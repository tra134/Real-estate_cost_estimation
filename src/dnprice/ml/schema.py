"""Training-frame columns (a subset of plan section 5.3) and their validation.

One place defines what a training row looks like, so synthetic data and the real Gold parquet
are held to the same contract and a bad file fails early with a readable message.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

# column -> kind: "id", "time", "cat", "pos" (strictly positive number), "num" (>= 0, nullable)
COLUMNS: dict[str, str] = {
    "listing_id": "id",
    "cluster_id": "id",
    "first_seen_at": "time",
    "property_type": "cat",
    "ward_new": "cat",
    "area_m2": "pos",
    "price_vnd": "pos",
    "bedrooms": "num",
    "floors": "num",
    "frontage_m": "num",
    "road_width_m": "num",
    "legal_status": "cat",
    "geo_precision": "cat",
}

CATEGORICAL = ["property_type", "ward_new", "legal_status", "geo_precision"]
NUMERIC = ["bedrooms", "floors", "frontage_m", "road_width_m"]


class SchemaError(ValueError):
    """The frame does not match the training schema."""


def validate_frame(df: pd.DataFrame) -> None:
    """Raise SchemaError listing every problem found, or return None if the frame is fine."""
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise SchemaError(f"missing columns: {missing}")
    if len(df) == 0:
        raise SchemaError("frame has no rows")
    problems: list[str] = []
    for col, kind in COLUMNS.items():
        s: Any = df[col]
        if kind == "id":
            if s.isna().any():
                problems.append(f"{col}: contains nulls")
        elif kind == "time":
            if not pd.api.types.is_datetime64_any_dtype(s):
                problems.append(f"{col}: must be a datetime column, got {s.dtype}")
            elif s.isna().any():
                problems.append(f"{col}: contains nulls")
        elif kind == "cat":
            if s.isna().any():
                problems.append(f"{col}: contains nulls (use an explicit 'unknown' value)")
        elif not pd.api.types.is_numeric_dtype(s):
            problems.append(f"{col}: must be numeric, got {s.dtype}")
        elif kind == "pos" and (s.isna().any() or (s <= 0).any()):
            problems.append(f"{col}: must be present and > 0")
        elif kind == "num" and (s.dropna() < 0).any():
            problems.append(f"{col}: has negative values")
    if not problems and df["listing_id"].duplicated().any():
        problems.append("listing_id: duplicates")
    if problems:
        raise SchemaError("; ".join(problems))
