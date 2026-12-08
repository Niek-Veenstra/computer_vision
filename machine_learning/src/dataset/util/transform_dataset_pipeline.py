"""Apply an ordered chain of image mutations to a dated classifier dataset."""

from datetime import datetime
import hashlib
import json
from pathlib import Path
import random
import shutil
from typing import Callable

import numpy as np
from PIL import Image, ImageOps

from dataset.util.compare_gridline_techniques import preview_technique
from dataset.util.augment_random_lines import draw_random_lines
from dataset.util.staging import dataset_staging_directory
from symbol_classifier.dataset_versions import VERSIONS_DIR, dataset_details, dataset_fingerprint


RANDOM_LINE_DEFAULTS = dict(
    min_lines=2, max_lines=5, min_width_percent=1.0, max_width_percent=3.0,
    min_width_pixels=2, min_angle=0.0, max_angle=180.0,
    min_intensity=30, max_intensity=230, grayscale_probability=0.5, seed=42,
)


def apply_mutation(
    image: Image.Image, mutation: dict, *, image_key: str = '', split: str = 'train',
    operation_index: int = 0,
) -> Image.Image:
    name = mutation["name"]
    parameters = mutation.get("parameters", {})
    if name == 'random_lines':
        settings = {**RANDOM_LINE_DEFAULTS, **parameters}
        seed = settings.pop('seed')
        if not isinstance(seed, int) or not 0 <= seed <= 2**32 - 1:
            raise ValueError('Seed moet een geheel getal tussen 0 en 4294967295 zijn.')
        if split != 'train':
            return image.copy()
        # Stable across preview/export and independent of file traversal order.
        seed_key = f'{seed}:{image_key}' if operation_index == 0 else f'{seed}:{image_key}:{operation_index}'
        image_seed = int.from_bytes(hashlib.sha256(seed_key.encode()).digest()[:8], 'big')
        result, _ = draw_random_lines(image, random.Random(image_seed), **settings)
        return result
    if name == "grayscale_autocontrast":
        return ImageOps.autocontrast(image.convert("L"), cutoff=parameters.get("cutoff", 1))
    if name in {"hough_telea", "morph_telea", "morph_ns", "morph_ink_protected"}:
        if name == "hough_telea":
            result, _ = preview_technique(image, name, hough_parameters=parameters)
        else:
            result, _ = preview_technique(image, name, morphology_parameters=parameters)
        return result
    raise ValueError(f"Onbekende datasetmutatie: {name}")


def transform_dataset_pipeline(
    source: Path,
    mutations: list[dict],
    *,
    versions_dir: Path = VERSIONS_DIR,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Create a new version; preserve all splits and provenance, never overwrite source."""
    source = Path(source)
    if not mutations:
        raise ValueError("Voeg eerst minstens één mutatie toe aan de keten.")
    before = dataset_details(source)
    files = [path for split in ("train", "val") for path in sorted((source / split).rglob("*.png"))]
    if not files:
        raise ValueError("De geselecteerde dataset bevat geen classifierbeelden.")

    # Validate the complete chain before copying a potentially large dataset.
    probe = Image.new("RGB", (32, 32), "white")
    for mutation in mutations:
        probe = apply_mutation(probe, mutation)

    version_root = source.parent
    metadata_file = version_root / "dataset_version.json"
    metadata = json.loads(metadata_file.read_text(encoding="utf-8")) if metadata_file.exists() else {}
    source_fingerprint = dataset_fingerprint(source)
    stamp = datetime.now()
    versions_dir.mkdir(parents=True, exist_ok=True)
    destination = versions_dir / stamp.strftime("%Y%m%d-%H%M%S-%f")
    if destination.exists():
        raise FileExistsError(destination)

    processed = 0
    changed_images = 0
    operation_stats = [
        {"name": item["name"],
         "parameters": {**RANDOM_LINE_DEFAULTS, **item.get("parameters", {})} if item['name'] == 'random_lines' else item.get('parameters', {}),
         "scope": "classifier/train only" if item['name'] == 'random_lines' else "classifier/train and classifier/val",
         **({'algorithm_version': 3, 'static_augmentation': True} if item['name'] == 'random_lines' else {}),
         "images_changed": 0}
        for item in mutations
    ]
    with dataset_staging_directory(versions_dir, prefix=".mutate-") as stage:
        for name in ("images", "labels", "original_labels", "classes.txt", "notes.json"):
            path = version_root / name
            if path.is_dir():
                shutil.copytree(path, stage / name)
            elif path.is_file():
                shutil.copy2(path, stage / name)
        for path in files:
            relative = path.relative_to(source)
            with Image.open(path) as image:
                current = image.copy()
            image_changed = False
            for index, mutation in enumerate(mutations):
                previous = np.asarray(current.convert("RGB"))
                current = apply_mutation(current, mutation, image_key=relative.as_posix(),
                                         split=relative.parts[0], operation_index=index)
                changed = not np.array_equal(previous, np.asarray(current.convert("RGB")))
                operation_stats[index]["images_changed"] += int(changed)
                image_changed = image_changed or changed
            changed_images += int(image_changed)
            target = stage / "classifier" / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            if not image_changed:
                shutil.copy2(path, target)
            else:
                current.save(target, format="PNG")
            processed += 1
            if progress:
                progress(processed, len(files))

        after = dataset_details(stage / "classifier")
        if after != before:
            raise ValueError("Klasseverdeling of train/validatie-splits veranderden tijdens de mutatie.")
        record = {
            **{key: value for key, value in metadata.items() if key not in {"legacy_names", "version", "dataset_fingerprint", "display_name"}},
            "version": destination.name,
            "imported_at": stamp.isoformat(timespec="microseconds"),
            "parent_version": version_root.name,
            "parent_fingerprint": source_fingerprint,
            "dataset_fingerprint": dataset_fingerprint(stage / "classifier"),
            "counts": {split: sum(counts.values()) for split, counts in after["counts"].items()},
            "class_counts": after["counts"],
            "transforms": [
                *metadata.get("transforms", []),
                {
                    "name": "mutation_chain",
                    "operations": operation_stats,
                    "processed_images": processed,
                    "images_changed": changed_images,
                    "scope": "classifier/train and classifier/val; raw pages unchanged",
                },
            ],
            "split": {"policy": "preserved exactly from parent dataset"},
        }
        (stage / "dataset_version.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        stage.rename(destination)
    return destination
