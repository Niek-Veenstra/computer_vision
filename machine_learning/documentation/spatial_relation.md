# Spatial relation MLP

`spatial_relation` is independent of YOLO and the symbol CNN. It contains an
untrained TensorFlow/Keras model and interfaces for caller-supplied bounding
boxes and labeled pairs. It does not create datasets, annotations, candidate
pairs, relation graphs or reconstructed expressions.

The fixed output order is `0: RIGHT`, `1: SUPERSCRIPT`, `2: NONE`, available as
`RELATION_CLASSES` and `CLASS_TO_INDEX`. Pairs are directed: source → target.
`RIGHT` means direct succession on the same baseline; `SUPERSCRIPT` means the
target starts the source's exponent; `NONE` means no direct relation. These
semantics must come from the supplied labels; geometry alone does not enforce
adjacency or exponent ownership.

## Geometry contract (version 1)

Boxes are `[x1, y1, x2, y2]`, with x increasing rightward, y downward, and
strictly positive width and height. Both boxes must use the same coordinate
system. Nonfinite, zero-area and inverted boxes are rejected rather than
silently repaired. Source and target order matters.

Let `s` and `t` denote source and target; `w`, `h`, `cx`, `cy` are box width,
height and center coordinates. Features are float32 in this order:

| Feature | Formula |
| --- | --- |
| Relative horizontal center distance | `(cx_t - cx_s) / w_s` |
| Relative vertical center distance | `(cy_t - cy_s) / h_s` |
| Height ratio | `h_t / h_s` |
| Width ratio | `w_t / w_s` |
| Relative horizontal gap | `(x1_t - x2_s) / w_s` |
| Baseline difference | `(y2_t - y2_s) / h_s` |
| Horizontal overlap | `max(0, min(x2_s, x2_t) - max(x1_s, x1_t)) / min(w_s, w_t)` |
| Vertical overlap | `max(0, min(y2_s, y2_t) - max(y1_s, y1_t)) / min(h_s, h_t)` |

The bottom of a box is a baseline **proxy**, not a measured typographic
baseline. A higher target has negative vertical displacement. Features are
invariant to common translation and positive image scaling, including separate
x/y scale factors. No extra normalization or image resize is needed.

`extract_pair_features(source, target)` returns `(8,)`.
`extract_features(sources, targets)` accepts aligned `(P, 4)` arrays and returns
`(P, 8)`, including `(0, 8)` for empty inputs. Both training preparation and
inference use this same implementation.

## Model and future training

### Dashboard training

In the dashboard choose **Onderdeel → Spatial relations trainen**. This section
is available even without a CNN dataset. Upload a labeled JSON file, or place
one under `ml_data/spatial_relations/`. No examples or annotations are generated.

The JSON contract is an object containing `schema_version: 1`, `train` and
`val`. Each split is a nonempty array of records with:

- `source_box`: four numbers in xyxy order.
- `target_box`: four numbers in xyxy order, in the same image coordinates.
- `label`: `RIGHT`, `SUPERSCRIPT`, `NONE`, or the corresponding integer 0–2.
- Optional `expression_id`: a nonempty string, required on every record if used.

All three classes must occur in training. Expression IDs cannot overlap between
splits. Without IDs, the tool cannot check expression leakage. Existing splits
are preserved. Missing validation classes are reported in the UI.

Configure epochs, batch size, seed and learning rate, then press **Start
MLP-training**. Training runs as a hidden background process. The default Adam
learning rate is 0.001. Early stopping restores the best validation-loss weights
after five epochs without improvement. Use **Voortgang vernieuwen** to update
the run view. Starting a training requires an explicit button press.

Each run is isolated under `runs/spatial_relation/<timestamp>/` with metadata,
PID/status, history, log, `final.keras`, `final.schema.json` and evaluation JSON.
The exact input is frozen by SHA-256 under `ml_data/spatial_relations/.snapshots/`.
The run view reports accuracy, macro-F1, balanced accuracy, per-class metrics
and the confusion matrix. Macro-F1 averages all three labels (zero for absent
classes); balanced accuracy averages recall over classes present in validation.
These models are kept separate from CNN model selectors.

`build_mlp()` returns a compiled model: Input(8), Dense(64, ReLU),
Dense(32, ReLU), Dropout(0.2), Dense(3, softmax). It has 2,755 parameters and
uses Adam(0.001), sparse categorical cross-entropy and accuracy.

Once real labeled pairs and separate validation data are available:

```python
from spatial_relation import build_mlp, prepare_training_inputs, save_model

# These arrays must come from your separately supplied dataset.
X_train, y_train = prepare_training_inputs(source_boxes, target_boxes, labels)
X_val, y_val = prepare_training_inputs(val_sources, val_targets, val_labels)
model = build_mlp()
# Future caller-controlled training, not run by this implementation:
# model.fit(X_train, y_train, validation_data=(X_val, y_val), epochs=..., batch_size=...)
# save_model(model, "runs/models/spatial_relation/<run-id>/model.keras")
```

Labels are a one-dimensional integer array in the fixed class order.
Split by original expression/page when preparing the future dataset to avoid
putting related pairs from one expression in both training and validation.

## Saving, loading and inference

`save_model(model, path)` writes a `.keras` artifact and adjacent
`.schema.json` contract. Existing files are protected from overwrites. Keep
both files together. `load_model(path, compile=True)` checks the feature version,
feature order and class mapping. Use `compile=False` for inference only.
Saving a model does not indicate that it has been trained.

```python
from spatial_relation import load_model, predict_pairs

model = load_model("runs/models/spatial_relation/<run-id>/model.keras", compile=False)
# boxes: (N, 4); pair_indices: (P, 2) source/target detection indices.
result = predict_pairs(model, boxes, pair_indices, batch_size=256)
probabilities = result.probabilities  # (P, 3), fixed output class order
labels = result.labels              # tuple of P relationship names
indices = result.class_indices      # (P,) argmax indices
```

N and P can vary between equations. Results preserve the supplied pair order.
Empty pair lists return empty results without invoking the model. Self-pairs,
noninteger indices and out-of-range indices are rejected. Dropout is disabled
for inference. Untrained model outputs carry no learned relationship meaning.
