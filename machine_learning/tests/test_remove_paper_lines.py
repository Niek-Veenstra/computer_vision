import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from dataset.util.remove_paper_lines import remove_paper_lines


class PaperLineTests(unittest.TestCase):
    def test_grid_removal_preserves_dark_circle_and_dimensions(self):
        original = np.full((256, 256, 3), 245, dtype=np.uint8)
        cv2.line(original, (40, 0), (44, 255), (180, 180, 180), 2)
        cv2.line(original, (0, 24), (255, 35), (180, 180, 180), 2)
        cv2.circle(original, (120, 125), 35, (20, 35, 65), 5)
        cleaned, mask = remove_paper_lines(Image.fromarray(original))
        result = np.asarray(cleaned)
        ink = original.max(axis=2) < 80
        np.testing.assert_array_equal(result[ink], original[ink])
        self.assertEqual(cleaned.size, (256, 256))
        self.assertGreater(np.count_nonzero(np.asarray(mask)), 200)
        self.assertGreater(float(result[180:230, 42:45].mean()), float(original[180:230, 42:45].mean()) + 10)

    def test_dark_minus_remains(self):
        original = np.full((128, 256, 3), 240, dtype=np.uint8)
        cv2.line(original, (20, 64), (235, 64), (20, 25, 45), 5)
        cleaned, _ = remove_paper_lines(Image.fromarray(original))
        ink = original.max(axis=2) < 80
        np.testing.assert_array_equal(np.asarray(cleaned)[ink], original[ink])

    def test_blank_image_unchanged(self):
        source = Image.new("RGB", (128, 128), "white")
        result, mask = remove_paper_lines(source)
        np.testing.assert_array_equal(np.asarray(result), np.asarray(source))
        self.assertFalse(np.asarray(mask).any())

    def test_invalid_parameters(self):
        with self.assertRaises(ValueError):
            remove_paper_lines(Image.new("RGB", (128, 128)), min_length=0)

    def test_short_detected_segment_can_represent_full_height_grid_line(self):
        original = np.full((76, 65, 3), 180, dtype=np.uint8)
        cv2.line(original, (53, 0), (57, 75), (125, 125, 125), 2)
        cv2.circle(original, (27, 40), 18, (20, 30, 60), 3)
        # 43px is shorter than 65% of image height. The continuation is real.
        with patch('dataset.util.remove_paper_lines.cv2.HoughLinesP', return_value=np.array([[53, 0, 55, 43]])):
            cleaned, mask = remove_paper_lines(Image.fromarray(original))
        self.assertGreater(np.count_nonzero(np.asarray(mask)), 200)
        self.assertGreater(float(np.asarray(cleaned)[:35, 53:56].mean()), float(original[:35, 53:56].mean()) + 10)
        ink = original.max(axis=2) < 80
        np.testing.assert_array_equal(np.asarray(cleaned)[ink], original[ink])


if __name__ == "__main__":
    unittest.main()
