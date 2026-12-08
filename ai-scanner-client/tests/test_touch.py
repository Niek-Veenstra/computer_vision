import json
from uuid import uuid4

import httpx
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLineEdit, QPushButton
from test_desktop import desktop_services as desktop_services
from test_desktop import qt_app as qt_app
from test_desktop import wait_for

from ai_scanner_client.backend.client import ScannerBackendClient
from ai_scanner_client.interfaces.touch.app import ScannerTouch, TouchKeyboard
from ai_scanner_client.interfaces.touch.development import TouchShutdownSignals
from ai_scanner_client.models import DocumentMarker, MarkerContent, Prediction


def shutdown(app, window):
    window.close()
    wait_for(app, lambda: window._can_close)


@pytest.mark.parametrize("failure_status", [0, 401, 502, 503, 504])
def test_backend_check_shows_short_error_and_can_recover(qt_app, desktop_services, failure_status):
    controller, preview, *_ = desktop_services
    status = [200]

    def respond(request):
        if status[0] == 0:
            raise httpx.ConnectError("internal connection details", request=request)
        if status[0] != 200:
            return httpx.Response(status[0], text="<html>proxy details</html>" * 1000)
        return httpx.Response(
            200,
            json={
                "id": "ca3999a4-1479-41ed-b03e-604b6cd3a7a8",
                "ownerId": "bbc167e5-a0b0-4c45-ac6c-ee722ac83540",
                "name": "Touch Pi",
                "createdAt": "2026-01-01T00:00:00Z",
                "lastSeenAt": None,
                "revokedAt": None,
            },
        )

    controller._backend_factory = lambda: ScannerBackendClient(
        "http://backend", "secret-do-not-print", transport=httpx.MockTransport(respond)
    )
    window = ScannerTouch(controller.settings, controller, preview)
    window.show()
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)
        window.check_backend()
        wait_for(qt_app, lambda: window._task is None)
        assert "Verbonden: Touch Pi" in window.backend_info.text()
        status[0] = failure_status
        window.check_backend()
        wait_for(qt_app, lambda: window._task is None)
        assert window.status.text() == "Backendcontrole niet gelukt."
        assert "Verbonden" not in window.backend_info.text()
        assert len(window.backend_info.text()) < 120
        assert "proxy details" not in window.backend_info.text()
        assert "secret-do-not-print" not in window.backend_info.text()
        assert window.backend_button.isEnabled()
        if failure_status == 401:
            assert "API-key" in window.backend_info.text()
        else:
            assert "niet bereikbaar" in window.backend_info.text()
        status[0] = 200
        window.check_backend()
        wait_for(qt_app, lambda: window._task is None)
        assert "Verbonden: Touch Pi" in window.backend_info.text()
    finally:
        shutdown(qt_app, window)


def test_portrait_layout_fits_and_every_action_is_reachable(qt_app, desktop_services, monkeypatch):
    controller, preview, *_ = desktop_services
    window = ScannerTouch(controller.settings, controller, preview)
    window.show()
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)
        assert window.width() == 720
        assert window.height() == 1280
        assert window.mode.currentData() == "pipeline"
        for page in range(window.tabs.count()):
            window.tabs.setCurrentIndex(page)
            qt_app.processEvents()
            assert window.minimumSizeHint().width() <= 720
        window.tabs.setCurrentIndex(0)
        qt_app.processEvents()
        assert window.mode.height() >= 64
        window.mode.showPopup()
        qt_app.processEvents()
        choices = window.mode.view()
        pipeline = window.mode.model().index(window.mode.count() - 1, 0)
        target = choices.visualRect(pipeline)
        assert target.height() >= 76
        QTest.mouseClick(choices.viewport(), Qt.MouseButton.LeftButton, pos=target.center())
        assert window.mode.currentIndex() == pipeline.row()
        assert not window.camera_button.isEnabled()
        for button in [
            window.camera_button,
        ]:
            assert button.height() >= 54
            top = button.mapTo(window, QPoint(0, 0))
            assert top.x() >= 0 and top.y() >= 0
            assert top.x() + button.width() <= 720
            assert top.y() + button.height() <= 1280
        for button in [window.review_button, window.save_button, window.retry_button, window.cancel_button, window.diagnostic_button]:
            assert not button.isVisible()
        assert window.canvas.height() >= 180
        window.grab().save("/tmp/scanner-touch.png")
        window.tabs.setCurrentIndex(2)
        window.select_button.click()
        wait_for(qt_app, lambda: window._task is None)
        window.tabs.setCurrentIndex(0)
        assert window.camera_button.isEnabled()
        QTest.mouseClick(window.camera_button, Qt.MouseButton.LeftButton)
        wait_for(qt_app, lambda: window._screens.currentWidget() == window._capture_page)
        window.capture_back.click()
        wait_for(qt_app, lambda: window._task is None)
        window.tabs.setCurrentIndex(2)

        def enter_number(keyboard):
            keyboard.text.setText("1280")
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(TouchKeyboard, "exec", enter_number)
        QTest.mouseClick(window.image_size.findChild(QLineEdit), Qt.MouseButton.LeftButton)
        assert window.image_size.value() == 1280
    finally:
        shutdown(qt_app, window)


