import keras.layers as layers
import keras.models as models
from keras import optimizers

def build_cnn(num_classes=14, learning_rate=0.001):
    model = models.Sequential([
        layers.Rescaling(1./255),
        layers.RandomRotation(0.05),
        layers.RandomZoom(0.001),

        layers.Conv2D(16, (3, 3), activation='relu', padding='same'),
        layers.MaxPooling2D((2, 2)),

        layers.Conv2D(32, (3, 3), activation='relu', padding='same'),
        layers.MaxPooling2D((2, 2)),


        layers.Conv2D(32, (3, 3), activation='relu', padding='same'),
        layers.MaxPooling2D((2, 2)),

        layers.Flatten(),

        layers.Dense(128, activation='relu'),
        layers.Dropout(0.5),

        layers.Dense(num_classes, activation='softmax')
    ])

    model.compile(
        optimizer=optimizers.Adam(learning_rate=learning_rate),
        loss='sparse_categorical_crossentropy',
        metrics=['accuracy']
    )

    return model


def build_cnn_v2(num_classes=14, learning_rate=0.001):
    """Build a lower-parameter CNN with normalized convolutional features."""
    model = models.Sequential([
        layers.Rescaling(1./255),

        layers.Conv2D(32, (3, 3), padding='same', use_bias=False),
        layers.BatchNormalization(),
        layers.ReLU(),
        layers.MaxPooling2D((2, 2)),

        layers.Conv2D(64, (3, 3), padding='same', use_bias=False),
        layers.BatchNormalization(),
        layers.ReLU(),
        layers.MaxPooling2D((2, 2)),

        layers.Conv2D(128, (3, 3), padding='same', use_bias=False),
        layers.BatchNormalization(),
        layers.ReLU(),
        layers.MaxPooling2D((2, 2)),

        layers.Conv2D(256, (3, 3), padding='same', use_bias=False),
        layers.BatchNormalization(),
        layers.ReLU(),
        layers.MaxPooling2D((2, 2)),

        layers.Flatten(),
        layers.Dense(128, activation='relu'),
        layers.Dropout(0.3),
        layers.Dense(num_classes, activation='softmax')
    ], name="symbol_classifier_cnn_v2")

    model.compile(
        optimizer=optimizers.Adam(learning_rate=learning_rate),
        loss='sparse_categorical_crossentropy',
        metrics=['accuracy']
    )

    return model


def build_cnn_v1_small_dense(num_classes=15, learning_rate=0.001):
    """V1 ablation: change only Dense(128) to Dense(32)."""
    return _v1_variant(num_classes, learning_rate, dense_units=32)


def build_cnn_v1_extra_pool(num_classes=15, learning_rate=0.001):
    """V1 ablation: halve the spatial grid before Flatten."""
    return _v1_variant(num_classes, learning_rate, extra_pool=True)


def _v1_variant(num_classes, learning_rate, dense_units=128, extra_pool=False):
    baseline = build_cnn(num_classes, learning_rate)
    config = baseline.get_config()
    model = models.Sequential.from_config(config)
    # Clone the unchanged feature extractor; no weights are shared with a baseline.
    feature_layers = list(model.layers[:9])
    if extra_pool:
        feature_layers.append(layers.MaxPooling2D((2, 2)))
    result = models.Sequential(feature_layers + [
        layers.Flatten(), layers.Dense(dense_units, activation='relu'),
        layers.Dropout(0.5), layers.Dense(num_classes, activation='softmax'),
    ])
    result.compile(optimizer=optimizers.Adam(learning_rate=learning_rate),
                   loss='sparse_categorical_crossentropy', metrics=['accuracy'])
    return result


def build_cnn_v2_gap_no_bn(num_classes=15, learning_rate=0.001):
    """Original GAP v2 ablation: remove only batch normalization layers.

    Bias-free convolutions and all other original GAP-v2 settings are retained.
    This is not an ablation of the later Flatten implementation of cnn_v2.
    """
    feature_layers = [layers.Rescaling(1./255)]
    for filters in (32, 64, 128, 256):
        feature_layers.extend([
            layers.Conv2D(filters, 3, padding='same', use_bias=False),
            layers.ReLU(), layers.MaxPooling2D(2),
        ])
    model = models.Sequential(feature_layers + [
        layers.GlobalAveragePooling2D(), layers.Dense(128, activation='relu'),
        layers.Dropout(0.3), layers.Dense(num_classes, activation='softmax'),
    ], name='symbol_classifier_cnn_v2_gap_no_bn')
    model.compile(optimizer=optimizers.Adam(learning_rate=learning_rate),
                  loss='sparse_categorical_crossentropy', metrics=['accuracy'])
    return model


MODEL_BUILDERS = {
    "cnn_v1": build_cnn,
    "cnn_v2": build_cnn_v2,
    "cnn_v1_small_dense": build_cnn_v1_small_dense,
    "cnn_v1_extra_pool": build_cnn_v1_extra_pool,
    "cnn_v2_gap_no_bn": build_cnn_v2_gap_no_bn,
}

MODEL_LABELS = {
    "cnn_v1_small_dense": "CNN v1 - Dense 32 (minder parameters)",
    "cnn_v1_extra_pool": "CNN v1 - extra pooling voor Flatten",
    "cnn_v2_gap_no_bn": "CNN v2 - global pooling zonder batch normalization",
    "cnn_v1": "build_cnn() — CNN v1 Flatten baseline",
    "cnn_v2": "build_cnn_v2() — CNN v2 Global average pooling",
}
