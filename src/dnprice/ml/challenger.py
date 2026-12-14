"""The fitted challenger (plan 6.4 O4) and its conformal intervals (O8).

`GradientBoostingChallenger` is a sklearn HistGradientBoostingRegressor trained with the
absolute-error (L1) loss on log total price, which lines up with the MdAPE metric. It uses the
same columns as the baselines (see schema.py).

`ModelBundle` is what gets saved as `model.joblib`: the model plus split-conformal half-widths
per property type. The intervals are calibrated on a window NEWER than the training data, so
they reflect price drift. The half-width is in log space: interval = pred * exp(-hw) .. pred *
exp(+hw), so it is a symmetric percentage band whatever the price level.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder

from dnprice.ml.schema import CATEGORICAL, NUMERIC

FEATURE_SET = "attrs-v1"  # area, type, ward, legal, geo precision, bedrooms, floors, frontage, road
LEVEL = 0.9
MIN_TYPE_CAL = 30  # fewer calibration rows than this: use the all-types half-width
ALL_KEY = "_all"


def _features(df: pd.DataFrame) -> pd.DataFrame:
    out = df[[*CATEGORICAL, *NUMERIC]].copy()
    out["log_area"] = np.log(df["area_m2"].to_numpy(dtype=float))
    return out


class GradientBoostingChallenger:
    """HistGradientBoosting, L1 loss, on log total price."""

    def __init__(self, seed: int = 0, max_iter: int = 200, learning_rate: float = 0.08) -> None:
        pre = ColumnTransformer(
            [
                (
                    "cat",
                    OrdinalEncoder(
                        handle_unknown="use_encoded_value",
                        unknown_value=np.nan,
                        encoded_missing_value=np.nan,
                    ),
                    CATEGORICAL,
                ),
                ("num", "passthrough", [*NUMERIC, "log_area"]),
            ]
        )
        gbm = HistGradientBoostingRegressor(
            loss="absolute_error",
            max_iter=max_iter,
            learning_rate=learning_rate,
            categorical_features=[True] * len(CATEGORICAL) + [False] * (len(NUMERIC) + 1),
            random_state=seed,
        )
        self.pipeline = Pipeline([("pre", pre), ("gbm", gbm)])

    def fit(self, df: pd.DataFrame) -> GradientBoostingChallenger:
        self.pipeline.fit(_features(df), np.log(df["price_vnd"].to_numpy(dtype=float)))
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        return np.exp(np.asarray(self.pipeline.predict(_features(df)), dtype=float))


def conformal_quantile(scores: np.ndarray, level: float = LEVEL) -> float:
    """Split-conformal quantile: the ceil((n+1)*level)-th smallest score (capped at the max)."""
    n = len(scores)
    if n == 0:
        raise ValueError("no calibration scores")
    k = min(n, math.ceil((n + 1) * level))
    return float(np.sort(scores)[k - 1])


def calibrate(
    model: Any, cal: pd.DataFrame, level: float = LEVEL, min_type_rows: int = MIN_TYPE_CAL
) -> dict[str, float]:
    """Per property type half-widths (log space) from absolute log residuals on `cal`."""
    resid = np.abs(np.log(cal["price_vnd"].to_numpy(dtype=float)) - np.log(model.predict(cal)))
    out = {ALL_KEY: conformal_quantile(resid, level)}
    types = cal["property_type"].to_numpy()
    for t in sorted(set(types)):
        r = resid[types == t]
        if len(r) >= min_type_rows:
            out[str(t)] = conformal_quantile(r, level)
    return out


class ModelBundle:
    """A fitted model plus its per-type conformal half-widths; saved whole with joblib."""

    def __init__(
        self, model: Any, halfwidths: dict[str, float], feature_set: str = FEATURE_SET
    ) -> None:
        self.model = model
        self.halfwidths = dict(halfwidths)
        self.feature_set = feature_set

    def halfwidth(self, property_type: str) -> float:
        return self.halfwidths.get(property_type, self.halfwidths[ALL_KEY])

    def predict_interval(self, df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        pred = self.model.predict(df)
        hw = np.array([self.halfwidth(str(t)) for t in df["property_type"]])
        return pred, pred * np.exp(-hw), pred * np.exp(hw)

    def predict_one(self, req: dict[str, Any]) -> tuple[float, float, float]:
        """Price and interval for one /predict request; unknown fields become missing values."""
        row: dict[str, Any] = {
            "property_type": str(req.get("property_type") or "unknown"),
            "ward_new": str(req.get("ward_new") or "unknown"),
            "area_m2": float(req["area_m2"]),
            "legal_status": str(req.get("legal_status") or "unknown"),
            "geo_precision": str(req.get("geo_precision") or "unknown"),
        }
        for col in NUMERIC:
            v = req.get(col)
            row[col] = float(v) if v is not None else np.nan
        pred, low, high = self.predict_interval(pd.DataFrame([row]))
        return float(pred[0]), float(low[0]), float(high[0])