def test_touch_scan_solutions_keep_separate_settings(qt_app, desktop_services, monkeypatch):
    controller, preview, *_ = desktop_services

    def name_solution(keyboard):
        keyboard.text.setText("Wiskunde")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(TouchKeyboard, "exec", name_solution)
    window = ScannerTouch(controller.settings, controller, preview)
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)
        window.select_button.click()
        wait_for(qt_app, lambda: window.state.selected_id is not None and window._task is None)
        window.preprocessing.setCurrentIndex(window.preprocessing.findData("contrast"))
        window.add_solution_button.click()
        wait_for(qt_app, lambda: window._task is None)
        assert window.scan_solution.currentText() == "Wiskunde"
        assert window.state.selected_id is None
        assert window.preprocessing.currentData() == "original"
        window.select_button.click()
        wait_for(qt_app, lambda: window.state.selected_id is not None and window._task is None)
        window.preprocessing.setCurrentIndex(window.preprocessing.findData("otsu"))

        window.settings_solution.setCurrentIndex(0)
        window.settings_solution.activated.emit(0)
        wait_for(qt_app, lambda: window._task is None)
        assert window.state.selected_id is not None
        assert window.preprocessing.currentData() == "contrast"
        window.scan_solution.setCurrentIndex(1)
        wait_for(qt_app, lambda: window._task is None)
        assert window.state.selected_id is not None
        assert window.settings_solution.currentText() == "Wiskunde"
        assert window.preprocessing.currentData() == "otsu"

        window.start_button.click()
        wait_for(qt_app, lambda: window.state.document is not None and window._task is None)
        assert not window.scan_solution.isEnabled()
    finally:
        shutdown(qt_app, window)

    reopened = ScannerTouch(controller.settings)
    try:
        wait_for(qt_app, lambda: reopened.state is not None and reopened._task is None)
        assert reopened.scan_solution.currentText() == "Wiskunde"
        assert reopened.state.selected_id is not None
        assert reopened.preprocessing.currentData() == "otsu"
    finally:
        shutdown(qt_app, reopened)


def test_touch_keyboard_edits_paths_and_cancel_keeps_original(qt_app):
    field = QLineEdit("/models/")
    keyboard = TouchKeyboard(field, field)
    keyboard.shift()
    keyboard.insert("a")
    keyboard.shift()
    keyboard.insert("-1.pt")
    assert keyboard.text.text() == "/models/A-1.pt"
    keyboard.text.backspace()
    assert keyboard.text.text() == "/models/A-1.p"
    keyboard.reject()
    assert keyboard.result() == QDialog.DialogCode.Rejected
    assert field.text() == "/models/"


