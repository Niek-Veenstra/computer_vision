"""Import a Label Studio YOLO-with-images ZIP as a dated dataset version."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import zipfile

from dataset.util.prepare_classifier_dataset import prepare_dataset, RANDOM_SEED, VALIDATION_RATIO
from dataset.util.yolo_annotations import normalize_label_files
from dataset.util.staging import dataset_staging_directory
from symbol_classifier.dataset_versions import (
    VERSIONS_DIR, available_training_datasets, dataset_details, dataset_fingerprint,
)


def export_timestamp(archive: Path) -> datetime:
    match = re.search(r"at-(\d{4}-\d{2}-\d{2}-\d{2}-\d{2})(?:-|$)", archive.stem)
    if match is None:
        raise ValueError("No export date in filename; specify --exported-at YYYY-MM-DDTHH:MM")
    return datetime.strptime(match.group(1), "%Y-%m-%d-%H-%M")


def import_dataset(archive: Path, exported_at: datetime | None = None, versions_dir: Path = VERSIONS_DIR) -> Path:
    archive = Path(archive)
    if exported_at is None:
        try:
            exported_at = export_timestamp(archive)
        except ValueError:
            pass
    imported_at = datetime.now()
    destination = versions_dir / imported_at.strftime("%Y%m%d-%H%M%S-%f")
    if destination.exists():
        raise FileExistsError(f"Dataset version already exists: {destination}")
    versions_dir.mkdir(parents=True, exist_ok=True)
    with dataset_staging_directory(versions_dir, prefix=".import-") as stage:
        if archive.is_dir():
            for name in ("images", "labels", "original_labels", "classes.txt", "notes.json"):
                source = archive / name
                if source.is_dir():
                    shutil.copytree(source, stage / name)
                elif source.is_file():
                    shutil.copy2(source, stage / name)
        else:
            with zipfile.ZipFile(archive) as export:
                for item in export.infolist():
                    target = (stage / item.filename).resolve()
                    if not target.is_relative_to(stage.resolve()) or Path(item.filename).is_absolute():
                        raise ValueError(f"Unsafe archive path: {item.filename}")
                    parts = Path(item.filename).parts
                    if not parts or parts[0] not in {"images", "labels", "classes.txt", "notes.json"}:
                        raise ValueError(f"Unexpected export entry: {item.filename}")
                export.extractall(stage)
        classes = (stage / "classes.txt").read_text(encoding="utf-8").splitlines()
        previous = available_training_datasets()
        if previous:
            previous_classes = next(iter(previous.values())).parent / "classes.txt"
            previous_symbols = previous_classes.read_text(encoding="utf-8").splitlines()
            if classes[:len(previous_symbols)] != previous_symbols:
                raise ValueError(
                    "Existing classes must keep their order; new classes may only be appended"
                )
        annotation_info = normalize_label_files(stage)
        counts = prepare_dataset(stage, stage / "classifier")
        details = dataset_details(stage / "classifier")
        metadata = {
            "version": destination.name,
            "exported_at": exported_at.isoformat(timespec="minutes") if exported_at else None,
            "imported_at": imported_at.isoformat(timespec="microseconds"),
            "archive": archive.name,
            "source_type": "directory" if archive.is_dir() else "zip",
            "annotations": annotation_info,
            "dataset_fingerprint": dataset_fingerprint(stage / "classifier"),
            "split": {"seed": RANDOM_SEED, "validation_ratio": VALIDATION_RATIO,
                      "policy": "regenerated_per_class; not fixed across versions"},
            "counts": dict(counts),
            "class_counts": details["counts"],
        }
        (stage / "dataset_version.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        # Publish only after extraction, crop generation and validation all succeed.
        stage.rename(destination)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--exported-at", type=datetime.fromisoformat)
    args = parser.parse_args()
    destination = import_dataset(args.archive, args.exported_at)
    print(f"Imported dataset: {destination}")
    print("The dashboard discovers this dated version automatically; previous versions are unchanged.")
    print("Splits are regenerated per version; scores of models trained on other versions may contain training overlap.")


if __name__ == "__main__":
    main()
