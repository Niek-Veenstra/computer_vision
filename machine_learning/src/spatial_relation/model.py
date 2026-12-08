"""MLP architecture and versioned Keras persistence; no training on import."""

import json
from pathlib import Path
from types import MappingProxyType

from .features import FEATURE_NAMES

RELATION_CLASSES = ('RIGHT', 'SUPERSCRIPT', 'NONE')
CLASS_TO_INDEX = MappingProxyType({label: index for index, label in enumerate(RELATION_CLASSES)})
MODEL_NAME = 'spatial_relation_mlp_v1'


def build_mlp(learning_rate: float = 0.001):
    """Return an untrained, compiled 8 → 64 → 32 → 3 TensorFlow/Keras MLP."""
    from tensorflow import keras
    import math

    if not math.isfinite(learning_rate) or learning_rate <= 0:
        raise ValueError('Learning rate must be finite and positive.')

    model = keras.Sequential([
        keras.Input(shape=(len(FEATURE_NAMES),), name='geometry'),
        keras.layers.Dense(64, activation='relu'),
        keras.layers.Dense(32, activation='relu'),
        keras.layers.Dropout(0.2),
        keras.layers.Dense(len(RELATION_CLASSES), activation='softmax', name='relations'),
    ], name=MODEL_NAME)
    model.compile(optimizer=keras.optimizers.Adam(learning_rate=learning_rate),
                  loss='sparse_categorical_crossentropy', metrics=['accuracy'])
    return model


def _schema() -> dict:
    return {'model': MODEL_NAME, 'feature_schema_version': 1,
            'features': list(FEATURE_NAMES), 'classes': list(RELATION_CLASSES)}


def _validate_model(model) -> None:
    if model.input_shape != (None, 8) or model.output_shape != (None, 3) or model.name != MODEL_NAME:
        raise ValueError('Expected spatial_relation_mlp_v1 with input (None, 8) and output (None, 3).')


def _paths(path) -> tuple[Path, Path]:
    path = Path(path)
    if path.suffix != '.keras':
        raise ValueError('Model path must end in .keras.')
    return path, path.with_suffix('.schema.json')


def save_model(model, path) -> None:
    """Save a .keras model plus its class/feature contract; refuse overwrites.

    Keep the adjacent .schema.json file with the model when moving artifacts.
    This function does not imply the supplied model has been trained.
    """
    _validate_model(model)
    path, schema_path = _paths(path)
    if path.exists() or schema_path.exists():
        raise FileExistsError(f'Model or schema already exists for {path}')
    path.parent.mkdir(parents=True, exist_ok=True)
    model.save(path)
    schema_path.write_text(json.dumps(_schema(), indent=2), encoding='utf-8')


def load_model(path, *, compile: bool = True):
    """Load a model and reject incompatible class order or feature contracts."""
    from tensorflow import keras

    path, schema_path = _paths(path)
    if json.loads(schema_path.read_text(encoding='utf-8')) != _schema():
        raise ValueError('Incompatible spatial relation feature/class schema.')
    model = keras.models.load_model(path, compile=compile)
    _validate_model(model)
    return model
