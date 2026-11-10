"""SYNTHETIC Da Nang listings. NOT REAL DATA.

Exists so the whole training pipeline can be built and tested before any real Silver data is
available. Prices follow a log-normal price per m2 with ward and type effects, so a model that
learns ward and type should beat one that ignores them. Some properties are re-posted several
times (same cluster_id) to exercise the cluster-aware splits.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# ward -> typical price per m2 in million VND (invented; only the ordering is plausible)
WARD_BASE = {
    "Hai Chau": 85.0,
    "Thanh Khe": 60.0,
    "Son Tra": 75.0,
    "Ngu Hanh Son": 65.0,
    "Cam Le": 48.0,
    "Lien Chieu": 40.0,
    "Hoa Vang": 22.0,
}
TYPE_FACTOR = {"house": 1.0, "apartment": 0.85, "land": 0.7}
LEGAL_FACTOR = {"so_do": 1.0, "so_hong": 1.0, "giay_to_khac": 0.85}
PRECISION = ["exact", "street", "ward"]
START = pd.Timestamp("2026-01-01")
DAYS = 120


def make_synthetic(n: int, seed: int = 0) -> pd.DataFrame:
    """Return ``n`` synthetic listings, identical for the same (n, seed)."""
    if n < 1:
        raise ValueError("n must be >= 1")
    rng = np.random.default_rng(seed)
    n_props = max(1, int(n * 0.8))
    wards = list(WARD_BASE)
    types = list(TYPE_FACTOR)
    legals = list(LEGAL_FACTOR)

    ward = rng.choice(wards, n_props)
    ptype = rng.choice(types, n_props, p=[0.5, 0.25, 0.25])
    legal = rng.choice(legals, n_props, p=[0.6, 0.3, 0.1])
    area = np.exp(rng.normal(np.log(90), 0.45, n_props)).clip(15, 1000)
    bedrooms = np.where(ptype == "land", 0, rng.integers(1, 6, n_props)).astype(float)
    floors = np.where(ptype == "house", rng.integers(1, 5, n_props), 0).astype(float)
    frontage = np.where(ptype == "apartment", 0.0, rng.uniform(3, 12, n_props))
    road = rng.choice([3.0, 5.0, 7.5, 10.5, 15.0], n_props)
    first_day = rng.integers(0, DAYS, n_props)

    ppm2 = (
        np.array([WARD_BASE[w] for w in ward])
        * np.array([TYPE_FACTOR[t] for t in ptype])
        * np.array([LEGAL_FACTOR[x] for x in legal])
        * (1 + 0.012 * road)
        * (1 + 0.1 * floors)
        * np.exp(rng.normal(0, 0.12, n_props))  # unobserved property quality
    )
    true_price = ppm2 * 1e6 * area

    # every property gets one listing; the remaining ones are reposts of random properties
    owner = np.sort(np.concatenate([np.arange(n_props), rng.integers(0, n_props, n - n_props)]))
    k = len(owner)
    is_first = np.arange(k) == np.searchsorted(owner, owner)
    delay = np.where(is_first, 0, rng.integers(1, 25, k))
    delay = np.minimum(delay, DAYS - 1 - first_day[owner])  # keep the whole data in DAYS days
    price = true_price[owner] * np.exp(rng.normal(0, 0.06, k))
    df = pd.DataFrame(
        {
            "listing_id": [f"syn-{i:07d}" for i in range(k)],
            "cluster_id": [f"cl-{o:07d}" for o in owner],
            "first_seen_at": START + pd.to_timedelta(first_day[owner] + delay, unit="D"),
            "property_type": ptype[owner],
            "ward_new": ward[owner],
            "area_m2": area[owner].round(1),
            "price_vnd": (price / 1e5).round() * 1e5,
            "bedrooms": bedrooms[owner],
            "floors": floors[owner],
            "frontage_m": frontage[owner].round(1),
            "road_width_m": road[owner],
            "legal_status": legal[owner],
            "geo_precision": rng.choice(PRECISION, k, p=[0.3, 0.5, 0.2]),
        }
    )
    return df.sort_values(["first_seen_at", "listing_id"]).reset_index(drop=True)
