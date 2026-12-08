"""Launch and monitor isolated Ultralytics detection training runs."""

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback

from .dataset import ROOT, inspect_dataset

RUNS = ROOT / 'runs/detect'


def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2), encoding='utf-8')
    temporary.replace(path)


def start_training(dataset: Path, weights: Path, *, epochs=100, batch_size=8, image_size=640, seed=42, device='cpu') -> Path:
    dataset, weights = dataset.resolve(), weights.resolve()
    if not dataset.is_relative_to((ROOT / 'ml_data').resolve()):
        raise ValueError('Dataset moet onder ml_data staan.')
    if not weights.is_file() or weights.suffix != '.pt' or not weights.is_relative_to(ROOT):
        raise ValueError('Kies lokale .pt-startgewichten binnen het project.')
    if not (1 <= epochs <= 1000 and 1 <= batch_size <= 128 and image_size >= 128 and image_size <= 1536 and image_size % 32 == 0 and 0 <= seed <= 2**31-1):
        raise ValueError('Ongeldige trainingsinstellingen.')
    if device not in {'cpu', '0'}:
        raise ValueError('Kies CPU of CUDA GPU 0.')
    counts, digest = inspect_dataset(dataset)
    run = RUNS / ('yolo-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    run.mkdir(parents=True, exist_ok=False)
    # Keep a stable copy of starting weights; existing checkpoints are untouched.
    import shutil
    shutil.copy2(weights, run / 'initial.pt')
    metadata = dict(run_id=run.name, dataset_path=str(dataset), dataset_sha256=digest,
                    weights_source=str(weights), weights_sha256=hashlib.sha256((run / 'initial.pt').read_bytes()).hexdigest(),
                    counts=counts, epochs=int(epochs), batch_size=int(batch_size), image_size=int(image_size),
                    seed=int(seed), device=device, started_at=datetime.now().isoformat())
    write_json(run / 'metadata.json', metadata)
    write_json(run / 'status.json', {**metadata, 'state': 'starting', 'current_epoch': 0})
    try:
        with (run / 'training.log').open('w', encoding='utf-8') as log:
            subprocess.Popen([sys.executable, '-m', 'yolo.model_training', '--run-dir', str(run)],
                             cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError as error:
        write_json(run / 'status.json', {**metadata, 'state': 'failed', 'error': str(error)})
        raise
    return run


def train(run: Path):
    run = run.resolve()
    if run.parent != RUNS.resolve():
        raise ValueError('Run moet direct onder runs/detect staan.')
    metadata = json.loads((run / 'metadata.json').read_text())
    base = {**metadata, 'process_id': os.getpid()}
    def status(state, **extra):
        write_json(run / 'status.json', {**base, 'state': state, 'updated_at': datetime.now().isoformat(), **extra})
    try:
        status('starting', current_epoch=0)
        from ultralytics import YOLO
        dataset = Path(metadata['dataset_path'])
        _, digest = inspect_dataset(dataset)
        if digest != metadata['dataset_sha256']:
            raise ValueError('Dataset gewijzigd sinds het starten.')
        model = YOLO(str(run / 'initial.pt'))
        if model.task != 'detect':
            raise ValueError('Startgewichten moeten een detectiemodel zijn.')
        def progress(trainer):
            status('running', current_epoch=trainer.epoch + 1,
                   metrics={key: float(value) for key, value in trainer.metrics.items()})
        model.add_callback('on_fit_epoch_end', progress)
        status('running', current_epoch=0)
        result = model.train(data=str(dataset / 'dataset.yaml'), epochs=metadata['epochs'],
                             batch=metadata['batch_size'], imgsz=metadata['image_size'], seed=metadata['seed'],
                             device=metadata['device'], project=str(RUNS), name=run.name,
                             exist_ok=True, workers=0, patience=20, plots=True)
        checkpoint = run / 'weights/best.pt'
        if not checkpoint.is_file():
            raise ValueError('Training heeft geen best.pt opgeleverd.')
        previous = json.loads((run / 'status.json').read_text())
        metrics = {key: float(value) for key, value in result.results_dict.items()}
        write_json(run / 'evaluation.json', metrics)
        status('completed', current_epoch=previous.get('current_epoch', 0), metrics=metrics, model_path=str(checkpoint))
    except BaseException as error:
        status('failed', error=str(error))
        traceback.print_exc()
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    train(parser.parse_args().run_dir)