def test_touch_marker_workflow_and_diagnostics(qt_app, desktop_services, monkeypatch):
    controller, preview, backend, cameras, *_ = desktop_services
    marker_id = backend.document.markers[0].id
    photos = controller.settings.diagnostics_directory / "markers" / str(marker_id)
    window = ScannerTouch(controller.settings, controller, preview)
    window.mode.setCurrentIndex(window.mode.findData("pipeline"))
    window.show()
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)
        window.select_button.click()
        wait_for(qt_app, lambda: window._task is None)
        window.tabs.setCurrentWidget(window.session_page)
        window.start_button.click()
        wait_for(qt_app, lambda: window._task is None)
        window.markers.clearSelection()
        window.tabs.setCurrentWidget(window.scan_page)
        assert window.camera_button.text() == "Kies een marker"
        QTest.mouseClick(window.camera_button, Qt.MouseButton.LeftButton)
        assert window.tabs.currentWidget() == window.session_page
        window.markers.selectRow(0)
        window.tabs.setCurrentWidget(window.scan_page)
        assert window.camera_button.text() == "Geselecteerde marker scannen"
        QTest.mouseClick(window.camera_button, Qt.MouseButton.LeftButton)
        wait_for(qt_app, lambda: window.review_button.isEnabled())
        assert window.tabs.currentWidget() == window.scan_page
        assert window._screens.currentWidget() == window._capture_page
        assert window.canvas.height() >= 1080
        assert {
            button.text() for button in window.findChildren(QPushButton) if button.isVisible()
        } == {"Terug", "Controleer"}
        window.grab().save("/tmp/scanner-touch-capture.png")
        window.diagnostic_button.click()
        wait_for(qt_app, lambda: preview.diagnostic_path() is not None)
        window.capture_confirm.click()
        wait_for(qt_app, lambda: window.save_button.isEnabled())
        assert backend.update_version is None
        QTest.mouseClick(window.canvas, Qt.MouseButton.LeftButton)
        wait_for(qt_app, lambda: window.review_button.isEnabled())
        window.capture_back.click()
        wait_for(qt_app, lambda: window._task is None)
        assert backend.update_version is None
        assert window._screens.currentWidget() == window._overview
        assert not photos.exists()
        assert window.tabs.currentWidget() == window.scan_page
        window.tabs.setCurrentWidget(window.session_page)
        window.preprocessing.setCurrentIndex(window.preprocessing.findData("contrast"))
        persisted = QSettings(window.touch_settings.fileName(), QSettings.Format.IniFormat)
        assert persisted.value("marker_preprocessing") == "contrast"
        original_predict = controller._pipeline.predict_image
        transformed_modes = []

        def predict_with_transform(image, *, crop_transform):
            transformed_modes.append(crop_transform(image).mode)
            return original_predict(image)

        monkeypatch.setattr(controller._pipeline, "predict_image", predict_with_transform)
        update_marker = backend.update_marker
        operations = []

        def fail_first_save(document_id, marker_id, **kwargs):
            operations.append(kwargs["operation_id"])
            if len(operations) == 1:
                raise RuntimeError("Verbinding verbroken")
            return update_marker(document_id, marker_id, **kwargs)

        monkeypatch.setattr(backend, "update_marker", fail_first_save)
        window.marker_button.click()
        wait_for(qt_app, lambda: window.review_button.isEnabled())
        window.capture_confirm.click()
        wait_for(qt_app, lambda: window.save_button.isEnabled())
        window.capture_confirm.click()
        wait_for(qt_app, lambda: window._task is None)
        assert window.status.text() == "Verbinding verbroken"
        assert transformed_modes and set(transformed_modes) == {"L"}
        assert window.markers.item(0, 2).text() == ""
        captures = list(photos.iterdir())
        assert len(captures) == 1
        prediction = json.loads((captures[0] / "prediction.json").read_text())
        box = prediction["detections"][0]["box"]

        first_crop = next(captures[0].glob("symbol-*.png"))
        second_crop = captures[0] / "symbol-999.png"
        second_crop.write_bytes(first_crop.read_bytes())

        window.photos_button.click()
        page = window.data_page
        assert window.tabs.currentWidget() == page
        assert page.markers.currentData() == marker_id
        assert len(page.images) == 3
        assert not page.previous_button.isEnabled()
        assert not page.run_button.isVisible()
        assert page.canvas.image.width() == 640
        assert page.canvas.image.pixelColor(int(box["left"]), int(box["top"])).name() == "#00edaa"
        page.next_button.click()
        assert page.current_crop == first_crop
        assert (page.canvas.image.width(), page.canvas.image.height()) == (60, 70)
        assert page.canvas.image.pixelColor(0, 0).name() == "#7b0000"
        page.filters.setCurrentIndex(page.filters.findData("contrast"))
        assert page.canvas.image.isGrayscale()

        classified = []

        def predict_images(images):
            classified.extend((image.mode, image.size) for image in images)
            return [Prediction.model_validate(prediction["detections"][0]["prediction"])]

        monkeypatch.setattr(controller._classifier, "predict_images", predict_images, raising=False)
        page.run_button.click()
        assert window._task is not None
        assert page.back_button.isEnabled()
        page.back_button.click()
        assert window.tabs.currentWidget() == window.session_page
        wait_for(qt_app, lambda: window._task is None)
        assert classified == [("L", (60, 70))]
        assert "Dit symbool · 8" in page.result.text()
        assert len(operations) == 1
        window.photos_button.click()
        assert page.current_crop == first_crop
        page.next_button.click()
        assert page.current_crop == second_crop
        assert not page.next_button.isEnabled()
        page.previous_button.click()
        assert page.current_crop == first_crop
        page.filters.setCurrentIndex(page.filters.findData("original"))
        assert page.result.text() == ""
        assert page.canvas.image.pixelColor(0, 0).name() == "#7b0000"
        window.resize(720, 600)
        qt_app.processEvents()
        assert page.scroll.verticalScrollBar().maximum() > 0
        back_position = page.back_button.mapTo(window, QPoint(0, 0))
        assert back_position.y() + page.back_button.height() <= 600
        QTest.mouseClick(page.back_button, Qt.MouseButton.LeftButton)
        assert window.tabs.currentWidget() == window.session_page
        window.markers.cellWidget(0, 3).click()
        wait_for(qt_app, lambda: window._task is None)
        assert operations[0] == operations[1]
        assert backend.update_version == 3
        assert window.markers.item(0, 2).text() == "8"
        assert window.status.text() == "Marker opnieuw opgeslagen"
        assert window.tabs.currentWidget() == window.session_page
        window.markers.cellWidget(0, 3).click()
        wait_for(qt_app, lambda: window._task is None)
        assert operations[2] != operations[1]
        assert backend.update_version == 4
        assert list(photos.iterdir()) == captures
        window.complete_button.click()
        wait_for(qt_app, lambda: window._task is None)
        assert not cameras[0].opened
        assert backend.closed
    finally:
        shutdown(qt_app, window)


