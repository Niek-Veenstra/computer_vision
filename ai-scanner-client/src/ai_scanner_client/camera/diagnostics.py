from datetime import datetime
from pathlib import Path

from PIL import Image

from ai_scanner_client.camera.region import RecognitionRegion
from ai_scanner_client.models import DetectorPrediction, PagePrediction


class CameraDiagnosticWriter:
    """Save the exact unannotated frame, inference crop and overlay on explicit request."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def write(
        self,
        raw: Image.Image,
        overlay: Image.Image,
        result: DetectorPrediction | PagePrediction | None,
        region: RecognitionRegion | None = None,
    ) -> Path:
        destination = self.directory / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        destination.mkdir(parents=True, exist_ok=False)
        raw.convert("RGB").save(destination / "frame.png")
        crop = raw.crop(region.bounds(*raw.size)) if region is not None else raw
        crop.convert("RGB").save(destination / "inference-input.png")
        overlay.save(destination / "preview.png")
        if result is not None:
            (destination / "prediction.json").write_text(result.model_dump_json(indent=2) + "\n")
        return destination.resolve()
