"""Small, inspectable line-removal variants for side-by-side dashboard previews."""

import cv2
import numpy as np
from PIL import Image

from dataset.util.remove_paper_lines import remove_paper_lines


TECHNIQUE_LABELS = {
    "hough_telea": "Hough + Telea (huidig filter)",
    "morph_telea": "Morfologie + Telea",
    "morph_ns": "Morfologie + Navier–Stokes",
    "morph_ink_protected": "Morfologie + inktbescherming",
}


def morphology_mask(
    image: Image.Image,
    *,
    min_length: float = 0.22,
    adaptive_block: int = 31,
    adaptive_c: int = 8,
    protect_ink: bool = False,
    saturation_limit: int = 38,
    ink_contrast: int = 58,
) -> Image.Image:
    """Find long horizontal/vertical dark structures with adaptive thresholding."""
    if not 0.05 <= min_length <= 0.8:
        raise ValueError("min_length must be between 0.05 and 0.8")
    if adaptive_block < 3 or adaptive_block % 2 == 0:
        raise ValueError("adaptive_block must be odd and at least 3")
    rgb = np.asarray(image.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    threshold = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV,
        adaptive_block, adaptive_c,
    )
    horizontal_length = max(5, round(width * min_length))
    vertical_length = max(5, round(height * min_length))
    horizontal = cv2.morphologyEx(
        threshold, cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (horizontal_length, 1)),
    )
    vertical = cv2.morphologyEx(
        threshold, cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, vertical_length)),
    )
    mask = cv2.bitwise_or(horizontal, vertical)
    if protect_ink:
        saturation = (rgb.max(axis=2).astype(np.int16) - rgb.min(axis=2).astype(np.int16))
        protection = (saturation >= saturation_limit).astype(np.uint8) * 255
        # Keep dark strokes even when they are nearly grayscale.
        background_size = max(5, round(min(height, width) * 0.20)) | 1
        background = cv2.morphologyEx(
            gray, cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (background_size, background_size)),
        )
        contrast_ink = (background.astype(np.int16) - gray.astype(np.int16) >= ink_contrast).astype(np.uint8) * 255
        protection = cv2.dilate(cv2.bitwise_or(protection, contrast_ink), np.ones((3, 3), np.uint8))
        mask[protection > 0] = 0
    return Image.fromarray(mask)


def preview_technique(
    image: Image.Image,
    technique: str,
    *,
    hough_parameters: dict | None = None,
    morphology_parameters: dict | None = None,
) -> tuple[Image.Image, Image.Image]:
    """Return (processed image, exact binary replacement mask)."""
    if technique == "hough_telea":
        return remove_paper_lines(image, **(hough_parameters or {}))
    if technique not in {"morph_telea", "morph_ns", "morph_ink_protected"}:
        raise ValueError(f"Unknown gridline technique: {technique}")
    mask_image = morphology_mask(
        image, protect_ink=technique == "morph_ink_protected",
        **(morphology_parameters or {}),
    )
    rgb = np.asarray(image.convert("RGB"))
    mask = np.asarray(mask_image)
    method = cv2.INPAINT_NS if technique == "morph_ns" else cv2.INPAINT_TELEA
    result = cv2.inpaint(rgb, mask, 3, method) if np.any(mask) else rgb.copy()
    return Image.fromarray(result), mask_image
