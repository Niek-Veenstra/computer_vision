import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime

from symbol_classifier.dataset_versions import available_training_datasets, dataset_details, dataset_fingerprint, dataset_version_label, delete_dataset_version, delete_dataset_versions, delete_all_dataset_versions, set_dataset_display_name
from dataset.util.import_symbol_dataset import export_timestamp, import_dataset


class DatasetVersionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "classes.txt").write_text("*\n-\n")
        self.dataset = self.root / "classifier"
        for split in ("train", "val"):
            for index in (0, 1):
                directory = self.dataset / split / f"class_{index}"
                directory.mkdir(parents=True)
                (directory / "sample.png").write_bytes(b"sample")

    def test_counts_and_missing_class(self):
        self.assertEqual(dataset_details(self.dataset)["counts"]["train"], {"class_0": 1, "class_1": 1})
        (self.dataset / "val/class_1/sample.png").unlink()
        with self.assertRaises(ValueError):
            dataset_details(self.dataset)

    def test_name_persists_without_changing_id_or_dataset_contents(self):
        import json
        import shutil
        versions = self.root / 'versions'
        version = versions / '20320203-1405'
        shutil.copytree(self.dataset, version / 'classifier')
        (version / 'classes.txt').write_text('*\n-\n')
        (version / 'dataset_version.json').write_text('{"version":"20320203-1405","exported_at":"2032-02-03T14:05"}')
        original_fingerprint = dataset_fingerprint(version / 'classifier')
        with patch('symbol_classifier.dataset_versions.VERSIONS_DIR', versions):
            set_dataset_display_name(version.name, '  Zonder lijnfilter  ')
            self.assertEqual(dataset_version_label(version.name), 'Zonder lijnfilter · 03-02-2032 14:05')
            self.assertEqual(list(available_training_datasets()), ['20320203-1405'])
            self.assertEqual(json.loads((version / 'dataset_version.json').read_text())['exported_at'], '2032-02-03T14:05')
            self.assertEqual(dataset_fingerprint(version / 'classifier'), original_fingerprint)
            set_dataset_display_name(version.name, '')
            self.assertEqual(dataset_version_label(version.name), '03-02-2032 14:05')
            with self.assertRaises(ValueError):
                set_dataset_display_name('../outside', 'Bad')
            with self.assertRaises(ValueError):
                set_dataset_display_name(version.name, 'a' * 121)

    def test_fingerprint_tracks_contents_and_split(self):
        initial = dataset_fingerprint(self.dataset)
        self.assertEqual(initial, dataset_fingerprint(self.dataset))
        image = self.dataset / "val/class_0/sample.png"
        image.write_bytes(b"changed")
        changed = dataset_fingerprint(self.dataset)
        self.assertNotEqual(initial, changed)
        image.rename(self.dataset / "train/class_0/extra.png")
        self.assertNotEqual(changed, dataset_fingerprint(self.dataset))

    def test_discovery_accepts_future_version_without_code_changes(self):
        versions = self.root / "versions"
        versions.mkdir()
        import shutil
        for name, stamp in (("20310101-1200", "2031-01-01T12:00"), ("20320203-1405", "2032-02-03T14:05")):
            target = versions / name
            shutil.copytree(self.root / "classifier", target / "classifier")
            (target / "classes.txt").write_text("*\n-\n")
            (target / "dataset_version.json").write_text('{"exported_at": "' + stamp + '"}')
        (versions / ".incomplete").mkdir()
        (versions / "undated_dataset").mkdir()
        with patch('symbol_classifier.dataset_versions.VERSIONS_DIR', versions):
            self.assertEqual(list(available_training_datasets()), ["20320203-1405", "20310101-1200"])
        self.assertEqual(dataset_version_label("20320203-1405"), "03-02-2032 14:05")

    def test_export_date_and_reject_zip_traversal(self):
        self.assertEqual(export_timestamp(Path("project-1-at-2032-02-03-14-05-abcd.zip")), datetime(2032, 2, 3, 14, 5))
        import zipfile
        archive = self.root / "unsafe.zip"
        with zipfile.ZipFile(archive, "w") as export:
            export.writestr("../escape.txt", "bad")
        with self.assertRaises(ValueError):
            import_dataset(archive, datetime(2032, 2, 3, 14, 5), self.root / "versions")
        self.assertFalse((self.root / "versions/20320203-1405").exists())

    def test_identical_imports_are_separate_versions(self):
        import io
        import zipfile
        from PIL import Image
        image = io.BytesIO()
        Image.new('RGB', (100, 100), 'white').save(image, format='PNG')
        archive = self.root / 'export.zip'
        with zipfile.ZipFile(archive, 'w') as export:
            export.writestr('classes.txt', '*\n-\n')
            export.writestr('images/page.png', image.getvalue())
            export.writestr('labels/page.txt', '0 0.2 0.2 0.1 0.1\n0 0.4 0.2 0.1 0.1\n1 0.6 0.2 0.1 0.1\n1 0.8 0.2 0.1 0.1\n')
        with patch('dataset.util.import_symbol_dataset.available_training_datasets', return_value={}):
            first = import_dataset(archive, datetime(2032, 2, 3, 14, 5), self.root / 'versions')
            second = import_dataset(archive, datetime(2032, 2, 3, 14, 5), self.root / 'versions')
            directory_import = import_dataset(first, versions_dir=self.root / 'versions')
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_dir() and second.is_dir())
        self.assertEqual(dataset_fingerprint(first / 'classifier'), dataset_fingerprint(second / 'classifier'))
        self.assertEqual(dataset_fingerprint(first / 'classifier'), dataset_fingerprint(directory_import / 'classifier'))

    def test_delete_only_selected_dated_directory(self):
        import shutil
        versions = self.root / 'versions'
        target = versions / '20320203-1405'
        other = versions / '20310101-1200'
        shutil.copytree(self.dataset, target / 'classifier')
        other.mkdir()
        with patch('symbol_classifier.dataset_versions.VERSIONS_DIR', versions):
            with self.assertRaises(ValueError):
                delete_dataset_version('../classifier')
            with self.assertRaises(ValueError):
                delete_dataset_version('')
            delete_dataset_version(target.name)
        self.assertFalse(target.exists())
        self.assertTrue(other.exists())
        self.assertTrue(self.dataset.exists())

    def test_delete_all_removes_only_dated_versions(self):
        versions = self.root / 'versions'
        for name in ('20310101-1200', '20320203-1405', 'unrelated', '.import-in-progress'):
            (versions / name).mkdir(parents=True)
            (versions / name / 'example.txt').write_text('test')
        with patch('symbol_classifier.dataset_versions.VERSIONS_DIR', versions):
            removed = delete_all_dataset_versions()
        self.assertEqual(removed, ['20310101-1200', '20320203-1405'])
        self.assertEqual({path.name for path in versions.iterdir()}, {'unrelated', '.import-in-progress'})
        self.assertTrue(self.dataset.exists())

    def test_batch_deletes_only_selection_and_handles_duplicates(self):
        versions = self.root / 'versions'
        names = ['20310101-1200', '20320203-1405', '20330304-1506']
        for name in names:
            (versions / name).mkdir(parents=True)
        with patch('symbol_classifier.dataset_versions.VERSIONS_DIR', versions):
            self.assertEqual(delete_dataset_versions([]), [])
            removed = delete_dataset_versions([names[0], names[2], names[0]])
        self.assertEqual(removed, [names[0], names[2]])
        self.assertEqual([p.name for p in versions.iterdir()], [names[1]])

    def test_batch_validates_all_paths_before_deletion(self):
        versions = self.root / 'versions'
        target = versions / '20310101-1200'
        target.mkdir(parents=True)
        with patch('symbol_classifier.dataset_versions.VERSIONS_DIR', versions):
            with self.assertRaises(ValueError):
                delete_dataset_versions([target.name, '../classifier'])
        self.assertTrue(target.is_dir())

    def test_delete_all_checks_running_training_before_removing_anything(self):
        versions = self.root / 'versions'
        for name in ('20310101-1200', '20320203-1405'):
            (versions / name).mkdir(parents=True)
        models = self.root / 'models'
        status = models / 'cnn_v1' / 'run' / 'status.json'
        status.parent.mkdir(parents=True)
        status.write_text('{"state":"running","dataset_version":"20320203-1405"}')
        with patch('symbol_classifier.dataset_versions.VERSIONS_DIR', versions), patch('symbol_classifier.dataset_versions.MODEL_RUNS_DIR', models):
            with self.assertRaisesRegex(ValueError, 'lopende training'):
                delete_all_dataset_versions()
        self.assertTrue((versions / '20310101-1200').is_dir())
        self.assertTrue((versions / '20320203-1405').is_dir())
        self.assertTrue(status.is_file())


if __name__ == "__main__":
    unittest.main()
