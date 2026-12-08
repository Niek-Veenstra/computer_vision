import hashlib
import json
import tempfile
from pathlib import Path

from ai_scanner_client.inference.classifier import SymbolClassifier
from ai_scanner_client.inference.pipeline import SymbolRecognitionPipeline
from ai_scanner_client.model_management.bundle import DetectorManifest, ModelBundle
from ai_scanner_client.model_management.factory import ClassifierFactory, PipelineFactory
from ai_scanner_client.model_management.registry import ModelRegistry, RegistrySnapshot
from ai_scanner_client.model_management.selection import ModelSelection, ModelSelectionStore


class NoModelSelectedError(RuntimeError):
    pass


class ModelManager:
    """Refresh, select and instantiate models without application-level path handling."""

    def __init__(
        self,
        registry: ModelRegistry,
        selection_store: ModelSelectionStore,
        classifier_factory: ClassifierFactory | None = None,
        pipeline_factory: PipelineFactory | None = None,
    ) -> None:
        self._registry = registry
        self._selection_store = selection_store
        self._classifier_factory = classifier_factory or ClassifierFactory()
        self._pipeline_factory = pipeline_factory or PipelineFactory(self._classifier_factory)

    def refresh(self) -> RegistrySnapshot:
        return self._registry.refresh()

    def configure_spatial(self, model_id: str, source: Path, schema: Path, *, run_id: str,
                          confidence_threshold: float = 0.6) -> RegistrySnapshot:
        """Explicitly attach a validated MLP to a discovered bundle."""
        from ai_scanner_client.inference.spatial import SpatialRelationClassifier
        from ai_scanner_client.model_management.bundle import SpatialManifest
        import shutil

        bundle = self._registry.get(model_id)
        with tempfile.TemporaryDirectory(prefix='.spatial-', dir=bundle.directory) as temporary:
            staging = Path(temporary)
            shutil.copy2(source, staging / 'model.keras')
            shutil.copy2(schema, staging / 'schema.json')
            SpatialRelationClassifier(staging / 'model.keras', staging / 'schema.json')
            digest = ModelRegistry._sha256(staging / 'model.keras')
            schema_digest = ModelRegistry._sha256(staging / 'schema.json')
            model_name, schema_name = f'spatial-{digest}.keras', f'spatial-{schema_digest}.json'
            configuration = SpatialManifest(run_id=run_id, model_file=model_name,
                                             schema_file=schema_name, model_sha256=digest,
                                             confidence_threshold=confidence_threshold)
            for name, origin in ((model_name, 'model.keras'), (schema_name, 'schema.json')):
                target = bundle.directory / name
                if target.exists() and target.read_bytes() != (staging / origin).read_bytes():
                    raise ValueError('Spatial artifact path already contains different bytes')
                if not target.exists():
                    (staging / origin).replace(target)
            manifest = bundle.manifest.model_copy(update={'spatial': configuration})
            updated = staging / 'manifest.json'
            updated.write_text(manifest.model_dump_json(indent=2, by_alias=True), encoding='utf-8')
            updated.replace(bundle.directory / 'manifest.json')
        return self.refresh()

    def select(self, model_id: str) -> ModelSelection:
        self._registry.get(model_id)
        return self._selection_store.write(model_id)

    def current_selection(self) -> ModelSelection | None:
        return self._selection_store.read()

    def selected_bundle(self) -> ModelBundle:
        selection = self.current_selection()
        if selection is None:
            raise NoModelSelectedError(
                "No model is selected. Run `ai-scanner-client models select <MODEL_ID>`."
            )
        return self._registry.get(selection.model_id)

    def get_bundle(self, model_id: str) -> ModelBundle:
        return self._registry.get(model_id)

    def create_classifier(self, model_id: str | None = None) -> SymbolClassifier:
        bundle = self._registry.get(model_id) if model_id is not None else self.selected_bundle()
        return self._classifier_factory.create(bundle)

    def create_pipeline(
        self, model_id: str | None = None, classifier: SymbolClassifier | None = None
    ) -> SymbolRecognitionPipeline:
        bundle = self._registry.get(model_id) if model_id is not None else self.selected_bundle()
        if classifier is not None:
            return self._pipeline_factory.create(bundle, classifier)
        return self._pipeline_factory.create(bundle)

    def select_detector(self, model_id: str, model_file: str) -> RegistrySnapshot:
        """Explicitly activate an available detector, preserving inference settings."""
        bundle = self._registry.get(model_id)
        choice = next((item for item in bundle.detector_options if item.model_file == model_file), None)
        if choice is None:
            raise ValueError("YOLO-model is niet beschikbaar; vernieuw de modellenlijst")
        source = ModelRegistry._resolve_artifact(bundle.directory, choice.model_file)
        if not source.is_file():
            raise FileNotFoundError("YOLO-gewichten ontbreken")
        if choice.model_sha256 and ModelRegistry._sha256(source) != choice.model_sha256:
            raise ValueError("YOLO SHA-256 komt niet overeen; model niet gewijzigd")
        active = bundle.manifest.detector
        if active is not None:
            choice = choice.model_copy(update={
                "confidence_threshold": active.confidence_threshold,
                "image_size": active.image_size,
                "max_detections": active.max_detections,
            })
        return self.configure_detector(model_id, source, choice)

    def configure_detector(
        self, model_id: str, source: Path, configuration: DetectorManifest
    ) -> RegistrySnapshot:
        """Copy detector weights into a discovered bundle and persist its configuration."""
        bundle = self._registry.get(model_id)
        source = source.expanduser()
        if not source.is_file():
            raise FileNotFoundError(f"Detector model does not exist: {source}")
        # Hash the copied bytes, keeping the active manifest valid until the copy completes.
        with tempfile.NamedTemporaryFile(dir=bundle.directory, suffix=".pt", delete=False) as file:
            temporary = Path(file.name)
            digest = hashlib.sha256()
            try:
                with source.open("rb") as input_file:
                    for block in iter(lambda: input_file.read(1024 * 1024), b""):
                        file.write(block)
                        digest.update(block)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        model_hash = digest.hexdigest()
        target = bundle.directory / f"detector-{model_hash}.pt"
        try:
            if target in {bundle.model_path, bundle.class_mapping_path}:
                raise ValueError("Detector must not replace classifier artifacts")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        detector = configuration.model_copy(
            update={
                "model_file": target.name,
                "model_sha256": model_hash,
            }
        )
        options = {item.model_file: item for item in bundle.detector_options}
        if bundle.manifest.detector is not None:
            options[bundle.manifest.detector.model_file] = bundle.manifest.detector
        options[detector.model_file] = detector
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=bundle.directory, delete=False
        ) as file:
            temporary_catalog = Path(file.name)
            json.dump([item.model_dump(by_alias=True, mode="json") for item in options.values()], file, indent=2)
            file.write("\n")
        try:
            temporary_catalog.replace(bundle.directory / "detectors.json")
        finally:
            temporary_catalog.unlink(missing_ok=True)
        manifest = bundle.manifest.model_copy(update={"detector": detector})
        manifest_path = bundle.directory / "manifest.json"
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=bundle.directory, delete=False
        ) as file:
            temporary_manifest = Path(file.name)
            file.write(manifest.model_dump_json(indent=2, by_alias=True) + "\n")
        try:
            temporary_manifest.replace(manifest_path)
        finally:
            temporary_manifest.unlink(missing_ok=True)
        return self.refresh()
