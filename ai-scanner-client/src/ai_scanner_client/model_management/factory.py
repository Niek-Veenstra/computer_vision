from ai_scanner_client.inference.classifier import KerasSymbolClassifier, SymbolClassifier
from ai_scanner_client.inference.detector import YoloSymbolDetector
from ai_scanner_client.inference.inspection import DetectorInspectionPipeline
from ai_scanner_client.inference.pipeline import SymbolRecognitionPipeline
from ai_scanner_client.inference.preprocessing import ImagePreprocessor
from ai_scanner_client.inference.expression import ExpressionAssembler
from ai_scanner_client.inference.spatial import SpatialRelationClassifier
from ai_scanner_client.model_management.bundle import ModelBundle, ModelFormat


class UnsupportedModelFormatError(ValueError):
    pass


class ClassifierFactory:
    def create(self, bundle: ModelBundle) -> SymbolClassifier:
        manifest = bundle.manifest
        if manifest.format is not ModelFormat.KERAS:
            raise UnsupportedModelFormatError(f"Unsupported model format: {manifest.format}")
        preprocessing = manifest.preprocessing
        return KerasSymbolClassifier(
            bundle.model_path,
            bundle.class_mapping_path,
            model_id=manifest.id,
            architecture=manifest.architecture,
            run_id=manifest.run_id,
            preprocessor=ImagePreprocessor((preprocessing.width, preprocessing.height)),
        )


class PipelineFactory:
    def __init__(self, classifier_factory: ClassifierFactory | None = None) -> None:
        self._classifier_factory = classifier_factory or ClassifierFactory()

    def create(
        self, bundle: ModelBundle, classifier: SymbolClassifier | None = None
    ) -> SymbolRecognitionPipeline:
        detector_manifest = bundle.manifest.detector
        if detector_manifest is None or bundle.detector_path is None:
            raise ValueError(f"Model bundle '{bundle.manifest.id}' does not contain a detector")
        detector = YoloSymbolDetector(
            bundle.detector_path,
            task=detector_manifest.task,
            confidence_threshold=detector_manifest.confidence_threshold,
            image_size=detector_manifest.image_size,
            max_detections=detector_manifest.max_detections,
        )
        assembler = None
        spatial = bundle.manifest.spatial
        if spatial is not None:
            if bundle.spatial_model_path is None or bundle.spatial_schema_path is None:
                raise ValueError('Spatial model paths are missing')
            assembler = ExpressionAssembler(
                SpatialRelationClassifier(bundle.spatial_model_path, bundle.spatial_schema_path),
                confidence_threshold=spatial.confidence_threshold, max_neighbors=spatial.max_neighbors,
            )
        return SymbolRecognitionPipeline(
            detector,
            classifier if classifier is not None else self._classifier_factory.create(bundle),
            model_id=bundle.manifest.id,
            classifier_architecture=bundle.manifest.architecture,
            classifier_run_id=bundle.manifest.run_id,
            detector_architecture=detector_manifest.architecture,
            detector_run_id=detector_manifest.run_id,
            expression_assembler=assembler,
            spatial_architecture=spatial.architecture if spatial else None,
            spatial_run_id=spatial.run_id if spatial else None,
        )


class DetectorInspectionFactory:
    def create(self, bundle: ModelBundle) -> DetectorInspectionPipeline:
        manifest = bundle.manifest.detector
        if manifest is None or bundle.detector_path is None:
            raise ValueError("Stel eerst YOLO-gewichten in bij de geselecteerde bundle")
        detector = YoloSymbolDetector(
            bundle.detector_path,
            task=manifest.task,
            confidence_threshold=manifest.confidence_threshold,
            image_size=manifest.image_size,
            max_detections=manifest.max_detections,
        )
        return DetectorInspectionPipeline(
            detector,
            model_id=bundle.manifest.id,
            architecture=manifest.architecture,
            run_id=manifest.run_id,
            task=manifest.task,
        )
