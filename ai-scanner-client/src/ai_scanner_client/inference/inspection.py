from enum import StrEnum

from PIL import Image

from ai_scanner_client.inference.detector import YoloSymbolDetector
from ai_scanner_client.models import BoundingBox, DetectedObject, DetectorPrediction


class PreviewMode(StrEnum):
    DETECT = "detect"
    SEGMENT = "segment"
    PIPELINE = "pipeline"


class DetectorInspectionPipeline:
    """Inspect YOLO boxes, class names and masks without a symbol classifier."""

    def __init__(
        self,
        detector: YoloSymbolDetector,
        *,
        model_id: str,
        architecture: str,
        run_id: str,
        task: str,
    ) -> None:
        if task not in {"detect", "segment"}:
            raise ValueError("Inspection requires a detection or segmentation model")
        self.detector = detector
        self._model_id = model_id
        self._architecture = architecture
        self._run_id = run_id
        self._task = task

    def predict_image(self, image: Image.Image) -> DetectorPrediction:
        image = image.convert("RGB")
        candidates = self.detector.detect(image)
        detections = []
        for item in candidates:
            left = max(0.0, min(float(image.width), item.left))
            top = max(0.0, min(float(image.height), item.top))
            right = max(0.0, min(float(image.width), item.right))
            bottom = max(0.0, min(float(image.height), item.bottom))
            if right <= left or bottom <= top:
                continue
            if self._task == "segment" and item.mask is None:
                raise ValueError("Segmentation model returned an object without a mask")
            if item.mask is not None and item.mask.size != image.size:
                raise ValueError("Object mask must match the input image size")
            detections.append(
                DetectedObject(
                    box=BoundingBox(left=left, top=top, right=right, bottom=bottom),
                    confidence=item.confidence,
                    class_index=item.class_index,
                    label=item.label,
                    mask=item.mask if self._task == "segment" else None,
                )
            )
        detections.sort(key=lambda item: (item.box.top, item.box.left))
        return DetectorPrediction(
            model_id=self._model_id,
            architecture=self._architecture,
            run_id=self._run_id,
            task=self._task,
            image_width=image.width,
            image_height=image.height,
            detections=detections,
        )
