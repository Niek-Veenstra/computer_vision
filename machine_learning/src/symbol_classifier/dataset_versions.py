"""Discover prepared classifier datasets and record their exact contents."""

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path


VERSIONS_DIR = Path("ml_data/dataset_versions/symbols_and_operators")
MODEL_RUNS_DIR = Path("runs/models")


def dataset_version_timestamp(name: str) -> datetime:
    for pattern in ("%Y%m%d-%H%M", "%Y%m%d-%H%M%S-%f"):
        try:
            return datetime.strptime(name, pattern)
        except ValueError:
            continue
    raise ValueError(f"Invalid dated dataset name: {name}")


def dataset_version_label(name: str) -> str:
    try:
        stamp = dataset_version_timestamp(name)
    except ValueError:
        return name
    date_label = stamp.strftime("%d-%m-%Y %H:%M:%S" if len(name) > 13 else "%d-%m-%Y %H:%M")
    try:
        metadata = json.loads((VERSIONS_DIR / name / "dataset_version.json").read_text(encoding="utf-8"))
        display_name = metadata.get("display_name", "")
    except (OSError, ValueError):
        display_name = ""
    return f"{display_name} · {date_label}" if display_name else date_label


def set_dataset_display_name(version: str, display_name: str) -> None:
    """Change only presentation metadata, retaining the dated ID and crop data."""
    if not is_dated_version(version) or Path(version).name != version:
        raise ValueError("Selecteer een gedateerde datasetversie")
    directory = VERSIONS_DIR / version
    resolved = directory.resolve()
    if directory.is_symlink() or resolved.parent != VERSIONS_DIR.resolve() or not resolved.is_dir():
        raise ValueError("Dataset moet direct onder de versiemap staan")
    display_name = display_name.strip()
    if len(display_name) > 120 or any(ord(character) < 32 for character in display_name):
        raise ValueError("Gebruik maximaal 120 tekens en geen regelovergangen")
    metadata_path = resolved / "dataset_version.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {"version": version}
    if display_name:
        metadata["display_name"] = display_name
    else:
        metadata.pop("display_name", None)
    temporary = metadata_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    temporary.replace(metadata_path)


def dataset_version_sort_key(path: Path) -> tuple[str, str]:
    try:
        metadata = json.loads((path / "dataset_version.json").read_text(encoding="utf-8"))
        created = datetime.fromisoformat(metadata.get("imported_at") or metadata.get("exported_at") or metadata["recorded_at"]).isoformat()
    except (OSError, ValueError, KeyError, TypeError):
        created = dataset_version_timestamp(path.name).isoformat()
    return created, path.name


def dataset_details(directory: Path) -> dict:
    directory = Path(directory)
    symbols = (directory.parent / "classes.txt").read_text(encoding="utf-8").splitlines()
    expected = {f"class_{index}" for index in range(len(symbols))}
    if not symbols:
        raise ValueError("Dataset has no classes")
    counts = {}
    for split in ("train", "val"):
        split_dir = directory / split
        found = {path.name for path in split_dir.iterdir() if path.is_dir()}
        if found != expected:
            raise ValueError(f"Invalid class directories in {split_dir}")
        counts[split] = {}
        for name in sorted(expected):
            count = len(list((split_dir / name).glob("*.png")))
            if not count:
                raise ValueError(f"No images in {split_dir / name}")
            counts[split][name] = count
    return {"symbols": symbols, "counts": counts}


def available_training_datasets() -> dict[str, Path]:
    versions = sorted(
        (path for path in VERSIONS_DIR.glob("*") if path.is_dir() and is_dated_version(path.name)),
        key=dataset_version_sort_key,
        reverse=True,
    )
    candidates = {path.name: path / "classifier" for path in versions}
    available = {}
    for name, directory in candidates.items():
        try:
            dataset_details(directory)
        except (OSError, ValueError):
            continue
        available[name] = directory
    return available


def is_dated_version(name: str) -> bool:
    try:
        dataset_version_timestamp(name)
    except ValueError:
        return False
    return True


def resolve_dataset_version(name: str | None = None) -> Path:
    datasets = available_training_datasets()
    if not datasets:
        raise ValueError("Geen gedateerde dataset gevonden; importeer eerst een dataset.")
    if name is None:
        return next(iter(datasets.values()))
    if name not in datasets:
        raise ValueError(f"Onbekende datasetversie: {name}")
    return datasets[name]


def _dataset_deletion_target(name: str) -> Path:
    """Validate the complete deletion target and check for active training."""
    if not is_dated_version(name) or Path(name).name != name:
        raise ValueError("Select a dated dataset version")
    root = VERSIONS_DIR.resolve()
    directory = VERSIONS_DIR / name
    resolved = directory.resolve()
    if directory.is_symlink() or resolved.parent != root or not resolved.is_relative_to(root):
        raise ValueError("Dataset must be directly below the versions directory")
    if not resolved.is_dir():
        raise FileNotFoundError(directory)
    for status_path in MODEL_RUNS_DIR.glob("*/*/status.json"):
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if status.get("state") in {"starting", "running"} and (
            status.get("dataset_version") == name
            or (status.get("data_dir") and Path(status["data_dir"]).resolve() == resolved / "classifier")
        ):
            raise ValueError("Deze dataset wordt gebruikt door een lopende training. Stop die training eerst.")
    return resolved


def delete_dataset_version(name: str) -> None:
    """Delete exactly one dated directory below the dataset version root."""
    shutil.rmtree(_dataset_deletion_target(name))


def dataset_versions_to_delete() -> list[str]:
    """Include dated versions even when their crop layout is incomplete."""
    return sorted(path.name for path in VERSIONS_DIR.iterdir() if path.is_dir() and is_dated_version(path.name)) if VERSIONS_DIR.is_dir() else []


def delete_all_dataset_versions() -> list[str]:
    return delete_dataset_versions(dataset_versions_to_delete())


def delete_dataset_versions(names: list[str]) -> list[str]:
    """Delete only the selected dated versions, validating the entire batch first."""
    names = list(dict.fromkeys(names))
    # Check every target before removing the first one. A running training or
    # an invalid path must not cause only part of the batch to be deleted.
    targets = [_dataset_deletion_target(name) for name in names]
    for target in targets:
        shutil.rmtree(target)
    return names


def recorded_dataset_label(name: str) -> str:
    """Resolve historical names through version metadata without changing old run records."""
    for directory in VERSIONS_DIR.glob("*"):
        if not directory.is_dir() or not is_dated_version(directory.name):
            continue
        try:
            metadata = json.loads((directory / "dataset_version.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if name in metadata.get("legacy_names", []):
            return dataset_version_label(directory.name)
    return dataset_version_label(name)


def dataset_fingerprint(directory: Path) -> str:
    """Include the split, class, filename and file contents in the identity."""
    digest = hashlib.sha256()
    digest.update((directory.parent / "classes.txt").read_bytes())
    for path in sorted(directory.rglob("*.png")):
        digest.update(path.relative_to(directory).as_posix().encode())
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()
