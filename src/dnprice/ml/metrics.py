"""Accuracy metrics (plan 6.1) in plain numpy.

MdAPE is the primary metric because MAE in VND is dominated by luxury listings. PPE10/PPE20
are the share of predictions within +-10% / +-20% of the true price.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike


def _arrays(y: ArrayLike, p: ArrayLike) -> tuple[np.ndarray, np.ndarray]:
    a = np.asarray(y, dtype=float)
    b = np.asarray(p, dtype=float)
    if a.shape != b.shape or a.size == 0:
        raise ValueError("y_true and y_pred must be non-empty and the same shape")
    return a, b


def mdape(y: ArrayLike, p: ArrayLike) -> float:
    """Median absolute percentage error, as a fraction (0.1 = 10%)."""
    a, b = _arrays(y, p)
    return float(np.median(np.abs(b - a) / a))


def ppe(y: ArrayLike, p: ArrayLike, tol: float) -> float:
    """Share of predictions within +-tol of the truth."""
    a, b = _arrays(y, p)
    return float(np.mean(np.abs(b - a) / a <= tol + 1e-12))


def ppe10(y: ArrayLike, p: ArrayLike) -> float:
    return ppe(y, p, 0.10)


def ppe20(y: ArrayLike, p: ArrayLike) -> float:
    return ppe(y, p, 0.20)


def mae(y: ArrayLike, p: ArrayLike) -> float:
    a, b = _arrays(y, p)
    return float(np.mean(np.abs(b - a)))


def r2(y: ArrayLike, p: ArrayLike) -> float:
    a, b = _arrays(y, p)
    ss_tot = float(np.sum((a - a.mean()) ** 2))
    if ss_tot == 0.0:
        return 0.0
    return 1.0 - float(np.sum((a - b) ** 2)) / ss_tot


def all_metrics(y: ArrayLike, p: ArrayLike) -> dict[str, float]:
    return {
        "mdape": mdape(y, p),
        "ppe10": ppe10(y, p),
        "ppe20": ppe20(y, p),
        "mae": mae(y, p),
        "r2": r2(y, p),
    }
