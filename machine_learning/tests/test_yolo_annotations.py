import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

from dataset.util.yolo_annotations import parse_annotation, normalize_label_files
from dataset.util.import_symbol_dataset import import_dataset


class AnnotationImportTests(unittest.TestCase):
    def test_rotated_quadrilateral_envelope(self):
        parsed = parse_annotation('2 0.5 0.1 0.8 0.5 0.5 0.9 0.2 0.5')
        self.assertEqual(parsed[0], 2)
        for actual, expected in zip(parsed[1:], (.5,.5,.6,.8)):
            self.assertAlmostEqual(actual, expected)

    def test_invalid_annotation_reports_location(self):
        for line in ('0 .1 .2 .3 .4 .5', '0 nan .5 .2 .2', '0 -.1 .5 .2 .2', '0 .5 .5 0 .2'):
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, 'page.txt, line 3'):
                parse_annotation(line, 'page.txt, line 3')

    def test_mixed_import_preserves_originals_and_creates_correct_crops(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'export.zip'
            image = io.BytesIO()
            Image.new('RGB',(100,80),'white').save(image,format='PNG')
            labels = (
                '0 .1 .1 .3 .1 .3 .4 .1 .4\n'
                '0 .5 .5 .2 .2\n'
                '1 .6 .1 .8 .3 .6 .5 .4 .3\n'
                '1 .1 .6 .4 .6 .2 .9\n'
            )
            with zipfile.ZipFile(archive,'w') as export:
                export.writestr('images/page.png',image.getvalue())
                export.writestr('labels/page.txt',labels)
                export.writestr('classes.txt','*\n-\n')
            with patch('dataset.util.import_symbol_dataset.available_training_datasets',return_value={}):
                destination = import_dataset(archive,versions_dir=root/'versions')
            self.assertEqual((destination/'original_labels/page.txt').read_bytes(),labels.encode())
            self.assertTrue(all(len(line.split())==5 for line in (destination/'labels/page.txt').read_text().splitlines()))
            expected_sizes = {0:(20,24),1:(20,16),2:(40,32),3:(30,24)}
            crops = list((destination/'classifier').rglob('*.png'))
            self.assertEqual(len(crops),4)
            for path in crops:
                with Image.open(path) as crop:
                    self.assertEqual(crop.size,expected_sizes[int(path.stem.split('_')[-1])])
            metadata = json.loads((destination/'dataset_version.json').read_text())
            self.assertEqual(metadata['annotations']['source_annotations'],{'polygon':3,'bbox':1})
            self.assertEqual(metadata['counts'],{'train':2,'val':2})

    def test_existing_bbox_file_remains_byte_identical(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'labels').mkdir()
            original = b'0 0.5 0.5 0.2 0.4\r\n'
            (root/'labels/page.txt').write_bytes(original)
            normalize_label_files(root)
            self.assertEqual((root/'labels/page.txt').read_bytes(),original)
            self.assertFalse((root/'original_labels').exists())


if __name__=='__main__':
    unittest.main()
