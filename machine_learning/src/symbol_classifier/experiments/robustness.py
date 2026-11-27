"""Measure geometric robustness without training or changing source images."""

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from PIL import Image

from symbol_classifier.end_to_end import match_detections, read_yolo_ground_truth


EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Scenario:
    kind: str
    value: float

    @property
    def name(self):
        return "original" if self.kind == "original" else f"{self.kind}:{self.value:g}"


def scenarios(kinds=None):
    values = {
        "rotation": [-30, -20, -10, -5, 5, 10, 20, 30],
        "perspective_x": [-0.2, -0.1, 0.1, 0.2],
        "perspective_y": [-0.2, -0.1, 0.1, 0.2],
        "scale": [0.8, 1.2],
        "translate_x": [-0.1, 0.1],
        "translate_y": [-0.1, 0.1],
        "shear": [-10, -5, 5, 10],
    }
    selected = list(values) if kinds is None else kinds
    if not selected or any(kind not in values for kind in selected):
        raise ValueError("Select at least one known transformation")
    return [Scenario("original", 0)] + [Scenario(kind, value) for kind in selected for value in values[kind]]


def transform(image: Image.Image, scenario: Scenario):
    """Return RGB image and homography. Extend canvas to retain all source pixels.

    Perspective values are edge insets as a fraction of source width/height,
    NOT physical camera angles. Each scenario changes only one parameter.
    """
    image = image.convert("RGB")
    width, height = image.size
    matrix = np.eye(3, dtype=np.float64)
    kind, value = scenario.kind, scenario.value
    corners = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    if kind == "original" or value == 0 and kind != "scale" or kind == "scale" and value == 1:
        return image.copy(), matrix
    if kind == "rotation":
        matrix[:2] = cv2.getRotationMatrix2D((width / 2, height / 2), value, 1)
    elif kind in {"perspective_x", "perspective_y"}:
        if not abs(value) < .5:
            raise ValueError("Perspective must be between -0.5 and 0.5")
        destination = corners.copy()
        if kind == "perspective_x":
            edge = [0, 3] if value > 0 else [1, 2]
            destination[edge[0], 1] += abs(value) * height
            destination[edge[1], 1] -= abs(value) * height
        else:
            edge = [0, 1] if value > 0 else [3, 2]
            destination[edge[0], 0] += abs(value) * width
            destination[edge[1], 0] -= abs(value) * width
        matrix = cv2.getPerspectiveTransform(corners, destination)
    elif kind == "scale":
        if value <= 0:
            raise ValueError("Scale must be positive")
        matrix[:2, :2] *= value
        matrix[:2, 2] = [(1 - value) * width / 2, (1 - value) * height / 2]
    elif kind == "translate_x":
        matrix[0, 2] = value * width
    elif kind == "translate_y":
        matrix[1, 2] = value * height
    elif kind == "shear":
        matrix[0, 1] = np.tan(np.deg2rad(value))
        matrix[0, 2] = -matrix[0, 1] * height / 2
    else:
        raise ValueError(f"Unknown transform: {kind}")
    mapped = cv2.perspectiveTransform(corners[None], matrix)[0]
    low = np.floor(np.minimum(mapped.min(axis=0), [0, 0]))
    high = np.ceil(np.maximum(mapped.max(axis=0), [width, height]))
    offset = np.eye(3)
    offset[:2, 2] = -low
    matrix = offset @ matrix
    size = tuple(int(value) for value in high - low)
    pixels = cv2.warpPerspective(np.asarray(image), matrix, size,
                                 flags=cv2.INTER_LINEAR, borderValue=(240, 240, 240))
    return Image.fromarray(pixels), matrix


def transform_boxes(boxes, matrix):
    boxes = np.asarray(boxes, dtype=np.float32).reshape(-1, 4)
    if not len(boxes):
        return boxes.copy()
    points = np.stack([boxes[:, [0, 1]], boxes[:, [2, 1]], boxes[:, [2, 3]], boxes[:, [0, 3]]], axis=1)
    transformed = cv2.perspectiveTransform(points.reshape(1, -1, 2), matrix).reshape(-1, 4, 2)
    return np.column_stack([transformed.min(axis=1), transformed.max(axis=1)])


