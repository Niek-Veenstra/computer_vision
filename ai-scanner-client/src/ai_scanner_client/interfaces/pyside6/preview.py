from dataclasses import dataclass
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Lock

from PIL import Image
from PySide6.QtGui import QImage

from ai_scanner_client.models import DetectorPrediction, PagePrediction

PreviewPrediction = PagePrediction | DetectorPrediction


@dataclass(frozen=True)
class PreviewFrame:
    image: QImage
    prediction: PreviewPrediction | None
    frozen: bool
    revision: int


class DesktopPreview:
    """Bounded image mailbox: workers produce pixels, the GUI paints the latest frame."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._closed = Event()
        self._actions: SimpleQueue[int] = SimpleQueue()
        self._latest: PreviewFrame | None = None
        self._prediction: PreviewPrediction | None = None
        self._frozen = False
        self._revision = 0
        self._diagnostic_path: Path | None = None

    def prepare(self) -> None:
        with self._lock:
            self._latest = None
        self._closed.clear()
        self._actions = SimpleQueue()
        self._prediction = None
        self._frozen = False

    def open(self) -> None:
        pass

    def set_state(self, prediction: PreviewPrediction | None, frozen: bool) -> None:
        self._prediction = prediction
        self._frozen = frozen

    def show(self, image: Image.Image) -> None:
        rgb = image.convert("RGB")
        # Detach from the Python byte buffer before crossing the thread boundary.
        frame = QImage(
            rgb.tobytes(), rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888
        ).copy()
        with self._lock:
            self._revision += 1
            self._latest = PreviewFrame(frame, self._prediction, self._frozen, self._revision)

    def snapshot(self) -> PreviewFrame | None:
        with self._lock:
            return self._latest

    def set_diagnostic_path(self, path: Path) -> None:
        with self._lock:
            self._diagnostic_path = path

    def diagnostic_path(self) -> Path | None:
        with self._lock:
            return self._diagnostic_path

    def send_key(self, key: int) -> None:
        self._actions.put(key)

    def poll_key(self) -> int:
        if self._closed.is_set():
            return 27
        try:
            return self._actions.get_nowait()
        except Empty:
            return -1

    def close(self) -> None:
        self._closed.set()
