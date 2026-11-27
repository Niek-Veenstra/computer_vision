"""The RGB float32 resize used by the classifier's TensorFlow data loader."""

import numpy as np
from PIL import Image


def classifier_input(image: Image.Image, size: tuple[int, int] = (128, 128)) -> np.ndarray:
    """Direct bilinear resize to (height, width), without extra normalization.

    Preserve TensorFlow's fractional pixels; scaling to [0, 1] is inside the
    trained model. Aspect ratio is not retained, matching existing training.
    """
    import tensorflow as tf
    return tf.image.resize(
        np.asarray(image.convert("RGB"), dtype=np.float32),
        size, method="bilinear", antialias=False,
    ).numpy()