def classification_metrics(actual, predicted, class_count):
    confusion = np.zeros((class_count, class_count), dtype=np.int64)
    np.add.at(confusion, (actual, predicted), 1)
    support = confusion.sum(axis=1)
    positives = confusion.sum(axis=0)
    tp = confusion.diagonal()
    precision = np.divide(tp, positives, out=np.zeros(class_count), where=positives > 0)
    recall = np.divide(tp, support, out=np.zeros(class_count), where=support > 0)
    f1 = np.divide(2 * precision * recall, precision + recall, out=np.zeros(class_count), where=precision + recall > 0)
    present = support > 0
    return {
        "accuracy": float(tp.sum() / max(1, support.sum())),
        "balanced_accuracy": float(recall[present].mean()) if present.any() else 0.,
        "macro_f1": float(f1[present].mean()) if present.any() else 0.,
        "confusion": confusion.tolist(),
        "per_class": [{"precision": float(p), "recall": float(r), "f1": float(f), "support": int(n)}
                      for p, r, f, n in zip(precision, recall, f1, support)],
    }


def read_classifier_samples(directory, class_names):
    if sorted(p.name for p in directory.iterdir() if p.is_dir()) != list(class_names):
        raise ValueError("Class directories do not match the selected model's class order")
    samples = [(path, index) for index, name in enumerate(class_names)
               for path in sorted((directory / name).iterdir()) if path.suffix.lower() in EXTENSIONS]
    if not samples:
        raise ValueError("No validation images found")
    return samples


def classifier_input(image):
    # Match image_dataset_from_directory: RGB float32, TensorFlow bilinear,
    # direct 128x128 resize without normalization or aspect-ratio preservation.
    from symbol_classifier.input_preprocessing import classifier_input as prepare_input
    return prepare_input(image)


def evaluate_classifier(model, samples, class_names, cases, progress=None):
    actual = np.asarray([label for _, label in samples], dtype=int)
    rows, details, predictions = [], {}, []
    baseline = None
    for case_index, case in enumerate(cases):
        probabilities = []
        for start in range(0, len(samples), 32):
            inputs = []
            for path, _ in samples[start:start + 32]:
                with Image.open(path) as source:
                    transformed, _ = transform(source, case)
                inputs.append(classifier_input(transformed))
            probabilities.append(np.asarray(model.predict(np.stack(inputs), verbose=0)))
        scores = np.concatenate(probabilities)
        if scores.shape != (len(samples), len(class_names)) or not np.isfinite(scores).all():
            raise ValueError("Classifier output does not match the dataset classes")
        guessed = scores.argmax(axis=1)
        if baseline is None:
            baseline = guessed.copy()
        metrics = classification_metrics(actual, guessed, len(class_names))
        details[case.name] = metrics
        row = {"scenario": case.name, "kind": case.kind, "value": case.value,
               **{key: metrics[key] for key in ("accuracy", "balanced_accuracy", "macro_f1")},
               "changed_predictions": int((guessed != baseline).sum()),
               "lost_correct": int(((baseline == actual) & (guessed != actual)).sum()),
               "gained_correct": int(((baseline != actual) & (guessed == actual)).sum()),
               "samples": len(samples)}
        if "class_4" in class_names:
            zero = class_names.index("class_4")
            for symbol, folder in (("6", "class_10"), ("4", "class_8")):
                if folder in class_names:
                    row[f"{symbol}_to_0"] = int(((actual == class_names.index(folder)) & (guessed == zero)).sum())
        rows.append(row)
        for index, (path, label) in enumerate(samples):
            predictions.append({"scenario": case.name, "path": str(path), "actual": int(label),
                                "predicted": int(guessed[index]), "baseline_predicted": int(baseline[index]),
                                "confidence": float(scores[index, guessed[index]]),
                                "correct": bool(guessed[index] == label)})
        if progress:
            progress((case_index + 1) / len(cases))
    for row in rows:
        row["accuracy_delta"] = row["accuracy"] - rows[0]["accuracy"]
    return {"mode": "classifier", "rows": rows, "details": details, "predictions": predictions,
            "class_names": list(class_names), "scenarios": [asdict(case) for case in cases]}


