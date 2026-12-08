"""Prepare caller-supplied labeled pairs for Keras fit; no data generation."""

import numpy as np

from .features import extract_features
from .model import RELATION_CLASSES


def prepare_training_inputs(source_boxes, target_boxes, labels) -> tuple[np.ndarray, np.ndarray]:
    """Return (float32 features, int64 labels) for model.fit(X, y, ...).

    Labels must be integer indices in RELATION_CLASSES order. Training and
    validation splits are supplied separately by the caller. Nothing is fitted.
    """
    features = extract_features(source_boxes, target_boxes)
    labels = np.asarray(labels)
    if (labels.shape != (len(features),) or not np.issubdtype(labels.dtype, np.integer)
            or np.any(labels < 0) or np.any(labels >= len(RELATION_CLASSES))):
        raise ValueError('Labels must be an integer vector of pair count length with values 0, 1 or 2.')
    if not len(features):
        raise ValueError('Training inputs must contain at least one labeled pair.')
    return features, labels.astype(np.int64, copy=True)
