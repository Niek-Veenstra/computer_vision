from types import SimpleNamespace

import pytest
from PIL import Image

from ai_scanner_client.camera.recognition_preview import RecognitionCameraPreview
from ai_scanner_client.camera.region import RecognitionRegion
from ai_scanner_client.models import BoundingBox, DetectedObject, DetectorPrediction


@pytest.mark.parametrize("task", ["detect", "segment"])
def test_camera_inspects_only_region_and_restores_boxes_and_masks(task):
    region = RecognitionRegion(0.8, 0.4)
    image = Image.new("RGB", (200, 100), "red")
    image.paste("white", (20, 30, 180, 70))
    calls = []

    class Inspection:
        def predict_image(self, crop):
            calls.append(crop.size)
            assert crop.mode == "RGB"
            assert crop.size == (160, 40)
            assert crop.getextrema() == ((255, 255), (255, 255), (255, 255))
            mask = None
            if task == "segment":
                mask = Image.new("L", crop.size)
                mask.putpixel((8, 6), 255)
            return DetectorPrediction(
                model_id="trained-model",
                architecture="yolo11n",
                run_id="training-run",
                task=task,
                image_width=crop.width,
                image_height=crop.height,
                detections=[
                    DetectedObject(
                        box=BoundingBox(left=5, top=4, right=30, bottom=20),
                        confidence=0.9,
                        class_index=0,
                        label="symbol",
                        mask=mask,
                    )
                ],
            )

    preview = RecognitionCameraPreview(
        None, inspection=Inspection(), region=region, display=SimpleNamespace()
    )
    result = preview._predict(image)
    assert calls == [(160, 40)]
    assert (result.image_width, result.image_height) == image.size
    assert result.region == BoundingBox(left=20, top=30, right=180, bottom=70)
    assert result.detections[0].box == BoundingBox(left=25, top=34, right=50, bottom=50)
    assert result.model_id == "trained-model"
    if task == "segment":
        mask = result.detections[0].mask
        assert mask.size == image.size
        assert mask.getpixel((28, 36)) == 255
        assert mask.getpixel((8, 6)) == 0
        assert mask.getpixel((199, 99)) == 0
    preview._draw(image, result, frozen=False)
    assert image.getpixel((20, 30)) == (255, 207, 74)  # Yellow ROI border.
    assert image.getpixel((199, 99))[0] < 255  # Outside the inference ROI is dimmed.
    assert image.getpixel((170, 60)) == (255, 255, 255)  # Undetected ROI pixels stay intact.


def test_region_validates_ratios_and_result_dimensions():
    with pytest.raises(ValueError, match="Region ratios"):
        RecognitionRegion(0, 0.25)
    with pytest.raises(ValueError, match="classifier or recognition pipeline"):
        RecognitionCameraPreview(None, region=RecognitionRegion())._predict(
            Image.new("RGB", (200, 100))
        )
    result = DetectorPrediction(
        model_id="model",
        architecture="yolo",
        run_id="run",
        task="detect",
        image_width=200,
        image_height=100,
        detections=[],
    )
    with pytest.raises(ValueError, match="region dimensions"):
        RecognitionRegion(0.8, 0.4).restore(result, (200, 100))


@pytest.mark.parametrize("segmentation", [False, True])
def test_full_pipeline_detects_and_classifies_only_the_selected_region(segmentation):
    from ai_scanner_client.inference.detector import DetectionCandidate
    from ai_scanner_client.inference.pipeline import SymbolRecognitionPipeline
    from ai_scanner_client.models import Prediction

    frame = Image.new("RGB", (200, 100), "red")
    frame.paste((10, 20, 30), (20, 30, 180, 70))
    detector_sizes = []
    classifier_sizes = []

    class Detector:
        def detect(self, image, **kwargs):
            detector_sizes.append(image.size)
            assert image.getextrema() == ((10, 10), (20, 20), (30, 30))
            mask = None
            if segmentation:
                mask = Image.new("L", image.size)
                mask.paste(255, (8, 6, 25, 18))
            return [DetectionCandidate(5, 4, 30, 20, 0.9, mask)]

    class Classifier:
        def predict_images(self, images):
            classifier_sizes.extend(image.size for image in images)
            assert images[0].mode == "RGB"
            assert images[0].getpixel((4, 3)) == (10, 20, 30)
            assert images[0].getpixel((0, 0)) == ((255, 255, 255) if segmentation else (10, 20, 30))
            return [
                Prediction(
                    model_id="own-model",
                    architecture="cnn",
                    run_id="cnn-run",
                    class_index=8,
                    label="8",
                    confidence=0.95,
                )
            ]

    pipeline = SymbolRecognitionPipeline(
        Detector(),
        Classifier(),
        model_id="own-model",
        classifier_architecture="cnn",
        classifier_run_id="cnn-run",
        detector_architecture="yolo11n",
        detector_run_id="yolo-run",
    )
    preview = RecognitionCameraPreview(
        None, pipeline, region=RecognitionRegion(0.8, 0.4), display=SimpleNamespace()
    )
    result = preview._predict(frame)
    assert detector_sizes == [(160, 40)]
    assert classifier_sizes == [(25, 16)]
    assert result.sequence == "8"
    assert result.region == BoundingBox(left=20, top=30, right=180, bottom=70)
    assert result.detections[0].box == BoundingBox(left=25, top=34, right=50, bottom=50)
    assert result.classifier_run_id == "cnn-run"
    assert result.detector_run_id == "yolo-run"
    assert not hasattr(result.detections[0], "mask")


def test_classifier_only_bundle_uses_entire_explicit_region_without_nested_crop():
    from ai_scanner_client.models import Prediction

    class Classifier:
        def predict_images(self, images):
            assert images[0].size == (160, 40)
            return [
                Prediction(
                    model_id="own-model",
                    architecture="cnn",
                    run_id="run",
                    class_index=0,
                    label="0",
                    confidence=0.9,
                )
            ]

    result = RecognitionCameraPreview(Classifier(), region=RecognitionRegion(0.8, 0.4))._predict(
        Image.new("RGB", (200, 100))
    )
    assert result.detections[0].box == BoundingBox(left=20, top=30, right=180, bottom=70)
    assert result.sequence == "0"
