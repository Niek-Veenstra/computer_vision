import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np
from PIL import Image

from symbol_classifier.experiments.robustness import (
    Scenario, classification_metrics, classifier_input, evaluate_classifier,
    evaluate_detector, scenarios, transform, transform_boxes, write_report,
)


class RobustnessTests(unittest.TestCase):
    def test_original_preserves_pixels_and_scenarios_retain_source_corners(self):
        pixels = np.arange(20 * 100 * 3, dtype=np.uint8).reshape(100, 20, 3)
        image = Image.fromarray(pixels)
        original, matrix = transform(image, Scenario('original', 0))
        np.testing.assert_array_equal(np.asarray(original), pixels)
        np.testing.assert_array_equal(matrix, np.eye(3))
        for case in scenarios():
            with self.subTest(case=case):
                changed, matrix = transform(image, case)
                box = transform_boxes([[0, 0, 20, 100]], matrix)[0]
                self.assertGreaterEqual(box.min(), -1e-4)
                self.assertLessEqual(box[2], changed.width + 1e-4)
                self.assertLessEqual(box[3], changed.height + 1e-4)
                repeated, other = transform(image, case)
                np.testing.assert_array_equal(np.asarray(changed), np.asarray(repeated))
                np.testing.assert_array_equal(matrix, other)

    def test_known_box_translation_and_invalid_perspective(self):
        matrix = np.array([[1, 0, 10], [0, 1, 20], [0, 0, 1]], dtype=float)
        np.testing.assert_allclose(transform_boxes([[2, 3, 8, 9]], matrix), [[12, 23, 18, 29]])
        self.assertEqual(transform_boxes([], matrix).shape, (0, 4))
        with self.assertRaises(ValueError):
            transform(Image.new('RGB',(20,20)), Scenario('perspective_x', .6))

    def test_macro_metrics_and_confusion(self):
        result = classification_metrics([0, 0, 1, 1], [0, 1, 1, 1], 2)
        self.assertEqual(result['confusion'], [[1, 1], [0, 2]])
        self.assertAlmostEqual(result['accuracy'], .75)
        self.assertAlmostEqual(result['balanced_accuracy'], .75)
        self.assertAlmostEqual(result['macro_f1'], (2/3 + .8)/2)

    def test_preprocessing_matches_keras_loader(self):
        import tensorflow as tf
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory/'class_0').mkdir()
            image = Image.fromarray(np.random.default_rng(42).integers(0,256,(17,39,3),dtype=np.uint8))
            image.save(directory/'class_0/image.png')
            dataset = tf.keras.utils.image_dataset_from_directory(directory, image_size=(128,128), shuffle=False)
            expected = next(iter(dataset))[0].numpy()[0]
            np.testing.assert_allclose(classifier_input(image), expected, atol=1e-5)

    def test_paired_predictions_and_report(self):
        class Model:
            calls = 0
            def predict(self, batch, verbose=0):
                self.calls += 1
                return np.array([[.9,.1],[.1,.9]]) if self.calls == 1 else np.array([[.1,.9],[.1,.9]])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root/'sample.png'
            Image.new('RGB',(20,30),'white').save(image)
            samples = [(image,0),(image,1)]
            with patch('symbol_classifier.experiments.robustness.classifier_input', return_value=np.zeros((128,128,3))):
                result = evaluate_classifier(Model(), samples, ['a','b'], [Scenario('original',0),Scenario('rotation',10)])
            self.assertEqual(result['rows'][1]['changed_predictions'],1)
            self.assertEqual(result['rows'][1]['lost_correct'],1)
            self.assertEqual(result['rows'][1]['gained_correct'],0)
            checkpoint = root/'fake.keras'
            checkpoint.write_bytes(b'checkpoint')
            with patch('symbol_classifier.experiments.robustness.ROOT', root):
                report = write_report(result,checkpoint,{'architecture':'fake','run':'test'},root,samples)
            self.assertTrue((report/'summary.csv').is_file())
            self.assertTrue((report/'report.json').is_file())

    def test_detector_counts_missed_extra_and_matches(self):
        class Tensor:
            def __init__(self, data): self.data = np.array(data, dtype=np.float32)
            def cpu(self): return self
            def numpy(self): return self.data
        result = SimpleNamespace(boxes=SimpleNamespace(xyxy=Tensor([[2,2,8,8],[12,12,18,18]]),conf=Tensor([.9,.8])))
        class Model:
            def predict(self, *args, **kwargs): return [result]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image, label = root/'image.png', root/'image.txt'
            Image.new('RGB',(20,20),'white').save(image)
            label.write_text('0 .25 .25 .3 .3\n0 .25 .75 .3 .3\n')
            report = evaluate_detector(Model(),[(image,label)],[Scenario('original',0)])
            row = report['rows'][0]
            self.assertEqual((row['tp'],row['fp'],row['fn']),(1,1,1))
            self.assertAlmostEqual(row['precision'],.5)
            self.assertAlmostEqual(row['recall'],.5)
            self.assertAlmostEqual(row['mean_matched_iou'],1)


if __name__ == '__main__':
    unittest.main()
