import csv
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import perf_counter

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ai_scanner_client.inference.detector import DetectionCandidate, YoloSymbolDetector
from ai_scanner_client.model_management.bundle import ModelBundle


@dataclass(frozen=True)
class EvaluationBox:
    class_index: int
    left: float
    top: float
    right: float
    bottom: float


def box_iou(first: EvaluationBox, second: EvaluationBox) -> float:
    intersection = max(0.0, min(first.right, second.right) - max(first.left, second.left)) * max(
        0.0, min(first.bottom, second.bottom) - max(first.top, second.top)
    )
    area_first = max(0.0, first.right - first.left) * max(0.0, first.bottom - first.top)
    area_second = max(0.0, second.right - second.left) * max(0.0, second.bottom - second.top)
    union = area_first + area_second - intersection
    return intersection / union if union > 0 else 0.0


def match_boxes(
    truth: Sequence[EvaluationBox],
    predictions: Sequence[DetectionCandidate],
    iou_threshold: float,
) -> tuple[list[tuple[int, int, float]], list[int], list[int]]:
    """Class-aware, confidence-ordered one-to-one matching; duplicate detections are FP."""
    remaining = set(range(len(truth)))
    matched = []
    false_positives = []
    for index in sorted(
        range(len(predictions)), key=lambda i: predictions[i].confidence, reverse=True
    ):
        item = predictions[index]
        box = EvaluationBox(item.class_index, item.left, item.top, item.right, item.bottom)
        options = [
            (box_iou(box, truth[j]), j)
            for j in sorted(remaining)
            if truth[j].class_index == box.class_index
        ]
        overlap, target = max(options, default=(0.0, -1))
        if target >= 0 and overlap >= iou_threshold:
            remaining.remove(target)
            matched.append((index, target, overlap))
        else:
            false_positives.append(index)
    return matched, false_positives, sorted(remaining)


