from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image
from keras.utils import image_dataset_from_directory

from symbol_classifier.input_preprocessing import classifier_input
from symbol_classifier.dashboard import resize_comparison


class InputPreprocessingTests(unittest.TestCase):
    def test_comparison_and_inference_match_loader_for_up_and_downscaling(self):
        rng = np.random.default_rng(42)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / 'class_0').mkdir()
            images = [Image.fromarray(rng.integers(0, 256, shape, dtype=np.uint8)) for shape in ((17,39,3), (255,333,3))]
            for index, image in enumerate(images):
                image.save(directory / 'class_0' / f'{index}.png')
            dataset = image_dataset_from_directory(directory, image_size=(128,128), interpolation='bilinear', shuffle=False)
            expected = next(iter(dataset))[0].numpy()
            comparison = resize_comparison(images[0], images[1], None, 4)
            for index, key in enumerate(('first_pixels','second_pixels')):
                actual = classifier_input(images[index])
                np.testing.assert_allclose(actual, expected[index], atol=1e-5)
                np.testing.assert_allclose(comparison[key], expected[index], atol=1e-5)
                self.assertEqual(actual.dtype, np.float32)
                self.assertGreater(float(actual.max()), 1.0)
                self.assertTrue(np.any(actual != actual.round()))

    def test_pillow_option_is_an_explicit_alternative(self):
        image = Image.fromarray(np.random.default_rng(1).integers(0,256,(255,333,3),dtype=np.uint8))
        standard = resize_comparison(image,image,None,4)
        pillow = resize_comparison(image,image,Image.Resampling.BILINEAR,4)
        self.assertFalse(np.array_equal(standard['first_pixels'],pillow['first_pixels']))
        self.assertEqual(standard['foreground_iou'],1.0)


if __name__ == '__main__':
    unittest.main()
