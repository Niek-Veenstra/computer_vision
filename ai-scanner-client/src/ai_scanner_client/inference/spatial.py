"""Load a versioned relation MLP once and classify candidate pairs in batches."""

import json
from pathlib import Path
from threading import Lock

import numpy as np

from ai_scanner_client.inference.spatial_features import FEATURE_NAMES, extract_features
from ai_scanner_client.models import SpatialRelation

RELATIONS = ('RIGHT', 'SUPERSCRIPT', 'NONE')


def validate_schema(path: Path) -> None:
    expected = dict(model='spatial_relation_mlp_v1', feature_schema_version=1,
                    features=list(FEATURE_NAMES), classes=list(RELATIONS))
    if json.loads(path.read_text(encoding='utf-8')) != expected:
        raise ValueError('Spatial model class/feature schema is incompatible')


class SpatialRelationClassifier:
    def __init__(self, path: Path, schema: Path, *, loader=None):
        validate_schema(schema)
        if loader is None:
            from keras.models import load_model
            loader = lambda path: load_model(path, compile=False)
        self._model = loader(path)
        if self._model.input_shape != (None, 8) or self._model.output_shape != (None, 3):
            raise ValueError('Spatial model requires 8 input features and 3 outputs')
        self._lock = Lock()

    def predict_pairs(self, boxes, pairs, batch_size=256):
        boxes = np.asarray(boxes, dtype=np.float64)
        results = []
        with self._lock:
            for start in range(0, len(pairs), batch_size):
                batch = np.asarray(pairs[start:start+batch_size], dtype=np.int64)
                features = extract_features(boxes[batch[:, 0]], boxes[batch[:, 1]])
                scores = np.asarray(self._model(features, training=False), dtype=np.float32)
                if (scores.shape != (len(batch), 3) or not np.isfinite(scores).all()
                        or np.any(scores < 0) or np.any(scores > 1)
                        or not np.allclose(scores.sum(axis=1), 1, atol=1e-5)):
                    raise ValueError('Spatial model returned invalid probabilities')
                for (source, target), row in zip(batch, scores, strict=True):
                    index = int(row.argmax())
                    results.append(SpatialRelation(source_index=int(source), target_index=int(target),
                                                   label=RELATIONS[index], confidence=float(row[index]),
                                                   probabilities=row.tolist()))
        return results
