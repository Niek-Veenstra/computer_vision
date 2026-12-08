"""Version 1 geometry contract, shared by training and inference."""

import numpy as np

FEATURE_NAMES = (
    'relative_center_dx', 'relative_center_dy', 'height_ratio', 'width_ratio',
    'relative_horizontal_gap', 'baseline_difference',
    'horizontal_overlap', 'vertical_overlap',
)


def validate_boxes(boxes) -> np.ndarray:
    """Return finite float64 (N, 4) xyxy boxes with strictly positive area.

    Coordinates share one image coordinate system, x rightward and y downward.
    Negative coordinates are allowed (e.g. unclipped detector outputs).
    """
    array = np.asarray(boxes, dtype=np.float64)
    if array.shape == (0,):
        array = array.reshape(0, 4)
    if array.ndim != 2 or array.shape[1] != 4:
        raise ValueError('Boxes must have shape (N, 4) in xyxy order.')
    if not np.isfinite(array).all() or np.any(array[:, 2:] <= array[:, :2]):
        raise ValueError('Boxes must be finite with x2 > x1 and y2 > y1.')
    return array


def extract_features(source_boxes, target_boxes) -> np.ndarray:
    """Extract float32 (N, 8) features for aligned directed box pairs.

    Order/formulas (s = source, t = target, w/h = width/height):
      (cxt-cxs)/ws, (cyt-cys)/hs, ht/hs, wt/ws,
      (xt1-xs2)/ws, (yt2-ys2)/hs,
      intersection_width/min(ws,wt), intersection_height/min(hs,ht).

    Intersections are clipped at zero. Signed gaps are negative for horizontal
    penetration; negative dy/baseline means the target is higher. Bottom y is
    only a baseline proxy. No clipping, learned scaling or image resize occurs.
    Common translation and independent positive x/y scaling leave features
    unchanged. Empty aligned batches return (0, 8).
    """
    source, target = validate_boxes(source_boxes), validate_boxes(target_boxes)
    if source.shape != target.shape:
        raise ValueError('Source and target batches must contain the same number of boxes.')
    with np.errstate(over='ignore', invalid='ignore', divide='ignore'):
        size_s, size_t = source[:, 2:] - source[:, :2], target[:, 2:] - target[:, :2]
        center_s, center_t = source[:, :2] + size_s / 2, target[:, :2] + size_t / 2
        delta = (center_t - center_s) / size_s
        ratios = size_t / size_s
        overlap = np.maximum(0, np.minimum(source[:, 2:], target[:, 2:])
                             - np.maximum(source[:, :2], target[:, :2])) / np.minimum(size_s, size_t)
        features = np.column_stack((
            delta[:, 0], delta[:, 1], ratios[:, 1], ratios[:, 0],
            (target[:, 0] - source[:, 2]) / size_s[:, 0],
            (target[:, 3] - source[:, 3]) / size_s[:, 1],
            overlap[:, 0], overlap[:, 1],
        )).astype(np.float32)
    if not np.isfinite(features).all():
        raise ValueError('Box geometry exceeds the numerical range of float32 features.')
    return features


def extract_pair_features(source_box, target_box) -> np.ndarray:
    """Return eight features for two single xyxy boxes (shape (4,) each)."""
    source, target = np.asarray(source_box), np.asarray(target_box)
    if source.shape != (4,) or target.shape != (4,):
        raise ValueError('Each single box must have shape (4,).')
    return extract_features(source[None, :], target[None, :])[0]
