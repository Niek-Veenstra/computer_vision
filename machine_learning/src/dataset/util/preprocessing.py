"""Neutralize a coloured paper background with deterministic image processing."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


def neutralize_background(image: Image.Image) -> Image.Image:
    """Estimate slow background colour, divide it out and increase contrast.

    No thresholding, geometric warping or generated/replaced handwriting.
    Intended for dark writing on relatively uniform, coloured/unevenly lit paper.
    """
    rgb = np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    factor = min(1.0, 960 / max(height, width))
    small = cv2.resize(rgb, (max(1, round(width * factor)), max(1, round(height * factor))),
                       interpolation=cv2.INTER_AREA)
    small = cv2.medianBlur(small, 3)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (61, 61))
    background = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel)
    background = cv2.GaussianBlur(background.astype(np.float32), (31, 31), 0)
    background = cv2.resize(background, (width, height), interpolation=cv2.INTER_LINEAR)
    relative = rgb.astype(np.float32) / np.maximum(background, 1)
    # Paper approaches white; dark strokes retain a continuous range of tones.
    corrected = 255 * (1 - 1.65 * (1 - relative))
    return Image.fromarray(np.clip(corrected, 0, 255).astype(np.uint8))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(f"Output already exists: {args.output}")
    with Image.open(args.image) as source:
        result = neutralize_background(source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.save(args.output)
    print(f"Saved {args.output} ({result.width}x{result.height})")


if __name__ == "__main__":
    main()
