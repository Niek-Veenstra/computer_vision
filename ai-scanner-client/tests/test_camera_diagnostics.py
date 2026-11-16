import json

from PIL import Image

from ai_scanner_client.camera.diagnostics import CameraDiagnosticWriter
from ai_scanner_client.camera.region import RecognitionRegion
from ai_scanner_client.models import DetectorPrediction


def test_diagnostics_store_raw_rgb_crop_and_zero_detection_result(tmp_path):
    raw = Image.new("RGB", (200, 100), "red")
    raw.paste("white", (20, 30, 180, 70))
    overlay = Image.new("RGB", raw.size, "green")
    result = DetectorPrediction(
        model_id="own-model",
        architecture="yolo11n",
        run_id="own-run",
        task="detect",
        image_width=200,
        image_height=100,
        detections=[],
    )
    writer = CameraDiagnosticWriter(tmp_path / "diagnostics")
    path = writer.write(raw, overlay, result, RecognitionRegion(0.8, 0.4))
    with Image.open(path / "frame.png") as image:
        assert image.size == (200, 100)
        assert image.getpixel((0, 0)) == (255, 0, 0)
    with Image.open(path / "inference-input.png") as image:
        assert image.size == (160, 40)
        assert image.getextrema() == ((255, 255), (255, 255), (255, 255))
    prediction = json.loads((path / "prediction.json").read_text())
    assert prediction["detections"] == []
    assert prediction["modelId"] == "own-model"
    assert writer.write(raw, overlay, None) != path
