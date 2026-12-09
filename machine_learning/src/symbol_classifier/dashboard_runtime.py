"""Discover model runs and manage their training processes and saved artifacts."""

import ctypes
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from symbol_classifier import MODEL_LABELS
from symbol_classifier.dashboard_config import (
    DETECTOR_RUNS_DIR,
    MODEL_PATH,
    MODEL_RUNS_DIR,
    PROJECT_ROOT,
)
from symbol_classifier.dataset_versions import dataset_details, recorded_dataset_label


def read_json(path: Path) -> dict:
    """Read an optional run artifact; tolerate files still being written by training."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def write_json(path: Path, value: dict) -> None:
    """Replace status atomically so concurrent dashboard reads see complete JSON."""
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary_path.replace(path)


def available_trained_models() -> dict[str, dict]:
    """List the protected baseline and saved final models, newest runs first."""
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
    """Read run status files independently of whether a final model already exists."""
    statuses = [
        (path, read_json(path)) for path in MODEL_RUNS_DIR.glob("*/*/status.json")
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
    """Launch training outside Streamlit's rerun lifecycle in a unique run directory."""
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
                "Dataset": recorded_dataset_label(
                    status.get("dataset_version", "Niet vastgelegd")
                ),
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
    """Check process liveness without treating an access-denied response as exit."""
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
    """Stop an active managed run and retain its checkpoints, history and logs."""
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
        raise ValueError(
            "Deze run bevat geen geldig proces-ID en kan niet worden gestopt."
        )

    try:
        os.kill(process_id, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except OSError as error:
        latest_status = read_json(resolved_status_path)
        if latest_status.get("state") in {"completed", "failed", "stopped"}:
            return latest_status
        raise RuntimeError(
            f"Proces {process_id} kon niet worden gestopt: {error}"
        ) from error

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
    """Delete only a run two levels below runs/models; reject the baseline path."""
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
