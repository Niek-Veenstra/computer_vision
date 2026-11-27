import os
import sys
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QScroller,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ai_scanner_client.config import ClientSettings
from ai_scanner_client.interfaces.pyside6.app import ScannerDesktop
from ai_scanner_client.interfaces.pyside6.controller import DesktopState
from ai_scanner_client.interfaces.touch.development import TouchShutdownSignals
from ai_scanner_client.interfaces.touch.marker_events import MarkerEvents
from ai_scanner_client.interfaces.touch.scrolling import TouchDragScroll


class TouchKeyboard(QDialog):
    """Small local keyboard, including path characters, independent of the Pi desktop."""

    def __init__(self, field: QLineEdit, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tekst invoeren")
        self.setMinimumWidth(620)
        self.resize(680, 540)
        layout = QVBoxLayout(self)
        self.text = QLineEdit(field.text())
        self.text.setCursorPosition(len(field.text()))
        self.text.setReadOnly(True)
        layout.addWidget(self.text)
        self.uppercase = False
        self.letters: list[QPushButton] = []
        keys = QGridLayout()
        for row, characters in enumerate(
            [
                "1234567890",
                "qwertyuiop",
                "asdfghjkl",
                "zxcvbnm",
                "/._-:~@",
            ]
        ):
            for column, character in enumerate(characters):
                button = QPushButton(character)
                button.setMinimumSize(52, 54)
                button.clicked.connect(lambda checked=False, key=character: self.insert(key))
                keys.addWidget(button, row, column)
                if character.isalpha():
                    self.letters.append(button)
        layout.addLayout(keys)
        editing = QHBoxLayout()
        for title, action in [
            ("ABC / abc", self.shift),
            ("Spatie", lambda: self.insert(" ")),
            ("⌫", self.text.backspace),
            ("Wissen", self.text.clear),
        ]:
            button = QPushButton(title)
            button.clicked.connect(action)
            editing.addWidget(button)
        layout.addLayout(editing)
        actions = QHBoxLayout()
        cancel = QPushButton("Annuleren")
        cancel.clicked.connect(self.reject)
        accept = QPushButton("Toepassen")
        accept.setObjectName("confirm")
        accept.clicked.connect(self.accept)
        actions.addWidget(cancel)
        actions.addWidget(accept)
        layout.addLayout(actions)

    def insert(self, text: str) -> None:
        # QLineEdit.insert also works for a read-only display when called directly.
        self.text.insert(text.upper() if self.uppercase else text)

    def shift(self) -> None:
        self.uppercase = not self.uppercase
        for button in self.letters:
            button.setText(button.text().upper() if self.uppercase else button.text().lower())


class ScannerTouch(ScannerDesktop):
    """Touch layout using the desktop's worker, preview and complete action lifecycle."""

    _resend_column = 3

    def __init__(self, settings: ClientSettings, controller=None, preview=None) -> None:
        super().__init__(settings, controller, preview)
        self._marker_events = MarkerEvents(settings, self)
        self._marker_events.changed.connect(self._queue_marker_refresh)
        self._marker_version = -1
        self._marker_refresh_timer = QTimer(self, singleShot=True)
        self._marker_refresh_timer.timeout.connect(self._refresh_pending_markers)
        self.setWindowTitle("AI Scanner · Touch")
        self.resize(720, 1280)
        self.setStyleSheet(Path(__file__).with_name("style.qss").read_text())

    def _build(self) -> None:
        super()._build()
        old = self.takeCentralWidget()
        settings_scroll = old.widget(0)
        settings_scroll.setMinimumWidth(0)
        settings_scroll.setParent(None)
        sidebar = settings_scroll.widget()
        # Reuse all existing controls and their connections; only their layout changes.
        self.mode.setParent(None)
        self.mode_hint.setParent(None)
        for label in sidebar.findChildren(QLabel):
            if label.text() in {"Modus", "PySide6 desktop · YOLO + Keras"}:
                label.hide()
        for form in sidebar.findChildren(QFormLayout):
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        sidebar.layout().setContentsMargins(14, 14, 14, 14)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(12, 8, 12, 8)
        heading = QHBoxLayout()
        title = QLabel("AI Scanner")
        title.setObjectName("heading")
        heading.addWidget(title, 1)
        close = QPushButton("Afsluiten")
        close.clicked.connect(self.close)
        heading.addWidget(close)
        layout.addLayout(heading)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.TabPosition.South)
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs, 1)

        self.scan_page = QScrollArea()
        self.scan_page.setWidgetResizable(True)
        scan_body = QWidget()
        self.scan_page.setWidget(scan_body)
        scan = QVBoxLayout(scan_body)
        self._scan_layout = scan
        scan.setContentsMargins(0, 8, 0, 8)
        scan.addWidget(self.mode)
        scan.addWidget(self.mode_hint)
        scan.addWidget(self.canvas, 1)
        results = QScrollArea()
        results.setWidgetResizable(True)
        results.setFixedHeight(110)
        results.setWidget(self.prediction_info)
        scan.addWidget(results)
        controls = QGridLayout()
        controls.addWidget(self.camera_button, 0, 0, 1, 2)
        for column, (button, text) in enumerate(
            [(self.review_button, "Controleer"), (self.save_button, "Bevestigen")]
        ):
            button.setText(text)
            controls.addWidget(button, 1, column)
        # Keep the inherited action state available to the focused scan controls.
        for widget in [
            self.cancel_button,
            self.retry_button,
            self.diagnostic_button,
            self.diagnostic_info,
        ]:
            widget.setParent(root)
            widget.hide()
        scan.addLayout(controls)
        self.tabs.addTab(self.scan_page, "Scannen")

        self.session_page = QScrollArea()
        self.session_page.setWidgetResizable(True)
        session_body = QWidget()
        self.session_page.setWidget(session_body)
        session = QVBoxLayout(session_body)
        session_hint = QLabel("Kies de volledige pipeline bij Scannen voor opnamesessies.")
        session_hint.setWordWrap(True)
        session.addWidget(session_hint)
        session.addWidget(self.recording_group, 1)
        recording_layout = self.recording_group.layout()
        old_row = recording_layout.takeAt(0).layout()
        while old_row.count():
            old_row.takeAt(0)
        self.refresh_markers_button = QPushButton("Markers vernieuwen")
        self.refresh_markers_button.clicked.connect(self._refresh_markers)
        self.refresh_markers_button.setEnabled(False)
        for index, button in enumerate(
            [
                self.start_button,
                self.refresh_markers_button,
                self.marker_button,
                self.complete_button,
            ]
        ):
            recording_layout.insertWidget(index, button)
        self.marker_button.setText("Geselecteerde marker scannen")
        self.markers.setMaximumHeight(16777215)
        self.markers.setMinimumHeight(240)
        self.markers.verticalHeader().setDefaultSectionSize(64)
        self.markers.setColumnCount(4)
        self.markers.setHorizontalHeaderLabels(["Marker", "Label", "Inhoud", "Opslaan"])
        header = self.markers.horizontalHeader()
        header.setSectionResizeMode(self._resend_column, QHeaderView.ResizeMode.Fixed)
        self.markers.setColumnWidth(self._resend_column, 180)
        self.tabs.addTab(self.session_page, "Sessies")
        self.tabs.addTab(settings_scroll, "Instellingen")
        self._drag_scroll = TouchDragScroll(self)
        for scroll in [self.scan_page, self.session_page, settings_scroll, results, self.markers]:
            QScroller.grabGesture(scroll.viewport(), QScroller.ScrollerGestureType.TouchGesture)
            self._drag_scroll.register(scroll)
        for combo in [self.mode, self.models, self.detector_choices, self.task]:
            combo.setMinimumWidth(0)
            combo.view().setMinimumWidth(0)
        for field in sidebar.findChildren(QLineEdit):
            field.installEventFilter(self)
        for button in sidebar.findChildren(QPushButton):
            button.setMaximumWidth(16777215)
        self._overview = root
        self._focus_active = False
        self._return_page = self.scan_page
        self._screens = QStackedWidget()
        self._screens.addWidget(root)
        self._capture_page = QWidget()
        self._capture_layout = QVBoxLayout(self._capture_page)
        self._capture_layout.setContentsMargins(8, 8, 8, 8)
        self.capture_hint = QLabel()
        self.capture_hint.setWordWrap(True)
        self._capture_layout.addWidget(self.capture_hint)
        actions = QHBoxLayout()
        self.capture_back = QPushButton("Terug")
        self.capture_back.clicked.connect(self.cancel)
        self.capture_confirm = QPushButton("Bevestigen")
        self.capture_confirm.setObjectName("confirm")
        self.capture_confirm.clicked.connect(self._confirm_capture)
        for button in [self.capture_back, self.capture_confirm]:
            button.setMinimumHeight(76)
            actions.addWidget(button)
        self._capture_layout.addLayout(actions)
        self._screens.addWidget(self._capture_page)
        self.canvas.installEventFilter(self)
        self.setCentralWidget(self._screens)
        old.deleteLater()

    def eventFilter(self, watched, event) -> bool:
        if (
            watched is self.canvas
            and self._focus_active
            and event.type() == QEvent.Type.MouseButtonRelease
        ):
            if self._frozen:
                self.retry()
            else:
                self.review()
            return True
        if isinstance(watched, QLineEdit) and event.type() == QEvent.Type.MouseButtonRelease:
            keyboard = TouchKeyboard(watched, self)
            if keyboard.exec() == QDialog.DialogCode.Accepted:
                watched.setText(keyboard.text.text())
                if isinstance(watched.parent(), QAbstractSpinBox):
                    watched.parent().interpretText()
            keyboard.deleteLater()
            return True
        return super().eventFilter(watched, event)

    def _browse(self) -> None:
        dialog = QFileDialog(self, "YOLO-model kiezen", "", "YOLO (*.pt)")
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.resize(680, 900)
        for field in dialog.findChildren(QLineEdit):
            field.installEventFilter(self)
        if dialog.exec() and dialog.selectedFiles():
            self.weights.setText(dialog.selectedFiles()[0])
        dialog.deleteLater()

    def _display_state(self, state: DesktopState) -> None:
        super()._display_state(state)
        if state.document is None:
            return
        for row, marker in enumerate(state.document.markers):
            button = QPushButton("Opnieuw sturen")
            button.clicked.connect(
                lambda checked=False, row=row, marker_id=marker.id: self._resend_marker(
                    row, marker_id
                )
            )
            self.markers.setCellWidget(row, self._resend_column, button)

    def _queue_marker_refresh(self, version: int) -> None:
        self._marker_version = max(self._marker_version, version)
        self._schedule_marker_refresh()

    def _schedule_marker_refresh(self) -> None:
        document = self.state.document if self.state is not None else None
        document_id = document.document_id if document is not None and not self._closing else None
        if document_id != self._marker_events.document_id:
            self._marker_version = -1
            self._marker_refresh_timer.stop()
            self._marker_events.watch(document_id)
        if (
            document_id is not None
            and self._marker_version > document.version
            and self._task is None
            and not self._marker_refresh_timer.isActive()
        ):
            self._marker_refresh_timer.start(1000)

    def _refresh_pending_markers(self) -> None:
        if not self.refresh_markers_button.isEnabled():
            return
        if self._marker_version > self.state.document.version:
            self._refresh_markers()

    def _refresh_markers(self) -> None:
        selected = self.markers.item(self.markers.currentRow(), 0)
        selected_id = selected.text() if selected is not None else None

        def display(state: DesktopState) -> None:
            self._display_state(state)
            for row, marker in enumerate(state.document.markers):
                if str(marker.id) == selected_id:
                    self.markers.selectRow(row)
                    break
            self.status.setText(f"Markers vernieuwd · documentversie {state.document.version}.")

        self._submit(self.controller.refresh_markers, display, "Markers ophalen…")

    def _resend_marker(self, row: int, marker_id: UUID) -> None:
        if self._task is not None or self._closing:
            return
        self.markers.selectRow(row)

        def display(state: DesktopState) -> None:
            self._display_state(state)
            self.markers.selectRow(row)
            self.status.setText("Marker opnieuw opgeslagen")

        self._submit(
            lambda: self.controller.resend_marker(marker_id),
            display,
            "Marker opnieuw versturen…",
        )

    def _begin_preview(self, operation, success) -> None:
        if self._task is not None:
            return
        self._return_page = self.tabs.currentWidget()
        self.tabs.setCurrentWidget(self.scan_page)
        super()._begin_preview(operation, success)

    def _confirm_capture(self) -> None:
        if self._frozen:
            self.save()
        else:
            self.review()

    def _update_controls(self) -> None:
        super()._update_controls()
        if not hasattr(self, "_screens"):
            return
        self.refresh_markers_button.setEnabled(self.complete_button.isEnabled())
        if hasattr(self, "_marker_events"):
            self._schedule_marker_refresh()
        if self._preview_active != self._focus_active:
            self._focus_active = self._preview_active
            if self._focus_active:
                self._capture_layout.insertWidget(1, self.canvas, 1)
                self._screens.setCurrentWidget(self._capture_page)
            else:
                self._scan_layout.insertWidget(2, self.canvas, 1)
                self._screens.setCurrentWidget(self._overview)
                self.tabs.setCurrentWidget(self._return_page)
        self.capture_back.setEnabled(self.cancel_button.isEnabled())
        self.capture_confirm.setEnabled(
            self.save_button.isEnabled() if self._frozen else self.review_button.isEnabled()
        )
        if self._waiting or self._closing:
            hint = "Even wachten…"
        elif self._frozen:
            hint = "Bevestig om op te slaan. Tik op het beeld om opnieuw te scannen."
        elif self._has_detections:
            hint = "Tik op Bevestigen om het resultaat eerst te controleren."
        else:
            hint = "Camera starten…" if self.preview.snapshot() is None else "Zoeken naar symbolen…"
        self.capture_hint.setText(hint)

    def _update_preview(self) -> None:
        super()._update_preview()
        if self._preview_active and not self._waiting and not self._closing:
            self.status.setText(
                "Controleer het resultaat en tik op Bevestigen."
                if self._frozen
                else "Live · Tik op Controleer om het beeld vast te zetten."
            )


def run(settings: ClientSettings, fullscreen: bool = True) -> int:
    if (
        sys.platform.startswith("linux")
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
        and not os.environ.get("QT_QPA_PLATFORM")
    ):
        raise RuntimeError("Start de touch-app in een grafische sessie op de Raspberry Pi.")
    application = QApplication.instance() or QApplication([sys.argv[0]])
    application.setApplicationName("AI Scanner Touch")
    application.setStyle("Fusion")
    window = ScannerTouch(settings)
    shutdown_signals = TouchShutdownSignals(window)
    if fullscreen:
        window.showFullScreen()
    else:
        window.show()
    try:
        return application.exec()
    finally:
        shutdown_signals.restore()
