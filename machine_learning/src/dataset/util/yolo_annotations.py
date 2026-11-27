"""Read YOLO boxes and normalized polygons, preserving polygon source labels."""

from collections import Counter
import math
from pathlib import Path
import shutil


def parse_annotation(line: str, location: str = "annotation") -> tuple[int, float, float, float, float]:
    fields = line.split()
    try:
        class_index = int(fields[0])
        values = list(map(float, fields[1:]))
    except (IndexError, ValueError) as error:
        raise ValueError(f"{location}: invalid YOLO class or coordinates") from error
    if not all(math.isfinite(value) for value in values):
        raise ValueError(f"{location}: coordinates must be finite")
    if any(value < 0 or value > 1 for value in values):
        raise ValueError(f"{location}: expected normalized coordinates between 0 and 1")
    if len(values) == 4:
        x, y, width, height = values
    elif len(values) >= 6 and len(values) % 2 == 0:
        xs, ys = values[::2], values[1::2]
        left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
        x, y, width, height = (left + right) / 2, (top + bottom) / 2, right - left, bottom - top
    else:
        raise ValueError(f"{location}: expected class + 4 box coordinates or class + at least 3 (x,y) polygon points; got {len(fields)} fields")
    if class_index < 0 or width <= 0 or height <= 0:
        raise ValueError(f"{location}: invalid class or empty bounding box")
    return class_index, x, y, width, height


def normalize_label_files(source: Path) -> dict:
    """Normalize working labels to boxes; keep original polygon files byte-identical."""
    counts = Counter()
    for label in sorted((source / "labels").glob("*.txt")):
        lines = label.read_text(encoding="utf-8").splitlines()
        output = []
        has_polygon = False
        for index, line in enumerate(lines):
            if not line.strip():
                output.append(line)
                continue
            annotation = parse_annotation(line, f"{label.name}, line {index + 1}")
            polygon = len(line.split()) != 5
            counts["polygon" if polygon else "bbox"] += 1
            has_polygon |= polygon
            output.append(" ".join((str(annotation[0]), *(format(value, ".17g") for value in annotation[1:]))) if polygon else line)
        if has_polygon:
            originals = source / "original_labels"
            originals.mkdir(exist_ok=True)
            shutil.copy2(label, originals / label.name)
            label.write_text("\n".join(output) + "\n", encoding="utf-8")
    return {
        "source_annotations": dict(counts),
        "working_format": "YOLO bbox: class x_center y_center width height",
        "conversion": "axis-aligned polygon envelope" if counts["polygon"] else None,
        "original_labels": "original_labels/" if (source / "original_labels").is_dir() else None,
    }
