"""Honest baseline price estimator: the median price per m2 of comparable listings.

This is NOT a fitted model. It is the ward x property-type median (experiments #001/#002),
plus a few small hand-set heuristic adjustments. The adjustments are transparent rules of
thumb, not learned coefficients, and should be replaced once a model is promoted.
"""

import statistics
from typing import Any

from dnprice.parse.common import fold
from dnprice.rag.search import Retriever, SearchFilters

MODEL_VERSION = "baseline-ward-type-median-v1"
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


class UnknownWardError(ValueError):
    """The requested ward is not in the loaded Silver."""


class NoComparablesError(ValueError):
    """Silver holds no listing to compare with."""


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


def _comparable(d: dict[str, Any], fallback_ward: str) -> dict[str, Any]:
    urls = d.get("source_urls") or []
    return {
        "listing_id": d["listing_id"],
        "source_url": urls[0] if urls else "",
        "title": d.get("title") or "",
        "property_type": d["property_type"],
        "ward_new": d.get("ward") or fallback_ward,
        "area_m2": d["area_m2"],
        "price_vnd": d["price_vnd"],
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
    base = median_ppm * area
    enough = len(comps) >= MIN_COMPARABLES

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
    if enough:
        low = _round(_quantile(ppm, 0.1) * area * ratio)
        high = _round(_quantile(ppm, 0.9) * area * ratio)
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

    ranked = sorted(comps, key=lambda d: (abs(float(d["area_m2"]) - area), d["listing_id"]))
    return {
        "price_vnd": price,
        "interval_low_vnd": low,
        "interval_high_vnd": high,
        "interval_level": INTERVAL_LEVEL,
        "price_per_m2_vnd": round(price / area),
        "model_version": MODEL_VERSION,
        "factors": factors,
        "comparables": [_comparable(d, ward) for d in ranked[:N_COMPARABLES]],
        "comparable_level": level,
        "comparable_count": len(comps),
    }


__all__ = ["MODEL_VERSION", "NoComparablesError", "UnknownWardError", "predict"]
