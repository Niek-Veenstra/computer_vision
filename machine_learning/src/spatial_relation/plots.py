"""Figures for spatial relation evaluation."""

import numpy as np
from matplotlib.figure import Figure

from .model import RELATION_CLASSES


def confusion_figure(matrix, normalized: bool = True) -> Figure:
    counts = np.asarray(matrix)
    if counts.shape != (3, 3) or not np.isfinite(counts).all() or np.any(counts < 0):
        raise ValueError('Expected a finite nonnegative 3-by-3 confusion matrix.')
    values = counts.astype(np.float64)
    if normalized:
        totals = values.sum(axis=1, keepdims=True)
        values = np.divide(values, totals, out=np.zeros_like(values), where=totals > 0)
    figure = Figure(figsize=(7, 5.5))
    axis = figure.subplots()
    image = axis.imshow(values, cmap='Blues', vmin=0, vmax=1 if normalized else None)
    figure.colorbar(image, ax=axis, fraction=0.046, pad=0.04)
    axis.set(xlabel='Voorspelde relatie', ylabel='Werkelijke relatie',
             title='Confusion matrix · validatie', xticks=range(3), yticks=range(3),
             xticklabels=RELATION_CLASSES, yticklabels=RELATION_CLASSES)
    axis.tick_params(axis='x', rotation=30)
    threshold = values.max() / 2
    for row in range(3):
        for column in range(3):
            label = f'{values[row, column]:.1%}' if normalized else f'{counts[row, column]:g}'
            axis.text(column, row, label, ha='center', va='center', fontsize=12,
                      color='white' if values[row, column] > threshold else 'black')
    figure.tight_layout()
    return figure
