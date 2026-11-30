"""Interactive validation dashboard for the symbol classifier."""

import csv
import ctypes
import json
import os
import signal
import shutil
import subprocess
import sys
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
# Streamlit adds this script's directory first; keep the project package root
# ahead of it so dataset/ is not shadowed by symbol_classifier/dataset.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import keras
import matplotlib.pyplot as plt
import numpy as np
import streamlit as st
from keras.utils import image_dataset_from_directory
from PIL import Image, ImageDraw, ImageOps

from symbol_classifier import MODEL_BUILDERS, MODEL_LABELS
from symbol_classifier.model_catalog_dashboard import render_model_catalog
from symbol_classifier.input_preprocessing import classifier_input
from symbol_classifier.dataset_import_dashboard import render_dataset_import
from symbol_classifier.dataset_transform_dashboard import render_dataset_transformation
from symbol_classifier.dataset_versions import available_training_datasets, dataset_details, dataset_version_label, recorded_dataset_label, delete_dataset_version, dataset_versions_to_delete, delete_all_dataset_versions, set_dataset_display_name
from symbol_classifier.robustness_dashboard import render_robustness
from symbol_classifier.end_to_end import (
    match_detections,
    pipeline_metrics,
    read_yolo_ground_truth,
)


MODEL_PATH = Path("symbol_classifier_final.keras")
LEARNING_CURVE_DIR = Path("runs/learning_curve")
MODEL_RUNS_DIR = Path("runs/models")
DETECTOR_RUNS_DIR = Path("runs/detect")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
IMAGE_SIZE = (128, 128)
BATCH_SIZE = 32
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp"}
RESIZE_FILTERS = {
    "Bilinear — modelstandaard (TensorFlow)": None,
    "Bilinear — Pillow (vergelijking)": Image.Resampling.BILINEAR,
    "Nearest neighbour": Image.Resampling.NEAREST,
    "Bicubic": Image.Resampling.BICUBIC,
    "Lanczos": Image.Resampling.LANCZOS,
}

PREPROCESSING_OPTIONS = ("Origineel", "Grijswaarden + autocontrast")

def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def write_json(path: Path, value: dict) -> None:
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary_path.replace(path)


