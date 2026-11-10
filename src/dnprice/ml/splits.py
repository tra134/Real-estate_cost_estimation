"""Train/test splits (plan 6.3).

Walk-forward is the real protocol: train up to T, skip an embargo, test the next window. A
cluster (the same property reposted) lives on exactly one side, decided by its FIRST
appearance, otherwise near-duplicates leak the answer from train into test. Grouped K-fold is
only a stand-in while history is short, and its results must be labelled provisional.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


class InsufficientHistoryError(ValueError):
    """Not enough days of data for the requested folds."""


@dataclass(frozen=True)
class Fold:
    train: np.ndarray  # positional row indices
    test: np.ndarray


def walk_forward(
    df: pd.DataFrame, n_folds: int = 4, test_days: int = 14, embargo_days: int = 7
) -> list[Fold]:
    """Chronological folds; the last test window ends at the newest day in the data.

    Train rows: first_seen_at before (test start - embargo), in clusters whose first appearance
    is also before that cutoff. Test rows: rows in the window whose cluster first appeared in
    the window. Clusters that straddle a boundary are dropped from that fold.
    """
    t = pd.to_datetime(df["first_seen_at"]).dt.normalize()
    first = t.groupby(df["cluster_id"]).transform("min")
    end = t.max() + pd.Timedelta(days=1)  # exclusive
    folds: list[Fold] = []
    for i in range(n_folds):
        test_end = end - pd.Timedelta(days=test_days * (n_folds - 1 - i))
        test_start = test_end - pd.Timedelta(days=test_days)
        cutoff = test_start - pd.Timedelta(days=embargo_days)
        train = ((t < cutoff) & (first < cutoff)).to_numpy()
        test = ((t >= test_start) & (t < test_end) & (first >= test_start)).to_numpy()
        if not train.any() or not test.any():
            raise InsufficientHistoryError(
                f"fold {i}: {int(train.sum())} train rows, {int(test.sum())} test rows; "
                f"need more history for {n_folds} folds of {test_days} days"
            )
        folds.append(Fold(np.flatnonzero(train), np.flatnonzero(test)))
    return folds


def grouped_kfold(df: pd.DataFrame, n_folds: int = 4, seed: int = 0) -> list[Fold]:
    """Random folds that keep each cluster whole. PROVISIONAL: ignores time order."""
    clusters = np.sort(df["cluster_id"].unique())
    if len(clusters) < n_folds:
        raise InsufficientHistoryError(f"{len(clusters)} clusters for {n_folds} folds")
    perm = np.random.default_rng(seed).permutation(len(clusters))
    fold_of = pd.Series(perm % n_folds, index=clusters)
    assigned = df["cluster_id"].map(fold_of).to_numpy()
    return [
        Fold(np.flatnonzero(assigned != k), np.flatnonzero(assigned == k)) for k in range(n_folds)
    ]
