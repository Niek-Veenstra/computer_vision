"""Shared paths and image settings for the classifier dashboard."""

from pathlib import Path

from PIL import Image

MODEL_PATH = Path("symbol_classifier_final.keras")
LEARNING_CURVE_DIR = Path("runs/learning_curve")
MODEL_RUNS_DIR = Path("runs/models")
DETECTOR_RUNS_DIR = Path("runs/detect")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
IMAGE_SIZE = (128, 128)
BATCH_SIZE = 32
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp"}
RESIZE_FILTERS = {
    "Bilinear — modelstandaard (TensorFlow)": None,
    "Bilinear — Pillow (vergelijking)": Image.Resampling.BILINEAR,
    "Nearest neighbour": Image.Resampling.NEAREST,
    "Bicubic": Image.Resampling.BICUBIC,
    "Lanczos": Image.Resampling.LANCZOS,
}
PREPROCESSING_OPTIONS = ("Origineel", "Grijswaarden + autocontrast")