def available_trained_models() -> dict[str, dict]:
    models_by_key: dict[str, dict] = {}
    if MODEL_PATH.is_file():
        models_by_key["baseline"] = {
            "label": "CNN v1 — bestaande baseline",
            "model_name": "cnn_v1",
            "run_id": "baseline",
            "path": MODEL_PATH,
        }

    run_models = sorted(
        MODEL_RUNS_DIR.glob("*/*/final.keras"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for model_path in run_models:
        metadata = read_json(model_path.parent / "metadata.json")
        model_name = metadata.get("model_name", model_path.parent.parent.name)
        run_id = metadata.get("run_id", model_path.parent.name)
        key = str(model_path)
        models_by_key[key] = {
            "label": f"{MODEL_LABELS.get(model_name, model_name)} — {run_id}",
            "model_name": model_name,
            "run_id": run_id,
            "path": model_path,
            "metadata": metadata,
        }
    return models_by_key


def available_detector_models() -> dict[str, Path]:
    detector_paths = sorted(
        DETECTOR_RUNS_DIR.glob("*/weights/best.pt"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return {path.parent.parent.name: path for path in detector_paths}


def model_training_statuses() -> list[tuple[Path, dict]]:
    statuses = [
        (path, read_json(path))
        for path in MODEL_RUNS_DIR.glob("*/*/status.json")
    ]
    return sorted(
        statuses,
        key=lambda item: item[1].get("updated_at", ""),
        reverse=True,
    )


def start_training_process(
    model_name: str,
    epochs: int,
    seed: int,
    batch_size: int,
    learning_rate: float,
    data_dir: Path,
    dataset_version: str,
) -> tuple[Path, int]:
    dataset_details(data_dir)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    architecture_dir = MODEL_RUNS_DIR / model_name
    architecture_dir.mkdir(parents=True, exist_ok=True)
    run_dir = architecture_dir / run_id
    log_path = architecture_dir / f"{run_id}.log"
    command = [
        sys.executable,
        "-m",
        "symbol_classifier.model_training",
        "--model",
        model_name,
        "--epochs",
        str(epochs),
        "--seed",
        str(seed),
        "--batch-size",
        str(batch_size),
        "--learning-rate",
        str(learning_rate),
        "--data-dir",
        str(data_dir.resolve()),
        "--dataset-version",
        dataset_version,
        "--run-dir",
        str(run_dir.resolve()),
    ]
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            cwd=PROJECT_ROOT,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
        )
    return run_dir, process.pid


def training_status_rows(statuses: list[tuple[Path, dict]]) -> list[dict]:
    rows = []
    for _, status in statuses:
        metrics = status.get("metrics", status.get("latest_metrics", {}))
        if status.get("state") == "completed":
            validation_accuracy = metrics.get("accuracy")
        else:
            validation_accuracy = metrics.get("val_accuracy")
        rows.append(
            {
                "Model": status.get("model_label", status.get("model_name", "?")),
                "Run": status.get("run_id", "?"),
                "Dataset": recorded_dataset_label(status.get("dataset_version", "Niet vastgelegd")),
                "Status": status.get("state", "unknown"),
                "Epoch": status.get("current_epoch", 0),
                "Max epochs": status.get("epochs", 0),
                "Learning rate": status.get("learning_rate"),
                "Val accuracy": validation_accuracy,
                "Macro-F1": metrics.get("macro_f1"),
            }
        )
    return rows


def process_is_running(process_id: int) -> bool:
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_process = kernel32.OpenProcess
        open_process.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        open_process.restype = ctypes.c_void_p
        get_exit_code = kernel32.GetExitCodeProcess
        get_exit_code.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        get_exit_code.restype = ctypes.c_int
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_int
        handle = open_process(0x1000, False, process_id)
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            exit_code = ctypes.c_ulong()
            if not get_exit_code(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == 259
        finally:
            close_handle(handle)
    try:
        os.kill(process_id, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_training_process(status_path: Path) -> dict:
    resolved_status_path = status_path.resolve()
    model_runs_root = MODEL_RUNS_DIR.resolve()
    run_dir = resolved_status_path.parent
    if (
        resolved_status_path.name != "status.json"
        or run_dir.parent.parent != model_runs_root
        or not run_dir.is_relative_to(model_runs_root)
    ):
        raise ValueError(f"Refusing to stop training outside {model_runs_root}")

    status = read_json(resolved_status_path)
    if status.get("state") not in {"starting", "running"}:
        raise ValueError("Deze training is niet meer actief.")
    process_id = status.get("process_id")
    if not isinstance(process_id, int) or process_id < 1:
        raise ValueError("Deze run bevat geen geldig proces-ID en kan niet worden gestopt.")

    try:
        os.kill(process_id, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except OSError as error:
        latest_status = read_json(resolved_status_path)
        if latest_status.get("state") in {"completed", "failed", "stopped"}:
            return latest_status
        raise RuntimeError(f"Proces {process_id} kon niet worden gestopt: {error}") from error

    for _ in range(20):
        if not process_is_running(process_id):
            break
        time.sleep(0.1)
    if process_is_running(process_id):
        raise RuntimeError(f"Proces {process_id} draait nog na het stopsignaal.")

    stopped_at = datetime.now().isoformat(timespec="seconds")
    stopped_status = {
        **status,
        "state": "stopped",
        "stopped_at": stopped_at,
        "updated_at": stopped_at,
    }
    write_json(resolved_status_path, stopped_status)
    return stopped_status


def delete_model_run(model_record: dict) -> Path:
    model_path = Path(model_record["path"]).resolve()
    model_runs_root = MODEL_RUNS_DIR.resolve()
    run_dir = model_path.parent
    if (
        model_path.name != "final.keras"
        or run_dir.parent.parent != model_runs_root
        or not run_dir.is_relative_to(model_runs_root)
    ):
        raise ValueError(f"Refusing to delete model outside {model_runs_root}")

    log_path = run_dir.parent / f"{run_dir.name}.log"
    shutil.rmtree(run_dir)
    if log_path.is_file():
        log_path.unlink()
    return run_dir


def delete_model_runs(model_records: list[dict]) -> list[Path]:
    return [delete_model_run(model_record) for model_record in model_records]


def dataset_signature(directory: Path) -> tuple[tuple[str, int], ...]:
    return tuple(
        (str(path.relative_to(directory)), path.stat().st_mtime_ns)
        for path in sorted(directory.rglob("*.png"))
    )


@st.cache_data(show_spinner="Model evalueren…")
def evaluate_model(
    model_path: str,
    data_dir: str,
    split: str,
    model_timestamp: int,
    dataset_signature: tuple[tuple[str, int], ...],
) -> dict:
    model = keras.models.load_model(model_path)
    dataset = image_dataset_from_directory(
        Path(data_dir) / split,
        image_size=IMAGE_SIZE,
        batch_size=BATCH_SIZE,
        label_mode="int",
        shuffle=False,
    )

    probabilities = model.predict(dataset, verbose=0)
    predicted = np.argmax(probabilities, axis=1)
    actual = np.concatenate([labels.numpy() for _, labels in dataset]).astype(np.int32)
    class_count = len(dataset.class_names)
    confusion = np.zeros((class_count, class_count), dtype=np.int32)
    np.add.at(confusion, (actual, predicted), 1)

    true_positives = np.diag(confusion).astype(np.float64)
    predicted_count = confusion.sum(axis=0)
    actual_count = confusion.sum(axis=1)
    precision = np.divide(true_positives, predicted_count, out=np.zeros(class_count), where=predicted_count > 0)
    recall = np.divide(true_positives, actual_count, out=np.zeros(class_count), where=actual_count > 0)
    f1 = np.divide(2 * precision * recall, precision + recall, out=np.zeros(class_count), where=(precision + recall) > 0)
    loss, accuracy = model.evaluate(dataset, verbose=0)

    return {
        "loss": float(loss),
        "accuracy": float(accuracy),
        "macro_precision": float(precision.mean()),
        "balanced_accuracy": float(recall.mean()),
        "macro_f1": float(f1.mean()),
        "class_names": list(dataset.class_names),
        "file_paths": list(dataset.file_paths),
        "actual": actual,
        "predicted": predicted,
        "probabilities": probabilities,
        "confusion": confusion,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "support": actual_count,
    }


@st.cache_resource
def load_inference_model(model_path: str, model_timestamp: int):
    return keras.models.load_model(model_path)


@st.cache_resource
def load_detector_model(model_path: str, model_timestamp: int):
    from ultralytics import YOLO

    return YOLO(model_path)


@st.cache_data(show_spinner="Volledige detectie- en classificatiepipeline evalueren…")
def evaluate_pipeline(
    detector_path: str,
    classifier_path: str,
    image_path: str,
    label_path: str,
    classifier_class_names: tuple[str, ...],
    confidence_threshold: float,
    iou_threshold: float,
    detector_image_size: int,
    detector_timestamp: int,
    classifier_timestamp: int,
    image_timestamp: int,
    label_timestamp: int,
) -> dict:
    image = load_rgb_image(Path(image_path))
    detector = load_detector_model(detector_path, detector_timestamp)
    detector_result = detector.predict(
        source=np.asarray(image),
        conf=confidence_threshold,
        imgsz=detector_image_size,
        max_det=500,
        verbose=False,
    )[0]
    if detector_result.boxes is None:
        predicted_boxes = np.empty((0, 4), dtype=np.float32)
        predicted_confidences = np.empty(0, dtype=np.float32)
    else:
        predicted_boxes = detector_result.boxes.xyxy.cpu().numpy().astype(np.float32)
        predicted_confidences = detector_result.boxes.conf.cpu().numpy().astype(np.float32)

    classifier = load_inference_model(classifier_path, classifier_timestamp)
    classifier_probabilities = np.empty(
        (0, len(classifier_class_names)), dtype=np.float32
    )
    if len(predicted_boxes):
        crops = []
        for left, top, right, bottom in predicted_boxes:
            crop_box = (
                max(0, int(np.floor(left))),
                max(0, int(np.floor(top))),
                min(image.width, int(np.ceil(right))),
                min(image.height, int(np.ceil(bottom))),
            )
            crops.append(classifier_input(image.crop(crop_box), IMAGE_SIZE))
        classifier_probabilities = classifier.predict(
            np.stack(crops), batch_size=BATCH_SIZE, verbose=0
        )

    classifier_output_indices = (
        np.argmax(classifier_probabilities, axis=1).astype(np.int32)
        if len(classifier_probabilities)
        else np.empty(0, dtype=np.int32)
    )
    predicted_class_ids = np.asarray(
        [
            int(classifier_class_names[index].removeprefix("class_"))
            for index in classifier_output_indices
        ],
        dtype=np.int32,
    )
    ground_truth_class_ids, ground_truth_boxes = read_yolo_ground_truth(
        Path(image_path), Path(label_path)
    )
    prediction_to_ground_truth, ground_truth_to_prediction, matched_ious = (
        match_detections(
            ground_truth_boxes,
            predicted_boxes,
            predicted_confidences,
            iou_threshold,
        )
    )

    return {
        "ground_truth_class_ids": ground_truth_class_ids,
        "ground_truth_boxes": ground_truth_boxes,
        "predicted_class_ids": predicted_class_ids,
        "predicted_boxes": predicted_boxes,
        "predicted_confidences": predicted_confidences,
        "classifier_probabilities": classifier_probabilities,
        "prediction_to_ground_truth": prediction_to_ground_truth,
        "ground_truth_to_prediction": ground_truth_to_prediction,
        "matched_ious": matched_ious,
        "metrics": pipeline_metrics(
            ground_truth_class_ids,
            predicted_class_ids,
            prediction_to_ground_truth,
        ),
    }


def pipeline_annotation(
    image: Image.Image, results: dict, symbols: list[str]
) -> Image.Image:
    annotated = image.copy()
    draw = ImageDraw.Draw(annotated)
    ground_truth_boxes = results["ground_truth_boxes"]
    predicted_boxes = results["predicted_boxes"]
    predicted_classes = results["predicted_class_ids"]
    prediction_to_ground_truth = results["prediction_to_ground_truth"]
    ground_truth_to_prediction = results["ground_truth_to_prediction"]
    actual_classes = results["ground_truth_class_ids"]

    for ground_truth_index in np.flatnonzero(ground_truth_to_prediction < 0):
        box = tuple(ground_truth_boxes[ground_truth_index])
        draw.rectangle(box, outline="red", width=4)

    for prediction_index, box_values in enumerate(predicted_boxes):
        ground_truth_index = prediction_to_ground_truth[prediction_index]
        if ground_truth_index < 0:
            color = "deepskyblue"
            prefix = "extra"
        elif predicted_classes[prediction_index] == actual_classes[ground_truth_index]:
            color = "limegreen"
            prefix = "goed"
        else:
            color = "orange"
            prefix = f"{symbols[actual_classes[ground_truth_index]]}→"
        box = tuple(box_values)
        draw.rectangle(box, outline=color, width=4)
        predicted_symbol = symbols[predicted_classes[prediction_index]]
        draw.text((box[0] + 3, max(0, box[1] - 14)), f"{prefix} {predicted_symbol}", fill=color)
    return annotated


def pipeline_error_rows(results: dict, symbols: list[str]) -> list[dict]:
    rows = []
    actual_classes = results["ground_truth_class_ids"]
    predicted_classes = results["predicted_class_ids"]
    confidences = results["predicted_confidences"]
    prediction_to_ground_truth = results["prediction_to_ground_truth"]
    ground_truth_to_prediction = results["ground_truth_to_prediction"]
    matched_ious = results["matched_ious"]

    for ground_truth_index in np.flatnonzero(ground_truth_to_prediction < 0):
        rows.append(
            {
                "Uitkomst": "Gemist",
                "Werkelijk": symbols[actual_classes[ground_truth_index]],
                "Voorspeld": "—",
                "Detector confidence": None,
                "IoU": None,
            }
        )
    for prediction_index, ground_truth_index in enumerate(prediction_to_ground_truth):
        if ground_truth_index < 0:
            outcome = "Extra detectie"
            actual = "—"
        elif predicted_classes[prediction_index] != actual_classes[ground_truth_index]:
            outcome = "Verkeerd geclassificeerd"
            actual = symbols[actual_classes[ground_truth_index]]
        else:
            continue
        rows.append(
            {
                "Uitkomst": outcome,
                "Werkelijk": actual,
                "Voorspeld": symbols[predicted_classes[prediction_index]],
                "Detector confidence": float(confidences[prediction_index]),
                "IoU": (
                    float(matched_ious[prediction_index])
                    if ground_truth_index >= 0
                    else None
                ),
            }
        )
    return rows


def project_images(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return [
        path
        for path in sorted(directory.rglob("*"))
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    ]


def symbol_for(folder: str, symbols: list[str]) -> str:
    return symbols[int(folder.removeprefix("class_"))]


def load_rgb_image(path: Path) -> Image.Image:
    with Image.open(path) as source_image:
        return source_image.convert("RGB")


def preprocess_dataset_image(image: Image.Image, mode: str) -> Image.Image:
    if mode == PREPROCESSING_OPTIONS[1]:
        return ImageOps.autocontrast(ImageOps.grayscale(image), cutoff=1)
    return image


def export_preprocessed_dataset(directory: Path, mode: str) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for split in ("train", "val"):
            for path in project_images(directory / split):
                with Image.open(path) as source:
                    image = preprocess_dataset_image(source, mode)
                    encoded = BytesIO()
                    image.save(encoded, format=source.format)
                archive.writestr(path.relative_to(directory).as_posix(), encoded.getvalue())
    return output.getvalue()


def render_dataset_preprocessing(directory: Path) -> None:
    st.subheader("Dataset muteren")
    mode = st.selectbox("Beeldbewerking", PREPROCESSING_OPTIONS, key="dataset_preprocessing")
    split = st.radio(
        "Datasetdeel voor voorbeeld",
        ("train", "val"),
        format_func={"train": "Training", "val": "Validatie"}.__getitem__,
        horizontal=True,
    )
    split_directory = directory / split
    paths = project_images(split_directory)
    if paths:
        path = st.selectbox(
            "Voorbeeldafbeelding", paths, format_func=lambda item: str(item.relative_to(split_directory))
        )
        original = load_rgb_image(path)
        left, right = st.columns(2)
        left.image(original, caption="Origineel", width=240)
        right.image(preprocess_dataset_image(original, mode), caption=mode, width=240)
    else:
        st.info("Geen afbeeldingen in dit datasetdeel.")

    if mode != PREPROCESSING_OPTIONS[0] and st.button("Maak een bewerkte datasetkopie"):
        try:
            with st.spinner("Training- en validatiebeelden bewerken…"):
                archive = export_preprocessed_dataset(directory, mode)
        except OSError as error:
            st.error(f"Datasetkopie kon niet worden gemaakt: {error}")
        else:
            st.download_button(
                "Download datasetkopie", archive, "classifier-autocontrast.zip", "application/zip"
            )


def image_contrast(image: Image.Image | np.ndarray) -> tuple[np.ndarray, float]:
    pixels = np.asarray(image, dtype=np.float32)
    grayscale = pixels @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    border = np.concatenate(
        (grayscale[0, :], grayscale[-1, :], grayscale[:, 0], grayscale[:, -1])
    )
    background = float(np.median(border))
    return np.abs(grayscale - background) / 255.0, background


def resize_comparison(
    first_image: Image.Image,
    second_image: Image.Image,
    resize_filter: Image.Resampling | None,
    difference_strength: float,
) -> dict:
    if resize_filter is None:
        first_pixels = classifier_input(first_image, IMAGE_SIZE)
        second_pixels = classifier_input(second_image, IMAGE_SIZE)
    else:
        first_pixels = np.asarray(first_image.resize(IMAGE_SIZE, resample=resize_filter), dtype=np.float32)
        second_pixels = np.asarray(second_image.resize(IMAGE_SIZE, resample=resize_filter), dtype=np.float32)
    # Quantize only for display, never before inference or numerical comparison.
    resized_first = Image.fromarray(np.clip(np.rint(first_pixels), 0, 255).astype(np.uint8))
    resized_second = Image.fromarray(np.clip(np.rint(second_pixels), 0, 255).astype(np.uint8))
    absolute_difference = np.abs(first_pixels - second_pixels)

    first_contrast, first_background = image_contrast(first_pixels)
    second_contrast, second_background = image_contrast(second_pixels)
    contrast_difference = np.abs(first_contrast - second_contrast)
    difference_image = Image.fromarray(
        np.uint8(np.clip(contrast_difference * difference_strength * 255.0, 0, 255))
    )

    overlay = np.zeros((*IMAGE_SIZE[::-1], 3), dtype=np.float32)
    overlay[..., 0] = first_contrast
    overlay[..., 1] = second_contrast
    overlay[..., 2] = second_contrast
    overlay_image = Image.fromarray(np.uint8(np.clip(overlay * 255.0, 0, 255)))

    first_mask = first_contrast > 0.125
    second_mask = second_contrast > 0.125
    intersection = int(np.logical_and(first_mask, second_mask).sum())
    union = int(np.logical_or(first_mask, second_mask).sum())
    denominator = float(np.linalg.norm(first_contrast) * np.linalg.norm(second_contrast))
    cosine_similarity = (
        float(np.sum(first_contrast * second_contrast) / denominator)
        if denominator
        else 0.0
    )

    return {
        "resized_first": resized_first,
        "resized_second": resized_second,
        "first_pixels": first_pixels,
        "second_pixels": second_pixels,
        "difference_image": difference_image,
        "overlay_image": overlay_image,
        "mean_absolute_difference": float(absolute_difference.mean() / 255.0),
        "contrast_cosine_similarity": cosine_similarity,
        "foreground_iou": float(intersection / union) if union else 0.0,
        "first_foreground_fraction": float(first_mask.mean()),
        "second_foreground_fraction": float(second_mask.mean()),
        "first_background": first_background,
        "second_background": second_background,
    }


def confusion_figure(matrix: np.ndarray, labels: list[str], normalized: bool) -> plt.Figure:
    values = matrix.astype(np.float64)
    if normalized:
        totals = values.sum(axis=1, keepdims=True)
        values = np.divide(values, totals, out=np.zeros_like(values), where=totals > 0)

    figure, axis = plt.subplots(figsize=(9, 8))
    image = axis.imshow(values, cmap="Blues", vmin=0, vmax=1 if normalized else None)
    figure.colorbar(image, ax=axis, fraction=0.046, pad=0.04)
    axis.set(
        xlabel="Voorspelde klasse",
        ylabel="Werkelijke klasse",
        xticks=range(len(labels)),
        yticks=range(len(labels)),
        xticklabels=labels,
        yticklabels=labels,
    )
    axis.tick_params(axis="x", rotation=45)
    threshold = values.max() / 2 if values.size else 0
    for row in range(values.shape[0]):
        for column in range(values.shape[1]):
            text = f"{values[row, column]:.0%}" if normalized else str(matrix[row, column])
            axis.text(column, row, text, ha="center", va="center", fontsize=7,
                      color="white" if values[row, column] > threshold else "black")
    figure.tight_layout()
    return figure


def class_counts(directory: Path, class_names: list[str]) -> np.ndarray:
    return np.array(
        [len(project_images(directory / class_name)) for class_name in class_names],
        dtype=np.int32,
    )


def dataset_balance_figure(counts: np.ndarray, labels: list[str], title: str) -> plt.Figure:
    figure, axis = plt.subplots(figsize=(7, 4.5))
    wedges, _, _ = axis.pie(
        counts,
        autopct="%1.1f%%",
        pctdistance=0.78,
        startangle=90,
        textprops={"fontsize": 8},
    )
    axis.legend(
        wedges,
        [f"{label}: {count}" for label, count in zip(labels, counts)],
        title="Klasse: aantal",
        loc="center left",
        bbox_to_anchor=(1, 0.5),
    )
    axis.set_title(title)
    axis.axis("equal")
    figure.tight_layout()
    return figure


def latest_learning_curve_results() -> Path | None:
    results = sorted(
        LEARNING_CURVE_DIR.glob("*/results.csv"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return results[0] if results else None


def read_learning_curve(results_path: Path) -> list[dict]:
    with results_path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    numeric_fields = {
        "fraction": float,
        "seed": int,
        "training_images": int,
        "validation_images": int,
        "best_epoch": int,
        "epochs_run": int,
        "validation_loss": float,
        "accuracy": float,
        "balanced_accuracy": float,
        "macro_precision": float,
        "macro_f1": float,
    }
    for row in rows:
        for field, conversion in numeric_fields.items():
            row[field] = conversion(row[field])
    return rows


def learning_curve_figure(rows: list[dict], metric: str, label: str) -> plt.Figure:
    grouped: dict[int, list[float]] = {}
    for row in rows:
        grouped.setdefault(row["training_images"], []).append(row[metric])

    training_sizes = sorted(grouped)
    means = [float(np.mean(grouped[size])) for size in training_sizes]
    deviations = [
        float(np.std(grouped[size], ddof=1)) if len(grouped[size]) > 1 else 0.0
        for size in training_sizes
    ]
    figure, axis = plt.subplots(figsize=(7, 4.5))
    axis.errorbar(
        training_sizes,
        means,
        yerr=deviations,
        color="tab:blue",
        marker="o",
        capsize=5,
        linewidth=2,
        label="Gemiddelde ± standaardafwijking",
        zorder=3,
    )
    axis.set(
        title=f"Learning curve — {label}",
        xlabel="Aantal trainingsafbeeldingen",
        ylabel=label,
    )
    if metric != "validation_loss":
        axis.set_ylim(0, 1)
    axis.grid(alpha=0.25)
    axis.legend()
    figure.tight_layout()
    return figure


def learning_curve_summary(rows: list[dict]) -> list[dict]:
    grouped: dict[int, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["training_images"], []).append(row)

    summary = []
    for training_images in sorted(grouped):
        group = grouped[training_images]
        accuracies = [row["accuracy"] for row in group]
        summary.append(
            {
                "Trainingsdeel": group[0]["fraction"],
                "Trainingsbeelden": training_images,
                "Aantal runs": len(group),
                "Gemiddelde accuracy": float(np.mean(accuracies)),
                "Spreiding accuracy": (
                    float(np.std(accuracies, ddof=1)) if len(accuracies) > 1 else 0.0
                ),
                "Gemiddelde balanced accuracy": float(
                    np.mean([row["balanced_accuracy"] for row in group])
                ),
                "Gemiddelde macro-F1": float(
                    np.mean([row["macro_f1"] for row in group])
                ),
            }
        )
    return summary


def main() -> None:
    st.set_page_config(page_title="Classifierprestaties", page_icon="📊", layout="wide")
    st.title("Performance of the symbol classifier")
    pending_dataset = st.session_state.pop("pending_imported_dataset", None)
    if pending_dataset:
        for key in ("evaluation_dataset", "browsing_dataset_version", "training_dataset_version"):
            st.session_state[key] = pending_dataset
    imported_message = st.session_state.pop("dataset_imported_message", None)
    if imported_message:
        st.success(imported_message)
    dataset_message = st.session_state.pop("dataset_deleted_message", None)
    if dataset_message:
        st.success(dataset_message)
    renamed_message = st.session_state.pop("dataset_renamed_message", None)
    if renamed_message:
        st.success(renamed_message)
    datasets = available_training_datasets()
    if not datasets:
        st.info("Voeg je eerste dataset toe.")
        render_dataset_import()
        st.stop()
    if st.session_state.get("evaluation_dataset") not in (None, *datasets):
        st.session_state.pop("evaluation_dataset")
    evaluation_dataset_version = st.selectbox(
        "Dataset voor evaluatie",
        tuple(datasets),
        format_func=dataset_version_label,
        key="evaluation_dataset",
    )
    data_dir = datasets[evaluation_dataset_version]
    class_file = data_dir.parent / "classes.txt"
    pipeline_data_dir = data_dir.parent
    project_image_dirs = {
        "Uitgesneden symbolen": Path("ml_data/clipped_images"),
        "Validatieset": data_dir / "val",
        "Trainingsset": data_dir / "train",
        "Bronafbeeldingen": pipeline_data_dir / "images",
    }
    st.caption(f"Evaluatie op {data_dir / 'val'}")

    trained_models = available_trained_models()
    if st.session_state.get("evaluation_model") not in (None, *trained_models):
        st.session_state.pop("evaluation_model")
    deleted_message = st.session_state.pop("model_deleted_message", None)
    if deleted_message:
        st.success(deleted_message)
    stopped_message = st.session_state.pop("training_stopped_message", None)
    if stopped_message:
        st.warning(stopped_message)
    symbols = class_file.read_text(encoding="utf-8").splitlines()
    class_names = sorted(path.name for path in (data_dir / "val").iterdir() if path.is_dir())
    display_labels = [symbol_for(folder, symbols) for folder in class_names]
    if trained_models:
        selected_model_key = st.selectbox(
            "Model voor resultaten en inference",
            tuple(trained_models),
            format_func=lambda key: trained_models[key]["label"],
            key="evaluation_model",
        )
        selected_model = trained_models[selected_model_key]
        selected_model_path = selected_model["path"]
        st.caption(
            f"Geselecteerd: {selected_model['label']} — bestand: {selected_model_path}"
        )
        selected_metadata = selected_model.get("metadata", {})
        if selected_metadata:
            st.caption(
                f"Getraind op: {recorded_dataset_label(selected_metadata.get('dataset_version', 'niet vastgelegd'))} · "
                f"Evaluatie op: {dataset_version_label(evaluation_dataset_version)}."
            )
            st.caption(
                f"Seed {selected_metadata.get('seed', '?')} · "
                f"maximaal {selected_metadata.get('epochs', '?')} epochs · "
                f"learning rate {selected_metadata.get('learning_rate', '?')} · "
                f"{selected_metadata.get('parameters', '?')} parameters"
            )

        validation_results = evaluate_model(
            str(selected_model_path),
            str(data_dir),
            "val",
            selected_model_path.stat().st_mtime_ns,
            dataset_signature(data_dir / "val"),
        )
        training_results = evaluate_model(
            str(selected_model_path),
            str(data_dir),
            "train",
            selected_model_path.stat().st_mtime_ns,
            dataset_signature(data_dir / "train"),
        )
        display_labels = [symbol_for(folder, symbols) for folder in validation_results["class_names"]]

        columns = st.columns(5)
        columns[0].metric("Accuracy", f"{validation_results['accuracy']:.1%}")
        columns[1].metric("Balanced accuracy", f"{validation_results['balanced_accuracy']:.1%}")
        columns[2].metric("Macro-F1", f"{validation_results['macro_f1']:.1%}")
        columns[3].metric("Macro-precision", f"{validation_results['macro_precision']:.1%}")
        columns[4].metric("Loss", f"{validation_results['loss']:.3f}")

    else:
        st.info("Er is nog geen getraind model. Start je eerste training in de tab Model trainen.")

    (
        performance_tab,
        confusion_tab,
        errors_tab,
        inference_tab,
        pipeline_tab,
        dataset_tab,
        resize_comparison_tab,
        robustness_tab,
        model_training_tab,
        model_catalog_tab,
        learning_curve_tab,
    ) = st.tabs(
        [
            "Per klasse",
            "Confusion matrix",
            "Fouten",
            "Inference",
            "End-to-end",
            "Dataset",
            "Resize vergelijking",
            "Rotatie & perspectief",
            "Model trainen",
            "Modellen en modelmutaties",
            "Training runs",
        ]
    )

    if trained_models:
        with performance_tab:
            rows = []
            for index, folder in enumerate(validation_results["class_names"]):
                rows.append({
                    "Klasse": folder,
                    "Symbool": display_labels[index],
                    "Voorbeelden": int(validation_results["support"][index]),
                    "Precision": float(validation_results["precision"][index]),
                    "Recall": float(validation_results["recall"][index]),
                    "F1": float(validation_results["f1"][index]),
                })
            st.dataframe(
                rows,
                hide_index=True,
                width="stretch",
                column_config={
                    "Precision": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                    "Recall": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                    "F1": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                },
            )
            figure, axis = plt.subplots(figsize=(11, 4))
            axis.bar(display_labels, validation_results["f1"])
            axis.set(title="F1 per klasse", xlabel="Symbool", ylabel="F1", ylim=(0, 1))
            st.pyplot(figure)

        with confusion_tab:
            selected_split = st.radio(
                "Gegevens",
                ("Validatie", "Training"),
                horizontal=True,
                help="Training laat zien wat het model op geleerde voorbeelden doet; validatie is de relevantere controle.",
            )
            normalized = st.toggle("Normaliseer per werkelijke klasse", value=True)
            matrix_results = validation_results if selected_split == "Validatie" else training_results
            st.metric(f"Accuracy op {selected_split.lower()}", f"{matrix_results['accuracy']:.1%}")
            st.pyplot(confusion_figure(matrix_results["confusion"], display_labels, normalized))

        with errors_tab:
            errors = np.flatnonzero(validation_results["actual"] != validation_results["predicted"])
            st.write(
                f"{len(errors)} van de {len(validation_results['actual'])} "
                "validatiebeelden zijn verkeerd geclassificeerd."
            )
            filter_columns = st.columns(2)
            actual_filter = filter_columns[0].selectbox(
                "Werkelijke klasse",
                [None, *range(len(display_labels))],
                format_func=lambda index: "Alle klassen" if index is None else display_labels[index],
                key="error_actual_class",
                help="Toon fouten bij beelden die werkelijk tot deze klasse behoren.",
            )
            predicted_filter = filter_columns[1].selectbox(
                "Voorspelde klasse",
                [None, *range(len(display_labels))],
                format_func=lambda index: "Alle klassen" if index is None else display_labels[index],
                key="error_predicted_class",
                help="Toon fouten waarbij het model deze klasse heeft voorspeld.",
            )
            filtered_errors = errors
            if actual_filter is not None:
                filtered_errors = filtered_errors[validation_results["actual"][filtered_errors] == actual_filter]
            if predicted_filter is not None:
                filtered_errors = filtered_errors[validation_results["predicted"][filtered_errors] == predicted_filter]
            st.caption(f"{len(filtered_errors)} foutvoorbeelden binnen de gekozen filters.")
            if len(filtered_errors):
                selected = st.selectbox(
                    "Foutvoorbeeld",
                    filtered_errors.tolist(),
                    format_func=lambda index: (
                        f"{Path(validation_results['file_paths'][index]).name}: "
                        f"{display_labels[validation_results['actual'][index]]} → "
                        f"{display_labels[validation_results['predicted'][index]]}"
                    ),
                )
                predicted_index = validation_results["predicted"][selected]
                st.image(validation_results["file_paths"][selected], width=240)
                st.write({
                    "Werkelijk": display_labels[validation_results["actual"][selected]],
                    "Voorspeld": display_labels[predicted_index],
                    "Zekerheid": f"{validation_results['probabilities'][selected, predicted_index]:.1%}",
                })
            else:
                st.info("Geen foutvoorbeelden voor deze combinatie van klassen.")

        with inference_tab:
            st.write(f"Test {selected_model['label']} met een uitgesneden symbool.")
            source = st.radio("Afbeeldingsbron", ("Projectbestand", "Uploaden"), horizontal=True)
            selected_image = None

            if source == "Projectbestand":
                directory_label = st.selectbox("Projectmap", tuple(project_image_dirs))
                directory = project_image_dirs[directory_label]
                available_images = project_images(directory)
                if available_images:
                    selected_image = st.selectbox(
                        "Afbeelding",
                        available_images,
                        format_func=lambda path: str(path.relative_to(directory)),
                    )
                else:
                    st.warning(f"Geen afbeeldingen gevonden in {directory}.")
            else:
                selected_image = st.file_uploader(
                    "Afbeelding", type=tuple(extension.removeprefix(".") for extension in IMAGE_EXTENSIONS)
                )

            preprocessing = st.selectbox(
                "Beeldbewerking", PREPROCESSING_OPTIONS, key="inference_preprocessing"
            )
            if selected_image is not None:
                with Image.open(selected_image) as source_image:
                    image = source_image.convert("RGB")
                image = preprocess_dataset_image(image, preprocessing)
                array = classifier_input(image, IMAGE_SIZE)[None, ...]
                model = load_inference_model(
                    str(selected_model_path), selected_model_path.stat().st_mtime_ns
                )
                probabilities = model.predict(array, verbose=0)[0]
                top_indices = np.argsort(probabilities)[::-1][:5]
                st.image(image, width=280)
                st.success(
                    f"Voorspelling: {display_labels[top_indices[0]]} "
                    f"({probabilities[top_indices[0]]:.1%} zekerheid)"
                )
                st.dataframe(
                    [
                        {
                            "Klasse": validation_results["class_names"][index],
                            "Symbool": display_labels[index],
                            "Zekerheid": float(probabilities[index]),
                        }
                        for index in top_indices
                    ],
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Zekerheid": st.column_config.ProgressColumn(
                            format="percent", min_value=0, max_value=1
                        )
                    },
                )

        with pipeline_tab:
            st.subheader("Detector → classifier evaluatie")
            st.write(
                "Meet eerst of YOLO ieder symbool vindt en daarna of de geselecteerde "
                "classifier de gevonden crop correct herkent. Voorspellingen worden "
                "één-op-één aan annotaties gekoppeld met intersection-over-union (IoU)."
            )
            detector_models = available_detector_models()
            pipeline_images_dir = pipeline_data_dir / "images"
            pipeline_labels_dir = pipeline_data_dir / "labels"
            pipeline_images = [
                image_path
                for image_path in project_images(pipeline_images_dir)
                if (pipeline_labels_dir / f"{image_path.stem}.txt").is_file()
            ]
            if not detector_models:
                st.warning("Geen detectorcheckpoint gevonden onder runs/detect/*/weights/best.pt.")
            elif not pipeline_images:
                st.warning("Geen bronafbeelding met YOLO-labelbestand gevonden.")
            else:
                with st.form("pipeline_evaluation_form"):
                    pipeline_controls = st.columns(5)
                    detector_name = pipeline_controls[0].selectbox(
                        "Detectorrun", tuple(detector_models)
                    )
                    pipeline_image = pipeline_controls[1].selectbox(
                        "Bronpagina", pipeline_images, format_func=lambda path: path.name
                    )
                    confidence_threshold = pipeline_controls[2].slider(
                        "Detector confidence", 0.01, 0.95, 0.25, 0.01
                    )
                    iou_threshold = pipeline_controls[3].slider(
                        "Match-IoU", 0.10, 0.90, 0.50, 0.05
                    )
                    detector_image_size = pipeline_controls[4].selectbox(
                        "YOLO-resolutie", (640, 960, 1280), index=1
                    )
                    run_pipeline = st.form_submit_button(
                        "Voer end-to-end evaluatie uit", type="primary"
                    )

                st.caption(
                    f"Classifier: {selected_model['model_name']} / {selected_model['run_id']} · "
                    f"detector: {detector_name}. Deze bronpagina's leveren ook de "
                    "classifier-uitsneden; dit is geen onafhankelijke generalisatietest."
                )
                if run_pipeline:
                    detector_path = detector_models[detector_name]
                    label_path = (
                        pipeline_labels_dir / f"{pipeline_image.stem}.txt"
                    )
                    pipeline_results = evaluate_pipeline(
                        str(detector_path),
                        str(selected_model_path),
                        str(pipeline_image),
                        str(label_path),
                        tuple(validation_results["class_names"]),
                        float(confidence_threshold),
                        float(iou_threshold),
                        int(detector_image_size),
                        detector_path.stat().st_mtime_ns,
                        selected_model_path.stat().st_mtime_ns,
                        pipeline_image.stat().st_mtime_ns,
                        label_path.stat().st_mtime_ns,
                    )
                    pipeline_metrics_result = pipeline_results["metrics"]
                    metric_columns = st.columns(6)
                    metric_columns[0].metric(
                        "Detectie precision",
                        f"{pipeline_metrics_result['detection_precision']:.1%}",
                    )
                    metric_columns[1].metric(
                        "Detectie recall", f"{pipeline_metrics_result['detection_recall']:.1%}"
                    )
                    metric_columns[2].metric(
                        "Classificatie op matches",
                        f"{pipeline_metrics_result['classification_accuracy_on_matches']:.1%}",
                    )
                    metric_columns[3].metric(
                        "End-to-end precision",
                        f"{pipeline_metrics_result['end_to_end_precision']:.1%}",
                    )
                    metric_columns[4].metric(
                        "End-to-end recall",
                        f"{pipeline_metrics_result['end_to_end_recall']:.1%}",
                    )
                    metric_columns[5].metric(
                        "End-to-end F1", f"{pipeline_metrics_result['end_to_end_f1']:.1%}"
                    )

                    outcome_columns = st.columns(4)
                    outcome_columns[0].metric("Correct", pipeline_metrics_result["correct"])
                    outcome_columns[1].metric(
                        "Verkeerd geclassificeerd", pipeline_metrics_result["misclassified"]
                    )
                    outcome_columns[2].metric("Gemist", pipeline_metrics_result["missed"])
                    outcome_columns[3].metric(
                        "Extra detecties", pipeline_metrics_result["false_positives"]
                    )

                    annotated_image = pipeline_annotation(
                        load_rgb_image(pipeline_image), pipeline_results, symbols
                    )
                    st.image(
                        annotated_image,
                        caption=(
                            "Groen: volledig correct · oranje: verkeerde klasse · "
                            "rood: gemiste annotatie · blauw: extra detectie"
                        ),
                        width="stretch",
                    )

                    actual_classes = pipeline_results["ground_truth_class_ids"]
                    predicted_classes = pipeline_results["predicted_class_ids"]
                    ground_truth_to_prediction = pipeline_results[
                        "ground_truth_to_prediction"
                    ]
                    per_class_rows = []
                    for class_id, symbol in enumerate(symbols):
                        ground_truth_indices = np.flatnonzero(actual_classes == class_id)
                        detected_indices = [
                            index
                            for index in ground_truth_indices
                            if ground_truth_to_prediction[index] >= 0
                        ]
                        correct = sum(
                            predicted_classes[ground_truth_to_prediction[index]] == class_id
                            for index in detected_indices
                        )
                        support = len(ground_truth_indices)
                        per_class_rows.append(
                            {
                                "Symbool": symbol,
                                "Werkelijk": support,
                                "Gedetecteerd": len(detected_indices),
                                "Correct end-to-end": int(correct),
                                "Detectie recall": (
                                    len(detected_indices) / support if support else 0.0
                                ),
                                "End-to-end recall": correct / support if support else 0.0,
                            }
                        )
                    st.subheader("Resultaat per klasse")
                    st.dataframe(
                        per_class_rows,
                        hide_index=True,
                        width="stretch",
                        column_config={
                            "Detectie recall": st.column_config.ProgressColumn(
                                format="percent", min_value=0, max_value=1
                            ),
                            "End-to-end recall": st.column_config.ProgressColumn(
                                format="percent", min_value=0, max_value=1
                            ),
                        },
                    )
                    error_rows = pipeline_error_rows(pipeline_results, symbols)
                    st.subheader("Foutuitsplitsing")
                    if error_rows:
                        st.dataframe(
                            error_rows,
                            hide_index=True,
                            width="stretch",
                            column_config={
                                "Detector confidence": st.column_config.NumberColumn(
                                    format="percent"
                                ),
                                "IoU": st.column_config.NumberColumn(format="%.3f"),
                            },
                        )
                    else:
                        st.success("Geen end-to-end fouten bij deze instellingen.")

    else:
        for tab in (performance_tab, confusion_tab, errors_tab, inference_tab, pipeline_tab):
            with tab:
                st.info("Train eerst een model via Model trainen om deze resultaten te bekijken.")

    with robustness_tab:
        render_robustness(
            selected_model if trained_models else None, class_names, symbols,
            available_detector_models(), load_inference_model, load_detector_model,
            data_dir,
        )

    with dataset_tab:
        render_dataset_import()
        st.divider()
        browsing_datasets = available_training_datasets()
        if st.session_state.get("browsing_dataset_version") not in (None, *browsing_datasets):
            st.session_state.pop("browsing_dataset_version")
        browsing_dataset_version = st.selectbox(
            "Dataset bekijken",
            tuple(browsing_datasets),
            format_func=dataset_version_label,
            key="browsing_dataset_version",
        )
        browsing_data_dir = browsing_datasets[browsing_dataset_version]
        naming_metadata = read_json(browsing_data_dir.parent / "dataset_version.json")
        with st.form(f"name_dataset_{browsing_dataset_version}"):
            dataset_name = st.text_input(
                "Datasetnaam",
                value=naming_metadata.get("display_name", ""),
                max_chars=120,
                help="Deze naam verschijnt naast de datum in de datasetkeuzelijsten. Leeg laten toont alleen de datum.",
                key=f"dataset_display_name_{browsing_dataset_version}",
            )
            save_dataset_name = st.form_submit_button("Datasetnaam opslaan")
        if save_dataset_name:
            try:
                set_dataset_display_name(browsing_dataset_version, dataset_name)
            except (OSError, ValueError) as error:
                st.error(str(error))
            else:
                st.session_state["dataset_renamed_message"] = "Datasetnaam opgeslagen."
                st.rerun()
        render_dataset_transformation(browsing_datasets, browsing_dataset_version)
        browsing_details = dataset_details(browsing_data_dir)
        browsing_class_names = sorted(browsing_details["counts"]["train"])
        browsing_labels = [symbol_for(folder, browsing_details["symbols"]) for folder in browsing_class_names]
        st.caption(f"Dataset: {browsing_data_dir}. Deze keuze staat los van de geselecteerde modelrun.")
        version_metadata = read_json(browsing_data_dir.parent / "dataset_version.json")
        if version_metadata.get("transforms"):
            st.caption("Transformaties: " + " → ".join(item["name"] for item in version_metadata["transforms"]))
            transform_info = version_metadata["transforms"][-1]
            processed_count = transform_info.get("processed_images", 0)
            changed_count = transform_info.get("images_changed", transform_info.get("images_with_mask", 0))
            st.info(f"Laatste transformatie: {changed_count} van {processed_count} classifierbeelden aangepast; {processed_count - changed_count} ongewijzigd. De bronpagina's onder images/ zijn onbewerkt.")
        if version_metadata.get("archive"):
            st.caption(
                f"Bronbestand: {version_metadata['archive']} · "
                f"Geïmporteerd: {version_metadata.get('imported_at', 'onbekend')}"
            )
        st.subheader("Klasseverdeling")
        st.write(f"Bekijk hoe de voorbeelden over de {len(browsing_class_names)} klassen zijn verdeeld.")
        train_counts = class_counts(browsing_data_dir / "train", browsing_class_names)
        validation_counts = class_counts(browsing_data_dir / "val", browsing_class_names)
        dataset_columns = st.columns(3)
        dataset_columns[0].metric("Trainingsbeelden", int(train_counts.sum()))
        dataset_columns[1].metric("Validatiebeelden", int(validation_counts.sum()))
        dataset_columns[2].metric("Totaal beelden", int(train_counts.sum() + validation_counts.sum()))
        total_counts = train_counts + validation_counts
        selected_dataset = st.radio(
            "Datasetdeel",
            ("Totaal", "Training", "Validatie"),
            horizontal=True,
        )
        counts_by_dataset = {
            "Totaal": total_counts,
            "Training": train_counts,
            "Validatie": validation_counts,
        }
        selected_counts = counts_by_dataset[selected_dataset]
        st.pyplot(
            dataset_balance_figure(
                selected_counts,
                browsing_labels,
                f"Klasseverdeling — {selected_dataset.lower()}",
            ),
            width="content",
        )
        selected_total = int(selected_counts.sum())
        st.dataframe(
            [
                {
                    "Klasse": folder,
                    "Symbool": browsing_labels[index],
                    "Aantal": int(selected_counts[index]),
                    "Percentage": (
                        float(selected_counts[index] / selected_total) if selected_total else 0.0
                    ),
                }
                for index, folder in enumerate(browsing_class_names)
            ],
            hide_index=True,
            width="stretch",
            column_config={
                "Percentage": st.column_config.ProgressColumn(
                    format="percent", min_value=0, max_value=1
                )
            },
        )

        render_dataset_preprocessing(browsing_data_dir)

        st.divider()
        st.subheader("Dataset verwijderen")
        st.caption("Verwijdert de geselecteerde dataset met bronbeelden, annotaties en uitsneden. Getrainde modellen blijven bewaard.")
        confirm_dataset_deletion = st.checkbox(
            f"Verwijder dataset {dataset_version_label(browsing_dataset_version)} definitief",
            key=f"confirm_delete_dataset_{browsing_dataset_version}",
        )
        if st.button("Verwijder deze dataset", type="primary", disabled=not confirm_dataset_deletion):
            try:
                delete_dataset_version(browsing_dataset_version)
            except (OSError, ValueError) as error:
                st.error(str(error))
            else:
                st.session_state["dataset_deleted_message"] = f"Dataset {dataset_version_label(browsing_dataset_version)} verwijderd."
                st.rerun()

        st.subheader("Alle datasets verwijderen")
        all_dataset_versions = dataset_versions_to_delete()
        st.caption(f"Verwijdert alle {len(all_dataset_versions)} gedateerde datasetversies met hun bronbeelden, labels en crops. Getrainde modellen blijven bewaard.")
        confirm_all_datasets = st.checkbox(
            "Ik wil alle datasetversies definitief verwijderen",
            key="confirm_delete_all_datasets",
        )
        if st.button("Verwijder alle datasets", type="primary", disabled=not confirm_all_datasets or not all_dataset_versions):
            try:
                removed_datasets = delete_all_dataset_versions()
            except (OSError, ValueError) as error:
                st.error(str(error))
            else:
                st.session_state["dataset_deleted_message"] = f"Alle {len(removed_datasets)} datasetversies verwijderd. Je kunt een nieuwe dataset importeren."
                st.rerun()

    with resize_comparison_tab:
        st.subheader("Twee datasetbeelden na resize vergelijken")
        st.write(
            "Vergelijk twee uitsneden vóór en na dezelfde resize die de classifier gebruikt. "
            "De modelstandaard gebruikt dezelfde TensorFlow-bilinearresize als training en evaluatie. "
            "Andere methodes zijn alleen vergelijkingsproeven."
        )
        comparison_controls = st.columns(3)
        comparison_split = comparison_controls[0].radio(
            "Datasetdeel",
            ("Training", "Validatie"),
            horizontal=True,
            key="resize_comparison_split",
        )
        if st.session_state.get("resize_comparison_filter") not in (None, *RESIZE_FILTERS):
            st.session_state.pop("resize_comparison_filter")
        resize_filter_label = comparison_controls[1].selectbox(
            "Resize-methode",
            tuple(RESIZE_FILTERS),
            key="resize_comparison_filter",
        )
        comparison_preprocessing = st.selectbox(
            "Beeldbewerking vóór resize", PREPROCESSING_OPTIONS, key="resize_preprocessing"
        )
        difference_strength = comparison_controls[2].slider(
            "Diff versterken",
            min_value=1.0,
            max_value=10.0,
            value=4.0,
            step=0.5,
        )
        comparison_directory = data_dir / (
            "train" if comparison_split == "Training" else "val"
        )
        error_images_by_class = {}
        prediction_image_labels = {}
        if trained_models:
            error_results = training_results if comparison_split == "Training" else validation_results
            for index in range(len(error_results["actual"])):
                folder = error_results["class_names"][error_results["actual"][index]]
                path = Path(error_results["file_paths"][index])
                if error_results["actual"][index] != error_results["predicted"][index]:
                    error_images_by_class.setdefault(folder, []).append(path)
                prediction_image_labels[path] = (
                    f"{path.name}: {display_labels[error_results['actual'][index]]} → "
                    f"{display_labels[error_results['predicted'][index]]}"
                )
            st.caption(
                f"{sum(len(paths) for paths in error_images_by_class.values())} fouten in {comparison_split.lower()} · "
                f"{selected_model['model_name']} / {selected_model['run_id']} · modelstandaardresize."
            )
        class_labels = {
            folder: f"{symbol_for(folder, symbols)} ({folder})"
            for folder in class_names
        }
        selection_columns = st.columns(2)
        selected_paths = {}
        for side, default_symbol, column in zip(("a", "b"), ("-", "*"), selection_columns):
            with column:
                only_errors = st.checkbox(
                    f"Alleen fout voorspelde beelden {side.upper()}",
                    key=f"resize_comparison_only_errors_{side}",
                    disabled=not trained_models,
                    help="Deze filter geldt alleen voor deze kolom. Uitgevinkt kun je ook goed voorspelde beelden kiezen.",
                ) and bool(trained_models)
                comparison_classes = [folder for folder in class_names if folder in error_images_by_class] if only_errors else class_names
                class_key = f"resize_comparison_class_{side}"
                image_key = f"resize_comparison_image_{side}"
                if st.session_state.get(class_key) not in (None, *comparison_classes):
                    st.session_state.pop(class_key)
                default_index = next((index for index, folder in enumerate(comparison_classes) if symbol_for(folder, symbols) == default_symbol), 0)
                selected_class = st.selectbox(
                    f"Klasse {side.upper()}", comparison_classes, index=default_index,
                    format_func=lambda folder: class_labels[folder], key=class_key,
                    disabled=not comparison_classes,
                )
                images = (
                    error_images_by_class.get(selected_class, []) if only_errors
                    else project_images(comparison_directory / selected_class) if selected_class is not None else []
                )
                if st.session_state.get(image_key) not in (None, *images):
                    st.session_state.pop(image_key)
                selected_paths[side] = st.selectbox(
                    f"Afbeelding {side.upper()}", images,
                    format_func=lambda path: prediction_image_labels.get(path, path.name),
                    key=image_key, disabled=not images,
                )
                if only_errors and not images:
                    st.info("Geen fouten in dit datasetdeel. Zet deze filter uit of kies een ander datasetdeel.")
        first_path, second_path = selected_paths["a"], selected_paths["b"]

        if first_path and second_path:
            first_image = load_rgb_image(first_path)
            second_image = load_rgb_image(second_path)
            original_columns = st.columns(2)
            original_columns[0].image(
                first_image,
                caption=f"A origineel — {first_image.width}×{first_image.height}",
                width=240,
            )
            original_columns[1].image(
                second_image,
                caption=f"B origineel — {second_image.width}×{second_image.height}",
                width=240,
            )
            comparison = resize_comparison(
                preprocess_dataset_image(first_image, comparison_preprocessing),
                preprocess_dataset_image(second_image, comparison_preprocessing),
                RESIZE_FILTERS[resize_filter_label],
                difference_strength,
            )
            resized_columns = st.columns(2)
            resized_columns[0].image(
                comparison["resized_first"], caption="A na resize — 128×128", width=256
            )
            resized_columns[1].image(
                comparison["resized_second"], caption="B na resize — 128×128", width=256
            )
            st.caption(
                f"Verhouding breedte/hoogte: A {first_image.width / first_image.height:.2f} → 1.00; "
                f"B {second_image.width / second_image.height:.2f} → 1.00. "
                "Deze resize rekt de beelden uit naar een vierkant; papierlijnen worden mee uitgerekt."
            )
            if st.checkbox("Toon ook resize met behoud van verhouding", key="resize_show_aspect_preserved"):
                aspect_columns = st.columns(2)
                for column, image, label in zip(aspect_columns, (first_image, second_image), ("A", "B")):
                    pixels = np.asarray(image.convert("RGB"))
                    border = np.concatenate((pixels[0], pixels[-1], pixels[:,0], pixels[:,-1]))
                    background = tuple(np.median(border, axis=0).astype(int).tolist())
                    padded = ImageOps.pad(image, IMAGE_SIZE, method=Image.Resampling.BILINEAR, color=background)
                    column.image(padded, caption=f"{label} verhouding behouden, aangevuld met papierkleur", width=256)
                st.caption("Dit is alleen een vormvergelijking. Het huidige model is getraind op uitgerekte beelden; een eerlijke test van deze alternatieve resize vraagt een nieuwe training.")
            if trained_models and st.button("Voorspel A en B na resize"):
                inference_model = load_inference_model(str(selected_model_path), selected_model_path.stat().st_mtime_ns)
                predictions = inference_model.predict(np.stack([comparison["first_pixels"], comparison["second_pixels"]]), verbose=0)
                prediction_columns = st.columns(2)
                for column, probabilities in zip(prediction_columns, predictions):
                    top = np.argsort(probabilities)[::-1][:3]
                    column.dataframe([
                        {"Symbool": display_labels[index], "Modelscore": float(probabilities[index])}
                        for index in top
                    ], hide_index=True)

            metric_columns = st.columns(4)
            metric_columns[0].metric(
                "Gemiddeld pixelverschil",
                f"{comparison['mean_absolute_difference']:.1%}",
            )
            metric_columns[1].metric(
                "Contrast-cosinus",
                f"{comparison['contrast_cosine_similarity']:.1%}",
                help="Hoger betekent dat de contrastpatronen op dezelfde posities meer op elkaar lijken.",
            )
            metric_columns[2].metric(
                "Voorgrond-overlap (IoU)",
                f"{comparison['foreground_iou']:.1%}",
            )
            metric_columns[3].metric(
                "Voorgrond A / B",
                (
                    f"{comparison['first_foreground_fraction']:.1%} / "
                    f"{comparison['second_foreground_fraction']:.1%}"
                ),
            )
            difference_columns = st.columns(2)
            difference_columns[0].image(
                comparison["difference_image"],
                caption="Contrastverschil — wit betekent meer verschil",
                width=320,
            )
            difference_columns[1].image(
                comparison["overlay_image"],
                caption="Overlay — A rood, B cyaan, overlap wit",
                width=320,
            )
            st.caption(
                f"Schaalfactor A: {IMAGE_SIZE[0] / first_image.width:.2f}× breed en "
                f"{IMAGE_SIZE[1] / first_image.height:.2f}× hoog. "
                f"Schaalfactor B: {IMAGE_SIZE[0] / second_image.width:.2f}× breed en "
                f"{IMAGE_SIZE[1] / second_image.height:.2f}× hoog."
            )

    with model_training_tab:
        st.subheader("Nieuw model trainen")
        st.write(
            "Iedere training krijgt een eigen runmap. Na voltooiing kun je het model "
            "bovenaan selecteren voor resultaten en inference."
        )
        training_datasets = available_training_datasets()
        if not training_datasets:
            st.warning("Geen complete trainingsdataset gevonden.")
            return
        training_dataset_version = st.selectbox(
            "Dataset voor training",
            tuple(training_datasets),
            format_func=dataset_version_label,
            key="training_dataset_version",
        )
        training_data_dir = training_datasets[training_dataset_version]
        training_dataset_details = dataset_details(training_data_dir)
        st.caption(
            f"{sum(training_dataset_details['counts']['train'].values())} training · "
            f"{sum(training_dataset_details['counts']['val'].values())} validatie · "
            f"{training_data_dir}"
        )
        st.caption("De datasetkeuze geldt voor deze training en de bijbehorende validatie tijdens training.")
        with st.form("model_training_form"):
            training_model_name = st.selectbox(
                "Modelfunctie",
                tuple(MODEL_BUILDERS),
                format_func=lambda name: MODEL_LABELS[name],
            )
            training_columns = st.columns(4)
            epochs = training_columns[0].number_input(
                "Max epochs", min_value=1, max_value=200, value=25, step=1
            )
            seed = training_columns[1].number_input(
                "Seed", min_value=0, max_value=2_147_483_647, value=42, step=1
            )
            batch_size = training_columns[2].number_input(
                "Batchgrootte", min_value=1, max_value=256, value=32, step=1
            )
            learning_rate = training_columns[3].number_input(
                "Learning rate",
                min_value=0.000001,
                max_value=0.1,
                value=0.001,
                step=0.0001,
                format="%.6f",
            )
            start_training = st.form_submit_button(
                "Start training", type="primary"
            )

        if start_training:
            run_dir, process_id = start_training_process(
                training_model_name,
                int(epochs),
                int(seed),
                int(batch_size),
                float(learning_rate),
                data_dir=training_data_dir,
                dataset_version=training_dataset_version,
            )
            st.success(
                f"Training gestart als proces {process_id}. Run: {run_dir}"
            )

        st.button("Status vernieuwen")
        statuses = model_training_statuses()
        if statuses:
            st.dataframe(
                training_status_rows(statuses),
                hide_index=True,
                width="stretch",
                column_config={
                    "Val accuracy": st.column_config.NumberColumn(format="percent"),
                    "Macro-F1": st.column_config.NumberColumn(format="percent"),
                },
            )
            latest_status_path, latest_status = statuses[0]
            maximum_epochs = max(1, int(latest_status.get("epochs", 1)))
            current_epoch = min(
                int(latest_status.get("current_epoch", 0)), maximum_epochs
            )
            progress_value = (
                1.0
                if latest_status.get("state") == "completed"
                else current_epoch / maximum_epochs
            )
            st.progress(
                progress_value,
                text=(
                    f"Laatste run: {latest_status.get('model_label', '?')} — "
                    f"{latest_status.get('state', 'unknown')} — "
                    f"epoch {current_epoch}/{maximum_epochs}"
                ),
            )
            log_path = (
                latest_status_path.parent.parent
                / f"{latest_status_path.parent.name}.log"
            )
            if log_path.is_file():
                try:
                    log_lines = log_path.read_text(
                        encoding="utf-8", errors="replace"
                    ).splitlines()
                    with st.expander("Laatste trainingslog"):
                        st.code("\n".join(log_lines[-30:]))
                except OSError:
                    st.caption("De trainingslog wordt momenteel bijgewerkt.")
        else:
            st.info("Er zijn nog geen modeltrainingen vanuit het dashboard gestart.")

        active_statuses = [
            (status_path, status)
            for status_path, status in statuses
            if status.get("state") in {"starting", "running"}
            and isinstance(status.get("process_id"), int)
        ]
        if active_statuses:
            st.divider()
            st.subheader("Actieve training stoppen")
            active_status_path = st.selectbox(
                "Actieve run",
                tuple(status_path for status_path, _ in active_statuses),
                format_func=lambda path: (
                    f"{read_json(path).get('model_label', '?')} — "
                    f"{read_json(path).get('run_id', path.parent.name)}"
                ),
                key="training_run_to_stop",
            )
            active_status = read_json(active_status_path)
            st.caption(
                "De training wordt direct beëindigd. Reeds geschreven checkpoints, "
                "trainingshistorie en logs blijven in de runmap staan."
            )
            confirm_stop = st.checkbox(
                f"Stop run {active_status.get('run_id', active_status_path.parent.name)}",
                key="confirm_training_stop",
            )
            if st.button(
                "Stop training",
                type="primary",
                disabled=not confirm_stop,
            ):
                stopped_status = stop_training_process(active_status_path)
                st.session_state["training_stopped_message"] = (
                    f"Training gestopt: {stopped_status.get('run_id', active_status_path.parent.name)}"
                )
                st.rerun()

        st.divider()
        st.subheader("Getrainde modelrun verwijderen")
        deletable_models = {
            key: model
            for key, model in trained_models.items()
            if key != "baseline"
        }
        if deletable_models:
            deletion_keys = st.multiselect(
                "Modelruns",
                tuple(deletable_models),
                format_func=lambda key: deletable_models[key]["label"],
                key="model_runs_to_delete",
            )
            st.caption(
                "Hiermee verwijder je de opgeslagen weights, metrics, historie en "
                "TensorBoard-data van de geselecteerde runs. De architectuurcode blijft bestaan."
            )
            confirm_deletion = st.checkbox(
                f"Verwijder {len(deletion_keys)} geselecteerde modelrun(s) definitief",
                disabled=not deletion_keys,
            )
            if st.button(
                "Verwijder geselecteerde modelruns",
                type="primary",
                disabled=not deletion_keys or not confirm_deletion,
            ):
                deleted_runs = delete_model_runs(
                    [deletable_models[key] for key in deletion_keys]
                )
                st.cache_data.clear()
                st.cache_resource.clear()
                st.session_state["model_deleted_message"] = (
                    f"{len(deleted_runs)} modelrun(s) verwijderd: "
                    + ", ".join(path.name for path in deleted_runs)
                )
                st.rerun()
        else:
            st.info(
                "Er zijn nog geen verwijderbare dashboardruns. "
                "De bestaande baseline blijft beschermd."
            )

    with model_catalog_tab:
        render_model_catalog()

    with learning_curve_tab:
        st.subheader("Trainingsdata tegenover validatieprestaties")
        results_path = latest_learning_curve_results()
        st.code(
            "python -m symbol_classifier.experiments.learning_curve",
            language="powershell",
        )
        if results_path:
            learning_rows = read_learning_curve(results_path)
            st.caption(
                f"Laatste experiment: {results_path.parent.name} — "
                f"{len(learning_rows)} voltooide runs"
            )
            metric_options = {
                "Accuracy": "accuracy",
                "Balanced accuracy": "balanced_accuracy",
                "Macro-F1": "macro_f1",
                "Macro-precision": "macro_precision",
                "Validatieloss": "validation_loss",
            }
            selected_metric_label = st.selectbox("Metric", tuple(metric_options))
            selected_metric = metric_options[selected_metric_label]
            st.pyplot(
                learning_curve_figure(
                    learning_rows,
                    selected_metric,
                    selected_metric_label,
                ),
                width="content",
            )
            st.dataframe(
                learning_curve_summary(learning_rows),
                hide_index=True,
                width="stretch",
                column_config={
                    "Trainingsdeel": st.column_config.NumberColumn(format="percent"),
                    "Gemiddelde accuracy": st.column_config.NumberColumn(format="percent"),
                    "Spreiding accuracy": st.column_config.NumberColumn(format="percent"),
                    "Gemiddelde balanced accuracy": st.column_config.NumberColumn(
                        format="percent"
                    ),
                    "Gemiddelde macro-F1": st.column_config.NumberColumn(format="percent"),
                },
            )
            st.caption(
                "De lijn toont het gemiddelde van de seeds per hoeveelheid data. "
                "De foutbalken tonen één standaardafwijking."
            )
        else:
            st.info(
                "Er zijn nog geen resultaten. Voer eerst het bovenstaande commando uit. "
                "Met --dry-run kun je de subsets controleren zonder modellen te trainen."
            )

    st.caption(
        "De train- en validatie-uitsneden komen uit dezelfde twee bronafbeeldingen. "
        "Deze cijfers zijn daardoor een interne controle en geen onafhankelijke test op nieuwe beelden."
    )


if __name__ == "__main__":
    main()
