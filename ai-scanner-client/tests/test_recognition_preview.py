from threading import Event

import numpy as np
import pytest
from PIL import Image

from ai_scanner_client.camera.preview import CaptureCancelledError
from ai_scanner_client.camera.recognition_preview import RecognitionCameraPreview
from ai_scanner_client.models import BoundingBox, DetectedSymbol, PagePrediction, Prediction


def page_result(width: int = 640, height: int = 480) -> PagePrediction:
    return PagePrediction(
        model_id="bundle",
        classifier_architecture="cnn",
        classifier_run_id="cnn-run",
        detector_architecture="yolo11n",
        detector_run_id="yolo-run",
        image_width=width,
        image_height=height,
        detections=[
            DetectedSymbol(
                box=BoundingBox(left=100, top=100, right=160, bottom=170),
                detection_confidence=0.9,
                prediction=Prediction(
                    model_id="bundle",
                    architecture="cnn",
                    run_id="cnn-run",
                    label="8",
                    confidence=0.95,
                    class_index=8,
                ),
            )
        ],
    )


class PreviewPipeline:
    def __init__(self):
        self.completed = Event()
        self.error = None

    def predict_image(self, image):
        assert image.mode == "RGB"
        assert image.getpixel((0, 0)) == (123, 0, 0)
        self.completed.set()
        if self.error:
            raise self.error
        return page_result()


class PreviewCamera:
    def read_frame(self):
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        frame[..., 0] = 123
        return frame


class PreviewCv2:
    COLOR_RGB2BGR = 1
    WND_PROP_VISIBLE = 2

    def __init__(self, pipeline, keys):
        self.pipeline = pipeline
        self.keys = iter(keys)
        self.frames = []
        self.destroyed = False

    def cvtColor(self, array, code):
        return array[..., ::-1].copy()

    def imshow(self, title, frame):
        self.frames.append(frame.copy())

    def waitKey(self, delay):
        assert self.pipeline.completed.wait(timeout=2)
        return next(self.keys)

    def getWindowProperty(self, title, property_id):
        return 1.0

    def destroyWindow(self, title):
        self.destroyed = True


def test_preview_requires_review_then_confirmation_and_draws_boxes():
    pipeline = PreviewPipeline()
    # Enter in live mode does not commit. Space freezes; a second Enter commits.
    cv2 = PreviewCv2(pipeline, [13, 32, 13])
    preview = RecognitionCameraPreview(None, pipeline, cv2_module=cv2)
    result = preview.recognize(PreviewCamera())

    assert result.sequence == "8"
    assert result.detector_run_id == "yolo-run"
    assert len(cv2.frames) == 3
    # The box at x=100/y=100 is green, not the unannotated red camera image.
    assert tuple(cv2.frames[-1][110, 100]) == (170, 237, 0)
    assert cv2.destroyed


def test_preview_can_cancel_after_review():
    pipeline = PreviewPipeline()
    cv2 = PreviewCv2(pipeline, [0, 32, 27])
    preview = RecognitionCameraPreview(None, pipeline, cv2_module=cv2)
    with pytest.raises(CaptureCancelledError):
        preview.recognize(PreviewCamera())
    assert cv2.destroyed


def test_preview_inference_error_closes_window():
    pipeline = PreviewPipeline()
    pipeline.error = ValueError("bad model output")
    cv2 = PreviewCv2(pipeline, [0])
    preview = RecognitionCameraPreview(None, pipeline, cv2_module=cv2)
    with pytest.raises(ValueError, match="bad model output"):
        preview.recognize(PreviewCamera())
    assert cv2.destroyed


def test_classifier_only_preview_uses_rgb_guide_crop():
    class Classifier:
        def predict_images(self, images):
            assert len(images) == 1
            assert images[0].mode == "RGB"
            assert images[0].size == (384, 288)
            return [page_result().detections[0].prediction]

    preview = RecognitionCameraPreview(Classifier())
    result = preview._predict(Image.new("RGBA", (640, 480)).convert("RGB"))
    assert result.sequence == "8"
    assert result.detector_architecture == "manual-guide"


def test_default_preview_uses_browser_without_opencv_gui(monkeypatch):
    pipeline = PreviewPipeline()
    frames = []
    keys = iter([0, 32, 13])
    closed = []

    class Browser:
        def __init__(self, *, on_open, port):
            self.on_open = on_open
            assert port == 8765

        def open(self):
            self.on_open("http://127.0.0.1:8765/preview/")

        def show(self, image):
            frames.append(image.copy())

        def poll_key(self):
            assert pipeline.completed.wait(timeout=2)
            return next(keys)

        def close(self):
            closed.append(True)

    monkeypatch.setattr(
        "ai_scanner_client.camera.recognition_preview.BrowserPreviewWindow", Browser
    )
    opened = []
    preview = RecognitionCameraPreview(None, pipeline, on_open=opened.append)
    assert preview.recognize(PreviewCamera()).sequence == "8"
    assert len(frames) == 3
    assert opened == ["http://127.0.0.1:8765/preview/"]
    assert closed == [True]


def test_recognition_delivers_frames_and_state_to_dashboard():
    pipeline = PreviewPipeline()
    frames = []
    states = []
    keys = iter([0, 32, 13])
    closed = []

    class Display:
        def open(self):
            pass

        def show(self, image):
            frames.append(image.copy())

        def poll_key(self):
            assert pipeline.completed.wait(timeout=2)
            return next(keys)

        def close(self):
            closed.append(True)

    preview = RecognitionCameraPreview(
        None,
        pipeline,
        display=Display(),
        on_state=lambda result, frozen: states.append((result, frozen)),
    )
    result = preview.recognize(PreviewCamera())
    assert result.sequence == "8"
    assert states[-1][1] is True
    assert states[-1][0].sequence == "8"
    assert len(frames) == 3
    assert closed == [True]


def test_diagnostic_can_capture_unannotated_frame_when_no_symbols_are_found():
    class EmptyPipeline(PreviewPipeline):
        def predict_image(self, image):
            self.completed.set()
            return page_result().model_copy(update={"detections": []})

    pipeline = EmptyPipeline()
    cv2 = PreviewCv2(pipeline, [0, ord("d"), 27])
    captures = []
    preview = RecognitionCameraPreview(
        None,
        pipeline,
        cv2_module=cv2,
        on_diagnostic=lambda raw, overlay, prediction: captures.append((raw, overlay, prediction)),
    )
    with pytest.raises(CaptureCancelledError):
        preview.recognize(PreviewCamera())
    assert len(captures) == 1
    raw, overlay, prediction = captures[0]
    assert raw.getpixel((0, 0)) == (123, 0, 0)
    assert overlay.getpixel((0, 0)) != raw.getpixel((0, 0))
    assert prediction.detections == []
