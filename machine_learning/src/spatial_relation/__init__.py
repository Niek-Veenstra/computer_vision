"""Independent geometric classification of directed symbol pairs.

TensorFlow is imported only by model-building, saving and loading functions.
"""

from .features import FEATURE_NAMES, extract_pair_features, extract_features
from .model import RELATION_CLASSES, CLASS_TO_INDEX, build_mlp, load_model, save_model
from .inference import PairPredictions, predict_pairs
from .training import prepare_training_inputs

__all__ = [
    'FEATURE_NAMES', 'RELATION_CLASSES', 'CLASS_TO_INDEX', 'extract_pair_features',
    'extract_features', 'build_mlp', 'load_model', 'save_model',
    'PairPredictions', 'predict_pairs', 'prepare_training_inputs',
]
