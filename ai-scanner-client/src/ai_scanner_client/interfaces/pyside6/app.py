import os
import sys
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Slot
from PySide6.QtGui import QCloseEvent, QImage, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ai_scanner_client.camera.region import RecognitionRegion
from ai_scanner_client.config import ClientSettings
from ai_scanner_client.inference.inspection import PreviewMode
from ai_scanner_client.inference.expression_display import display_expression
from ai_scanner_client.interfaces.pyside6.controller import DesktopController, DesktopState
from ai_scanner_client.interfaces.pyside6.preview import DesktopPreview
from ai_scanner_client.interfaces.pyside6.worker import ServiceTask
from ai_scanner_client.model_management.bundle import DetectorManifest
from ai_scanner_client.models import DetectorPrediction, PagePrediction, PageRecognitionResult


def plain_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class CameraCanvas(QWidget):
    """Paint native camera pixels; QPixmap/GUI operations stay on the main thread."""

    def __init__(self) -> None:
        super().__init__()
        self.image = QImage()
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(800, 450)

    def set_image(self, image: QImage) -> None:
        self.image = image
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        if self.image.isNull():
            painter.setPen(Qt.GlobalColor.lightGray)
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "Open de camera om livebeeld te bekijken"
            )
            return
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        target = QRect(
            (self.width() - size.width()) // 2,
            (self.height() - size.height()) // 2,
            size.width(),
            size.height(),
        )
        painter.drawImage(target, self.image)


