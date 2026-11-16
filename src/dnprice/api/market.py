"""Ward and trend tables for the market view. Standard library only.

Input is the Retriever's documents (one per dedup cluster). Wards that only have an `old:`
fallback key, or none, are left out: the UI works with the new ward names.

"Now" is the newest `first_seen_at` in the data, not the wall clock. A silver build that is a
few days old then still gives a meaningful 28-day change, and tests do not depend on the date.
"""

import statistics
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from dnprice.rag.store import ListingDoc

PROPERTY_TYPES = ("house", "apartment", "land", "villa", "shophouse")
WINDOW_DAYS = 28
MIN_WINDOW_LISTINGS = 5


def is_real_ward(ward: str | None) -> bool:
    return bool(ward) and not str(ward).startswith("old:") and str(ward).lower() != "unknown"


def _first_seen(doc: ListingDoc) -> datetime | None:
    if not doc.first_seen_at:
        return None
    try:
        parsed = datetime.fromisoformat(doc.first_seen_at)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _usable(docs: Sequence[ListingDoc]) -> list[ListingDoc]:
    return [d for d in docs if is_real_ward(d.ward) and d.property_type in PROPERTY_TYPES]


def _median(values: list[float]) -> float:
    return float(statistics.median(values))


def ward_market(docs: Sequence[ListingDoc], as_of: datetime | None = None) -> list[dict[str, Any]]:
    """Per ward x property type: listing count, median price per m2, 28-day median change."""
    usable = _usable(docs)
    if as_of is None:
        seen = [t for t in (_first_seen(d) for d in usable) if t]
        as_of = max(seen) if seen else None
    groups: dict[tuple[str, str], list[ListingDoc]] = defaultdict(list)
    for d in usable:
        groups[(str(d.ward), d.property_type)].append(d)

    rows = []
    for (ward, ptype), members in sorted(groups.items()):
        recent: list[float] = []
        prior: list[float] = []
        if as_of is not None:
            recent_start = as_of - timedelta(days=WINDOW_DAYS)
            prior_start = as_of - timedelta(days=2 * WINDOW_DAYS)
            for d in members:
                t = _first_seen(d)
                if t is None:
                    continue
                if recent_start < t <= as_of:
                    recent.append(d.price_per_m2_vnd)
                elif prior_start < t <= recent_start:
                    prior.append(d.price_per_m2_vnd)
        change: float | None = None
        if len(recent) >= MIN_WINDOW_LISTINGS and len(prior) >= MIN_WINDOW_LISTINGS:
            change = _median(recent) / _median(prior) - 1
        rows.append(
            {
                "ward_new": ward,
                "property_type": ptype,
                "listings": len(members),
                "median_price_per_m2_vnd": _median([d.price_per_m2_vnd for d in members]),
                "change_28d": change,
            }
        )
    return rows


def _week_start(t: datetime) -> date:
    d = t.date()
    return d - timedelta(days=d.weekday())


def trends(docs: Sequence[ListingDoc]) -> list[dict[str, Any]]:
    """Weekly (ISO week, dated by its Monday) median price per m2 and count per type."""
    buckets: dict[tuple[date, str], list[float]] = defaultdict(list)
    for d in _usable(docs):
        t = _first_seen(d)
        if t is not None:
            buckets[(_week_start(t), d.property_type)].append(d.price_per_m2_vnd)
    return [
        {
            "date": week.isoformat(),
            "property_type": ptype,
            "median_price_per_m2_vnd": _median(values),
            "listings": len(values),
        }
        for (week, ptype), values in sorted(buckets.items())
    ]
