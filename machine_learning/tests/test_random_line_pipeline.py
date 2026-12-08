import json
from pathlib import Path
import random
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

from dataset.util.augment_random_lines import draw_random_lines
from dataset.util.transform_dataset_pipeline import apply_mutation, transform_dataset_pipeline


class RandomLinePipelineTests(unittest.TestCase):
    def test_preview_matches_saved_train_and_validation_is_byte_identical(self):
        with tempfile.TemporaryDirectory(dir='ml_data') as temporary:
            root = Path(temporary)
            source = root / 'source' / 'classifier'
            for split in ('train', 'val'):
                folder = source / split / 'class_0'
                folder.mkdir(parents=True)
                image = Image.new('RGB', (120, 160), 'white')
                ImageDraw.Draw(image).ellipse((25, 30, 95, 130), outline='blue', width=4)
                image.save(folder / 'example.png')
            (source.parent / 'classes.txt').write_text('0\n', encoding='utf-8')
            original = {p.relative_to(source): p.read_bytes() for p in source.rglob('*.png')}
            operation = {'name': 'random_lines', 'parameters': {'seed': 123, 'min_width_percent': 2.0}}
            destination = transform_dataset_pipeline(source, [operation], versions_dir=root / 'versions')
            key = 'train/class_0/example.png'
            with Image.open(source / key) as image:
                preview = apply_mutation(image, operation, image_key=key)
                repeated = apply_mutation(image, operation, image_key=key)
                different = apply_mutation(image, operation, image_key='train/class_0/other.png')
            with Image.open(destination / 'classifier' / key) as saved:
                np.testing.assert_array_equal(np.asarray(saved), np.asarray(preview))
            np.testing.assert_array_equal(np.asarray(repeated), np.asarray(preview))
            self.assertFalse(np.array_equal(np.asarray(different), np.asarray(preview)))
            for relative, content in original.items():
                self.assertEqual((source / relative).read_bytes(), content)
                if relative.parts[0] == 'val':
                    self.assertEqual((destination / 'classifier' / relative).read_bytes(), content)
            record = json.loads((destination / 'dataset_version.json').read_text())
            operation_record = record['transforms'][-1]['operations'][0]
            self.assertEqual(operation_record['images_changed'], 1)
            self.assertEqual(operation_record['scope'], 'classifier/train only')
            self.assertEqual(operation_record['parameters']['max_width_percent'], 3.0)
            with Image.open(source / key) as image:
                np.testing.assert_array_equal(
                    np.asarray(apply_mutation(image, operation, split='val')), np.asarray(image))

    def test_settings_control_drawn_lines_and_reject_invalid_ranges(self):
        image = Image.new('RGB', (200, 300), 'white')
        _, lines = draw_random_lines(image, random.Random(42), min_lines=4, max_lines=4,
                                     min_width_percent=5, max_width_percent=5,
                                     min_angle=90, max_angle=90, min_intensity=80, max_intensity=80)
        self.assertEqual(len(lines), 4)
        self.assertTrue(all(line['width_pixels'] == 10 and line['rgb'] == (80, 80, 80)
                            and line['angle_degrees'] == 90 for line in lines))
        for parameters in ({'min_lines': 6, 'max_lines': 2}, {'min_width_percent': 4, 'max_width_percent': 1},
                           {'min_angle': 100, 'max_angle': 90}, {'min_intensity': -1},
                           {'grayscale_probability': 2}, {'min_width_pixels': 0}):
            with self.subTest(parameters=parameters), self.assertRaises(ValueError):
                draw_random_lines(image, random.Random(42), **parameters)

    def test_disjoint_angle_ranges_exclude_gap_and_reach_both_ranges(self):
        image = Image.new('RGB', (100, 100), 'white')
        angles = []
        for seed in range(20):
            _, lines = draw_random_lines(image, random.Random(seed), angle_ranges=[[0, 10], [80, 90]])
            angles.extend(line['angle_degrees'] for line in lines)
        self.assertTrue(all(0 <= angle <= 10 or 80 <= angle <= 90 for angle in angles))
        self.assertTrue(any(angle <= 10 for angle in angles))
        self.assertTrue(any(angle >= 80 for angle in angles))
        for ranges in ([], [[90, 80]], [[-1, 10]], [[0, 181]], [[1]], [['bad', 10]]):
            with self.subTest(ranges=ranges), self.assertRaises(ValueError):
                draw_random_lines(image, random.Random(42), angle_ranges=ranges)

    def test_weighted_ranges_and_zero_weight(self):
        image = Image.new('RGB', (40, 40), 'white')
        angles = []
        for seed in range(200):
            _, lines = draw_random_lines(image, random.Random(seed), min_lines=20, max_lines=20,
                                         angle_ranges=[[0, 10], [80, 90]], angle_weights=[80, 20])
            angles.extend(line['angle_degrees'] for line in lines)
        proportion = sum(angle <= 10 for angle in angles) / len(angles)
        self.assertTrue(0.77 < proportion < 0.83, proportion)
        _, lines = draw_random_lines(image, random.Random(42), angle_ranges=[[0, 10], [80, 90]], angle_weights=[0, 1])
        self.assertTrue(all(80 <= line['angle_degrees'] <= 90 for line in lines))
        for weights in ([0, 0], [-1, 2], [1], [float('nan'), 1], [float('inf'), 1]):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                draw_random_lines(image, random.Random(42), angle_ranges=[[0, 10], [80, 90]], angle_weights=weights)


if __name__ == '__main__':
    unittest.main()
