from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from time import monotonic, sleep
from types import ModuleType
from typing import Protocol

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

from ai_scanner_client.camera.base import CameraCapture, CameraError
from ai_scanner_client.camera.browser_preview import BrowserPreviewWindow
from ai_scanner_client.camera.preview import CaptureCancelledError, guide_box
from ai_scanner_client.camera.region import RecognitionRegion
from ai_scanner_client.inference.classifier import SymbolClassifier
from ai_scanner_client.inference.inspection import DetectorInspectionPipeline
from ai_scanner_client.inference.pipeline import SymbolRecognitionPipeline
from ai_scanner_client.models import BoundingBox, DetectedSymbol, DetectorPrediction, PagePrediction

PreviewPrediction = PagePrediction | DetectorPrediction


class PreviewDisplay(Protocol):
    def open(self) -> None: ...
    def show(self, image: Image.Image) -> None: ...
    def poll_key(self) -> int: ...
    def close(self) -> None: ...


class RecognitionCameraPreview:
    """Live recognition with a frozen review before committing a marker."""

    def __init__(
        self,
        classifier: SymbolClassifier | None,
        pipeline: SymbolRecognitionPipeline | None = None,
        *,
        cv2_module: ModuleType | None = None,
        window_title: str = "AI Scanner - marker preview",
        on_open: Callable[[str], None] | None = None,
        port: int = 8765,
        display: PreviewDisplay | None = None,
        on_state: Callable[[PreviewPrediction | None, bool], None] | None = None,
        inspection: DetectorInspectionPipeline | None = None,
        region: RecognitionRegion | None = None,
        on_diagnostic: Callable[[Image.Image, Image.Image, PreviewPrediction | None], None]
        | None = None,
    ) -> None:
        self._classifier = classifier
        self._pipeline = pipeline
        self._cv2 = cv2_module
        self._title = window_title
        self._on_open = on_open
        self._port = port
        self._display = display
        self._on_state = on_state
        self._inspection = inspection
        self._region = region
        self._on_diagnostic = on_diagnostic
        try:
            self._font = ImageFont.truetype("DejaVuSans.ttf", 20)
        except OSError:
            self._font = ImageFont.load_default(size=20)

    def _predict(self, frame: Image.Image) -> PreviewPrediction:
        frame_size = frame.size
        if self._region is not None:
            frame = frame.crop(self._region.bounds(*frame_size))
        if self._inspection is not None:
            result = self._inspection.predict_image(frame)
        elif self._pipeline is not None:
            result = self._pipeline.predict_image(frame)
        else:
            if self._classifier is None:
                raise ValueError("A classifier or recognition pipeline is required")
            # A classifier-only bundle still supports aiming at one symbol in a guide.
            left, top, right, bottom = (
                (0, 0, frame.width, frame.height)
                if self._region is not None
                else guide_box(frame.width, frame.height, 0.6, 0.6)
            )
            prediction = self._classifier.predict_images([frame.crop((left, top, right, bottom))])[
                0
            ]
            result = PagePrediction(
                model_id=prediction.model_id,
                classifier_architecture=prediction.architecture,
                classifier_run_id=prediction.run_id,
                detector_architecture="manual-guide",
                detector_run_id="manual-guide",
                image_width=frame.width,
                image_height=frame.height,
                detections=[
                    DetectedSymbol(
                        box=BoundingBox(left=left, top=top, right=right, bottom=bottom),
                        detection_confidence=1.0,
                        prediction=prediction,
                    )
                ],
            )
        if isinstance(result, PagePrediction):
            sequence = result.sequence if result.sequence is not None else "".join(
                item.prediction.label
                for item in sorted(result.detections, key=lambda item: item.box.left)
            )
            result = result.model_copy(update={"sequence": sequence})
        return self._region.restore(result, frame_size) if self._region is not None else result

    def recognize(self, camera: CameraCapture) -> PreviewPrediction:
        cv2 = self._cv2
        window = (
            None
            if cv2 is not None
            else self._display or BrowserPreviewWindow(on_open=self._on_open, port=self._port)
        )
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="marker-preview")
        pending: Future[PreviewPrediction] | None = None
        pending_frame: Image.Image | None = None
        latest: tuple[Image.Image, PreviewPrediction] | None = None
        frozen: tuple[Image.Image, PreviewPrediction] | None = None
        completed_at = 0.0
        try:
            if window is not None:
                window.open()
            while True:
                if frozen is None and pending is not None and pending.done():
                    # Surface inference errors; never save partial results.
                    result = pending.result()
                    assert pending_frame is not None
                    latest = (pending_frame, result)
                    completed_at = monotonic()
                    pending = None
                if frozen is None:
                    array = camera.read_frame()
                    if array.ndim != 3 or array.shape[2] != 3 or array.size == 0:
                        raise CameraError(f"Camera returned an invalid frame shape: {array.shape}")
                    frame = Image.fromarray(array).convert("RGB")
                    if pending is None:
                        pending_frame = frame.copy()
                        pending = executor.submit(self._predict, pending_frame)
                    # Show the exact analyzed image, with a live inset for aiming between results.
                    if latest is None:
                        display = frame.copy()
                        prediction = None
                    else:
                        display, prediction = latest[0].copy(), latest[1]
                    self._draw(display, prediction, frozen=False)
                    inset = frame.copy()
                    inset.thumbnail((max(1, frame.width // 4), max(1, frame.height // 4)))
                    self._draw_region(inset, caption=False)
                    display.paste(
                        inset, (display.width - inset.width, display.height - inset.height)
                    )
                    draw = ImageDraw.Draw(display)
                    draw.text(
                        (display.width - inset.width + 4, display.height - inset.height + 4),
                        "LIVE",
                        fill="#00ffb0",
                        font=self._font,
                        stroke_width=1,
                        stroke_fill="black",
                    )
                else:
                    display = frozen[0].copy()
                    self._draw(display, frozen[1], frozen=True)
                if window is not None:
                    if self._on_state is not None:
                        self._on_state(frozen[1] if frozen else prediction, frozen is not None)
                    window.show(display)
                    key = window.poll_key()
                    visible = 1
                else:
                    # Injectable legacy display for deterministic preview tests.
                    assert cv2 is not None
                    cv2.imshow(self._title, cv2.cvtColor(np.asarray(display), cv2.COLOR_RGB2BGR))
                    key = cv2.waitKey(1) & 0xFF
                    visible = cv2.getWindowProperty(self._title, cv2.WND_PROP_VISIBLE)
                if key == 27 or visible < 1:
                    raise CaptureCancelledError("Camera preview geannuleerd; marker niet gewijzigd")
                if key in {ord("d"), ord("D")} and self._on_diagnostic is not None:
                    current = frozen if frozen is not None else latest
                    raw = current[0] if current is not None else frame
                    result = current[1] if current is not None else None
                    self._on_diagnostic(raw.copy(), display.copy(), result)
                if frozen is not None:
                    if key in {10, 13}:
                        return frozen[1]
                    if key in {ord("r"), ord("R")}:
                        frozen = None
                        latest = None
                elif (
                    key == 32
                    and latest is not None
                    and latest[1].detections
                    and monotonic() - completed_at < 2.0
                ):
                    frozen = latest
                sleep(1 / 10 if self._display is not None else 1 / 30)
        finally:
            # No queued frames and no model thread left running when the session closes.
            if pending is not None:
                pending.cancel()
            executor.shutdown(wait=True, cancel_futures=True)
            if window is not None:
                window.close()
            elif cv2 is not None:
                with suppress(Exception):
                    cv2.destroyWindow(self._title)

    def _draw_region(self, image: Image.Image, *, caption: bool = True) -> None:
        if self._region is None:
            return
        left, top, right, bottom = self._region.bounds(image.width, image.height)
        shaded = Image.blend(image, Image.new("RGB", image.size, "black"), 0.55)
        shaded.paste(image.crop((left, top, right, bottom)), (left, top))
        image.paste(shaded)
        draw = ImageDraw.Draw(image)
        draw.rectangle(
            (left, top, right - 1, bottom - 1), outline="#ffcf4a", width=max(2, image.width // 300)
        )
        if caption:
            draw.text(
                (left + 6, max(0, top - 28)),
                "PLAATS 1 REGEL BINNEN HET KADER",
                fill="#ffcf4a",
                font=self._font,
                stroke_width=1,
                stroke_fill="black",
            )

    def _draw(self, image: Image.Image, result: PreviewPrediction | None, *, frozen: bool) -> None:
        self._draw_region(image)
        if isinstance(result, DetectorPrediction) and result.task == "segment":
            combined = Image.new("L", image.size)
            for item in result.detections:
                if item.mask is not None:
                    combined = ImageChops.lighter(combined, item.mask.convert("L"))
            tinted = Image.blend(image, Image.new("RGB", image.size, "#00edaa"), 0.35)
            image.paste(tinted, (0, 0), combined)
        draw = ImageDraw.Draw(image)
        if result is not None:
            for item in result.detections:
                box = item.box
                color = "#00edaa"
                draw.rectangle(
                    (box.left, box.top, box.right, box.bottom),
                    outline=color,
                    width=max(3, image.width // 120) if self._display else 3,
                )
                if self._display is not None:
                    continue  # Readable labels are shown by the dashboard, not as tiny raster text.
                if isinstance(result, DetectorPrediction):
                    label = f"{item.label}  {item.confidence:.0%}"
                else:
                    label = f"{item.prediction.label}  {item.prediction.confidence:.0%}" + (
                        f"  | YOLO {item.detection_confidence:.0%}" if self._pipeline else ""
                    )
                x, y = box.left, max(76, box.top - 28)
                bounds = draw.textbbox((x, y), label, font=self._font)
                draw.rectangle(bounds, fill="#102c30")
                draw.text((x, y), label, fill=color, font=self._font)
        if self._display is not None:
            return
        draw.rectangle((0, 0, image.width, 72), fill="#10202b")
        title = (
            "CONTROLE - ENTER: opslaan | R: opnieuw | ESC: annuleren"
            if frozen
            else "LIVE - SPATIE: controleer resultaat | ESC: annuleren"
        )
        if isinstance(result, DetectorPrediction):
            sequence = f"{len(result.detections)} objecten ({result.task})"
        else:
            sequence = result.sequence if result is not None and result.detections else "zoeken..."
        draw.text((12, 8), title, fill="white", font=self._font)
        draw.text((12, 39), f"Herkenning: {sequence}", fill="#00edaa", font=self._font)
