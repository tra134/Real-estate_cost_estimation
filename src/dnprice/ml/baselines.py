"""The two baselines every report includes (plan 6.5), plus a trivial reference.

A model that cannot beat the ward x type median does not ship. All models predict a total
price in VND; the Ridge is trained on log total price, which matches the MdAPE metric.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from dnprice.ml.schema import CATEGORICAL, NUMERIC


class GlobalMedianBaseline:
    """Trivial reference: global median price per m2 times area."""

    def fit(self, df: pd.DataFrame) -> GlobalMedianBaseline:
        self.global_ = float((df["price_vnd"] / df["area_m2"]).median())
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.global_ * df["area_m2"].to_numpy(dtype=float))


class WardTypeMedianBaseline:
    """Median price/m2 per (ward, type), falling back to type, then the global median."""

    def fit(self, df: pd.DataFrame) -> WardTypeMedianBaseline:
        ppm2 = df["price_vnd"] / df["area_m2"]
        self.global_ = float(ppm2.median())
        self.by_type_ = {
            str(k): float(v) for k, v in ppm2.groupby(df["property_type"]).median().items()
        }
        grouped = ppm2.groupby([df["ward_new"], df["property_type"]]).median()
        self.by_ward_type_ = {(str(w), str(t)): float(v) for (w, t), v in grouped.items()}
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        rates = [
            self.by_ward_type_.get((str(w), str(t)), self.by_type_.get(str(t), self.global_))
            for w, t in zip(df["ward_new"], df["property_type"], strict=True)
        ]
        return np.asarray(np.asarray(rates) * df["area_m2"].to_numpy(dtype=float))


def _with_log_area(df: pd.DataFrame) -> pd.DataFrame:
    out = df[[*CATEGORICAL, *NUMERIC]].copy()
    out["log_area"] = np.log(df["area_m2"].to_numpy(dtype=float))
    return out


class RidgeHedonic:
    """Ridge on log total price with one-hot ward/type/legal/precision and numeric features."""

    def __init__(self, alpha: float = 1.0) -> None:
        numeric = Pipeline([("fill", SimpleImputer(strategy="median")), ("z", StandardScaler())])
        pre = ColumnTransformer(
            [
                ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
                ("num", numeric, [*NUMERIC, "log_area"]),
            ]
        )
        self.pipeline = Pipeline([("pre", pre), ("ridge", Ridge(alpha=alpha))])

    def fit(self, df: pd.DataFrame) -> RidgeHedonic:
        self.pipeline.fit(_with_log_area(df), np.log(df["price_vnd"].to_numpy(dtype=float)))
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        return np.exp(np.asarray(self.pipeline.predict(_with_log_area(df)), dtype=float))
