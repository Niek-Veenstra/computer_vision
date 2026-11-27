"""Run a fixed-dataset, two-seed comparison through the registered trainer.

Requires the dated-dataset version of symbol_classifier.model_training.
Run from the active project root with its Python environment.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime
from statistics import mean, stdev


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-version', required=True)
    parser.add_argument('--epochs', type=int, default=25)
    args = parser.parse_args()
    from symbol_classifier.dataset_versions import dataset_fingerprint, dataset_details
    data = Path('ml_data/dataset_versions/symbols_and_operators') / args.dataset_version / 'classifier'
    details = dataset_details(data)
    fingerprint = dataset_fingerprint(data)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    output = Path('runs/architecture_comparisons') / stamp
    output.mkdir(parents=True, exist_ok=False)
    manifest = dict(dataset_version=args.dataset_version, fingerprint=fingerprint,
                    counts=details['counts'], epochs=args.epochs, seeds=[42, 123],
                    learning_rate=0.001, batch_size=32, runs=[], process_id=os.getpid())

    def save():
        temp = output / 'comparison.json.tmp'
        temp.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        temp.replace(output / 'comparison.json')

    save()
    for seed in manifest['seeds']:
        for model in ('cnn_v1', 'cnn_v1_small_dense', 'cnn_v1_extra_pool', 'cnn_v2_gap_no_bn'):
            if dataset_fingerprint(data) != fingerprint:
                raise RuntimeError('Dataset changed during comparison')
            run = Path('runs/models') / model / f'{stamp}-comparison-s{seed}'
            entry = dict(model=model, seed=seed, run_dir=str(run), state='running')
            manifest['runs'].append(entry)
            save()
            command = [sys.executable, '-m', 'symbol_classifier.model_training',
                       '--model', model, '--seed', str(seed), '--epochs', str(args.epochs),
                       '--batch-size', '32', '--learning-rate', '0.001',
                       '--data-dir', str(data.resolve()), '--dataset-version', args.dataset_version,
                       '--run-dir', str(run.resolve())]
            env = dict(os.environ, TF_NUM_INTRAOP_THREADS='4', TF_NUM_INTEROP_THREADS='2')
            with (output / f'{model}-s{seed}.log').open('w', encoding='utf-8') as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=env)
            entry['state'] = 'completed' if result.returncode == 0 else 'failed'
            if result.returncode == 0:
                metrics = json.loads((run / 'metrics.json').read_text())
                metadata = json.loads((run / 'metadata.json').read_text())
                entry['metrics'] = metrics
                entry['parameters'] = metadata['parameters']
                names = metadata['class_names']
                symbols = metadata['class_symbols']
                indices = {symbols[int(name.split('_')[1])]: i for i, name in enumerate(names)}
                entry['confusions_to_zero'] = {
                    source: metrics['confusion'][indices[source]][indices['0']]
                    for source in ('4', '6')}
            save()
            print(model, seed, entry['state'], flush=True)
    manifest['summary'] = {}
    for model in sorted({run['model'] for run in manifest['runs']}):
        completed = [run for run in manifest['runs'] if run['model'] == model and run['state'] == 'completed']
        if not completed:
            continue
        manifest['summary'][model] = {
            key: dict(mean=mean(values), std=stdev(values) if len(values) > 1 else None)
            for key in ('accuracy', 'balanced_accuracy', 'macro_f1')
            for values in [[run['metrics'][key] for run in completed]]}
    manifest['state'] = 'completed' if all(run['state'] == 'completed' for run in manifest['runs']) else 'failed'
    save()
    print(output, flush=True)


if __name__ == '__main__':
    main()
