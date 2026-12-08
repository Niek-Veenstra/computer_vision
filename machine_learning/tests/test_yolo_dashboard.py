import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

from yolo.dataset import build_dataset, inspect_dataset
from yolo.model_training import start_training


class YoloDatasetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'ml_data/source'
        (self.source / 'images').mkdir(parents=True)
        (self.source / 'labels').mkdir()
        (self.source / 'classes.txt').write_text('0\n1\n')
        # Tiny image fixtures for dataset plumbing; no training is performed.
        for i in range(4):
            Image.new('RGB', (32, 32), (100 + i, 120, 130)).save(self.source / 'images' / f'{i}.png')
            (self.source / 'labels' / f'{i}.txt').write_text('1 0.5 0.5 0.5 0.5\n')

    def test_build_and_launch_preserve_sources_and_single_class(self):
        before = {p: p.read_bytes() for p in self.source.rglob('*') if p.is_file()}
        destination = build_dataset(self.source, versions_dir=self.root / 'ml_data/versions')
        counts, _ = inspect_dataset(destination)
        self.assertEqual(counts['train']['images'], 3)
        self.assertEqual(counts['val']['images'], 1)
        for path in (destination / 'labels').glob('*/*.txt'):
            self.assertTrue(path.read_text().startswith('0 '))
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)
        weights = self.root / 'initial.pt'
        weights.write_bytes(b'launch fixture only')
        with patch('yolo.model_training.ROOT', self.root), patch('yolo.model_training.RUNS', self.root / 'runs/detect'), patch('yolo.model_training.subprocess.Popen') as launch:
            run = start_training(destination, weights, epochs=3)
        self.assertTrue(launch.called)
        self.assertEqual(json.loads((run / 'metadata.json').read_text())['epochs'], 3)
        self.assertEqual((run / 'initial.pt').read_bytes(), weights.read_bytes())
        self.assertFalse((run / 'weights/best.pt').exists())

    def test_duplicate_sources_never_cross_splits(self):
        (self.source / 'images/duplicate.png').write_bytes((self.source / 'images/0.png').read_bytes())
        (self.source / 'labels/duplicate.txt').write_bytes((self.source / 'labels/0.txt').read_bytes())
        destination = build_dataset(self.source, versions_dir=self.root / 'ml_data/versions')
        metadata = json.loads((destination / 'dataset_version.json').read_text())
        self.assertEqual(metadata['duplicate_images_removed'], 1)
        self.assertEqual(len(metadata['entries']), 4)
        inspect_dataset(destination)

    def test_zip_and_bad_annotation(self):
        archive = self.root / 'export.zip'
        with zipfile.ZipFile(archive, 'w') as bundle:
            for path in self.source.rglob('*'):
                if path.is_file():
                    bundle.write(path, path.relative_to(self.source))
        destination = build_dataset(archive, versions_dir=self.root / 'ml_data/versions')
        inspect_dataset(destination)
        (self.source / 'labels/0.txt').write_text('1 0.99 0.99 0.5 0.5')
        with self.assertRaises(ValueError):
            build_dataset(self.source, versions_dir=self.root / 'ml_data/bad')
        self.assertEqual(list((self.root / 'ml_data/bad').iterdir()), [])
        with zipfile.ZipFile(archive, 'w') as bundle:
            bundle.writestr('../outside.txt', 'bad')
        with self.assertRaises(ValueError):
            build_dataset(archive, versions_dir=self.root / 'ml_data/bad')

    def test_empty_ui_disables_training(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_string('''
from pathlib import Path
from unittest.mock import patch
import tempfile
from yolo.dashboard import render_yolo
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    with patch('yolo.dashboard.ROOT', root), patch('yolo.dashboard.VERSIONS', root / 'versions'), patch('yolo.dashboard.RUNS', root / 'runs'):
        render_yolo()
''', default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual([tab.label for tab in app.tabs], ['Dataset', 'Model trainen', 'Training runs'])
        self.assertTrue(next(button for button in app.button if button.label == 'Start YOLO-training').disabled)


if __name__ == '__main__':
    unittest.main()