def test_capture_error_restores_overview(qt_app, desktop_services):
    controller, preview, *_ = desktop_services
    window = ScannerTouch(controller.settings, controller, preview)
    window.show()
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)

        def broken_camera():
            raise RuntimeError("Camera niet beschikbaar")

        window._begin_preview(broken_camera, lambda _: None)
        wait_for(qt_app, lambda: window._task is None)
        assert window._screens.currentWidget() == window._overview
        assert "Camera niet beschikbaar" in window.status.text()
    finally:
        shutdown(qt_app, window)


def test_touch_resends_legacy_marker_as_equation(qt_app, desktop_services):
    controller, preview, backend, *_ = desktop_services
    backend.document.markers[0].content = [
        MarkerContent(type="inlineMath", value="class_12class_2class_8class_14class_8")
    ]
    window = ScannerTouch(controller.settings, controller, preview)
    window.mode.setCurrentIndex(window.mode.findData("pipeline"))
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)
        window.select_button.click()
        wait_for(qt_app, lambda: window._task is None)
        window.start_button.click()
        wait_for(qt_app, lambda: window._task is None)
        assert window.markers.item(0, 2).text() == "8-4=4"
        assert backend.update_version is None
        window.markers.cellWidget(0, 3).click()
        wait_for(qt_app, lambda: window._task is None)
        assert backend.update_content == [MarkerContent(type="inlineMath", value="8-4=4")]
    finally:
        shutdown(qt_app, window)


