"""Create a dated classifier dataset with paper lines removed from both splits."""

from datetime import datetime
import json
from pathlib import Path
import shutil
from typing import Callable

import numpy as np
from PIL import Image

from dataset.util.remove_paper_lines import remove_paper_lines
from dataset.util.staging import dataset_staging_directory
from symbol_classifier.dataset_versions import VERSIONS_DIR, dataset_details, dataset_fingerprint


def transform_dataset(
    source: Path,
    *,
    versions_dir: Path = VERSIONS_DIR,
    min_length: float = 0.65,
    max_angle: float = 10,
    line_width: int = 7,
    ink_contrast: float = 100,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Transform every PNG crop, keeping filenames, classes, split and geometry.

    Raw pages and their annotations are retained unchanged as provenance.
    They are not the processed classifier inputs. Publish only on success.
    """
    source = Path(source)
    before = dataset_details(source)
    parameters = dict(min_length=min_length, max_angle=max_angle, line_width=line_width, ink_contrast=ink_contrast)
    # Validate parameters before copying a potentially large source dataset.
    remove_paper_lines(Image.new("RGB", (16, 16), "white"), **parameters)
    version_root = source.parent
    metadata_file = version_root / "dataset_version.json"
    metadata = json.loads(metadata_file.read_text(encoding="utf-8")) if metadata_file.exists() else {}
    source_fingerprint = dataset_fingerprint(source)
    stamp = datetime.now()
    versions_dir.mkdir(parents=True, exist_ok=True)
    destination = versions_dir / stamp.strftime("%Y%m%d-%H%M%S-%f")
    if destination.exists():
        raise FileExistsError(destination)
    files = [path for split in ("train", "val") for path in sorted((source / split).rglob("*.png"))]
    processed = changed = removed_pixels = changed_pixels = 0
    with dataset_staging_directory(versions_dir, prefix=".transform-") as stage:
        for name in ("images", "labels", "original_labels", "classes.txt", "notes.json"):
            path = version_root / name
            if path.is_dir():
                shutil.copytree(path, stage / name)
            elif path.is_file():
                shutil.copy2(path, stage / name)
        for path in files:
            with Image.open(path) as image:
                original = np.asarray(image.convert("RGB"))
                result, mask = remove_paper_lines(image, **parameters)
            target = stage / "classifier" / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            result.save(target)
            pixels = int(np.count_nonzero(np.asarray(mask)))
            image_changed_pixels = int(np.count_nonzero(np.any(original != np.asarray(result), axis=2)))
            processed += 1
            changed += int(image_changed_pixels > 0)
            removed_pixels += pixels
            changed_pixels += image_changed_pixels
            if progress:
                progress(processed, len(files))
        after = dataset_details(stage / "classifier")
        if after != before:
            raise ValueError("Class counts or splits changed during preprocessing")
        transforms = [*metadata.get("transforms", []), {
            "name": "remove_paper_lines", "parameters": parameters,
            "algorithm_version": 2,
            "scope": "classifier/train and classifier/val; raw pages unchanged",
            "processed_images": processed, "images_changed": changed,
            "images_unchanged": processed - changed,
            "changed_pixels": changed_pixels,
            "removed_pixels": removed_pixels,
        }]
        record = {
            **{key: value for key, value in metadata.items() if key not in {"legacy_names", "version", "dataset_fingerprint", "display_name"}},
            "version": destination.name,
            "imported_at": stamp.isoformat(timespec="microseconds"),
            "parent_version": version_root.name,
            "parent_fingerprint": source_fingerprint,
            "dataset_fingerprint": dataset_fingerprint(stage / "classifier"),
            "counts": {split: sum(counts.values()) for split, counts in after["counts"].items()},
            "class_counts": after["counts"],
            "transforms": transforms,
            "split": {"policy": "preserved exactly from parent dataset"},
        }
        (stage / "dataset_version.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        stage.rename(destination)
    return destination
