"""Comparables price estimator: the price per m2 of the most similar listings.

This is NOT a fitted model. It works the way a valuer does: find the K listings most like
the one asked about (same type; then closest area, same ward, same street, similar bedrooms
and floors), take their similarity-weighted median price per m2 and multiply by the area.
In a leave-one-out backtest (experiment #005) this beat the ward x type median for every
property type. A few small hand-set heuristic adjustments follow; they are transparent rules
of thumb, not learned coefficients, and should be replaced once a model is promoted.

The 80% range comes from `reference/comparables_intervals.json` when it exists and matches
MODEL_VERSION: per property type, the 10th and 90th percentiles of ask / estimate measured in
the out-of-time backtest (`ml/oot_eval.py`, experiment #006), so the range is as wide as this
estimator's real errors on new listings. Without it, the range is the comparable pool's spread.
"""

import json
import math
import statistics
from functools import lru_cache
from importlib import resources
from typing import Any

from dnprice.lifecycle.champion import load_champion
from dnprice.parse.common import fold
from dnprice.rag.search import Retriever, SearchFilters

MODEL_VERSION = "comparables-knn-v1"
INTERVAL_LEVEL = 0.8
MIN_COMPARABLES = 5
FALLBACK_BAND = 0.4  # +-40% when there is too little data for an empirical interval
ROUND_TO_VND = 10_000_000
ROAD_PCT_PER_M, ROAD_CAP = 0.03, 0.15
FLOOR_PCT_PER_FLOOR, FLOOR_CAP = 0.04, 0.20
LEGAL_PENALTY = -0.10
FLOOR_TYPES = {"house", "villa", "shophouse"}
CLEAN_LEGAL = {"so_do", "so_hong"}
WEAK_LEGAL = {"hdmb", "dang_cho_so", "so_chung"}
N_COMPARABLES = 5
K_NEIGHBOURS = 10  # experiment #005: k=10 beat k=5 and k=20
# Similarity distance: |log area ratio| plus these penalties (0 = identical listing).
OTHER_WARD_PENALTY = 0.7
SAME_STREET_BONUS = 0.3
ROOM_PENALTY_PER_UNIT, ROOM_PENALTY_CAP = 0.1, 3
WEIGHT_EPS = 0.1


class UnknownWardError(ValueError):
    """The requested ward is not in the loaded Silver."""


class NoComparablesError(ValueError):
    """Silver holds no listing to compare with."""


@lru_cache(maxsize=1)
def interval_calibration() -> dict[str, Any] | None:
    """The range calibration shipped in the package, or None if absent or for another model."""
    path = resources.files("dnprice") / "reference" / "comparables_intervals.json"
    try:
        cal: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return cal if cal.get("model_version") == MODEL_VERSION else None


def _calibrated_band(ptype: str) -> tuple[float, float] | None:
    cal = interval_calibration()
    if cal is None:
        return None
    entry = cal.get("types", {}).get(ptype) or cal.get("_all")
    if not entry:
        return None
    return float(entry["low"]), float(entry["high"])


def _quantile(values: list[float], q: float) -> float:
    s = sorted(values)
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _round(value: float) -> float:
    return float(round(value / ROUND_TO_VND) * ROUND_TO_VND)


def _clamp(value: float, cap: float) -> float:
    return max(-cap, min(cap, value))


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _fetch(retriever: Retriever, ptype: str | None, ward: str | None) -> list[dict[str, Any]]:
    filters = SearchFilters(property_type=ptype, wards=[ward] if ward else [])
    return retriever.search_listings(None, filters, k=max(len(retriever), 1))


