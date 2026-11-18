import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from dataset.util import augment_yolo_dataset as augmentation


class GeometryTests(unittest.TestCase):
    def test_identity_and_translation(self):
        labels = np.array([[0, 0.5, 0.5, 0.4, 0.4]])
        np.testing.assert_allclose(augmentation.transform_labels(labels, np.eye(3), 100, 100), labels)
        matrix = np.array([[1, 0, 10], [0, 1, -10], [0, 0, 1]], dtype=float)
        np.testing.assert_allclose(augmentation.transform_labels(labels, matrix, 100, 100),
                                   [[0, 0.6, 0.4, 0.4, 0.4]], atol=1e-7)

    def test_clipping_and_visibility_filter(self):
        labels = np.array([[0, 0.5, 0.5, 0.4, 0.4]])
        matrix = np.eye(3)
        matrix[0, 2] = 50
        np.testing.assert_allclose(augmentation.transform_labels(labels, matrix, 100, 100),
                                   [[0, 0.9, 0.5, 0.2, 0.4]], atol=1e-7)
        matrix[0, 2] = 65
        self.assertEqual(len(augmentation.transform_labels(labels, matrix, 100, 100)), 0)

    def test_perspective_encloses_all_transformed_corners(self):
        labels = np.array([[0, 0.5, 0.5, 0.4, 0.4]])
        matrix = np.array([[1, 0.05, 0], [0.1, 1, 0], [0.001, 0.002, 1]])
        result = augmentation.transform_labels(labels, matrix, 100, 100)[0]
        corners = np.array([[30, 30, 1], [70, 30, 1], [70, 70, 1], [30, 70, 1]]) @ matrix.T
        points = corners[:, :2] / corners[:, 2:]
        _, x, y, w, h = result
        np.testing.assert_allclose([(x - w / 2) * 100, (y - h / 2) * 100], points.min(axis=0), atol=1e-5)
        np.testing.assert_allclose([(x + w / 2) * 100, (y + h / 2) * 100], points.max(axis=0), atol=1e-5)

    def test_tiny_and_fully_outside_boxes_are_removed(self):
        tiny = np.array([[0, 0.5, 0.5, 0.01, 0.01]])
        self.assertEqual(len(augmentation.transform_labels(tiny, np.eye(3), 100, 100)), 0)
        matrix = np.eye(3)
        matrix[1, 2] = 200
        self.assertEqual(len(augmentation.transform_labels(np.array([[0, .5, .5, .4, .4]]), matrix, 100, 100)), 0)


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "ml_data/source"
        for split in ("train", "val"):
            (self.source / "images" / split).mkdir(parents=True)
            (self.source / "labels" / split).mkdir(parents=True)
            image = np.full((120, 160, 3), 255, np.uint8)
            image[35:85, 50:110] = 0
            cv2.imwrite(str(self.source / "images" / split / "example.png"), image)
            (self.source / "labels" / split / "example.txt").write_text("0 0.5 0.5 0.4 0.4\n")
        (self.source / "dataset.yaml").write_text("train: ./images/train\nval: ./images/val\nnc: 1\nnames: ['symbol']\n")
        self.root_patch = patch.object(augmentation, "PROJECT_ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def test_generation_reproducible_preserves_validation_and_refuses_overwrite(self):
        snapshot = {p.relative_to(self.source): p.read_bytes() for p in self.source.rglob("*") if p.is_file()}
        first, second = self.root / "ml_data/first", self.root / "ml_data/second"
        metadata = augmentation.generate(self.source, first, variants=5)
        augmentation.generate(self.source, second, variants=5)
        self.assertEqual(metadata["counts"], {"train": 6, "val": 1})
        for path in first.rglob("*"):
            if path.is_file() and path.name != "dataset.yaml":
                self.assertEqual(path.read_bytes(), (second / path.relative_to(first)).read_bytes())
        for kind, extension in (("images", "png"), ("labels", "txt")):
            relative = Path(kind) / "val" / f"example.{extension}"
            self.assertEqual((first / relative).read_bytes(), (self.source / relative).read_bytes())
        self.assertEqual(snapshot, {p.relative_to(self.source): p.read_bytes() for p in self.source.rglob("*") if p.is_file()})
        with self.assertRaises(FileExistsError):
            augmentation.generate(self.source, first)

    def test_invalid_labels_and_missing_labels_fail_before_output_creation(self):
        output = self.root / "ml_data/output"
        label = self.source / "labels/train/example.txt"
        for invalid in ("0 nan .5 .2 .2", "1 .5 .5 .2 .2", "0 .1 .5 .8 .2", "0 .5 .5 -1 .2", "0 .5 .5"):
            label.write_text(invalid)
            with self.assertRaises(ValueError):
                augmentation.generate(self.source, output)
            self.assertFalse(output.exists())
        label.unlink()
        with self.assertRaises(ValueError):
            augmentation.generate(self.source, output)
        self.assertFalse(output.exists())

    def test_empty_training_labels_are_excluded_and_recorded(self):
        image_dir = self.source / "images/train"
        (image_dir / "unannotated.png").write_bytes((image_dir / "example.png").read_bytes())
        (self.source / "labels/train/unannotated.txt").write_text("")
        metadata = augmentation.generate(self.source, self.root / "ml_data/output", variants=1)
        self.assertEqual(metadata["counts"], {"train": 2, "val": 1})
        self.assertEqual(metadata["excluded"][0]["image"], "images/train/unannotated.png")


if __name__ == "__main__":
    unittest.main()
