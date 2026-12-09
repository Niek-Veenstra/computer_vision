"""Cached model evaluation, image diagnostics and plots used by dashboard views."""

import csv
from pathlib import Path

import keras
import matplotlib.pyplot as plt
import numpy as np
import streamlit as st
from keras.utils import image_dataset_from_directory
from PIL import Image, ImageDraw, ImageOps

from symbol_classifier.dashboard_config import (
    BATCH_SIZE,
    IMAGE_EXTENSIONS,
    IMAGE_SIZE,
    LEARNING_CURVE_DIR,
    PREPROCESSING_OPTIONS,
)
from symbol_classifier.end_to_end import (
    match_detections,
    pipeline_metrics,
    read_yolo_ground_truth,
)
from symbol_classifier.input_preprocessing import classifier_input


def dataset_signature(directory: Path) -> tuple[tuple[str, int], ...]:
    """Include crop paths and modification times in Streamlit's evaluation cache key."""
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
    """Evaluate one model/split, preserving file order for confusion and error views.

    The timestamps and dataset signature are cache inputs: replacing weights or
    changing crops must invalidate the result even when their paths stay equal.
    """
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
    precision = np.divide(
        true_positives,
        predicted_count,
        out=np.zeros(class_count),
        where=predicted_count > 0,
    )
    recall = np.divide(
        true_positives, actual_count, out=np.zeros(class_count), where=actual_count > 0
    )
    f1 = np.divide(
        2 * precision * recall,
        precision + recall,
        out=np.zeros(class_count),
        where=(precision + recall) > 0,
    )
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


@st.cache_data(show_spinner=False)
def model_output_class_count(model_path: str, model_timestamp: int) -> int:
    model = keras.models.load_model(model_path)
    output_shape = model.output_shape
    if isinstance(output_shape, list) or output_shape[-1] is None:
        raise ValueError(f"Model has no single fixed class output: {model_path}")
    return int(output_shape[-1])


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
        predicted_confidences = (
            detector_result.boxes.conf.cpu().numpy().astype(np.float32)
        )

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
        draw.text(
            (box[0] + 3, max(0, box[1] - 14)),
            f"{prefix} {predicted_symbol}",
            fill=color,
        )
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
    symbol = symbols[int(folder.removeprefix("class_"))]
    return "√" if symbol == "square_root" else symbol


def load_rgb_image(path: Path) -> Image.Image:
    with Image.open(path) as source_image:
        return source_image.convert("RGB")


def preprocess_dataset_image(image: Image.Image, mode: str) -> Image.Image:
    if mode == PREPROCESSING_OPTIONS[1]:
        return ImageOps.autocontrast(ImageOps.grayscale(image), cutoff=1)
    return image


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
        first_pixels = np.asarray(
            first_image.resize(IMAGE_SIZE, resample=resize_filter), dtype=np.float32
        )
        second_pixels = np.asarray(
            second_image.resize(IMAGE_SIZE, resample=resize_filter), dtype=np.float32
        )
    # Quantize only for display, never before inference or numerical comparison.
    resized_first = Image.fromarray(
        np.clip(np.rint(first_pixels), 0, 255).astype(np.uint8)
    )
    resized_second = Image.fromarray(
        np.clip(np.rint(second_pixels), 0, 255).astype(np.uint8)
    )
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
    denominator = float(
        np.linalg.norm(first_contrast) * np.linalg.norm(second_contrast)
    )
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


def confusion_figure(
    matrix: np.ndarray, labels: list[str], normalized: bool
) -> plt.Figure:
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
            text = (
                f"{values[row, column]:.0%}" if normalized else str(matrix[row, column])
            )
            axis.text(
                column,
                row,
                text,
                ha="center",
                va="center",
                fontsize=7,
                color="white" if values[row, column] > threshold else "black",
            )
    figure.tight_layout()
    return figure


def class_counts(directory: Path, class_names: list[str]) -> np.ndarray:
    return np.array(
        [len(project_images(directory / class_name)) for class_name in class_names],
        dtype=np.int32,
    )


def dataset_balance_figure(
    counts: np.ndarray, labels: list[str], title: str
) -> plt.Figure:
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
