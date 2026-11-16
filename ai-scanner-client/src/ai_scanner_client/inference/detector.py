import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Protocol

import numpy as np
from PIL import Image


@dataclass(frozen=True, slots=True)
class DetectionCandidate:
    left: float
    top: float
    right: float
    bottom: float
    confidence: float
    mask: Image.Image | None = None
    class_index: int = 0
    label: str = "object"


class DetectorModel(Protocol):
    def predict(self, **kwargs: object) -> object: ...


DetectorLoader = Callable[[Path], DetectorModel]


class YoloSymbolDetector:
    """Reusable YOLO detector that loads its weights once."""

    def __init__(
        self,
        model_path: Path,
        *,
        task: str = "detect",
        confidence_threshold: float = 0.25,
        image_size: int = 960,
        max_detections: int = 500,
        model_loader: DetectorLoader | None = None,
    ) -> None:
        if task not in {"detect", "segment"}:
            raise ValueError("task must be detect or segment")
        self._task = task
        self._confidence_threshold = confidence_threshold
        self._image_size = image_size
        self._max_detections = max_detections
        self._model = (model_loader or self._load_yolo_model)(model_path)
        actual_task = getattr(self._model, "task", task)
        if actual_task != task:
            raise ValueError(
                f"YOLO model task '{actual_task}' does not match configured task '{task}'. "
                "Choose weights trained for the configured task."
            )
        self._prediction_lock = Lock()

    def detect(
        self,
        image: Image.Image,
        *,
        confidence_threshold: float | None = None,
        image_size: int | None = None,
    ) -> list[DetectionCandidate]:
        confidence = (
            self._confidence_threshold if confidence_threshold is None else confidence_threshold
        )
        if not 0 < confidence <= 1:
            raise ValueError("confidence_threshold must be greater than 0 and at most 1")
        size = self._image_size if image_size is None else image_size
        if not 128 <= size <= 4096:
            raise ValueError("image_size must be between 128 and 4096")
        with self._prediction_lock:
            raw_results = self._model.predict(
                source=image.convert("RGB"),
                retina_masks=True,
                conf=confidence,
                imgsz=size,
                max_det=self._max_detections,
                verbose=False,
            )
        result = raw_results[0]  # type: ignore[index]
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            return []
        coordinates = boxes.xyxy.cpu().numpy()
        confidences = boxes.conf.cpu().numpy()
        classes = getattr(boxes, "cls", None)
        class_indices = classes.cpu().numpy() if classes is not None else np.zeros(len(coordinates))
        names = getattr(result, "names", None) or getattr(self._model, "names", {})
        masks = getattr(result, "masks", None)
        if self._task == "segment" and len(coordinates) and masks is None:
            raise ValueError("Segmentation model returned boxes without object masks")
        object_masks = [None] * len(coordinates)
        if masks is not None:
            data = masks.data.cpu().numpy()
            if data.shape != (len(coordinates), image.height, image.width):
                raise ValueError("Segmentation masks must match the input image and boxes")
            object_masks = [Image.fromarray((mask > 0.5).astype(np.uint8) * 255) for mask in data]
        return [
            DetectionCandidate(
                left=float(box[0]),
                top=float(box[1]),
                right=float(box[2]),
                bottom=float(box[3]),
                confidence=float(score),
                mask=mask,
                class_index=int(class_index),
                label=(
                    str(names.get(int(class_index), "object"))
                    if isinstance(names, dict)
                    else str(names[int(class_index)])
                ),
            )
            for box, score, mask, class_index in zip(
                coordinates, confidences, object_masks, class_indices, strict=True
            )
        ]

    @staticmethod
    def _load_yolo_model(path: Path) -> DetectorModel:
        if not path.is_file():
            raise FileNotFoundError(f"YOLO model does not exist: {path}")
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")
        try:
            from ultralytics import YOLO
        except ImportError as error:
            raise RuntimeError(
                "Pipeline support is not installed; run `uv sync --extra pipeline`"
            ) from error
        return YOLO(path)