def _distance(req: dict[str, Any], ward: str, d: dict[str, Any]) -> float:
    """How unlike the request a listing is; 0 means identical on every field we compare."""
    dist = abs(math.log(float(d["area_m2"]) / float(req["area_m2"])))
    if d.get("ward") != ward:
        dist += OTHER_WARD_PENALTY
    street = req.get("street")
    if street and d.get("street") and fold(str(street)) == fold(str(d["street"])):
        dist -= SAME_STREET_BONUS
    for key in ("bedrooms", "floors"):
        a, b = _num(req.get(key)), _num(d.get(key))
        if a is not None and b is not None:
            dist += ROOM_PENALTY_PER_UNIT * min(abs(a - b), ROOM_PENALTY_CAP)
    return max(dist, 0.0)


def _weighted_median(pairs: list[tuple[float, float]]) -> float:
    """Median of (value, weight) pairs: the value where the running weight passes half."""
    pairs = sorted(pairs)
    half = sum(w for _, w in pairs) / 2
    acc = 0.0
    for value, weight in pairs:
        acc += weight
        if acc >= half:
            return value
    return pairs[-1][0]


def _comparable(d: dict[str, Any], fallback_ward: str, dist: float) -> dict[str, Any]:
    urls = d.get("source_urls") or []
    return {
        "listing_id": d["listing_id"],
        "source_url": urls[0] if urls else "",
        "title": d.get("title") or "",
        "property_type": d["property_type"],
        "ward_new": d.get("ward") or fallback_ward,
        "area_m2": d["area_m2"],
        "price_vnd": d["price_vnd"],
        "price_per_m2_vnd": round(float(d["price_per_m2_vnd"])),
        "similarity": round(1.0 / (1.0 + dist), 3),
        "first_seen_at": str(d.get("first_seen_at") or "")[:10] if d.get("first_seen_at") else "",
    }


