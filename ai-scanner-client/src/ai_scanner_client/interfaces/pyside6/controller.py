from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from ai_scanner_client.backend.client import BackendRequestError, ScannerBackendClient
from ai_scanner_client.camera.base import CameraCapture
from ai_scanner_client.camera.diagnostics import CameraDiagnosticWriter
from ai_scanner_client.camera.factory import CameraFactory
from ai_scanner_client.camera.recognition_preview import RecognitionCameraPreview
from ai_scanner_client.camera.region import RecognitionRegion
from ai_scanner_client.config import ClientSettings
from ai_scanner_client.inference.classifier import SymbolClassifier
from ai_scanner_client.inference.inspection import DetectorInspectionPipeline, PreviewMode
from ai_scanner_client.inference.pipeline import SymbolRecognitionPipeline
from ai_scanner_client.interfaces.pyside6.preview import DesktopPreview
from ai_scanner_client.model_management.bundle import DetectorManifest, ModelBundle
from ai_scanner_client.model_management.factory import DetectorInspectionFactory
from ai_scanner_client.model_management.manager import ModelManager
from ai_scanner_client.model_management.registry import ModelRegistry, RegistrySnapshot
from ai_scanner_client.model_management.selection import ModelSelectionStore
from ai_scanner_client.models import (
    DetectorPrediction,
    DocumentMarkers,
    PagePrediction,
    PageRecognitionResult,
    RecognitionResult,
    ScannerIdentity,
)
from ai_scanner_client.scanning.session import RecordingSession


@dataclass(frozen=True)
class DesktopState:
    registry: RegistrySnapshot
    selected_id: str | None
    bundles: dict[str, ModelBundle]
    document: DocumentMarkers | None = None


