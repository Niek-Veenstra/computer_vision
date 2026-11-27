from dataclasses import dataclass
from functools import lru_cache
from queue import Empty, SimpleQueue
from threading import Lock
from time import monotonic
from typing import ClassVar

from PIL import Image
from rich.color import Color
from rich.style import Style
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from ai_scanner_client.models import PagePrediction


@lru_cache(maxsize=4096)
def pixel_style(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Style:
    return Style(color=Color.from_rgb(*top), bgcolor=Color.from_rgb(*bottom))


@dataclass(frozen=True)
class PreviewSnapshot:
    image: Text
    result: PagePrediction | None
    frozen: bool
    revision: int


class DashboardPreview:
    """One-frame mailbox between camera workers and the terminal dashboard."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._actions: SimpleQueue[int] = SimpleQueue()
        self._size = (80, 20)
        self._snapshot: PreviewSnapshot | None = None
        self._result: PagePrediction | None = None
        self._frozen = False
        self._revision = 0
        self._closed = False
        self._next_frame_at = 0.0
        self._last_size: tuple[int, int] | None = None

    def prepare(self) -> None:
        with self._lock:
            self._snapshot = None
        self._closed = False
        self._result = None
        self._frozen = False
        self._actions = SimpleQueue()
        self._next_frame_at = 0.0
        self._last_size = None

    def open(self) -> None:
        pass

    def set_size(self, width: int, height: int) -> None:
        with self._lock:
            self._size = (max(1, min(width, 80)), max(1, min(height, 24)))

    def set_state(self, result: PagePrediction | None, frozen: bool) -> None:
        self._result = result
        self._frozen = frozen

    def show(self, image: Image.Image) -> None:
        # PIL resizing and terminal pixel conversion both run in the camera worker.
        with self._lock:
            columns, rows = self._size
        now = monotonic()
        previous = self._snapshot
        state_changed = previous is None or previous.frozen != self._frozen
        resized = self._last_size != (columns, rows)
        if not state_changed and not resized and now < self._next_frame_at:
            return
        # A reviewed image is static; redraw only when resized or its state changes.
        if self._frozen and previous is not None and not state_changed and not resized:
            return
        self._next_frame_at = now + 0.25
        self._last_size = (columns, rows)
        pixels = image.convert("RGB")
        pixels.thumbnail((columns, rows * 2), Image.Resampling.BILINEAR)
        if pixels.height % 2:
            padded = Image.new("RGB", (pixels.width, pixels.height + 1))
            padded.paste(pixels)
            pixels = padded
        # Eight channel levels keep terminal output small while preserving the camera view.
        pixels = pixels.point([round(value / 255 * 7) * 255 // 7 for value in range(256)] * 3)
        data = pixels.load()
        text = Text(no_wrap=True, overflow="crop")
        for y in range(0, pixels.height, 2):
            run_style = None
            run_length = 0
            for x in range(pixels.width):
                style = pixel_style(data[x, y], data[x, y + 1])
                if style != run_style and run_length:
                    text.append("▀" * run_length, run_style)
                    run_length = 0
                run_style = style
                run_length += 1
            if run_length:
                text.append("▀" * run_length, run_style)
            if y + 2 < pixels.height:
                text.append("\n")
        with self._lock:
            self._revision += 1
            self._snapshot = PreviewSnapshot(text, self._result, self._frozen, self._revision)

    def snapshot(self) -> PreviewSnapshot | None:
        with self._lock:
            return self._snapshot

    def send_key(self, key: int) -> None:
        self._actions.put(key)

    def poll_key(self) -> int:
        if self._closed:
            return 27
        try:
            return self._actions.get_nowait()
        except Empty:
            return -1

    def close(self) -> None:
        self._closed = True


class CameraPreviewScreen(ModalScreen[None]):
    """Integrated camera view using ordinary terminal color cells, including in tmux."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("space", "review", "Controleer", priority=True),
        Binding("enter", "save", "Opslaan", priority=True),
        Binding("r", "retry", "Opnieuw", priority=True),
        Binding("escape", "cancel", "Annuleren", priority=True),
        Binding("q", "cancel", "Annuleren", show=False, priority=True),
    ]

    def __init__(self, preview: DashboardPreview) -> None:
        super().__init__()
        self._preview = preview
        self._revision = -1
        self._frozen = False
        self._has_result = False
        self._cancelling = False
        self._state_signature = None

    def compose(self) -> ComposeResult:
        with Vertical(id="camera-dialog"):
            yield Static("Camera · Live herkenning", id="camera-title")
            yield Static("YOLO: wachten op herkenning", id="camera-detector", markup=False)
            yield Static("Camera starten…", id="camera-image")
            yield Static("Zoeken naar symbolen…", id="camera-labels", markup=False)
            yield Static(
                "Spatie: controleer · Enter: opslaan · R: opnieuw · Esc: annuleren",
                id="camera-instructions",
            )
            with Horizontal(id="camera-controls"):
                yield Button("Controleer", id="camera-review", variant="primary", disabled=True)
                yield Button("Opslaan", id="camera-save", variant="success", disabled=True)
                yield Button("Opnieuw", id="camera-retry", disabled=True)
                yield Button("Annuleren", id="camera-cancel")

    def on_mount(self) -> None:
        self.set_interval(0.1, self._refresh_frame)
        self.query_one("#camera-cancel", Button).focus()

    def on_unmount(self) -> None:
        self._preview.close()

    def _refresh_frame(self) -> None:
        widget = self.query_one("#camera-image", Static)
        self._preview.set_size(widget.content_size.width, widget.content_size.height)
        snapshot = self._preview.snapshot()
        if snapshot is None or snapshot.revision == self._revision:
            return
        self._revision = snapshot.revision
        self._frozen = snapshot.frozen
        result = snapshot.result
        self._has_result = result is not None and bool(result.detections)
        widget.update(snapshot.image)
        signature = (id(result), self._frozen, self._cancelling)
        if signature == self._state_signature:
            return
        self._state_signature = signature
        self.query_one("#camera-title", Static).update(
            "Camera · Controleer resultaat" if self._frozen else "Camera · Live herkenning"
        )
        if result is not None:
            detector_text = (
                "YOLO: niet gebruikt (handmatig kader)"
                if result.detector_architecture == "manual-guide"
                else f"YOLO: {result.detector_architecture} | Run: {result.detector_run_id}"
            )
            self.query_one("#camera-detector", Static).update(detector_text)
        if result is not None and result.detections:
            labels = "  |  ".join(
                f"{item.prediction.label} ({item.prediction.confidence:.0%})"
                for item in sorted(result.detections, key=lambda item: item.box.left)[:12]
            )
            if len(result.detections) > 12:
                labels += f" · en {len(result.detections) - 12} andere"
            sequence = result.sequence or ""
            if len(sequence) > 120:
                sequence = sequence[:117] + "…"
            self.query_one("#camera-labels", Static).update(f"Reeks: {sequence}\n{labels}")
        else:
            self.query_one("#camera-labels", Static).update("Zoeken naar symbolen…")
        self.query_one("#camera-review", Button).disabled = (
            not self._has_result or self._frozen or self._cancelling
        )
        self.query_one("#camera-save", Button).disabled = not self._frozen or self._cancelling
        self.query_one("#camera-retry", Button).disabled = not self._frozen or self._cancelling

    @on(Button.Pressed)
    def control_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "camera-review": self.action_review,
            "camera-save": self.action_save,
            "camera-retry": self.action_retry,
            "camera-cancel": self.action_cancel,
        }
        action = actions.get(event.button.id)
        if action is not None:
            action()

    def action_review(self) -> None:
        if self._has_result and not self._frozen and not self._cancelling:
            self._preview.send_key(32)

    def action_save(self) -> None:
        if self._frozen and not self._cancelling:
            self._preview.send_key(13)
            self._waiting("Bevestigd. Resultaat verwerken…")

    def action_retry(self) -> None:
        if self._frozen and not self._cancelling:
            self._preview.send_key(ord("r"))

    def action_cancel(self) -> None:
        if not self._cancelling:
            self._preview.send_key(27)
            self._waiting("Preview sluiten…")

    def _waiting(self, message: str) -> None:
        self._cancelling = True
        self.query_one("#camera-instructions", Static).update(message)
        for button in self.query(Button):
            button.disabled = True
