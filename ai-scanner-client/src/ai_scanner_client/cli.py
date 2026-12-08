from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer
from pydantic import BaseModel

from ai_scanner_client.application import PiClientApplication
from ai_scanner_client.backend.client import ScannerBackendClient
from ai_scanner_client.camera.factory import CameraFactory
from ai_scanner_client.camera.preview import GuidedCameraPreview
from ai_scanner_client.config import ClientSettings
from ai_scanner_client.inference.classifier import SymbolClassifier
from ai_scanner_client.inference.pipeline import SymbolRecognitionPipeline
from ai_scanner_client.model_management.bundle import DetectorFormat, DetectorManifest
from ai_scanner_client.model_management.factory import ClassifierFactory
from ai_scanner_client.model_management.manager import ModelManager
from ai_scanner_client.model_management.registry import ModelRegistry
from ai_scanner_client.model_management.selection import ModelSelectionStore
from ai_scanner_client.scanning.page import CameraPageRecognizer

cli = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
models_cli = typer.Typer(no_args_is_help=True, help="Discover and select inference models.")
cli.add_typer(models_cli, name="models")


def _settings() -> ClientSettings:
    return ClientSettings()


def _model_manager(settings: ClientSettings) -> ModelManager:
    return ModelManager(
        ModelRegistry(settings.models_directory),
        ModelSelectionStore(settings.model_selection_path),
        ClassifierFactory(),
    )


def _classifier(settings: ClientSettings, model_id: str | None = None) -> SymbolClassifier:
    manager = _model_manager(settings)
    manager.refresh()
    return manager.create_classifier(model_id)


def _pipeline(settings: ClientSettings, model_id: str | None = None) -> SymbolRecognitionPipeline:
    manager = _model_manager(settings)
    manager.refresh()
    return manager.create_pipeline(model_id)


def _backend(settings: ClientSettings) -> ScannerBackendClient:
    return ScannerBackendClient(
        str(settings.backend_url),
        settings.require_scanner_api_key(),
        timeout_seconds=settings.request_timeout_seconds,
    )


def _print_model(value: BaseModel) -> None:
    typer.echo(value.model_dump_json(indent=2, by_alias=True))


@models_cli.command("refresh")
def refresh_models() -> None:
    """Rescan the models directory and report valid and invalid bundles."""
    manager = _model_manager(_settings())
    _print_model(manager.refresh())


@models_cli.command("list")
def list_models() -> None:
    """List all valid, deployable model bundles currently on disk."""
    manager = _model_manager(_settings())
    _print_model(manager.refresh())


@models_cli.command("select")
def select_model(model_id: str) -> None:
    """Persist the model used by subsequent inference commands."""
    manager = _model_manager(_settings())
    manager.refresh()
    _print_model(manager.select(model_id))


@models_cli.command("configure-detector")
def configure_detector(
    model_id: str,
    weights: Path,
    architecture: str = typer.Option(...),
    run_id: str = typer.Option(...),
    task: str = typer.Option("detect"),
    confidence: float = typer.Option(0.25, min=0.01, max=1.0),
    image_size: int = typer.Option(960, min=128, max=4096),
) -> None:
    """Configure YOLO for a classifier bundle without changing the selected model."""
    manager = _model_manager(_settings())
    manager.refresh()
    configuration = DetectorManifest(
        format=DetectorFormat.ULTRALYTICS,
        architecture=architecture,
        run_id=run_id,
        model_file=weights.name,
        task=task,  # type: ignore[arg-type]
        confidence_threshold=confidence,
        image_size=image_size,
    )
    _print_model(manager.configure_detector(model_id, weights, configuration))


@models_cli.command("current")
def current_model() -> None:
    """Show the persisted model selection."""
    manager = _model_manager(_settings())
    manager.refresh()
    selection = manager.current_selection()
    if selection is None:
        raise typer.BadParameter("No model is selected")
    manager.selected_bundle()
    _print_model(selection)


@models_cli.command('configure-spatial')
def configure_spatial(
    model_id: str,
    weights: Path,
    schema: Path,
    run_id: str,
    confidence: float = 0.6,
) -> None:
    """Attach a spatial relation MLP; restart a running camera session afterwards."""
    manager = _model_manager(_settings())
    manager.refresh()
    _print_model(manager.configure_spatial(model_id, weights, schema, run_id=run_id,
                                           confidence_threshold=confidence))


@cli.command()
def tui() -> None:
    """Open the interactive terminal user interface."""
    from ai_scanner_client.interfaces.textual.app import AiScannerTui

    AiScannerTui(_settings()).run()


@cli.command()
def desktop() -> None:
    """Open the optional PySide6 desktop interface."""
    try:
        from ai_scanner_client.interfaces.pyside6.app import run
    except ModuleNotFoundError as error:
        if error.name is None or not error.name.startswith(("PySide6", "shiboken6")):
            raise
        raise typer.BadParameter(
            "Desktop support is not installed; run `uv sync --extra desktop --extra pipeline`"
        ) from error
    try:
        result = run(_settings())
    except RuntimeError as error:
        raise typer.BadParameter(str(error)) from error
    raise typer.Exit(result)


