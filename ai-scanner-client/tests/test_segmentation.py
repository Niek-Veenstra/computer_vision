from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from ai_scanner_client.inference.detector import YoloSymbolDetector
from ai_scanner_client.inference.pipeline import SymbolRecognitionPipeline
from ai_scanner_client.models import Prediction


class Tensor:
    def __init__(self, data):
        self.data = np.asarray(data)

    def cpu(self):
        return self

    def numpy(self):
        return self.data


@pytest.mark.parametrize("with_masks", [True, False])
def test_segment_and_classify(tmp_path: Path, with_masks: bool):
    loads = []
    calls = []
    mask = np.zeros((1, 8, 10))
    mask[:, 2:6, 2:6] = 1
    result = SimpleNamespace(
        boxes=SimpleNamespace(xyxy=Tensor([[0, 0, 8, 8]]), conf=Tensor([0.9])),
        masks=SimpleNamespace(data=Tensor(mask)) if with_masks else None,
    )

    class Model:
        def predict(self, **kwargs):
            assert isinstance(kwargs["source"], Image.Image)
            assert kwargs["source"].getpixel((0, 0)) == (255, 0, 0)
            assert kwargs["retina_masks"] is True
            calls.append(kwargs)
            return [result]

    class Classifier:
        def predict_images(self, images):
            assert len(images) == 1
            assert images[0].size == (8, 8)
            assert images[0].getpixel((0, 0)) == (255, 255, 255)
            assert images[0].getpixel((4, 4)) == (255, 0, 0)
            return [Prediction(model_id="test", architecture="cnn", run_id="test",
                               label="object", confidence=0.9, class_index=0)]

    def load(path):
        loads.append(path)
        return Model()

    detector = YoloSymbolDetector(Path("segment.pt"), task="segment", model_loader=load)
    pipeline = SymbolRecognitionPipeline(
        detector, Classifier(), model_id="test",  # type: ignore[arg-type]
        classifier_architecture="cnn", classifier_run_id="test",
        detector_architecture="yolo-seg", detector_run_id="test",
    )
    image_path = tmp_path / "objects.png"
    Image.new("RGB", (10, 8), "red").save(image_path)
    if not with_masks:
        with pytest.raises(ValueError, match="without object masks"):
            pipeline.predict(image_path)
    else:
        for _ in range(2):
            assert len(pipeline.predict(image_path).detections) == 1
        assert len(calls) == 2
    assert len(loads) == 1
