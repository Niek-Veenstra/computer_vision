"""Background training of the relation MLP on supplied labeled pairs."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback

import numpy as np

from .dataset import DATA_ROOT, read_dataset
from .features import FEATURE_NAMES
from .model import RELATION_CLASSES, build_mlp, save_model

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNS_ROOT = PROJECT_ROOT / 'runs/spatial_relation'


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2), encoding='utf-8')
    temporary.replace(path)


def start_training(dataset_path: Path, *, epochs=25, batch_size=32, seed=42, learning_rate=0.001) -> Path:
    import math

    if not (type(epochs) is int and 1 <= epochs <= 1000 and type(batch_size) is int and 1 <= batch_size <= 4096
            and type(seed) is int and 0 <= seed <= 2**31 - 1 and math.isfinite(learning_rate) and 0 < learning_rate <= 0.1):
        raise ValueError('Ongeldige trainingsinstellingen.')
    path = dataset_path.resolve()
    if not path.is_relative_to((PROJECT_ROOT / DATA_ROOT).resolve()):
        raise ValueError('De relatiedataset moet onder ml_data/spatial_relations staan.')
    data = path.read_bytes()
    dataset = read_dataset(data)
    # Freeze input under ml_data so future edits cannot change a running experiment.
    snapshot = PROJECT_ROOT / DATA_ROOT / '.snapshots' / (dataset['sha256'] + '.json')
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    if snapshot.exists():
        if snapshot.read_bytes() != data:
            raise ValueError('Dataset-snapshot wijkt af van de verwachte hash.')
    else:
        with snapshot.open('xb') as file:
            file.write(data)
    run = RUNS_ROOT / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    run.mkdir(parents=True, exist_ok=False)
    metadata = dict(run_id=run.name, model_name='spatial_relation_mlp_v1',
                    dataset_path=str(path), snapshot_path=str(snapshot), dataset_sha256=dataset['sha256'],
                    counts=dataset['counts'], classes=list(RELATION_CLASSES), features=list(FEATURE_NAMES),
                    epochs=epochs, batch_size=batch_size, seed=seed, learning_rate=learning_rate,
                    started_at=datetime.now().isoformat())
    write_json(run / 'metadata.json', metadata)
    write_json(run / 'status.json', {**metadata, 'state': 'starting', 'current_epoch': 0})
    try:
        with (run / 'training.log').open('w', encoding='utf-8') as log:
            subprocess.Popen([sys.executable, '-m', 'spatial_relation.model_training', '--run-dir', str(run)],
                             cwd=PROJECT_ROOT, stdout=log, stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError as error:
        write_json(run / 'status.json', {**metadata, 'state': 'failed', 'error': str(error)})
        raise
    return run


def evaluate(actual, probabilities) -> dict:
    predicted = np.argmax(probabilities, axis=1)
    confusion = np.zeros((3, 3), dtype=np.int64)
    np.add.at(confusion, (actual, predicted), 1)
    support, predicted_count = confusion.sum(axis=1), confusion.sum(axis=0)
    correct = np.diag(confusion)
    precision = np.divide(correct, predicted_count, out=np.zeros(3), where=predicted_count > 0)
    recall = np.divide(correct, support, out=np.zeros(3), where=support > 0)
    f1 = np.divide(2 * precision * recall, precision + recall, out=np.zeros(3), where=precision + recall > 0)
    return dict(accuracy=float(np.mean(actual == predicted)), macro_f1=float(f1.mean()),
                balanced_accuracy=float(recall[support > 0].mean()), confusion=confusion.tolist(),
                per_class=[dict(relation=label, support=int(support[i]), precision=float(precision[i]),
                                recall=float(recall[i]), f1=float(f1[i])) for i, label in enumerate(RELATION_CLASSES)])


def train(run: Path) -> None:
    run = run.resolve()
    if run.parent != RUNS_ROOT.resolve() or run.is_symlink():
        raise ValueError('Run moet direct onder runs/spatial_relation staan.')
    metadata = json.loads((run / 'metadata.json').read_text(encoding='utf-8'))
    base = {**metadata, 'process_id': os.getpid()}
    def status(state, **extra):
        write_json(run / 'status.json', {**base, 'state': state, 'updated_at': datetime.now().isoformat(), **extra})
    try:
        status('starting', current_epoch=0)
        from tensorflow import keras
        dataset = read_dataset(Path(metadata['snapshot_path']).read_bytes())
        if dataset['sha256'] != metadata['dataset_sha256']:
            raise ValueError('Dataset hash changed.')
        keras.utils.set_random_seed(metadata['seed'])
        model = build_mlp(metadata['learning_rate'])
        history_rows = []
        class Progress(keras.callbacks.Callback):
            def on_epoch_end(self, epoch, logs=None):
                values = {key: float(value) for key, value in (logs or {}).items()}
                history_rows.append({'epoch': epoch + 1, **values})
                write_json(run / 'history.json', {'epochs': history_rows})
                status('running', current_epoch=epoch + 1, latest_metrics=values)
        status('running', current_epoch=0)
        model.fit(*dataset['train'], validation_data=dataset['val'], epochs=metadata['epochs'],
                  batch_size=metadata['batch_size'], verbose=2,
                  callbacks=[keras.callbacks.TerminateOnNaN(), Progress(),
                             keras.callbacks.EarlyStopping(monitor='val_loss', patience=5, restore_best_weights=True)])
        if any(not np.isfinite(row['loss']) or not np.isfinite(row['val_loss']) for row in history_rows):
            raise ValueError('Training produced nonfinite loss.')
        probabilities = model.predict(dataset['val'][0], batch_size=metadata['batch_size'], verbose=0)
        if not np.isfinite(probabilities).all():
            raise ValueError('Model produced nonfinite probabilities.')
        metrics = evaluate(dataset['val'][1], probabilities)
        best_epoch = 1 + int(np.argmin([row['val_loss'] for row in history_rows]))
        save_model(model, run / 'final.keras')
        write_json(run / 'evaluation.json', metrics)
        status('completed', current_epoch=len(history_rows), best_epoch=best_epoch, metrics=metrics)
    except BaseException as error:
        status('failed', error=str(error))
        traceback.print_exc()
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    train(parser.parse_args().run_dir)
