"""Build an offline, reproducible YOLO detection dataset with camera variation."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil

import cv2
import numpy as np
import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[3]
SETTINGS = {
    "corner_jitter": 0.05,
    "degrees": 10.0,
    "scale": [0.8, 1.2],
    "translate": 0.1,
    "min_pixels": 2,
    "min_visible_fraction": 0.2,
    "max_attempts": 20,
    "border_value": 240,
}
EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def read_labels(path: Path, class_count: int) -> np.ndarray:
    """Read YOLO detection labels, rejecting invalid or out-of-frame boxes."""
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = np.asarray([float(value) for value in line.split()])
            if len(row) != 5 or not np.isfinite(row).all():
                raise ValueError("expected five finite numbers")
            cls, x, y, w, h = row
            if cls != int(cls) or not 0 <= cls < class_count:
                raise ValueError("invalid class")
            if not (0 < w <= 1 and 0 < h <= 1):
                raise ValueError("invalid box dimensions")
            if min(x - w / 2, y - h / 2) < -1e-6 or max(x + w / 2, y + h / 2) > 1 + 1e-6:
                raise ValueError("box outside image")
        except ValueError as error:
            raise ValueError(f"{path}:{line_number}: {error}") from error
        rows.append(row)
    return np.asarray(rows, dtype=np.float64).reshape(-1, 5)


def sample_matrix(width: int, height: int, rng: np.random.Generator) -> np.ndarray:
    corners = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    jitter = rng.uniform(-SETTINGS["corner_jitter"], SETTINGS["corner_jitter"], (4, 2))
    destination = np.float32(corners + jitter * [width, height])
    perspective = cv2.getPerspectiveTransform(corners, destination)
    rotation = np.eye(3)
    rotation[:2] = cv2.getRotationMatrix2D(
        (width / 2, height / 2),
        rng.uniform(-SETTINGS["degrees"], SETTINGS["degrees"]),
        rng.uniform(*SETTINGS["scale"]),
    )
    translation = np.eye(3)
    translation[:2, 2] = rng.uniform(-SETTINGS["translate"], SETTINGS["translate"], 2) * [width, height]
    return translation @ rotation @ perspective


def transform_labels(labels: np.ndarray, matrix: np.ndarray, width: int, height: int) -> np.ndarray:
    """Clip transformed box polygons before computing enclosing YOLO boxes."""
    canvas = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    result = []
    for cls, x, y, w, h in labels:
        left, right = (x - w / 2) * width, (x + w / 2) * width
        top, bottom = (y - h / 2) * height, (y + h / 2) * height
        corners = np.float64([[left, top], [right, top], [right, bottom], [left, bottom]])
        homogeneous = np.column_stack([corners, np.ones(4)]) @ matrix.T
        if np.any(homogeneous[:, 2] <= 1e-8):
            continue
        polygon = np.float32(homogeneous[:, :2] / homogeneous[:, 2:])
        area = cv2.contourArea(polygon)
        visible_area, clipped = cv2.intersectConvexConvex(polygon, canvas)
        if clipped is None or area <= 0 or visible_area / area < SETTINGS["min_visible_fraction"]:
            continue
        points = clipped.reshape(-1, 2)
        low = np.clip(points.min(axis=0), [0, 0], [width, height])
        high = np.clip(points.max(axis=0), [0, 0], [width, height])
        size = high - low
        if np.any(size < SETTINGS["min_pixels"]):
            continue
        center = (low + high) / 2
        result.append([cls, center[0] / width, center[1] / height, size[0] / width, size[1] / height])
    return np.asarray(result, dtype=np.float64).reshape(-1, 5)


def write_labels(path: Path, labels: np.ndarray) -> None:
    path.write_text("".join(
        f"{int(cls)} {x:.10f} {y:.10f} {w:.10f} {h:.10f}\n"
        for cls, x, y, w, h in labels
    ), encoding="utf-8")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_source(source: Path) -> tuple[list[str], dict]:
    config = yaml.safe_load((source / "dataset.yaml").read_text(encoding="utf-8"))
    names = config["names"]
    if isinstance(names, dict):
        names = [names[index] for index in range(len(names))]
    if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names):
        raise ValueError("dataset.yaml must contain nonempty class names")
    if config.get("nc", len(names)) != len(names):
        raise ValueError("nc does not match class names")
    # This utility deliberately supports the project's images/{train,val} layout.
    for split in ("train", "val"):
        if config.get(split) not in (f"images/{split}", f"./images/{split}"):
            raise ValueError(f"Expected {split}: images/{split} in dataset.yaml")
    entries = {}
    for split in ("train", "val"):
        image_dir, label_dir = source / "images" / split, source / "labels" / split
        images = sorted(path for path in image_dir.iterdir() if path.suffix.lower() in EXTENSIONS)
        if not images or len({path.stem for path in images}) != len(images):
            raise ValueError(f"Empty split or duplicate image stems: {image_dir}")
        if {p.stem for p in label_dir.glob("*.txt")} != {p.stem for p in images}:
            raise ValueError(f"Images and labels do not match in {split}")
        entries[split] = []
        for path in images:
            image = cv2.imread(str(path))
            if image is None:
                raise ValueError(f"Unreadable image: {path}")
            label_path = label_dir / f"{path.stem}.txt"
            labels = read_labels(label_path, len(names))
            entries[split].append((path, label_path, labels))
    return names, entries


def preview_tile(image: np.ndarray, labels: np.ndarray, title: str) -> np.ndarray:
    height, width = image.shape[:2]
    tile = np.full((280, 360, 3), SETTINGS["border_value"], dtype=np.uint8)
    factor = min(360 / width, 250 / height)
    resized = cv2.resize(image, (max(1, round(width * factor)), max(1, round(height * factor))))
    tile[30:30 + resized.shape[0], :resized.shape[1]] = resized
    for _, x, y, w, h in labels:
        low = (round((x - w / 2) * width * factor), 30 + round((y - h / 2) * height * factor))
        high = (round((x + w / 2) * width * factor), 30 + round((y + h / 2) * height * factor))
        cv2.rectangle(tile, low, high, (0, 160, 0), 1)
    cv2.putText(tile, title, (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1)
    return tile


def generate(source: Path, output: Path, variants: int = 5, seed: int = 42) -> dict:
    source, output = source.resolve(), output.resolve()
    data_root = (PROJECT_ROOT / "ml_data").resolve()
    if output == data_root or data_root not in output.parents:
        raise ValueError("Output must be a dataset directory below ml_data/")
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("Source and output directories must be separate")
    if output.exists():
        raise FileExistsError(f"Destination already exists: {output}")
    if variants < 1:
        raise ValueError("variants must be at least 1")
    names, entries = inspect_source(source)  # Validate everything before creating output.
    excluded = [
        {"image": image.relative_to(source).as_posix(), "image_sha256": sha256(image),
         "label_sha256": sha256(label), "reason": "Empty training labels; excluded rather than treated as background"}
        for image, label, labels in entries["train"] if not len(labels)
    ]
    entries["train"] = [entry for entry in entries["train"] if len(entry[2])]
    if not entries["train"]:
        raise ValueError("No annotated training images remain")
    rng = np.random.default_rng(seed)
    records, tiles = [], []
    for split in ("train", "val"):
        for kind in ("images", "labels"):
            (output / kind / split).mkdir(parents=True, exist_ok=True)
        for source_index, (image_path, label_path, labels) in enumerate(entries[split]):
            # Reserve distinct names for originals and generated variants.
            original_name = image_path.stem if split == "val" else f"{image_path.stem}__original"
            original_image = output / "images" / split / f"{original_name}{image_path.suffix}"
            original_label = output / "labels" / split / f"{original_name}.txt"
            shutil.copy2(image_path, original_image)
            shutil.copy2(label_path, original_label)
            record = {
                "source_image": image_path.relative_to(source).as_posix(),
                "source_label": label_path.relative_to(source).as_posix(),
                "image_sha256": sha256(image_path), "label_sha256": sha256(label_path),
                "split": split, "original": original_image.relative_to(output).as_posix(),
                "variants": [],
            }
            records.append(record)
            if split == "val":
                continue
            image = cv2.imread(str(image_path))
            height, width = image.shape[:2]
            if source_index < 3:
                tiles.append(preview_tile(image, labels, f"Source {source_index + 1}: original"))
            for index in range(variants):
                for attempt in range(SETTINGS["max_attempts"]):
                    matrix = sample_matrix(width, height, rng)
                    transformed = transform_labels(labels, matrix, width, height)
                    if len(transformed):
                        break
                else:
                    raise ValueError(f"No objects retained after 20 attempts: {image_path}")
                augmented = cv2.warpPerspective(image, matrix, (width, height), flags=cv2.INTER_LINEAR,
                                              borderValue=(SETTINGS["border_value"],) * 3)
                name = f"{image_path.stem}__aug_{index + 1:02d}"
                target = output / "images" / split / f"{name}.png"
                if not cv2.imwrite(str(target), augmented):
                    raise OSError(f"Cannot write {target}")
                write_labels(output / "labels" / split / f"{name}.txt", transformed)
                record["variants"].append({
                    "image": target.relative_to(output).as_posix(), "matrix": matrix.tolist(),
                    "objects": len(transformed), "dropped_objects": len(labels) - len(transformed),
                    "attempts": attempt + 1,
                })
                if source_index < 3 and index < 3:
                    tiles.append(preview_tile(augmented, transformed, f"Source {source_index + 1}: variant {index + 1}"))
    config = {"path": output.as_posix(), "train": "images/train", "val": "images/val",
              "nc": len(names), "names": names}
    (output / "dataset.yaml").write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    metadata = {
        "seed": seed, "variants_per_image": variants, "settings": SETTINGS,
        "source": source.as_posix(), "names": names,
        "excluded": excluded,
        "versions": {"opencv": cv2.__version__, "numpy": np.__version__},
        "counts": {"train": len(entries["train"]) * (variants + 1), "val": len(entries["val"])},
        "records": records,
    }
    # Re-read every output to validate serialization and image/label pairing.
    for split in ("train", "val"):
        for image_path in (output / "images" / split).iterdir():
            if cv2.imread(str(image_path)) is None:
                raise ValueError(f"Unreadable generated image: {image_path}")
            read_labels(output / "labels" / split / f"{image_path.stem}.txt", len(names))
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    if tiles:
        while len(tiles) % 4:
            tiles.append(np.full_like(tiles[0], 240))
        preview = np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)])
        if not cv2.imwrite(str(output / "preview.jpg"), preview):
            raise OSError("Cannot write preview")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=PROJECT_ROOT / "ml_data/dataset_yolo")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "ml_data/dataset_yolo_augmented")
    parser.add_argument("--variants", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    result = generate(args.source, args.output, args.variants, args.seed)
    print(f"Created {args.output}: {result['counts']}")
    for entry in result["excluded"]:
        print(f"Excluded {entry['image']}: {entry['reason']}")


if __name__ == "__main__":
    main()