class DesktopController:
    """Serialized worker-side orchestration shared with the existing client services."""

    def __init__(
        self,
        settings: ClientSettings,
        preview: DesktopPreview,
        manager: ModelManager | None = None,
        camera_factory: Callable[[], CameraCapture] | None = None,
        backend_factory: Callable[[], ScannerBackendClient] | None = None,
        inspection_factory: DetectorInspectionFactory | None = None,
    ) -> None:
        self.settings = settings
        self.preview = preview
        self.manager = manager or ModelManager(
            ModelRegistry(settings.models_directory),
            ModelSelectionStore(settings.model_selection_path),
        )
        self._camera_factory = camera_factory or (lambda: CameraFactory().create(settings))
        self._backend_factory = backend_factory or self._create_backend
        self._classifier: SymbolClassifier | None = None
        self._pipeline: SymbolRecognitionPipeline | None = None
        self._loaded_id: str | None = None
        self._recording: RecordingSession | None = None
        self._snapshot: RegistrySnapshot | None = None
        self._inspection_factory = inspection_factory or DetectorInspectionFactory()
        self._inspection: DetectorInspectionPipeline | None = None
        self._inspection_id: str | None = None
        self._diagnostics = CameraDiagnosticWriter(settings.diagnostics_directory)

    def _create_backend(self) -> ScannerBackendClient:
        return ScannerBackendClient(
            str(self.settings.backend_url),
            self.settings.require_scanner_api_key(),
            timeout_seconds=self.settings.request_timeout_seconds,
        )

    def _state(self) -> DesktopState:
        if self._snapshot is None:
            raise RuntimeError("Refresh models first")
        selected = self.manager.current_selection()
        return DesktopState(
            self._snapshot,
            selected.model_id if selected else None,
            {item.id: self.manager.get_bundle(item.id) for item in self._snapshot.models},
            self._recording.document.model_copy(deep=True) if self._recording else None,
        )

    def refresh(self) -> DesktopState:
        self._require_idle_session()
        self._snapshot = self.manager.refresh()
        # A bundle may have been replaced on disk while retaining its ID.
        self._invalidate_models()
        return self._state()

    def select(self, model_id: str) -> DesktopState:
        self._require_idle_session()
        self.manager.select(model_id)
        if model_id != self._loaded_id:
            self._invalidate_models()
        return self._state()

    def select_detector(self, model_id: str, model_file: str) -> DesktopState:
        self._require_idle_session()
        self._snapshot = self.manager.select_detector(model_id, model_file)
        self._invalidate_models()
        return self._state()

    def configure_detector(
        self, model_id: str, weights: Path, configuration: DetectorManifest
    ) -> DesktopState:
        self._require_idle_session()
        self._snapshot = self.manager.configure_detector(model_id, weights, configuration)
        self._invalidate_models()
        return self._state()

    def _require_idle_session(self) -> None:
        if self._recording is not None:
            raise RuntimeError("Rond de opnamesessie af voordat je modellen wijzigt")

    def _invalidate_models(self) -> None:
        self._classifier = None
        self._pipeline = None
        self._loaded_id = None
        self._inspection = None
        self._inspection_id = None

    def _load_models(self) -> None:
        bundle = self.manager.selected_bundle()
        if self._loaded_id == bundle.manifest.id and self._classifier is not None:
            return
        classifier = self.manager.create_classifier(bundle.manifest.id)
        pipeline = (
            self.manager.create_pipeline(bundle.manifest.id, classifier)
            if bundle.manifest.detector is not None
            else None
        )
        self._classifier = classifier
        self._pipeline = pipeline
        self._loaded_id = bundle.manifest.id

    def _load_inspection(self, mode: PreviewMode) -> DetectorInspectionPipeline:
        bundle = self.manager.selected_bundle()
        manifest = bundle.manifest.detector
        if manifest is None:
            raise ValueError("Stel eerst een YOLO-model in bij de geselecteerde bundle")
        if manifest.task != mode.value:
            raise ValueError(
                f"Deze bundle gebruikt taak '{manifest.task}', "
                f"maar de testmodus is '{mode.value}'. "
                f"Kies de juiste gewichten en sla de detector op met taak '{mode.value}'."
            )
        if self._inspection is None or self._inspection_id != bundle.manifest.id:
            self._inspection = self._inspection_factory.create(bundle)
            self._inspection_id = bundle.manifest.id
        return self._inspection

    def _save_diagnostic(self, raw, overlay, result, region=None) -> None:
        path = self._diagnostics.write(raw, overlay, result, region)
        self.preview.set_diagnostic_path(path)

    def _preview_service(self, region: RecognitionRegion | None = None) -> RecognitionCameraPreview:
        return RecognitionCameraPreview(
            self._classifier,
            self._pipeline,
            display=self.preview,
            on_state=self.preview.set_state,
            region=region,
            on_diagnostic=lambda raw, overlay, result: self._save_diagnostic(
                raw, overlay, result, region
            ),
        )

    def check_backend(self) -> ScannerIdentity:
        with self._backend_factory() as backend:
            return backend.get_identity()

    def start_recording(self, mode: PreviewMode = PreviewMode.PIPELINE) -> DesktopState:
        if mode != PreviewMode.PIPELINE:
            raise ValueError("YOLO-testmodi werken lokaal; kies de volledige pipeline voor markers")
        self._require_idle_session()
        self._load_models()
        backend = self._backend_factory()
        recording = None
        try:
            camera = self._camera_factory()
            recording = RecordingSession(self._classifier, backend, camera, self._preview_service())
            recording.start()
        except Exception:
            if recording is not None:
                recording.close()
            else:
                backend.close()
            raise
        self._recording = recording
        return self._state()

    def scan_marker(
        self, marker_id: UUID, region: RecognitionRegion | None = None
    ) -> tuple[RecognitionResult | PageRecognitionResult, DesktopState]:
        if self._recording is None:
            raise RuntimeError("Start eerst een opnamesessie")
        result = self._recording.scan(marker_id, preview=self._preview_service(region))
        return result, self._state()

    def complete_recording(self) -> DesktopState:
        if self._recording is None:
            raise RuntimeError("Er is geen actieve opnamesessie")
        recording = self._recording
        recording.complete()
        self._recording = None
        recording.close()
        return self._state()

    def refresh_markers(self) -> DesktopState:
        if self._recording is None:
            raise RuntimeError("Er is geen actieve opnamesessie")
        self._recording.refresh_markers()
        return self._state()

    def resend_marker(self, marker_id: UUID) -> DesktopState:
        if self._recording is None:
            raise RuntimeError("Er is geen actieve opnamesessie")
        self._recording.resend_marker(marker_id)
        return self._state()

    def preview_camera(
        self, mode: PreviewMode = PreviewMode.PIPELINE, region: RecognitionRegion | None = None
    ) -> PagePrediction | DetectorPrediction:
        self._require_idle_session()
        mode = PreviewMode(mode)
        if mode == PreviewMode.PIPELINE:
            self._load_models()
            service = self._preview_service(region)
        else:
            inspection = self._load_inspection(mode)
            service = RecognitionCameraPreview(
                None,
                inspection=inspection,
                display=self.preview,
                on_state=self.preview.set_state,
                region=region,
                on_diagnostic=lambda raw, overlay, result: self._save_diagnostic(
                    raw, overlay, result, region
                ),
            )
        camera = self._camera_factory()
        try:
            camera.open()
            return service.recognize(camera)
        finally:
            camera.close()

    def close(self) -> None:
        self.preview.close()
        if self._recording is not None:
            recording, self._recording = self._recording, None
            recording.close()

    def error_message(self, error: Exception) -> str:
        if isinstance(error, BackendRequestError):
            return error.user_message
        message = str(error)
        if self.settings.scanner_api_key is not None:
            key = self.settings.scanner_api_key.get_secret_value()
            if key:
                message = message.replace(key, "[redacted]")
        return message
