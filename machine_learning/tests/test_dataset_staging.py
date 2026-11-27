import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from dataset.util.staging import dataset_staging_directory


class DatasetStagingTests(unittest.TestCase):
    def test_hidden_sibling_is_published_without_being_cleaned_up(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'versions'
            destination = root / '20320101-1200'
            with dataset_staging_directory(root, '.import-') as stage:
                self.assertEqual(stage.parent, root)
                self.assertTrue(stage.name.startswith('.import-'))
                (stage / 'example.txt').write_text('ready')
                stage.rename(destination)
            self.assertEqual((destination / 'example.txt').read_text(), 'ready')

    def test_failure_cleans_only_staging_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'existing').mkdir()
            with self.assertRaises(RuntimeError):
                with dataset_staging_directory(root, '.transform-') as stage:
                    (stage / 'partial.txt').write_text('partial')
                    raise RuntimeError('failed')
            self.assertEqual([path.name for path in root.iterdir()], ['existing'])

    @unittest.skipUnless(os.name == 'nt', 'Windows inherited dataset permissions')
    def test_windows_staging_and_published_files_keep_acl_inheritance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'versions'
            with dataset_staging_directory(root, '.import-') as stage:
                file = stage / 'example.txt'
                file.write_text('shared according to parent permissions')
                for path in (stage, file):
                    quoted = str(path).replace("'", "''")
                    result = subprocess.run(['powershell.exe', '-NoProfile', '-Command', f"(Get-Acl -LiteralPath '{quoted}').AreAccessRulesProtected"], capture_output=True, text=True, check=True)
                    self.assertEqual(result.stdout.strip(), 'False')


if __name__ == '__main__':
    unittest.main()