def evaluate_detector(model, samples, cases, confidence=.25, iou=.5, image_size=640, progress=None):
    rows, predictions = [], []
    for case_index, case in enumerate(cases):
        totals = {"tp": 0, "fp": 0, "fn": 0}
        matched_ious = []
        for path, label_path in samples:
            _, boxes = read_yolo_ground_truth(path, label_path)
            with Image.open(path) as source:
                image, matrix = transform(source, case)
            boxes = transform_boxes(boxes, matrix)
            result = model.predict(image, conf=confidence, imgsz=image_size, device="cpu", verbose=False)[0]
            predicted = result.boxes.xyxy.cpu().numpy()
            scores = result.boxes.conf.cpu().numpy()
            match, reverse, overlaps = match_detections(boxes, predicted, scores, iou)
            tp = int((match >= 0).sum())
            fp, fn = int((match < 0).sum()), int((reverse < 0).sum())
            totals["tp"] += tp
            totals["fp"] += fp
            totals["fn"] += fn
            matched_ious.extend(overlaps[match >= 0].tolist())
            predictions.append({"scenario": case.name, "path": str(path), "label_path": str(label_path),
                                "tp": tp, "fp": fp, "fn": fn,
                                "ground_truth": boxes.tolist(), "predicted_boxes": predicted.tolist(),
                                "predicted_confidences": scores.tolist(), "matches": match.tolist()})
        tp, fp, fn = totals["tp"], totals["fp"], totals["fn"]
        precision, recall = tp / max(1, tp + fp), tp / max(1, tp + fn)
        rows.append({"scenario": case.name, "kind": case.kind, "value": case.value, **totals,
                     "precision": precision, "recall": recall,
                     "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.,
                     "mean_matched_iou": float(np.mean(matched_ious)) if matched_ious else 0.,
                     "samples": len(samples)})
        if progress:
            progress((case_index + 1) / len(cases))
    for row in rows:
        row["recall_delta"] = row["recall"] - rows[0]["recall"]
    return {"mode": "detector", "rows": rows, "predictions": predictions,
            "scenarios": [asdict(case) for case in cases], "confidence": confidence,
            "iou": iou, "image_size": image_size}


def write_report(result, model_path, identity, dataset, samples):
    directory = ROOT / "runs/robustness" / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6])
    directory.mkdir(parents=True)
    artifacts = sorted({Path(item) for sample in samples for item in sample if isinstance(item, Path)})
    result["metadata"] = {
        "model": str(model_path.resolve()), "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
        "identity": identity, "dataset": str(dataset.resolve()),
        "sources": [{"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in artifacts],
        "preprocessing": "RGB float32, TensorFlow bilinear 128x128, no normalization" if result["mode"] == "classifier" else "Ultralytics predict",
        "border": [240, 240, 240], "canvas": "expanded when needed; no source pixels intentionally cropped",
        "opencv": cv2.__version__, "numpy": np.__version__,
    }
    (directory / "report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    for filename, records in (("summary.csv", result["rows"]), ("predictions.csv", result["predictions"])):
        keys = list(dict.fromkeys(key for row in records for key in row))
        with (directory / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=keys)
            writer.writeheader()
            writer.writerows(records)
    return directory


def detector_architecture(model):
    """Read the architecture from the model, not a resumed run's last.pt path."""
    return Path(str(model.model.yaml.get("yaml_file", "YOLO"))).stem


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["classifier", "detector"], default="classifier")
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--dataset-version", help="Classifier dataset version; defaults to the newest import")
    parser.add_argument("--kinds", nargs="+", default=["rotation", "perspective_x", "perspective_y"])
    args = parser.parse_args()
    cases = scenarios(args.kinds)
    if args.mode == "classifier":
        import keras
        from symbol_classifier.dataset_versions import resolve_dataset_version
        dataset = args.dataset or resolve_dataset_version(args.dataset_version) / "val"
        names = sorted(p.name for p in dataset.iterdir() if p.is_dir())
        samples = read_classifier_samples(dataset, names)
        result = evaluate_classifier(keras.models.load_model(args.model), samples, names, cases)
    else:
        from ultralytics import YOLO
        dataset = args.dataset or ROOT / "ml_data/dataset_yolo/images/val"
        samples = detector_samples(dataset)
        detector = YOLO(args.model)
        result = evaluate_detector(detector, samples, cases)
    identity = {"architecture": args.model.parent.parent.name, "run": args.model.parent.name}
    metadata = args.model.parent / "metadata.json"
    if metadata.is_file():
        source = json.loads(metadata.read_text())
        identity = {"architecture": source.get("model_name"), "run": source.get("run_id")}
    if args.mode == "detector":
        identity = {"architecture": detector_architecture(detector),
                    "run": args.model.parent.parent.name}
    print(write_report(result, args.model, identity, dataset, samples))


def detector_samples(directory):
    labels = directory.parent.parent / "labels" / directory.name
    samples = [(path, labels / f"{path.stem}.txt") for path in sorted(directory.iterdir()) if path.suffix.lower() in EXTENSIONS]
    if not samples or any(not label.is_file() for _, label in samples):
        raise ValueError("No images found or corresponding YOLO labels are missing")
    return samples


if __name__ == "__main__":
    main()
