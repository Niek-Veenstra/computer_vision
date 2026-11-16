from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from ai_scanner_client.camera.recognition_preview import RecognitionCameraPreview
from ai_scanner_client.inference.detector import YoloSymbolDetector
from ai_scanner_client.inference.inspection import DetectorInspectionPipeline
from ai_scanner_client.models import DetectorPrediction


class Tensor:
    def __init__(self, values):
        self.values = np.asarray(values)

    def cpu(self):
        return self

    def numpy(self):
        return self.values


@pytest.mark.parametrize("task", ["detect", "segment"])
def test_yolo_inspection_uses_native_classes_rgb_and_masks_without_classifier(task):
    loads = []
    sources = []
    mask = np.zeros((1, 40, 60))
    mask[0, 12:25, 22:35] = 1

    class Model:
        def predict(self, **kwargs):
            source = kwargs["source"]
            assert source.mode == "RGB"
            assert source.size == (60, 40)  # No Keras 128x128 resize or normalization.
            assert source.getpixel((0, 0)) == (180, 40, 20)
            sources.append(source)
            return [
                SimpleNamespace(
                    names={3: "symbol"},
                    boxes=SimpleNamespace(
                        xyxy=Tensor([[10, 8, 45, 32]]), conf=Tensor([0.87]), cls=Tensor([3])
                    ),
                    masks=SimpleNamespace(data=Tensor(mask)) if task == "segment" else None,
                )
            ]

    def load(path):
        loads.append(path)
        model = Model()
        model.task = task
        return model

    detector = YoloSymbolDetector(Path("weights.pt"), task=task, model_loader=load)
    pipeline = DetectorInspectionPipeline(
        detector, model_id="bundle", architecture="yolo11n", run_id="yolo-training", task=task
    )
    image = Image.new("RGBA", (60, 40), (180, 40, 20, 255))
    result = pipeline.predict_image(image)
    pipeline.predict_image(image)
    assert len(loads) == 1
    assert len(sources) == 2
    assert result.model_id == "bundle"
    assert result.run_id == "yolo-training"
    assert result.architecture == "yolo11n"
    assert result.detections[0].class_index == 3
    assert result.detections[0].label == "symbol"
    assert result.detections[0].confidence == pytest.approx(0.87)
    if task == "segment":
        assert result.detections[0].mask.getpixel((25, 15)) == 255
    else:
        assert result.detections[0].mask is None
    serialized = result.model_dump_json()
    assert '"mask"' not in serialized
    assert "classifier" not in serialized
    assert '"runId":"yolo-training"' in serialized
    assert isinstance(result, DetectorPrediction)

    preview = RecognitionCameraPreview(None, inspection=pipeline, display=SimpleNamespace())
    display = image.convert("RGB")
    preview._draw(display, result, frozen=False)
    if task == "segment":
        assert display.getpixel((25, 15)) != (180, 40, 20)
        assert display.getpixel((55, 35)) == (180, 40, 20)  # Outside mask and box.


def test_yolo_detect_weights_cannot_be_used_as_segmentation_weights():
    model = SimpleNamespace(task="detect")
    with pytest.raises(ValueError, match="does not match configured task"):
        YoloSymbolDetector(Path("detect.pt"), task="segment", model_loader=lambda _: model)
