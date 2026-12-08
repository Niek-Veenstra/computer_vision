"""Validate ingestion and launch contracts without fitting any model."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from spatial_relation.dataset import read_dataset
from spatial_relation.model_training import evaluate, start_training


def fixture():
    # Tiny geometry fixtures for validation, never used to fit a model.
    return {'schema_version': 1, **{
        split: [{'source_box': [0, 0, 10, 20], 'target_box': [12, 0, 20, 10],
                 'label': label, 'expression_id': split + str(i)}
                for i, label in enumerate(('RIGHT', 'SUPERSCRIPT', 'NONE'))]
        for split in ('train', 'val')
    }}


class SpatialTrainingTests(unittest.TestCase):
    def test_dataset_contract_and_group_leakage(self):
        document = fixture()
        data = read_dataset(json.dumps(document).encode())
        self.assertEqual(data['train'][0].shape, (3, 8))
        np.testing.assert_array_equal(data['train'][1], [0, 1, 2])
        self.assertTrue(data['has_expression_ids'])
        document['val'][0]['expression_id'] = 'train0'
        with self.assertRaisesRegex(ValueError, 'expression_id'):
            read_dataset(json.dumps(document).encode())

    def test_reject_bad_labels_missing_classes_and_invalid_geometry(self):
        for change in ('label', 'classes', 'box', 'split'):
            document = fixture()
            if change == 'label':
                document['train'][0]['label'] = 1.0
            elif change == 'classes':
                document['train'].pop()
            elif change == 'box':
                document['train'][0]['source_box'] = [0, 0, 0, 0]
            else:
                document['val'] = []
            with self.subTest(change=change), self.assertRaises(ValueError):
                read_dataset(json.dumps(document).encode())

    def test_metrics(self):
        result = evaluate(np.array([0, 1, 2]), np.eye(3))
        self.assertEqual(result['accuracy'], 1.0)
        self.assertEqual(result['macro_f1'], 1.0)
        self.assertEqual(result['balanced_accuracy'], 1.0)

    def test_launch_freezes_dataset_and_records_settings_without_training(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset = root / 'ml_data/spatial_relations/labeled.json'
            dataset.parent.mkdir(parents=True)
            dataset.write_text(json.dumps(fixture()))
            with patch('spatial_relation.model_training.PROJECT_ROOT', root), \
                 patch('spatial_relation.model_training.RUNS_ROOT', root / 'runs/spatial_relation'), \
                 patch('spatial_relation.model_training.subprocess.Popen') as launch:
                run = start_training(dataset, epochs=7, seed=4, learning_rate=0.002)
            record = json.loads((run / 'metadata.json').read_text())
            self.assertEqual(record['epochs'], 7)
            self.assertEqual(record['learning_rate'], 0.002)
            self.assertEqual(Path(record['snapshot_path']).read_bytes(), dataset.read_bytes())
            self.assertEqual(json.loads((run / 'status.json').read_text())['state'], 'starting')
            self.assertIn('spatial_relation.model_training', launch.call_args.args[0])
            self.assertFalse((run / 'final.keras').exists())

    def test_empty_dashboard_disables_training(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_string('''
from pathlib import Path
from unittest.mock import patch
import tempfile
from spatial_relation.dashboard import render_training
with tempfile.TemporaryDirectory() as directory:
    with patch('spatial_relation.dashboard.DATA_ROOT', Path(directory)), patch('spatial_relation.dashboard.RUNS_ROOT', Path(directory)):
        render_training()
''', default_timeout=30).run()
        self.assertFalse(app.exception)
        button = next(b for b in app.button if b.label == 'Start MLP-training')
        self.assertTrue(button.disabled)


if __name__ == '__main__':
    unittest.main()
