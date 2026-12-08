"""Batched inference for caller-selected directed symbol pairs."""

from dataclasses import dataclass

import numpy as np

from .features import extract_features, validate_boxes
from .model import RELATION_CLASSES


@dataclass(frozen=True)
class PairPredictions:
    pair_indices: np.ndarray  # (P, 2), source then target, in caller order
    probabilities: np.ndarray  # (P, 3), columns in RELATION_CLASSES order

    @property
    def class_indices(self) -> np.ndarray:
        return self.probabilities.argmax(axis=1)

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(RELATION_CLASSES[index] for index in self.class_indices)


def predict_pairs(model, boxes, pair_indices, *, batch_size: int = 256) -> PairPredictions:
    """Predict P explicit source/target pairs from N detections, in batches.

    N and P can vary per equation. This interface performs no pair selection,
    graph construction, thresholding or expression reconstruction. Boxes must
    share one coordinate system. Empty pairs require no model call.
    """
    boxes = validate_boxes(boxes)
    pairs = np.asarray(pair_indices)
    if pairs.shape == (0,):
        pairs = np.empty((0, 2), dtype=np.int64)
    if pairs.ndim != 2 or pairs.shape[1] != 2 or not np.issubdtype(pairs.dtype, np.integer):
        raise ValueError('pair_indices must be an integer array of shape (P, 2).')
    if np.any(pairs < 0) or np.any(pairs >= len(boxes)):
        raise ValueError('Pair indices must refer to existing boxes.')
    if np.any(pairs[:, 0] == pairs[:, 1]):
        raise ValueError('A relation must join two distinct symbols.')
    if not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError('batch_size must be a positive integer.')
    pairs = pairs.astype(np.int64, copy=True)
    probabilities = np.empty((len(pairs), len(RELATION_CLASSES)), dtype=np.float32)
    for start in range(0, len(pairs), batch_size):
        selected = pairs[start:start + batch_size]
        features = extract_features(boxes[selected[:, 0]], boxes[selected[:, 1]])
        # Explicit inference mode disables Dropout, including after load/fit.
        output = np.asarray(model(features, training=False), dtype=np.float32)
        if (output.shape != (len(selected), 3) or not np.isfinite(output).all()
                or np.any(output < 0) or np.any(output > 1)
                or not np.allclose(output.sum(axis=1), 1, atol=1e-5)):
            raise ValueError('Model must return finite (P, 3) softmax probabilities.')
        probabilities[start:start + len(selected)] = output
    return PairPredictions(pairs, probabilities)