def predict(
    req: dict[str, Any], retriever: Retriever, market: list[dict[str, Any]]
) -> dict[str, Any]:
    """Estimate a price. Raises ValueError for an unknown ward or a non-positive area.

    `market` is accepted for the route's convenience but unused: the retriever is the source.
    """
    area = _num(req.get("area_m2"))
    if area is None or area <= 0:
        raise ValueError("area_m2 must be positive")
    ward_in = str(req.get("ward_new") or "")
    canon = {fold(w): w for w in retriever.wards()}
    if fold(ward_in) not in canon:
        raise UnknownWardError(f"unknown ward: {ward_in}")
    ward = canon[fold(ward_in)]
    ptype = str(req.get("property_type") or "")

    # Back-off ladder: ward+type, type city-wide, all types city-wide.
    city_type = _fetch(retriever, ptype, None)
    levels = [
        ("ward_type", _fetch(retriever, ptype, ward)),
        ("city_type", city_type),
        ("city_all", _fetch(retriever, None, None)),
    ]
    level, comps = levels[-1]
    for name, docs in levels:
        if len(docs) >= MIN_COMPARABLES:
            level, comps = name, docs
            break
    if not comps:
        raise NoComparablesError("no comparable listings available")

    ppm = [float(d["price_per_m2_vnd"]) for d in comps]
    median_ppm = statistics.median(ppm)
    enough = len(comps) >= MIN_COMPARABLES

    # Nearest neighbours: same type city-wide (a nearby ward beats a far-off type), else all.
    candidates = city_type if len(city_type) >= MIN_COMPARABLES else levels[-1][1]
    scored = sorted(
        ((_distance(req, ward, d), d) for d in candidates),
        key=lambda t: (t[0], t[1]["listing_id"]),
    )
    neighbours = scored[:K_NEIGHBOURS]
    knn_ppm = _weighted_median(
        [(float(d["price_per_m2_vnd"]), 1.0 / (WEIGHT_EPS + dist)) for dist, d in neighbours]
    )
    base = knn_ppm * area

    # Heuristic adjustments, each a signed fraction of the base price.
    pcts: list[tuple[str, float]] = []
    road = _num(req.get("road_width_m"))
    if road is not None:
        roads = [float(d["road_width_m"]) for d in comps if d.get("road_width_m") is not None]
        if len(roads) >= MIN_COMPARABLES:
            pct = _clamp(ROAD_PCT_PER_M * (road - statistics.median(roads)), ROAD_CAP)
            pcts.append(("Chiều rộng đường", pct))
    floors = _num(req.get("floors"))
    if floors is not None and ptype in FLOOR_TYPES:
        fl = [float(d["floors"]) for d in comps if d.get("floors") is not None]
        if len(fl) >= MIN_COMPARABLES:
            pct = _clamp(FLOOR_PCT_PER_FLOOR * (floors - statistics.median(fl)), FLOOR_CAP)
            pcts.append(("Số tầng", pct))
    legal = req.get("legal_status")
    if legal in WEAK_LEGAL:
        pcts.append(("Pháp lý", LEGAL_PENALTY))
    elif legal in CLEAN_LEGAL:
        pcts.append(("Pháp lý", 0.0))

    total_pct = sum(p for _, p in pcts)
    ratio = 1.0 + total_pct
    price = _round(base * ratio)
    band = _calibrated_band(ptype)
    if enough and band is not None:
        # Measured out-of-time errors of this estimator for this type (experiment #006).
        low, high = _round(price * band[0]), _round(price * band[1])
    elif enough:
        # The spread of the wider comparable pool, re-centred on the neighbours' estimate.
        low = _round(base * ratio * _quantile(ppm, 0.1) / median_ppm)
        high = _round(base * ratio * _quantile(ppm, 0.9) / median_ppm)
    else:
        low, high = _round(price * (1 - FALLBACK_BAND)), _round(price * (1 + FALLBACK_BAND))
    low, high = min(low, price), max(high, price)

    factors: list[dict[str, Any]] = [{"name": n, "effect_vnd": _round(base * p)} for n, p in pcts]
    ward_effect = 0.0
    if level == "ward_type" and city_type:
        city_med = statistics.median(float(d["price_per_m2_vnd"]) for d in city_type)
        ward_effect = (median_ppm - city_med) * area
    factors.append({"name": "Phường", "effect_vnd": _round(ward_effect)})
    factors.append({"name": "Diện tích", "effect_vnd": 0.0})
    if not enough:
        factors.append({"name": "Ít dữ liệu so sánh", "effect_vnd": 0.0})
    factors.sort(key=lambda f: -abs(f["effect_vnd"]))

    result: dict[str, Any] = {
        "price_vnd": price,
        "interval_low_vnd": low,
        "interval_high_vnd": high,
        "interval_level": INTERVAL_LEVEL,
        "price_per_m2_vnd": round(price / area),
        "model_version": MODEL_VERSION,
        "factors": factors,
        "comparables": [_comparable(d, ward, dist) for dist, d in neighbours[:N_COMPARABLES]],
        "comparable_level": level,
        "comparable_count": len(comps),
        "neighbour_count": len(neighbours),
    }
    return _with_champion({**req, "ward_new": ward}, area, result)


def _with_champion(req: dict[str, Any], area: float, result: dict[str, Any]) -> dict[str, Any]:
    """Replace the price and interval with the champion model's, keeping the comparables.

    Only when a champion is registered and loadable (see lifecycle/champion.py); any failure
    leaves the comparables answer untouched. The hand-set factors described the comparables
    estimate, so they are dropped.
    """
    champion = load_champion()
    if champion is None:
        return result
    try:
        price, low, high = champion.predict(req)
    except (KeyError, ValueError, TypeError):
        return result
    price, low, high = _round(price), _round(low), _round(high)
    return {
        **result,
        "price_vnd": price,
        "interval_low_vnd": min(low, price),
        "interval_high_vnd": max(high, price),
        "interval_level": champion.level,
        "price_per_m2_vnd": round(price / area),
        "model_version": champion.version,
        "factors": [],
    }


__all__ = ["MODEL_VERSION", "NoComparablesError", "UnknownWardError", "predict"]
