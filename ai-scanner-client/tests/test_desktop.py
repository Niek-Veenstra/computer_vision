import os
import threading
import time

import pytest
from PIL import Image

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from ai_scanner_client.config import ClientSettings
from ai_scanner_client.interfaces.pyside6.app import ScannerDesktop
from ai_scanner_client.interfaces.pyside6.controller import DesktopController
from ai_scanner_client.interfaces.pyside6.preview import DesktopPreview
from ai_scanner_client.model_management.manager import ModelManager
from ai_scanner_client.model_management.registry import ModelRegistry
from ai_scanner_client.model_management.selection import ModelSelectionStore


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    yield app


def wait_for(app, predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Desktop did not reach the expected state")


@pytest.fixture
def desktop_services(tmp_path):
    from test_recognition_preview import PreviewCamera, PreviewPipeline
    from test_recording_session import FakeBackend, FakeCamera, FakeClassifier
    from test_tui import write_bundle

    class Camera(FakeCamera, PreviewCamera):
        def read_frame(self):
            assert self.opened
            return PreviewCamera.read_frame(self)

    classifier_loads = []
    pipeline_loads = []

    class ClassifierFactory:
        def create(self, bundle):
            classifier_loads.append(bundle.manifest.id)
            return FakeClassifier()

    class Pipeline(PreviewPipeline):
        def predict_image(self, image):
            result = super().predict_image(image)
            return result.model_copy(
                update={"image_width": image.width, "image_height": image.height}
            )

    class PipelineFactory:
        def create(self, bundle, classifier):
            assert isinstance(classifier, FakeClassifier)
            pipeline_loads.append(bundle.manifest.id)
            return Pipeline()

    write_bundle(tmp_path / "models")
    settings = ClientSettings(
        models_directory=tmp_path / "models",
        model_selection_path=tmp_path / "selection.json",
        scanner_api_key="secret-do-not-print",
        diagnostics_directory=tmp_path / "diagnostics",
    )
    manager = ModelManager(
        ModelRegistry(settings.models_directory),
        ModelSelectionStore(settings.model_selection_path),
        ClassifierFactory(),
        PipelineFactory(),
    )
    preview = DesktopPreview()
    backend = FakeBackend()
    cameras = []

    def camera_factory():
        camera = Camera()
        cameras.append(camera)
        return camera

    controller = DesktopController(settings, preview, manager, camera_factory, lambda: backend)
    yield controller, preview, backend, cameras, classifier_loads, pipeline_loads
    controller.close()


def test_native_mailbox_owns_pixels_and_does_not_queue_frames():
    preview = DesktopPreview()
    image = Image.new("RGB", (1280, 720), "red")
    preview.show(image)
    first = preview.snapshot()
    assert first.image.width() == 1280
    assert first.image.height() == 720
    image.paste("blue", (0, 0, 1280, 720))
    assert first.image.pixelColor(0, 0).red() == 255
    preview.show(image)
    assert preview.snapshot().image.pixelColor(0, 0).blue() == 255
    assert preview.snapshot().revision == first.revision + 1
    preview.close()
    assert preview.poll_key() == 27
    preview.prepare()
    assert preview.snapshot() is None
    assert preview.poll_key() == -1


def test_controller_requires_explicit_selection_and_reuses_both_models(desktop_services):
    controller, _, _, _, classifier_loads, pipeline_loads = desktop_services
    state = controller.refresh()
    assert state.selected_id is None
    with pytest.raises(RuntimeError, match="No model is selected"):
        controller.preview_camera()
    controller.select("cnn-v1-test")
    controller._load_models()
    controller._load_models()
    controller.start_recording()
    assert classifier_loads == ["cnn-v1-test"]
    assert pipeline_loads == ["cnn-v1-test"]
    with pytest.raises(RuntimeError, match="opnamesessie"):
        controller.refresh()
    assert controller.error_message(ValueError("key secret-do-not-print")) == "key [redacted]"


def test_desktop_scan_review_cancel_reopen_and_confirm(qt_app, desktop_services):
    controller, preview, backend, cameras, classifier_loads, pipeline_loads = desktop_services
    window = ScannerDesktop(controller.settings, controller, preview)
    window.mode.setCurrentIndex(window.mode.findData("pipeline"))
    window.show()
    try:
        wait_for(qt_app, lambda: window._task is None and window.state is not None)
        assert window.state.selected_id is None
        assert "detector-test-run" in window.model_info.text()
        assert "YOLO: niet ingesteld" in window.status.text()
        assert not window.camera_button.isEnabled()
        window.select_model()
        wait_for(qt_app, lambda: window._task is None)
        assert window.camera_button.isEnabled()
        assert "YOLO: yolo11n" in window.status.text()
        assert "detector-test-run" in window.status.text()
        assert window.region_group.isVisible()
        window.start_recording()
        wait_for(qt_app, lambda: window._task is None)
        assert window.markers.rowCount() == 1
        assert not cameras[0].captured
        window.scan_marker()
        wait_for(qt_app, lambda: window.review_button.isEnabled())
        assert not window.canvas.image.isNull()
        assert preview.snapshot().prediction.region is not None
        assert backend.update_version is None
        assert not window.save_button.isEnabled()
        window.review()
        wait_for(qt_app, lambda: window.save_button.isEnabled())
        window.cancel()
        wait_for(qt_app, lambda: window._task is None)
        assert backend.update_version is None
        assert cameras[0].opened

        window.scan_marker()
        wait_for(qt_app, lambda: window.review_button.isEnabled())
        window.review()
        wait_for(qt_app, lambda: window.save_button.isEnabled())
        window.save()
        wait_for(qt_app, lambda: window._task is None)
        assert backend.update_version == 3
        assert window.state.document.version == 4
        assert window.markers.item(0, 2).text() == "8"
        assert classifier_loads == pipeline_loads == ["cnn-v1-test"]
        window.complete_recording()
        wait_for(qt_app, lambda: window._task is None)
        assert not cameras[0].opened
        assert backend.closed
    finally:
        window.close()
        wait_for(qt_app, lambda: window._can_close)


def test_desktop_keeps_gui_responsive_and_waits_for_worker_on_close(qt_app, desktop_services):
    controller, preview, _, _, _, _ = desktop_services
    window = ScannerDesktop(controller.settings, controller, preview)
    window.mode.setCurrentIndex(window.mode.findData("pipeline"))
    window.show()
    wait_for(qt_app, lambda: window._task is None and window.state is not None)
    worker_started = threading.Event()
    release = threading.Event()
    gui_thread = threading.get_ident()
    observed_threads = []
    results = []
    ticks = []

    def operation():
        observed_threads.append(threading.get_ident())
        worker_started.set()
        release.wait(timeout=5)
        return "finished"

    def display(result):
        assert threading.get_ident() == gui_thread
        results.append(result)

    timer = QTimer(window)
    timer.timeout.connect(lambda: ticks.append(True))
    timer.start(10)
    window._submit(operation, display, "Testing worker")
    try:
        wait_for(qt_app, lambda: worker_started.is_set() and len(ticks) >= 3)
        assert observed_threads[0] != gui_thread
        window.close()
        assert window.isVisible()  # No terminate() or blocking wait() on the GUI thread.
        assert preview.poll_key() == 27
        release.set()
        wait_for(qt_app, lambda: window._can_close)
        assert results == ["finished"]
    finally:
        release.set()
        window.close()
        wait_for(qt_app, lambda: window._can_close)


def test_close_during_native_preview_releases_camera(qt_app, desktop_services):
    controller, preview, backend, cameras, _, _ = desktop_services
    window = ScannerDesktop(controller.settings, controller, preview)
    window.mode.setCurrentIndex(window.mode.findData("pipeline"))
    window.show()
    try:
        wait_for(qt_app, lambda: window._task is None and window.state is not None)
        window.select_model()
        wait_for(qt_app, lambda: window._task is None)
        window.open_camera()
        wait_for(qt_app, lambda: window.review_button.isEnabled())
        assert cameras[0].opened
        window.close()
        wait_for(qt_app, lambda: window._can_close)
        assert not cameras[0].opened
        assert backend.update_version is None
    finally:
        window.close()
        wait_for(qt_app, lambda: window._can_close)


@pytest.mark.parametrize("task", ["detect", "segment"])
def test_yolo_test_modes_never_load_keras_or_contact_backend(qt_app, desktop_services, task):
    import json

    from ai_scanner_client.inference.detector import DetectionCandidate
    from ai_scanner_client.inference.inspection import DetectorInspectionPipeline

    controller, preview, _, _, classifier_loads, pipeline_loads = desktop_services
    manifest_path = controller.settings.models_directory / "cnn-v1-test" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["detector"]["task"] = task
    manifest_path.write_text(json.dumps(manifest))
    inspection_loads = []

    class Detector:
        def detect(self, image):
            mask = None
            if task == "segment":
                mask = Image.new("L", image.size)
                mask.paste(255, (100, 100, 160, 170))
            return [DetectionCandidate(100, 100, 160, 170, 0.9, mask, 0, "symbol")]

    class Factory:
        def create(self, bundle):
            inspection_loads.append(bundle.manifest.id)
            return DetectorInspectionPipeline(
                Detector(),
                model_id=bundle.manifest.id,
                architecture="yolo11n",
                run_id="detector-test-run",
                task=task,
            )

    def forbidden_backend():
        raise AssertionError("YOLO inspection must not contact the backend")

    controller._inspection_factory = Factory()
    controller._backend_factory = forbidden_backend
    window = ScannerDesktop(controller.settings, controller, preview)
    window.show()
    try:
        wait_for(qt_app, lambda: window._task is None and window.state is not None)
        assert window.mode.currentData() == "detect"
        window.mode.setCurrentIndex(window.mode.findData(task))
        window.select_model()
        wait_for(qt_app, lambda: window._task is None)
        assert not window.start_button.isEnabled()
        assert not window.recording_group.isVisible()
        for _ in range(2):
            window.open_camera()
            wait_for(qt_app, lambda: window.review_button.isEnabled())
            assert "Keras uit" in window.prediction_info.text()
            assert "symbol 90%" in window.prediction_info.text()
            window.review()
            wait_for(qt_app, lambda: window.save_button.isEnabled())
            window.save()
            wait_for(qt_app, lambda: window._task is None)
            assert "geen marker gewijzigd" in window.status.text()
        assert inspection_loads == ["cnn-v1-test"]
        assert classifier_loads == []
        assert pipeline_loads == []
        with pytest.raises(ValueError, match="YOLO-testmodi"):
            controller.start_recording(task)
    finally:
        window.close()
        wait_for(qt_app, lambda: window._can_close)


def test_wrong_inspection_task_fails_before_loading_any_model(desktop_services):
    from ai_scanner_client.inference.inspection import PreviewMode

    controller, _, _, cameras, classifier_loads, pipeline_loads = desktop_services
    controller.refresh()
    controller.select("cnn-v1-test")
    with pytest.raises(ValueError, match="taak 'detect'"):
        controller.preview_camera(PreviewMode.SEGMENT)
    assert not classifier_loads
    assert not pipeline_loads
    assert not cameras


def test_diagnostic_button_saves_empty_detection_without_updating_marker(qt_app, desktop_services):
    from ai_scanner_client.inference.inspection import DetectorInspectionPipeline

    controller, preview, backend, cameras, _, _ = desktop_services

    class EmptyDetector:
        def detect(self, image):
            return []

    class Factory:
        def create(self, bundle):
            return DetectorInspectionPipeline(
                EmptyDetector(),
                model_id=bundle.manifest.id,
                architecture="yolo11n",
                run_id="own-run",
                task="detect",
            )

    controller._inspection_factory = Factory()
    window = ScannerDesktop(controller.settings, controller, preview)
    window.show()
    try:
        wait_for(qt_app, lambda: window._task is None and window.state is not None)
        window.select_model()
        wait_for(qt_app, lambda: window._task is None)
        window.open_camera()
        wait_for(
            qt_app,
            lambda: preview.snapshot() is not None and preview.snapshot().prediction is not None,
        )
        assert not window.save_button.isEnabled()
        assert window.diagnostic_button.isEnabled()
        window.capture_diagnostic()
        wait_for(qt_app, lambda: preview.diagnostic_path() is not None)
        folder = preview.diagnostic_path()
        with Image.open(folder / "frame.png") as image:
            assert image.size == (640, 480)
            assert image.getpixel((0, 0)) == (123, 0, 0)
        with Image.open(folder / "inference-input.png") as image:
            assert image.size == (544, 120)
        assert backend.update_version is None
        window.cancel()
        wait_for(qt_app, lambda: window._task is None)
        assert not cameras[0].opened
    finally:
        window.close()
        wait_for(qt_app, lambda: window._can_close)