class ScannerDesktop(QMainWindow):
    def __init__(
        self,
        settings: ClientSettings,
        controller: DesktopController | None = None,
        preview: DesktopPreview | None = None,
    ) -> None:
        super().__init__()
        self.preview = preview or (
            controller.preview if controller is not None else DesktopPreview()
        )
        self.controller = controller or DesktopController(settings, self.preview)
        self.state: DesktopState | None = None
        self._task: ServiceTask | None = None
        self._success: Callable[[object], None] | None = None
        self._failure: Callable[[str], None] | None = None
        self._preview_active = False
        self._frozen = False
        self._has_detections = False
        self._waiting = False
        self._closing = False
        self._shutdown_started = False
        self._can_close = False
        self._revision = -1
        self._shortcuts: list[QShortcut] = []
        self.setWindowTitle("AI Scanner · Desktop")
        self.resize(1280, 880)
        self._build()
        self.setStyleSheet(Path(__file__).with_name("style.qss").read_text())
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_preview)
        self._timer.start(50)
        for key, action in [
            ("Space", self.review),
            ("Return", self.save),
            ("R", self.retry),
            ("Escape", self.cancel),
            ("D", self.capture_diagnostic),
        ]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(action)
            shortcut.setEnabled(False)
            self._shortcuts.append(shortcut)
        QTimer.singleShot(0, self.refresh_models)

    def _build(self) -> None:
        root = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(root)
        sidebar = QWidget()
        left = QVBoxLayout(sidebar)
        title = plain_label("AI Scanner")
        title.setObjectName("heading")
        left.addWidget(title)
        left.addWidget(plain_label("PySide6 desktop · YOLO + Keras"))
        left.addWidget(plain_label("Modus"))
        self.mode = QComboBox()
        self.mode.addItem("Alleen objectdetectie · YOLO", PreviewMode.DETECT)
        self.mode.addItem("Alleen segmentatie · YOLO", PreviewMode.SEGMENT)
        self.mode.addItem("Volledige pipeline · YOLO + Keras", PreviewMode.PIPELINE)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        left.addWidget(self.mode)
        self.mode_hint = plain_label(
            "Testmodus: alleen YOLO-boxes, klassen en confidence. Keras uit."
        )
        left.addWidget(self.mode_hint)
        self.region_group = QGroupBox("Regelkader · camera")
        region_form = QFormLayout(self.region_group)
        self.region_enabled = QCheckBox("Alleen binnen kader herkennen")
        self.region_enabled.setChecked(True)
        self.region_width = QSpinBox()
        self.region_width.setRange(10, 100)
        self.region_width.setSuffix(" %")
        self.region_width.setValue(85)
        self.region_height = QSpinBox()
        self.region_height.setRange(5, 100)
        self.region_height.setSuffix(" %")
        self.region_height.setValue(25)
        region_form.addRow(self.region_enabled)
        region_form.addRow("Breedte", self.region_width)
        region_form.addRow("Hoogte", self.region_height)
        region_form.addRow(
            plain_label(
                "Plaats één volledige regel in het gele kader. "
                "Stop de preview om het kader aan te passen."
            )
        )
        left.addWidget(self.region_group)
        self.models = QComboBox()
        self.models.currentIndexChanged.connect(self._show_model)
        left.addWidget(self.models)
        self.refresh_button = QPushButton("Vernieuwen")
        self.select_button = QPushButton("Model selecteren")
        self.refresh_button.clicked.connect(self.refresh_models)
        self.select_button.clicked.connect(self.select_model)
        row = QHBoxLayout()
        row.addWidget(self.refresh_button)
        row.addWidget(self.select_button)
        left.addLayout(row)
        self.model_info = plain_label("Modellen zoeken…")
        left.addWidget(self.model_info)
        self.detector_group = QGroupBox("Detector instellen bij deze classifier")
        form = QFormLayout(self.detector_group)
        self.weights = QLineEdit()
        self.weights.setPlaceholderText("YOLO .pt-bestand")
        browse = QPushButton("…")
        browse.setMaximumWidth(36)
        browse.clicked.connect(self._browse)
        file_row = QHBoxLayout()
        file_row.addWidget(self.weights)
        file_row.addWidget(browse)
        form.addRow("Gewichten", file_row)
        self.architecture = QLineEdit()
        self.run_id = QLineEdit()
        self.task = QComboBox()
        self.task.addItems(["detect", "segment"])
        self.confidence = QDoubleSpinBox()
        self.confidence.setRange(0.01, 1.0)
        self.confidence.setSingleStep(0.05)
        self.confidence.setValue(0.25)
        self.image_size = QSpinBox()
        self.image_size.setRange(128, 4096)
        self.image_size.setValue(960)
        form.addRow("Architectuur", self.architecture)
        form.addRow("Trainingsrun", self.run_id)
        form.addRow("Taak", self.task)
        form.addRow("Confidence", self.confidence)
        form.addRow("YOLO beeldmaat", self.image_size)
        self.detector_choices = QComboBox()
        form.addRow("Bewaarde YOLO-modellen", self.detector_choices)
        self.choose_detector_button = QPushButton("Dit YOLO-model gebruiken")
        self.choose_detector_button.clicked.connect(self.choose_detector)
        form.addRow(self.choose_detector_button)
        self.configure_button = QPushButton("Detector opslaan")
        self.configure_button.clicked.connect(self.configure_detector)
        form.addRow(self.configure_button)
        left.addWidget(self.detector_group)
        self.backend_button = QPushButton("Backend controleren")
        self.backend_button.clicked.connect(self.check_backend)
        left.addWidget(self.backend_button)
        self.backend_info = plain_label("Backend nog niet gecontroleerd")
        left.addWidget(self.backend_info)
        left.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(sidebar)
        scroll.setMinimumWidth(300)
        root.addWidget(scroll)
        right = QWidget()
        main = QVBoxLayout(right)
        self.status = plain_label("Welkom. Selecteer expliciet een model om te beginnen.")
        self.status.setObjectName("status")
        main.addWidget(self.status)
        self.canvas = CameraCanvas()
        main.addWidget(self.canvas, 1)
        self.prediction_info = plain_label("Geen herkenningsresultaat")
        self.prediction_info.setObjectName("prediction")
        main.addWidget(self.prediction_info)
        controls = QHBoxLayout()
        self.camera_button = QPushButton("Camera openen")
        self.review_button = QPushButton("Controleer · Spatie")
        self.save_button = QPushButton("Bevestigen · Enter")
        self.retry_button = QPushButton("Opnieuw · R")
        self.cancel_button = QPushButton("Stoppen · Esc")
        for button, action in [
            (self.camera_button, self.open_camera),
            (self.review_button, self.review),
            (self.save_button, self.save),
            (self.retry_button, self.retry),
            (self.cancel_button, self.cancel),
        ]:
            button.clicked.connect(action)
            controls.addWidget(button)
        self.save_button.setObjectName("confirm")
        main.addLayout(controls)
        diagnostic_row = QHBoxLayout()
        self.diagnostic_button = QPushButton("Testbeeld bewaren · D")
        self.diagnostic_button.clicked.connect(self.capture_diagnostic)
        diagnostic_row.addWidget(self.diagnostic_button)
        self.diagnostic_info = plain_label(
            "Bewaar bij fouten het ruwe beeld en de exacte modeluitsnede."
        )
        self.diagnostic_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        diagnostic_row.addWidget(self.diagnostic_info, 1)
        main.addLayout(diagnostic_row)
        recording = QGroupBox("Opnamesessie")
        self.recording_group = recording
        recording_layout = QVBoxLayout(recording)
        row = QHBoxLayout()
        self.start_button = QPushButton("Sessie starten")
        self.complete_button = QPushButton("Sessie afronden")
        self.marker_button = QPushButton("Preview geselecteerde marker")
        self.start_button.clicked.connect(self.start_recording)
        self.complete_button.clicked.connect(self.complete_recording)
        self.marker_button.clicked.connect(self.scan_marker)
        for button in [self.start_button, self.complete_button, self.marker_button]:
            row.addWidget(button)
        recording_layout.addLayout(row)
        self.markers = QTableWidget(0, 3)
        self.markers.setHorizontalHeaderLabels(["Marker", "Label", "Inhoud"])
        self.markers.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.markers.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.markers.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.markers.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.markers.itemSelectionChanged.connect(self._update_controls)
        self.markers.setMaximumHeight(180)
        recording_layout.addWidget(self.markers)
        main.addWidget(recording)
        root.addWidget(right)
        root.setSizes([340, 940])
        self._update_controls()

    def _submit(
        self,
        operation: Callable[[], object],
        success: Callable[[object], None],
        message: str,
        failure: Callable[[str], None] | None = None,
    ) -> None:
        if self._task is not None:
            return
        self.status.setText(message)
        self.status.setProperty("error", False)
        self._success = success
        self._failure = failure
        self._task = ServiceTask(operation, self.controller.error_message)
        self._task.succeeded.connect(self._task_result)
        self._task.failed.connect(self._task_error)
        self._task.finished.connect(self._task_finished)
        self._update_controls()
        self._task.start()

    @Slot(object)
    def _task_result(self, result: object) -> None:
        if self._success is not None:
            self._success(result)

    @Slot(str)
    def _task_error(self, message: str) -> None:
        if self._failure is not None:
            self._failure(message)
            return
        self.status.setText(message)
        self.status.setProperty("error", True)

    @Slot()
    def _task_finished(self) -> None:
        task, self._task = self._task, None
        self._success = None
        self._failure = None
        self._preview_active = False
        if task is not None:
            task.deleteLater()
        self._update_controls()
        if self._closing:
            if self._shutdown_started:
                self._can_close = True
                self.close()
            else:
                self._shutdown()

    def refresh_models(self) -> None:
        self._submit(self.controller.refresh, self._display_state, "Modellen controleren…")

    def select_model(self) -> None:
        model_id = self.models.currentData()
        if model_id is not None:
            self._submit(
                lambda: self.controller.select(model_id),
                self._display_state,
                "Modelselectie opslaan…",
            )

    def _display_state(self, state: DesktopState) -> None:
        previous = self.models.currentData()
        self.state = state
        self.models.blockSignals(True)
        self.models.clear()
        for model in state.registry.models:
            suffix = " ✓" if model.id == state.selected_id else ""
            self.models.addItem(model.id + suffix, model.id)
        index = self.models.findData(previous or state.selected_id)
        self.models.setCurrentIndex(max(0, index))
        self.models.blockSignals(False)
        self._show_model()
        self.markers.setRowCount(0)
        if state.document is not None:
            for marker in state.document.markers:
                row = self.markers.rowCount()
                self.markers.insertRow(row)
                values = [
                    str(marker.id),
                    marker.label or "",
                    " ".join(display_expression(item.value) for item in marker.content),
                ]
                for column, value in enumerate(values):
                    self.markers.setItem(row, column, QTableWidgetItem(value))
            if self.markers.rowCount():
                first_empty = next(
                    (i for i, m in enumerate(state.document.markers) if not m.content), 0
                )
                self.markers.selectRow(first_empty)
        count = len(state.registry.invalid_bundles)
        selection = state.selected_id or "geen; kies een model en druk op Model selecteren"
        text = f"Actief model: {selection}. {count} ongeldige bundle(s)."
        active_bundle = state.bundles.get(state.selected_id)
        active_detector = active_bundle.manifest.detector if active_bundle else None
        if active_detector is not None:
            text += f" YOLO: {active_detector.architecture} | Run: {active_detector.run_id}."
        else:
            text += " YOLO: niet ingesteld."
        if state.document is not None:
            text += f" Sessie actief · documentversie {state.document.version}."
        self.status.setText(text)
        self._update_controls()

    def _show_model(self, *args) -> None:
        bundle = self.state.bundles.get(self.models.currentData()) if self.state else None
        if bundle is None:
            issues = (
                "\n".join(item.reason for item in self.state.registry.invalid_bundles)
                if self.state
                else ""
            )
            self.model_info.setText("Geen geldig model gevonden.\n" + issues)
            return
        manifest = bundle.manifest
        detector = manifest.detector
        self.detector_choices.clear()
        for option in bundle.detector_options:
            active = detector is not None and option.model_file == detector.model_file
            label = f"{option.architecture} | {option.run_id}" + (" (actief)" if active else "")
            self.detector_choices.addItem(label, option.model_file)
        if detector is not None:
            index = self.detector_choices.findData(detector.model_file)
            self.detector_choices.setCurrentIndex(max(0, index))
        self.choose_detector_button.setEnabled(bool(bundle.detector_options))
        self.model_info.setText(
            f"Classifier: {manifest.architecture}\nRun: {manifest.run_id}\n"
            f"Detector: {detector.architecture if detector else 'niet ingesteld'}\n"
            f"Detector run: {detector.run_id if detector else 'niet ingesteld'}\n"
            f"RGB · 128 x 128 · float32 · geen normalisatie"
        )
        self.weights.setText(str(bundle.detector_path) if bundle.detector_path else "")
        self.architecture.setText(detector.architecture if detector else "")
        self.run_id.setText(detector.run_id if detector else "")
        self.task.setCurrentText(detector.task if detector else "detect")
        self.confidence.setValue(detector.confidence_threshold if detector else 0.25)
        self.image_size.setValue(detector.image_size if detector else 960)
        self._update_controls()

    def _browse(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "YOLO-model kiezen", "", "YOLO (*.pt)")
        if filename:
            self.weights.setText(filename)

    def choose_detector(self) -> None:
        if self.state is None or self.models.currentData() is None:
            return
        model_id = self.models.currentData()
        model_file = self.detector_choices.currentData()
        if model_file is None:
            return
        self._submit(
            lambda: self.controller.select_detector(model_id, model_file),
            self._display_state,
            "YOLO-model selecteren en controleren…",
        )

    def configure_detector(self) -> None:
        if self.state is None or self.models.currentData() is None:
            return
        model_id = self.models.currentData()
        source = Path(self.weights.text()).expanduser()
        existing = self.state.bundles[model_id].manifest.detector
        values = existing.model_dump(by_alias=False) if existing else {}
        values.update(
            format="ultralytics",
            model_file=source.name,
            architecture=self.architecture.text(),
            run_id=self.run_id.text(),
            task=self.task.currentText(),
            confidence_threshold=self.confidence.value(),
            image_size=self.image_size.value(),
        )
        try:
            configuration = DetectorManifest.model_validate(values)
        except ValueError as error:
            self._task_error(str(error))
            return
        self._submit(
            lambda: self.controller.configure_detector(model_id, source, configuration),
            self._display_state,
            "Detector kopiëren en controleren…",
        )

    def check_backend(self) -> None:
        if self._task is not None:
            return

        def display(identity):
            self.backend_info.setText(f"Verbonden: {identity.name}\n{identity.id}")
            self.status.setText("Backendverbinding geslaagd")

        def unavailable(message):
            self.backend_info.setText(message)
            self.status.setText("Backendcontrole niet gelukt.")

        self.backend_info.setText("Verbinding controleren…")
        self._submit(
            self.controller.check_backend, display, "Backend controleren…", failure=unavailable
        )

    def start_recording(self) -> None:
        mode = self.mode.currentData()
        self._submit(
            lambda: self.controller.start_recording(mode),
            self._display_state,
            "Modellen laden en opnamesessie starten…",
        )

    def complete_recording(self) -> None:
        self._submit(self.controller.complete_recording, self._display_state, "Sessie afronden…")

    def _begin_preview(self, operation, success) -> None:
        if self._task is not None:
            return
        self.preview.prepare()
        self._revision = -1
        self._preview_active = True
        self._frozen = self._has_detections = self._waiting = False
        self.prediction_info.setText("Herkenning starten…")
        self._submit(operation, success, "Camera openen en modellen laden… Esc om te stoppen.")

    def _selected_region(self) -> RecognitionRegion | None:
        if not self.region_enabled.isChecked():
            return None
        return RecognitionRegion(self.region_width.value() / 100, self.region_height.value() / 100)

    def open_camera(self) -> None:
        mode = self.mode.currentData()
        region = self._selected_region()
        self._begin_preview(
            lambda: self.controller.preview_camera(mode, region), self._display_prediction
        )

    def scan_marker(self) -> None:
        row = self.markers.currentRow()
        if row < 0:
            return
        marker_id = UUID(self.markers.item(row, 0).text())
        region = self._selected_region()

        def display(value):
            result, state = value
            self._display_state(state)
            if isinstance(result, PageRecognitionResult):
                self._display_prediction(result.prediction)
            self.status.setText("Marker opgeslagen")

        self._begin_preview(lambda: self.controller.scan_marker(marker_id, region), display)

    def _mode_changed(self, *args) -> None:
        mode = self.mode.currentData()
        hints = {
            PreviewMode.DETECT: "Testmodus: alleen YOLO-boxes, klassen en confidence. Keras uit.",
            PreviewMode.SEGMENT: (
                "Testmodus: YOLO-boxes en gekleurde objectmaskers. Keras uit. "
                "Gebruik segmentatiegewichten met opgeslagen taak segment."
            ),
            PreviewMode.PIPELINE: (
                "Volledige herkenning met YOLO en Keras; markerupdates beschikbaar."
            ),
        }
        self.mode_hint.setText(hints[mode])
        self._update_controls()

    def _display_prediction(self, result: PagePrediction | DetectorPrediction) -> None:
        if isinstance(result, DetectorPrediction):
            self.prediction_info.setText(
                f"{result.task} · {len(result.detections)} objecten · Keras uit\n"
                f"{result.model_id} · {result.architecture} / {result.run_id}"
            )
            self.status.setText("YOLO-testresultaat bevestigd · lokaal, geen marker gewijzigd")
            return
        self.prediction_info.setText(
            f"Reeks: {display_expression(result.sequence or '(geen symbolen)')} · {len(result.detections)} symbolen\n"
            f"{result.model_id} · {result.detector_architecture}/{result.detector_run_id} → "
            f"{result.classifier_architecture}/{result.classifier_run_id}"
        )
        if result.spatial_run_id:
            self.prediction_info.setText(self.prediction_info.text() + f"\nMLP: {result.spatial_run_id}")
        self.status.setText("; ".join(result.expression_warnings) or "Herkenningsresultaat bevestigd")

    def _update_preview(self) -> None:
        if not self._preview_active:
            return
        path = self.preview.diagnostic_path()
        if path is not None:
            self.diagnostic_info.setText(f"Testbeeld bewaard: {path}")
        frame = self.preview.snapshot()
        if frame is None or frame.revision == self._revision:
            return
        self._revision = frame.revision
        self.canvas.set_image(frame.image)
        self._frozen = frame.frozen
        result = frame.prediction
        self._has_detections = result is not None and bool(result.detections)
        if result is not None:
            if isinstance(result, DetectorPrediction):
                labels = "  |  ".join(
                    f"{item.label} {item.confidence:.0%}"
                    for item in sorted(result.detections, key=lambda item: item.box.left)[:20]
                )
                region_text = "heel beeld"
                if result.region is not None:
                    box = result.region
                    region_text = (
                        f"kader {box.right - box.left:.0f} x {box.bottom - box.top:.0f} px"
                    )
                self.prediction_info.setText(
                    f"{result.task} · {len(result.detections)} objecten · {region_text} · "
                    f"Keras uit\n{labels}"
                )
            else:
                labels = "  |  ".join(
                    f"{item.prediction.label} {item.prediction.confidence:.0%}"
                    for item in sorted(result.detections, key=lambda item: item.box.left)[:20]
                )
                warnings = "\n" + "; ".join(result.expression_warnings) if result.expression_warnings else ""
                self.prediction_info.setText(f"Reeks: {display_expression(result.sequence or '')[:120]}\n{labels}{warnings}")
        if not self._waiting and not self._closing:
            self.status.setText(
                "Controleer het resultaat en bevestig met Enter."
                if frame.frozen
                else "Live · Spatie om het resultaat te controleren."
            )
        self._update_controls()

    def _update_controls(self) -> None:
        idle = self._task is None and not self._closing
        active_session = self.state is not None and self.state.document is not None
        selected = self.state is not None and self.state.selected_id in self.state.bundles
        full_pipeline = self.mode.currentData() == PreviewMode.PIPELINE
        self.mode.setEnabled(idle and not active_session)
        self.recording_group.setVisible(full_pipeline)
        self.region_group.setVisible(True)
        self.region_group.setEnabled(idle)
        self.models.setEnabled(idle and not active_session)
        self.refresh_button.setEnabled(idle and not active_session)
        self.select_button.setEnabled(idle and not active_session and self.models.count() > 0)
        self.detector_group.setEnabled(idle and not active_session and self.models.count() > 0)
        self.backend_button.setEnabled(idle)
        self.camera_button.setEnabled(idle and selected and not active_session)
        self.start_button.setEnabled(idle and selected and not active_session and full_pipeline)
        self.complete_button.setEnabled(idle and active_session)
        self.marker_button.setEnabled(idle and active_session and self.markers.currentRow() >= 0)
        self.markers.setEnabled(idle)
        for shortcut in self._shortcuts:
            shortcut.setEnabled(self._preview_active and not self._waiting and not self._closing)
        interactive = self._preview_active and not self._waiting and not self._closing
        self.review_button.setEnabled(interactive and self._has_detections and not self._frozen)
        self.save_button.setEnabled(interactive and self._frozen)
        self.retry_button.setEnabled(interactive and self._frozen)
        self.cancel_button.setEnabled(interactive)
        self.diagnostic_button.setEnabled(interactive)

    def capture_diagnostic(self) -> None:
        if self.diagnostic_button.isEnabled():
            self.preview.send_key(ord("d"))
            self.diagnostic_info.setText("Testbeeld bewaren…")

    def review(self) -> None:
        if self.review_button.isEnabled():
            self.preview.send_key(32)

    def save(self) -> None:
        if self.save_button.isEnabled():
            self.preview.send_key(13)
            self._waiting = True
            self.status.setText("Resultaat verwerken…")
            self._update_controls()

    def retry(self) -> None:
        if self.retry_button.isEnabled():
            self.preview.send_key(ord("r"))

    def cancel(self) -> None:
        if self.cancel_button.isEnabled():
            self.preview.close()
            self._waiting = True
            self.status.setText("Preview sluiten; lopende herkenning afronden…")
            self._update_controls()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._can_close:
            event.accept()
            return
        event.ignore()
        self._closing = True
        self.preview.close()
        self.status.setText("Afsluiten; camera en achtergrondwerk opruimen…")
        self._update_controls()
        if self._task is None:
            self._shutdown()

    def _shutdown(self) -> None:
        if self._shutdown_started:
            return
        self._shutdown_started = True
        self._submit(self.controller.close, lambda _: None, "Camera en verbinding sluiten…")


def run(settings: ClientSettings) -> int:
    if (
        sys.platform.startswith("linux")
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
        and not os.environ.get("QT_QPA_PLATFORM")
    ):
        raise RuntimeError("Start de desktop-app in een grafische sessie op de Pi (desktop/VNC).")
    application = QApplication.instance() or QApplication([sys.argv[0]])
    application.setApplicationName("AI Scanner Client")
    application.setStyle("Fusion")
    window = ScannerDesktop(settings)
    screen = application.primaryScreen()
    if screen is not None:
        available = screen.availableGeometry()
        window.resize(min(1280, available.width()), min(880, available.height()))
    window.show()
    return application.exec()
