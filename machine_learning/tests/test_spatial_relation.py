"""Geometry and interface checks only; no training or training data creation."""

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from spatial_relation import (
    CLASS_TO_INDEX, RELATION_CLASSES, build_mlp, extract_features,
    extract_pair_features, load_model, predict_pairs, prepare_training_inputs, save_model,
)


class SpatialFeaturesTests(unittest.TestCase):
    def test_feature_order_signs_and_resolution_independence(self):
        source = np.array([10, 20, 30, 60])
        target = np.array([35, 10, 45, 30])
        expected = [1, -0.5, 0.5, 0.5, 0.25, -0.75, 0, 0.5]
        features = extract_pair_features(source, target)
        np.testing.assert_allclose(features, expected)
        self.assertEqual(features.dtype, np.float32)
        scale, offset = np.array([3, 5, 3, 5]), np.array([12, -9, 12, -9])
        np.testing.assert_allclose(extract_pair_features(source * scale + offset, target * scale + offset), features)
        np.testing.assert_allclose(extract_pair_features(source, source), [0, 0, 1, 1, -1, 0, 1, 1])
        self.assertEqual(extract_features([], []).shape, (0, 8))

    def test_invalid_boxes_and_labels(self):
        box = [0, 0, 10, 20]
        for invalid in ([0, 0, 0, 20], [10, 0, 0, 20], [0, 0, np.nan, 20], [0, 1, 2]):
            with self.subTest(box=invalid), self.assertRaises(ValueError):
                extract_pair_features(invalid, box)
        with self.assertRaises(ValueError):
            extract_features([box], [])
        for labels in ([3], [-1], [1.0], ['RIGHT'], [0, 1]):
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                prepare_training_inputs([box], [box], labels)
        features, labels = prepare_training_inputs([box], [box], [CLASS_TO_INDEX['SUPERSCRIPT']])
        np.testing.assert_array_equal(features, extract_features([box], [box]))
        np.testing.assert_array_equal(labels, [1])

    def test_pair_batching_order_and_empty_equations(self):
        calls = []

        def model(features, training):
            self.assertFalse(training)
            calls.append(features.copy())
            return np.tile([0.2, 0.7, 0.1], (len(features), 1))

        boxes = [[0, 10, 10, 30], [15, 0, 20, 10], [25, 10, 35, 30]]
        pairs = [[2, 0], [0, 1], [1, 2]]
        result = predict_pairs(model, boxes, pairs, batch_size=2)
        self.assertEqual([len(call) for call in calls], [2, 1])
        self.assertEqual(result.labels, ('SUPERSCRIPT',) * 3)
        np.testing.assert_array_equal(result.pair_indices, pairs)
        np.testing.assert_array_equal(calls[0], extract_features([boxes[2], boxes[0]], [boxes[0], boxes[1]]))
        self.assertEqual(predict_pairs(model, [], []).probabilities.shape, (0, 3))
        self.assertEqual(predict_pairs(model, [boxes[0]], []).labels, ())
        self.assertEqual(len(calls), 2)
        for invalid in ([[0, 0]], [[0, 3]], [[-1, 1]], [[0.0, 1.0]], [0, 1]):
            with self.subTest(pairs=invalid), self.assertRaises(ValueError):
                predict_pairs(model, boxes, invalid)


class SpatialModelTests(unittest.TestCase):
    def test_architecture_and_untrained_save_load_roundtrip(self):
        model = build_mlp()
        self.assertEqual(model.input_shape, (None, 8))
        self.assertEqual(model.output_shape, (None, 3))
        self.assertEqual([layer.__class__.__name__ for layer in model.layers], ['Dense', 'Dense', 'Dropout', 'Dense'])
        self.assertEqual([model.layers[i].units for i in (0, 1, 3)], [64, 32, 3])
        self.assertEqual([model.layers[i].activation.__name__ for i in (0, 1, 3)], ['relu', 'relu', 'softmax'])
        self.assertEqual(model.layers[2].rate, 0.2)
        self.assertAlmostEqual(float(model.optimizer.learning_rate.numpy()), 0.001)
        self.assertEqual(model.loss, 'sparse_categorical_crossentropy')
        self.assertEqual(model.count_params(), 2755)
        self.assertEqual(RELATION_CLASSES, ('RIGHT', 'SUPERSCRIPT', 'NONE'))
        boxes = [[0, 10, 10, 30], [15, 0, 20, 10]]
        before = predict_pairs(model, boxes, [[0, 1], [1, 0]], batch_size=1)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'untrained.keras'
            save_model(model, path)
            restored = load_model(path, compile=False)
            after = predict_pairs(restored, boxes, [[0, 1], [1, 0]])
            np.testing.assert_allclose(before.probabilities, after.probabilities, atol=1e-6)
            with self.assertRaises(FileExistsError):
                save_model(model, path)
            schema_path = path.with_suffix('.schema.json')
            schema = json.loads(schema_path.read_text())
            schema['classes'].reverse()
            schema_path.write_text(json.dumps(schema))
            with self.assertRaises(ValueError):
                load_model(path)


if __name__ == '__main__':
    unittest.main()
