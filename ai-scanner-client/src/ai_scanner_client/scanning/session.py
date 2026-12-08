from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from ai_scanner_client.backend.client import ScannerBackendClient
from ai_scanner_client.camera.base import CameraCapture
from ai_scanner_client.camera.recognition_preview import RecognitionCameraPreview
from ai_scanner_client.inference.classifier import SymbolClassifier
from ai_scanner_client.models import (
    DocumentMarker,
    DocumentMarkers,
    MarkerContent,
    MarkerUpdateResult,
    PageRecognitionResult,
    RecognitionResult,
    ScanSession,
)


@dataclass(frozen=True)
class PendingMarkerSave:
    content: list[MarkerContent]
    version: int
    operation_id: UUID


class RecordingSession:
    """Coordinates one server-assigned document scanning session."""

    def __init__(
        self,
        classifier: SymbolClassifier,
        backend: ScannerBackendClient,
        camera: CameraCapture,
        preview: RecognitionCameraPreview | None = None,
    ) -> None:
        self._classifier = classifier
        self._backend = backend
        self._camera = camera
        self._preview = preview
        self._session: ScanSession | None = None
        self._document: DocumentMarkers | None = None
        self._capture_directory: TemporaryDirectory[str] | None = None
        self._pending_saves: dict[UUID, PendingMarkerSave] = {}

    @property
    def camera_name(self) -> str:
        return self._camera.name

    @property
    def session(self) -> ScanSession:
        if self._session is None:
            raise RuntimeError("No recording session is active")
        return self._session

    @property
    def document(self) -> DocumentMarkers:
        if self._document is None:
            raise RuntimeError("No document is loaded for recording")
        return self._document

    def start(self) -> tuple[ScanSession, DocumentMarkers]:
        session = self._backend.get_active_scan_session()
        document = self._fetch_document(session.document_id)
        self._camera.open()
        try:
            self._capture_directory = TemporaryDirectory(prefix="ai-scanner-")
        except Exception:
            self._camera.close()
            raise
        self._session = session
        self._document = document
        self._pending_saves.clear()
        return session, document

    def refresh_markers(self) -> None:
        document = self._fetch_document(self.session.document_id)
        self._document = document
        self._pending_saves = {
            marker.id: self._pending_saves[marker.id]
            for marker in document.markers
            if marker.id in self._pending_saves
        }

    def _fetch_document(self, document_id: UUID) -> DocumentMarkers:
        document = self._backend.get_document_markers(document_id)
        if document.document_id != document_id:
            raise RuntimeError("Backend returned markers for a different document")
        return document

    def scan(
        self, marker_id: UUID, *, preview: RecognitionCameraPreview | None = None
    ) -> RecognitionResult | PageRecognitionResult:
        marker = self._find_marker(marker_id)

        if self._capture_directory is None:
            raise RuntimeError("Camera capture directory is not available")
        page = None
        active_preview = preview if preview is not None else self._preview
        if active_preview is not None:
            page = active_preview.recognize(self._camera)
            if not page.detections:
                raise ValueError("No symbols recognized; marker has not been changed")
            label = page.sequence if page.sequence is not None else "".join(
                item.prediction.label
                for item in sorted(page.detections, key=lambda item: item.box.left)
            )
            page = page.model_copy(update={"sequence": label})
        else:
            image_path = Path(self._capture_directory.name) / "capture.png"
            try:
                self._camera.capture(image_path)
                prediction = self._classifier.predict(image_path)
            finally:
                image_path.unlink(missing_ok=True)
            label = prediction.label
        content = [MarkerContent(type="inlineMath", value=label)]
        self._pending_saves.pop(marker_id, None)
        update = self._save_marker(marker, content)
        if page is not None:
            return PageRecognitionResult(prediction=page, update=update)
        return RecognitionResult(prediction=prediction, update=update)

    def resend_marker(self, marker_id: UUID) -> None:
        marker = self._find_marker(marker_id)
        pending = self._pending_saves.get(marker_id)
        content = pending.content if pending is not None else marker.content
        if not content:
            raise ValueError("Deze marker heeft nog geen inhoud om te versturen.")
        self._save_marker(marker, content)

    def _find_marker(self, marker_id: UUID) -> DocumentMarker:
        marker = next((item for item in self.document.markers if item.id == marker_id), None)
        if marker is None:
            raise ValueError(f"Marker {marker_id} is not present in the active document")
        return marker

    def _save_marker(
        self, marker: DocumentMarker, content: list[MarkerContent]
    ) -> MarkerUpdateResult:
        document = self.document
        pending = self._pending_saves.get(marker.id)
        if pending is None or pending.version != document.version:
            pending = PendingMarkerSave(content, document.version, uuid4())
            self._pending_saves[marker.id] = pending
        update = self._backend.update_marker(
            document.document_id,
            marker.id,
            version=pending.version,
            content=pending.content,
            operation_id=pending.operation_id,
        )
        document.version = update.version
        marker.content = pending.content
        self._pending_saves.pop(marker.id)
        return update

    def complete(self) -> ScanSession:
        session = self._backend.finish_scan_session(self.session.id)
        try:
            self._close_camera()
        finally:
            self._session = None
            self._document = None
        return session

    def close(self) -> None:
        try:
            self._close_camera()
        finally:
            self._backend.close()

    def _close_camera(self) -> None:
        try:
            self._camera.close()
        finally:
            if self._capture_directory is not None:
                self._capture_directory.cleanup()
            self._capture_directory = None