@cli.command()
def touch(
    fullscreen: bool = typer.Option(True, "--fullscreen/--windowed"),
    dev: bool = typer.Option(
        False, "--dev/--no-dev", help="Restart automatically on source changes."
    ),
) -> None:
    """Open the portrait touchscreen interface (720 x 1280)."""
    if dev:
        from ai_scanner_client.interfaces.touch.development import TouchDevelopmentRunner

        raise typer.Exit(TouchDevelopmentRunner(fullscreen=fullscreen).run())
    try:
        from ai_scanner_client.interfaces.touch.app import run
    except ModuleNotFoundError as error:
        if error.name is None or not error.name.startswith(("PySide6", "shiboken6")):
            raise
        raise typer.BadParameter(
            "Touch support is not installed; run `uv sync --extra desktop --extra pipeline`"
        ) from error
    try:
        result = run(_settings(), fullscreen=fullscreen)
    except RuntimeError as error:
        raise typer.BadParameter(str(error)) from error
    raise typer.Exit(result)


@cli.command()
def predict(
    image: Path,
    model: str | None = typer.Option(None, "--model", help="One-off model ID override."),
) -> None:
    """Classify one local symbol image without contacting the backend."""
    settings = _settings()
    application = PiClientApplication(_classifier(settings, model))
    _print_model(application.classify(image))


@cli.command("predict-page")
def predict_page(
    image: Path,
    model: str | None = typer.Option(None, "--model", help="One-off model ID override."),
    confidence: float | None = typer.Option(
        None,
        "--confidence",
        min=0.01,
        max=1.0,
        help="Override the detector confidence threshold from the manifest.",
    ),
) -> None:
    """Detect and classify all symbols in one local page image."""
    result = _pipeline(_settings(), model).predict(image, confidence_threshold=confidence)
    _print_model(result)


@cli.command("predict-camera")
def predict_camera(
    model: str | None = typer.Option(None, "--model", help="One-off model ID override."),
    confidence: float | None = typer.Option(
        None,
        "--confidence",
        min=0.01,
        max=1.0,
        help="Override the detector confidence threshold from the manifest.",
    ),
    preview: bool = typer.Option(
        True,
        "--preview/--no-preview",
        help="Show a live camera frame with a sequence guide before capture.",
    ),
) -> None:
    """Capture one Raspberry Pi camera frame and run the full symbol pipeline."""
    settings = _settings()
    recognizer = CameraPageRecognizer(
        _pipeline(settings, model),
        CameraFactory().create(settings),
        GuidedCameraPreview(
            width_ratio=settings.preview_guide_width_ratio,
            height_ratio=settings.preview_guide_height_ratio,
        ),
    )
    _print_model(recognizer.predict(confidence_threshold=confidence, guided=preview))


@cli.command("evaluate-detector")
def evaluate_detector(
    dataset: Path,
    output: Annotated[Path, typer.Option("--output", help="New directory for metrics and images.")],
    image_size: Annotated[list[int] | None, typer.Option("--image-size", min=128, max=4096)] = None,
    full_pages: Annotated[
        bool, typer.Option("--full-pages", help="Evaluate root images; collapse labels to symbol.")
    ] = False,
    max_detections: Annotated[int | None, typer.Option("--max-detections", min=1, max=5000)] = None,
) -> None:
    """Evaluate the explicitly selected detector on local train/val/test annotations."""
    from ai_scanner_client.inference.evaluation import DatasetDetectionEvaluator

    manager = _model_manager(_settings())
    manager.refresh()
    evaluator = DatasetDetectionEvaluator(manager.selected_bundle(), max_detections=max_detections)
    summary = evaluator.run(
        dataset,
        output,
        image_sizes=image_size or [640, 960],
        progress=typer.echo,
        full_pages=full_pages,
    )
    typer.echo(f"Report: {output / 'report.md'}")
    for row in summary["metrics"]:
        if row["confidence"] == 0.25:
            typer.echo(
                f"{row['split']} imgsz={row['image_size']}: "
                f"precision={row['precision']:.1%}, recall={row['recall']:.1%}, "
                f"TP={row['tp']}, FP={row['fp']}, FN={row['fn']}"
            )


@cli.command()
def whoami() -> None:
    """Validate the scanner key and print the scanner identity."""
    settings = _settings()
    with _backend(settings) as backend:
        _print_model(backend.get_identity())


@cli.command()
def markers(document_id: UUID) -> None:
    """Read the current markers and version of a document."""
    settings = _settings()
    with _backend(settings) as backend:
        _print_model(backend.get_document_markers(document_id))


@cli.command("recognize-marker")
def recognize_marker(
    document_id: UUID,
    marker_id: UUID,
    image: Path,
    model: str | None = typer.Option(None, "--model", help="One-off model ID override."),
) -> None:
    """Classify an image and write the label to an existing document marker."""
    settings = _settings()
    with _backend(settings) as backend:
        application = PiClientApplication(_classifier(settings, model), backend)
        _print_model(application.recognize_and_update_marker(document_id, marker_id, image))


def main() -> None:
    cli()
