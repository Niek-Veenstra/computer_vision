from datetime import datetime
from typing import Literal
from uuid import UUID

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
    )


class ScannerIdentity(ApiModel):
    id: UUID
    owner_id: UUID
    name: str
    created_at: datetime
    last_seen_at: datetime | None
    revoked_at: datetime | None


class MarkerContent(ApiModel):
    type: str = Field(pattern="^(text|inlineMath)$")
    value: str


class DocumentMarker(ApiModel):
    id: UUID
    label: str | None
    content: list[MarkerContent]


class DocumentMarkers(ApiModel):
    document_id: UUID
    version: int = Field(gt=0)
    markers: list[DocumentMarker]


class MarkerUpdateResult(ApiModel):
    operation_id: UUID
    document_id: UUID
    marker_id: UUID
    version: int = Field(gt=0)
    applied: bool


class ScanSession(ApiModel):
    id: UUID
    document_id: UUID
    scanner_id: UUID
    status: str = Field(pattern="^(active|completed|cancelled)$")
    created_at: datetime
    completed_at: datetime | None


class Prediction(ApiModel):
    model_id: str
    architecture: str
    run_id: str
    label: str
    confidence: float = Field(ge=0.0, le=1.0)
    class_index: int = Field(ge=0)


class BoundingBox(ApiModel):
    left: float = Field(ge=0)
    top: float = Field(ge=0)
    right: float = Field(ge=0)
    bottom: float = Field(ge=0)


class DetectedSymbol(ApiModel):
    box: BoundingBox
    detection_confidence: float = Field(ge=0.0, le=1.0)
    prediction: Prediction


class SpatialRelation(ApiModel):
    source_index: int = Field(ge=0)
    target_index: int = Field(ge=0)
    label: Literal['RIGHT', 'SUPERSCRIPT', 'NONE']
    confidence: float = Field(ge=0, le=1)
    probabilities: list[float] = Field(min_length=3, max_length=3)
    accepted: bool = False


class PagePrediction(ApiModel):
    model_id: str
    classifier_architecture: str
    classifier_run_id: str
    detector_architecture: str
    detector_run_id: str
    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    sequence: str | None = None
    spatial_architecture: str | None = None
    spatial_run_id: str | None = None
    relations: list[SpatialRelation] = Field(default_factory=list)
    expression_warnings: list[str] = Field(default_factory=list)
    detections: list[DetectedSymbol]
    region: BoundingBox | None = None


class RecognitionResult(ApiModel):
    prediction: Prediction
    update: MarkerUpdateResult


class PageRecognitionResult(ApiModel):
    prediction: PagePrediction
    update: MarkerUpdateResult


class DetectedObject(ApiModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    box: BoundingBox
    confidence: float = Field(ge=0.0, le=1.0)
    class_index: int = Field(ge=0)
    label: str
    mask: Image.Image | None = Field(default=None, exclude=True, repr=False)


class DetectorPrediction(ApiModel):
    model_id: str
    architecture: str
    run_id: str
    task: Literal["detect", "segment"]
    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    detections: list[DetectedObject]
    region: BoundingBox | None = None
