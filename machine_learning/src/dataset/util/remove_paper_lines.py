"""Remove long, near-horizontal/vertical paper lines with Hough detection and inpainting.

Designed for ruled/grid paper. Inspect the mask before using results for ML:
straight handwriting and printed lines cannot always be distinguished.
"""

import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


def remove_paper_lines(
    image: Image.Image,
    min_length: float = 0.65,
    max_angle: float = 10.0,
    line_width: int = 7,
    ink_contrast: float = 100.0,
) -> tuple[Image.Image, Image.Image]:
    """Return the cleaned RGB image and the exact white-on-black removal mask.

    Only lines spanning min_length of their respective image axis qualify.
    Pixels substantially darker than their local background are protected.
    Geometry and dimensions remain unchanged; input is never modified.
    """
    if not 0 < min_length <= 1:
        raise ValueError("min_length must be between 0 and 1")
    if not 0 <= max_angle < 45:
        raise ValueError("max_angle must be between 0 and 45 degrees")
    if line_width < 1 or not 0 < ink_contrast <= 255:
        raise ValueError("line_width must be positive; ink_contrast must be in (0, 255]")
    rgb = np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 20, 60)
    shortest = min(width, height)
    lines = cv2.HoughLinesP(
        edges, rho=1, theta=np.pi / 720,
        threshold=max(12, round(shortest * 0.15)),
        minLineLength=max(8, round(shortest * min_length * 0.7)),
        maxLineGap=max(2, round(shortest * 0.08)),
    )
    mask = np.zeros_like(gray)
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            dx, dy = int(x2 - x1), int(y2 - y1)
            angle = abs(np.degrees(np.arctan2(dy, dx))) % 180
            horizontal = min(angle, 180 - angle) <= max_angle and dx != 0
            vertical = abs(90 - angle) <= max_angle and dy != 0
            if horizontal or vertical:
                # A crossing pen stroke can split one paper line into short
                # Hough segments. Validate its continuation across the image
                # instead of rejecting a short segment immediately.
                if vertical:
                    ys = np.arange(height)
                    xs = np.rint(x1 + (ys - y1) * dx / dy).astype(int)
                else:
                    xs = np.arange(width)
                    ys = np.rint(y1 + (xs - x1) * dy / dx).astype(int)
                valid = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
                xs, ys = xs[valid], ys[valid]
                if len(xs) < (height if vertical else width) * min_length:
                    continue
                # Reject alignments of isolated texture/ink edges: a paper line
                # must stay darker than both neighbouring strips along its span.
                half_band = max(1, line_width // 2)
                if vertical:
                    center = np.min(np.stack([gray[ys, np.clip(xs + offset, 0, width - 1)] for offset in range(-half_band, half_band + 1)]), axis=0)
                    sides = (gray[ys, np.clip(xs - line_width, 0, width - 1)].astype(float) + gray[ys, np.clip(xs + line_width, 0, width - 1)].astype(float)) / 2
                else:
                    center = np.min(np.stack([gray[np.clip(ys + offset, 0, height - 1), xs] for offset in range(-half_band, half_band + 1)]), axis=0)
                    sides = (gray[np.clip(ys - line_width, 0, height - 1), xs].astype(float) + gray[np.clip(ys + line_width, 0, height - 1), xs].astype(float)) / 2
                if np.mean(sides - center >= 8) >= 0.8:
                    cv2.line(mask, (int(xs[0]), int(ys[0])), (int(xs[-1]), int(ys[-1])), 255, line_width)

    # A broad grayscale closing estimates paper brightness beneath dark strokes.
    size = max(5, round(shortest * 0.20)) | 1
    background = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    dark_ink = (background.astype(np.float32) - gray.astype(np.float32) >= ink_contrast).astype(np.uint8)
    dark_ink = cv2.dilate(dark_ink, np.ones((3, 3), dtype=np.uint8))
    mask[dark_ink != 0] = 0
    result = cv2.inpaint(rgb, mask, 3, cv2.INPAINT_TELEA) if mask.any() else rgb.copy()
    return Image.fromarray(result), Image.fromarray(mask)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mask-output", type=Path)
    parser.add_argument("--min-length", type=float, default=0.65, help="Minimum fraction of image width/height (default: 0.65)")
    parser.add_argument("--max-angle", type=float, default=10, help="Maximum deviation from horizontal/vertical in degrees")
    parser.add_argument("--line-width", type=int, default=7, help="Removal band in pixels; increase for thicker paper lines")
    parser.add_argument("--ink-contrast", type=float, default=100, help="Protect strokes this much darker than paper; lower protects more")
    args = parser.parse_args()
    targets = [path for path in (args.output, args.mask_output) if path is not None]
    if len({path.resolve() for path in targets}) != len(targets):
        raise ValueError("Image and mask must have different output paths")
    for target in targets:
        if target.exists() or target.resolve() == args.image.resolve():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    with Image.open(args.image) as source:
        result, mask = remove_paper_lines(source, args.min_length, args.max_angle, args.line_width, args.ink_contrast)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.save(args.output)
    if args.mask_output:
        args.mask_output.parent.mkdir(parents=True, exist_ok=True)
        mask.save(args.mask_output)
    print(f"Saved {args.output}; removed {np.count_nonzero(np.asarray(mask))} pixels; inspect output and mask before training.")


if __name__ == "__main__":
    main()
