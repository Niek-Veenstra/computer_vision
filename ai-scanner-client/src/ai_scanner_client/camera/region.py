from dataclasses import dataclass
from typing import TypeVar

from PIL import Image

from ai_scanner_client.camera.preview import guide_box
from ai_scanner_client.models import BoundingBox, DetectedObject, DetectorPrediction, PagePrediction

RegionPrediction = TypeVar("RegionPrediction", DetectorPrediction, PagePrediction)


@dataclass(frozen=True)
class RecognitionRegion:
    """Centered camera ROI and the inverse mapping for boxes and segmentation masks."""

    width_ratio: float = 0.85
    height_ratio: float = 0.25

    def __post_init__(self) -> None:
        if not 0 < self.width_ratio <= 1 or not 0 < self.height_ratio <= 1:
            raise ValueError("Region ratios must be greater than 0 and at most 1")

    def bounds(self, width: int, height: int) -> tuple[int, int, int, int]:
        return guide_box(width, height, self.width_ratio, self.height_ratio)

    def restore(self, result: RegionPrediction, frame_size: tuple[int, int]) -> RegionPrediction:
        width, height = frame_size
        left, top, right, bottom = self.bounds(width, height)
        if (result.image_width, result.image_height) != (right - left, bottom - top):
            raise ValueError("Detection result must match the region dimensions")
        detections = []
        for item in result.detections:
            box = item.box
            mask = None
            if isinstance(item, DetectedObject) and item.mask is not None:
                if item.mask.size != (right - left, bottom - top):
                    raise ValueError("Object mask must match the region dimensions")
                mask = Image.new("L", frame_size)
                mask.paste(item.mask.convert("L"), (left, top))
            updates = {
                "box": BoundingBox(
                    left=box.left + left,
                    top=box.top + top,
                    right=box.right + left,
                    bottom=box.bottom + top,
                )
            }
            if isinstance(item, DetectedObject):
                updates["mask"] = mask
            detections.append(item.model_copy(update=updates))
        return result.model_copy(
            update={
                "image_width": width,
                "image_height": height,
                "detections": detections,
                "region": BoundingBox(left=left, top=top, right=right, bottom=bottom),
            }
        )