class DatasetDetectionEvaluator:
    """Read YOLO datasets without importing or writing to the training project."""

    def __init__(
        self,
        bundle: ModelBundle,
        detector: YoloSymbolDetector | None = None,
        *,
        max_detections: int | None = None,
    ) -> None:
        manifest = bundle.manifest.detector
        if manifest is None or bundle.detector_path is None:
            raise ValueError("The selected bundle has no detector")
        if manifest.task != "detect":
            raise ValueError("This evaluator compares detection boxes, not segmentation masks")
        self.bundle = bundle
        self.manifest = manifest
        self.max_detections = manifest.max_detections if max_detections is None else max_detections
        if not 1 <= self.max_detections <= 5000:
            raise ValueError("max_detections must be between 1 and 5000")
        self.detector = detector or YoloSymbolDetector(
            bundle.detector_path,
            task=manifest.task,
            confidence_threshold=manifest.confidence_threshold,
            image_size=manifest.image_size,
            max_detections=self.max_detections,
        )
        try:
            self.font = ImageFont.truetype("DejaVuSans.ttf", 16)
        except OSError:
            self.font = ImageFont.load_default(size=16)

    @staticmethod
    def read_labels(path: Path, width: int, height: int) -> list[EvaluationBox]:
        labels = []
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            fields = line.split()
            if len(fields) != 5:
                raise ValueError(f"Expected 5-field detection labels: {path}")
            class_index = int(fields[0])
            x, y, w, h = map(float, fields[1:])
            if (
                class_index < 0
                or not all(0 <= value <= 1 for value in (x, y, w, h))
                or w <= 0
                or h <= 0
            ):
                raise ValueError(f"Invalid normalized detection label: {path}")
            labels.append(
                EvaluationBox(
                    class_index,
                    max(0, (x - w / 2) * width),
                    max(0, (y - h / 2) * height),
                    min(width, (x + w / 2) * width),
                    min(height, (y + h / 2) * height),
                )
            )
        return labels

    def run(
        self,
        dataset: Path,
        output: Path,
        *,
        image_sizes: Sequence[int],
        thresholds: Sequence[float] = (0.1, 0.25, 0.5),
        iou_threshold: float = 0.5,
        progress: Callable[[str], None] | None = None,
        full_pages: bool = False,
    ) -> dict:
        sizes = sorted(set(image_sizes))
        thresholds = sorted(set(thresholds))
        if not sizes or any(not 128 <= size <= 4096 for size in sizes):
            raise ValueError("Specify image sizes between 128 and 4096")
        if (
            not thresholds
            or any(not 0 < value <= 1 for value in thresholds)
            or not 0 < iou_threshold <= 1
        ):
            raise ValueError("Confidence and IoU thresholds must be in (0, 1]")
        dataset = dataset.resolve()
        splits = {}
        for split in ("train", "val", "test"):
            folder = dataset / "images" / split
            paths = sorted(
                p for p in folder.glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
            )
            if paths:
                splits[split] = paths
        if full_pages:
            paths = sorted(
                p
                for p in (dataset / "images").glob("*")
                if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
            )
            splits = {"full_pages": paths} if paths else {}
        if not splits:
            raise ValueError("No suitable YOLO images found")
        self._iou_threshold = iou_threshold
        output.mkdir(parents=True, exist_ok=False)
        rows, details, split_info = [], [], {}
        with self.bundle.detector_path.open("rb") as file:
            model_hash = hashlib.file_digest(file, "sha256").hexdigest()
        for size in sizes:
            for split, paths in splits.items():
                records = []
                for index, path in enumerate(paths):
                    with Image.open(path) as source:
                        image = source.convert("RGB")
                    label_dir = dataset / "labels" if full_pages else dataset / "labels" / split
                    truth = self.read_labels(
                        label_dir / f"{path.stem}.txt", image.width, image.height
                    )
                    if full_pages:
                        # Every annotated digit/operator is a symbol for the one-class detector.
                        truth = [replace(box, class_index=0) for box in truth]
                    started = perf_counter()
                    predictions = self.detector.detect(
                        image,
                        confidence_threshold=min(*thresholds, self.manifest.confidence_threshold),
                        image_size=size,
                    )
                    seconds = perf_counter() - started
                    metrics = {}
                    for threshold in thresholds:
                        filtered = [p for p in predictions if p.confidence >= threshold]
                        matched, fp, fn = match_boxes(truth, filtered, iou_threshold)
                        metrics[str(threshold)] = {
                            "tp": len(matched),
                            "fp": len(fp),
                            "fn": len(fn),
                            "iou_sum": sum(item[2] for item in matched),
                        }
                    record = {
                        "image": str(path),
                        "width": image.width,
                        "height": image.height,
                        "ground_truth": [asdict(box) for box in truth],
                        "predictions": [
                            {
                                "box": [p.left, p.top, p.right, p.bottom],
                                "confidence": p.confidence,
                                "class_index": p.class_index,
                                "label": p.label,
                            }
                            for p in predictions
                        ],
                        "seconds": seconds,
                        "metrics": metrics,
                    }
                    records.append(record)
                    if progress and (
                        index == 0 or (index + 1) % 10 == 0 or index + 1 == len(paths)
                    ):
                        progress(f"{split} imgsz={size}: {index + 1}/{len(paths)} images")
                split_info[split] = {
                    "images": len(paths),
                    "objects": sum(len(r["ground_truth"]) for r in records),
                    "source_prefixes": dict(
                        Counter(p.stem.split("-")[-1].split("_")[0] for p in paths)
                    ),
                }
                for threshold in thresholds:
                    totals = {
                        key: sum(r["metrics"][str(threshold)][key] for r in records)
                        for key in ("tp", "fp", "fn", "iou_sum")
                    }
                    tp, fp, fn = totals["tp"], totals["fp"], totals["fn"]
                    precision = tp / (tp + fp) if tp + fp else 0
                    recall = tp / (tp + fn) if tp + fn else 0
                    rows.append(
                        {
                            "split": split,
                            "image_size": size,
                            "confidence": threshold,
                            "images": len(paths),
                            "objects": tp + fn,
                            "tp": tp,
                            "fp": fp,
                            "fn": fn,
                            "precision": precision,
                            "recall": recall,
                            "f1": 2 * precision * recall / (precision + recall)
                            if precision + recall
                            else 0,
                            "mean_matched_iou": totals["iou_sum"] / tp if tp else 0,
                            "mean_inference_ms": sum(r["seconds"] for r in records)
                            / len(records)
                            * 1000,
                        }
                    )
                self._examples(output, split, size, records)
                details.append({"split": split, "image_size": size, "images": records})
        summary = {
            "dataset": str(dataset),
            "model_id": self.bundle.manifest.id,
            "architecture": self.manifest.architecture,
            "run_id": self.manifest.run_id,
            "task": self.manifest.task,
            "model_file": str(self.bundle.detector_path),
            "model_sha256": model_hash,
            "iou_threshold": iou_threshold,
            "max_detections": self.max_detections,
            "splits": split_info,
            "full_page_probe": full_pages,
            "classes_collapsed_to_symbol": full_pages,
            "missing_splits": [s for s in ("train", "val", "test") if s not in splits],
            "metrics": rows,
            "notes": [
                "Fixed confidence, class-aware box IoU metrics; these are not mAP.",
                "No segmentation inference: selected model and dataset contain boxes only.",
                "Training-split scores measure fit, not independent generalization.",
            ],
        }
        (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        (output / "predictions.json").write_text(json.dumps(details, indent=2) + "\n")
        with (output / "metrics.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        self._report(output, summary)
        return summary

    def _examples(self, output: Path, split: str, size: int, records: list[dict]) -> None:
        threshold = self.manifest.confidence_threshold

        def errors(record):
            truth = [EvaluationBox(**box) for box in record["ground_truth"]]
            predictions = [
                DetectionCandidate(*p["box"], p["confidence"], class_index=p["class_index"])
                for p in record["predictions"]
                if p["confidence"] >= threshold
            ]
            _, fp, fn = match_boxes(truth, predictions, self._iou_threshold)
            return len(fp) + len(fn)

        picked = sorted(records, key=lambda record: (-errors(record), record["image"]))[:6]
        tiles = []
        folder = output / f"{split}-{size}"
        folder.mkdir()
        for record in picked:
            with Image.open(record["image"]) as source:
                image = source.convert("RGB")
            draw = ImageDraw.Draw(image)
            width = max(2, image.width // 350)
            for box in record["ground_truth"]:
                draw.rectangle(
                    (box["left"], box["top"], box["right"], box["bottom"]),
                    outline="#00ba40",
                    width=width,
                )
            for p in record["predictions"]:
                if p["confidence"] >= threshold:
                    draw.rectangle(p["box"], outline="#ff3b45", width=width)
            image.save(folder / (Path(record["image"]).stem + ".jpg"), quality=92)
            tile = ImageOps.pad(image, (900, 220), color="white")
            canvas = Image.new("RGB", (900, 250), "#142333")
            canvas.paste(tile, (0, 30))
            draw = ImageDraw.Draw(canvas)
            draw.text(
                (8, 5),
                f"{Path(record['image']).name} | groen: labels, rood: voorspellingen "
                f"| fouten: {errors(record)}",
                fill="white",
                font=self.font,
            )
            tiles.append(canvas)
        sheet = Image.new("RGB", (900, 250 * len(tiles)), "white")
        for i, tile in enumerate(tiles):
            sheet.paste(tile, (0, i * 250))
        sheet.save(output / f"{split}-{size}-examples.jpg", quality=92)

    @staticmethod
    def _report(output: Path, summary: dict) -> None:
        lines = [
            "# Lokale YOLO-evaluatie",
            "",
            f"Model: {summary['model_id']} / {summary['architecture']} / {summary['run_id']}",
            f"Dataset: {summary['dataset']}",
            f"Maximale detecties per afbeelding: {summary['max_detections']}",
            "",
            f"IoU >= {summary['iou_threshold']:.2f}, class-aware, vaste confidence; geen mAP.",
            "",
            "| Split | Beeldmaat | Conf | TP | FP | FN | Precision | Recall | F1 | ms/beeld |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for row in summary["metrics"]:
            lines.append(
                f"| {row['split']} | {row['image_size']} | {row['confidence']} | "
                f"{row['tp']} | {row['fp']} | {row['fn']} | "
                f"{row['precision']:.1%} | {row['recall']:.1%} | {row['f1']:.1%} | "
                f"{row['mean_inference_ms']:.0f} |"
            )
        lines += [
            "",
            "Er is geen onafhankelijke testset aanwezig."
            if "test" in summary["missing_splits"]
            else "",
            "",
            "Dit is objectdetectie: er zijn geen segmentatiegewichten of maskers aangeleverd.",
            "Trainresultaten meten de fit op trainingsdata; validatie is geen nieuwe fotosessie.",
            "",
            "Voorbeelden: groen = annotaties; rood = voorspelde boxes bij de manifest-confidence.",
        ]
        if summary["full_page_probe"]:
            lines += [
                "",
                "Volledige-paginaproef: alle cijfer/operatorlabels zijn "
                "als klasse symbol beoordeeld.",
                "Dit zijn bronfoto's, geen onafhankelijke testset.",
            ]
        (output / "report.md").write_text("\n".join(lines) + "\n")