@pytest.mark.parametrize("automatic", [False, True])
def test_touch_refreshes_markers_during_active_session(qt_app, desktop_services, automatic):
    controller, preview, backend, cameras, *_ = desktop_services
    window = ScannerTouch(controller.settings, controller, preview)
    window.mode.setCurrentIndex(window.mode.findData("pipeline"))
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)
        assert not window.refresh_markers_button.isEnabled()
        window.select_button.click()
        wait_for(qt_app, lambda: window._task is None)
        window.start_button.click()
        wait_for(qt_app, lambda: window._task is None)
        original = backend.document.markers[0]
        added = DocumentMarker(id=uuid4(), label="Nieuwe marker", content=[])
        backend.document = backend.document.model_copy(
            update={"version": 4, "markers": [added, original]}
        )

        assert window.markers.rowCount() == 1
        if automatic:
            window._marker_events.changed.emit(4)
        else:
            window.refresh_markers_button.click()
        wait_for(qt_app, lambda: window.markers.rowCount() == 2 and window._task is None)

        assert window.markers.rowCount() == 2
        assert window.markers.item(0, 1).text() == added.label
        assert window.markers.currentRow() == 1
        assert window.state.document.version == 4
        assert len(cameras) == 1 and cameras[0].opened
    finally:
        shutdown(qt_app, window)


def test_reload_shutdown_releases_active_camera(qt_app, desktop_services):
    controller, preview, _, cameras, *_ = desktop_services
    window = ScannerTouch(controller.settings, controller, preview)
    window.mode.setCurrentIndex(window.mode.findData("pipeline"))
    window.show()
    signals = TouchShutdownSignals(window)
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)
        window.select_model()
        wait_for(qt_app, lambda: window._task is None)
        window.open_camera()
        wait_for(qt_app, lambda: window.capture_confirm.isEnabled())
        assert cameras[0].opened
        signals.request()
        wait_for(qt_app, lambda: window._can_close)
        assert not cameras[0].opened
        assert window._task is None
    finally:
        signals.restore()
        shutdown(qt_app, window)


def test_one_finger_drag_scrolls_over_fields_without_opening_keyboard(
    qt_app,
    desktop_services,
    monkeypatch,
):
    controller, preview, *_ = desktop_services
    window = ScannerTouch(controller.settings, controller, preview)
    window.mode.setCurrentIndex(window.mode.findData("pipeline"))
    window.show()
    try:
        wait_for(qt_app, lambda: window.state is not None and window._task is None)
        window.tabs.setCurrentIndex(2)
        qt_app.processEvents()
        settings = window.tabs.currentWidget()
        assert settings.verticalScrollBar().maximum() > 0

        def unexpected_keyboard(_keyboard):
            raise AssertionError("A swipe must not open the keyboard")

        monkeypatch.setattr(TouchKeyboard, "exec", unexpected_keyboard)
        field = window.region_width.findChild(QLineEdit)
        QTest.mousePress(field, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        QTest.mouseMove(field, QPoint(20, -100), delay=20)
        QTest.mouseRelease(field, Qt.MouseButton.LeftButton, pos=QPoint(20, -100))
        assert settings.verticalScrollBar().value() > 0
        clicks = []
        window.refresh_button.clicked.connect(lambda: clicks.append(True))
        QTest.mousePress(window.refresh_button, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        QTest.mouseMove(window.refresh_button, QPoint(20, -100), delay=20)
        QTest.mouseRelease(window.refresh_button, Qt.MouseButton.LeftButton, pos=QPoint(20, -100))
        assert not clicks

        # Even when the desktop scales the display, the pipeline page stays scrollable.
        window.resize(720, 600)
        window.tabs.setCurrentWidget(window.scan_page)
        qt_app.processEvents()
        assert window.scan_page.verticalScrollBar().maximum() > 0
        hint = window.mode_hint
        QTest.mousePress(hint, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        QTest.mouseMove(hint, QPoint(20, -100), delay=20)
        QTest.mouseRelease(hint, Qt.MouseButton.LeftButton, pos=QPoint(20, -100))
        assert window.scan_page.verticalScrollBar().value() > 0
    finally:
        shutdown(qt_app, window)
