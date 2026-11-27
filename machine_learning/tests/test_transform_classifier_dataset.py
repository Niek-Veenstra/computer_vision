import json
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np
from PIL import Image

from dataset.util.transform_classifier_dataset import transform_dataset
from symbol_classifier.dataset_versions import dataset_details


class DatasetTransformationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source" / "classifier"
        self.source.parent.mkdir()
        (self.source.parent / "classes.txt").write_text("*\n-\n")
        (self.source.parent / "images").mkdir()
        (self.source.parent / "images/page.png").write_bytes(b"raw page retained")
        (self.source.parent / "labels").mkdir()
        (self.source.parent / "labels/page.txt").write_text("0 0.5 0.5 0.1 0.1\n")
        self.image = np.full((128, 160, 3), 245, np.uint8)
        cv2.line(self.image, (20, 0), (22, 127), (180, 180, 180), 2)
        cv2.circle(self.image, (85, 70), 20, (20, 35, 65), 4)
        for split in ("train", "val"):
            for label in ("class_0", "class_1"):
                folder = self.source / split / label
                folder.mkdir(parents=True)
                Image.fromarray(self.image).save(folder / f"{split}_{label}.png")

    def snapshot(self, root):
        return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}

    def test_both_splits_preserved_and_original_unchanged(self):
        original = self.snapshot(self.source.parent)
        progress = []
        destination = transform_dataset(self.source, versions_dir=self.root / "versions", progress=lambda done, total: progress.append((done, total)))
        self.assertEqual(self.snapshot(self.source.parent), original)
        self.assertEqual(dataset_details(destination / "classifier"), dataset_details(self.source))
        expected_names = {str(path.relative_to(self.source)) for path in self.source.rglob("*.png")}
        self.assertEqual({str(path.relative_to(destination / 'classifier')) for path in (destination / 'classifier').rglob('*.png')}, expected_names)
        for path in (destination / "classifier").rglob("*.png"):
            with Image.open(path) as image:
                result = np.asarray(image)
                self.assertEqual(image.size, (160, 128))
                self.assertFalse(np.array_equal(result, self.image))
                dark = self.image.max(axis=2) < 80
                np.testing.assert_array_equal(result[dark], self.image[dark])
        self.assertEqual((destination / "images/page.png").read_bytes(), b"raw page retained")
        self.assertEqual((destination / "labels/page.txt").read_bytes(), (self.source.parent / "labels/page.txt").read_bytes())
        metadata = json.loads((destination / "dataset_version.json").read_text())
        self.assertEqual(metadata["transforms"][-1]["processed_images"], 4)
        self.assertEqual(progress[-1], (4, 4))

    def test_failure_does_not_publish_partial_dataset(self):
        broken = next((self.source / "val").rglob("*.png"))
        broken.write_bytes(b"not an image")
        versions = self.root / "versions"
        with self.assertRaises(OSError):
            transform_dataset(self.source, versions_dir=versions)
        self.assertEqual(list(versions.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
