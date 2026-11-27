# CNN architecture comparison

The registry in `symbol_classifier.cnn` exposes three additional architectures
in the dashboard's existing architecture selector. Completed runs are discovered
by the existing model selector for evaluation and inference.

| Registered name | Change | Parameters (15 classes, 128×128 RGB) |
| --- | --- | ---: |
| `cnn_v1` | Existing reference | 1,064,975 |
| `cnn_v1_small_dense` | V1 with Dense(32) instead of Dense(128) | 277,007 |
| `cnn_v1_extra_pool` | V1 with one extra 2×2 pooling layer before Flatten | 278,543 |
| `cnn_v2_gap_no_bn` | Original global-pooling V2 without batch normalization | 422,767 |

The V1 variants retain V1's rescaling, rotation, zoom, convolutional filters,
dropout and optimizer. The GAP variant retains the original GAP-V2 settings,
including bias-free convolutions and no augmentation. It is an ablation of the
documented original GAP architecture, **not** the current `cnn_v2` builder,
which uses Flatten. The existing V2 builder and historical artifacts are unchanged.
The old V2 failure used an earlier dataset and cannot isolate the normalization
effect on the new dataset by itself.

The parameter counts above were measured from built models. Older project notes
list a different V1 parameter count and do not describe the current implementation.

## Reproducible comparison

The active project supports dated datasets. From that project root:

```powershell
.\.venv\Scripts\python.exe -m symbol_classifier.experiments.architecture_comparison --dataset-version 20261125-111856-838560
```

This compares all four models with seeds 42 and 123, batch size 32, initial
learning rate 0.001, up to 25 epochs and the existing early stopping/checkpoint
policy (validation accuracy). Runs execute sequentially with CPU thread limits.
They do not replace `symbol_classifier_final.keras`. The dataset fingerprint is
checked before each run. The selected dataset has 911 training and 227 validation
images, under display name `bounding box fixed dataset`. It contains three source
images; the split is per class, not a holdout of independent source images.

Models, history, status and per-class metrics are stored in
`runs/models/<architecture>/<timestamp>-comparison-s<seed>/`. Logs and the
aggregate JSON report are in `runs/architecture_comparisons/<timestamp>/`.
The report includes mean and sample standard deviation of accuracy, balanced
accuracy and macro-F1, per-run confusion matrices, and explicit 4→0 and 6→0
counts. Inspect per-class precision, recall and F1 for 0, 4, 6, 8 and 9 as well.

Two seeds are an initial screen. A higher validation score does not establish
generalization to independent handwriting or photographs. Using the validation
set for both early stopping and architecture selection also makes it unsuitable
as an unbiased final test set.

## Smoke validation

Run `tests/check_cnn_variants.py` with the installed Keras environment. It checks
finite training loss, output shape and probabilities, the absence of batch
normalization in the GAP variant, and prediction equivalence after `.keras`
serialization. No custom layers are required for dashboard loading.
