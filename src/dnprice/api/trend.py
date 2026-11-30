"""Market trend series for one ward / property type. Standard library only.

Input is the listing cards (one per dedup cluster) and the price moves taken from
`listing_versions`. Everything is asking prices, grouped by `first_seen_at` (UTC). "Now" is the
newest `first_seen_at` in the data, not the wall clock, so a slightly old Silver still shows its
latest weeks and tests do not depend on the date.
"""

import statistics
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from dnprice.silver.versions import read_versions

MIN_POINT_LISTINGS = 5  # a period with fewer listings is flagged low_data
MIN_GOOD_POINTS = 3  # fewer usable points than this makes the whole answer low_data
NOTE_FEW_WEEKS = "Dữ liệu mới chỉ có vài tuần nên xu hướng chưa chắc chắn."
NOTE_BACKLOG = "Kỳ đầu gồm tin tồn từ lần thu thập đầu tiên, không dùng để tính thay đổi."
NOTE_PARTIAL = "Kỳ gần nhất chưa kết thúc, không dùng để tính thay đổi."
NOTE_ASKING = "Đây là giá rao bán, không phải giá giao dịch."


def price_moves(silver_root: Path) -> dict[str, float]:
    """listing_id -> % change of the asking price between first and latest version.

    Only listings whose first and latest versions both have a price are included (0.0 means
    the price did not change).
    """
    by_listing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in read_versions(silver_root):
        by_listing[str(v["listing_id"])].append(v)
    moves: dict[str, float] = {}
    for lid, versions in by_listing.items():
        versions.sort(key=lambda v: v["version"])
        first, last = versions[0].get("price_vnd"), versions[-1].get("price_vnd")
        if (
            isinstance(first, int | float)
            and isinstance(last, int | float)
            and first > 0
            and last > 0
        ):
            moves[lid] = (last / first - 1) * 100
    return moves


def _date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).astimezone(UTC).date()


def _period_start(d: date, interval: str) -> date:
    if interval == "week":
        return d - timedelta(days=d.weekday())
    if interval == "month":
        return d.replace(day=1)
    return d


def _shift_months(d: date, months: int) -> date:
    """First day of the month `months` away from d's month (d is a month start)."""
    total = d.year * 12 + d.month - 1 + months
    return date(total // 12, total % 12 + 1, 1)


def _period_end(start: date, interval: str) -> date:
    if interval == "week":
        return start + timedelta(days=6)
    if interval == "month":
        return _shift_months(start, 1) - timedelta(days=1)
    return start


def _series(
    dated: list[tuple[date, float]],
    interval: str,
    periods: int,
    anchor: date,
    earliest: date | None,
) -> list[dict[str, Any]]:
    last = _period_start(anchor, interval)
    if interval == "month":
        starts = [_shift_months(last, -i) for i in range(periods - 1, -1, -1)]
    else:
        step = timedelta(days=7 if interval == "week" else 1)
        starts = [last - step * i for i in range(periods - 1, -1, -1)]
    buckets: dict[date, list[float]] = defaultdict(list)
    for d, ppm in dated:
        buckets[_period_start(d, interval)].append(ppm)
    # The window's last period is incomplete unless the data reaches its final day (a day
    # period is never complete: the crawl can stop mid-day). The period holding the earliest
    # crawl date is the first bulk crawl, where first_seen_at is cut off on the left.
    last_day = _period_end(last, interval) if interval != "day" else None
    partial_last = last_day is None or anchor < last_day
    backlog = _period_start(earliest, interval) if earliest else None
    points = []
    for s in starts:
        vals = buckets.get(s, [])
        points.append(
            {
                "period_start": s.isoformat(),
                "median_price_per_m2_vnd": float(statistics.median(vals)) if vals else None,
                "listing_count": len(vals),
                "low_data": len(vals) < MIN_POINT_LISTINGS,
                "partial": s == last and partial_last,
                "backlog": s == backlog,
            }
        )
    return points


def _pct(new: float, old: float) -> float:
    return (new / old - 1) * 100


def _change(points: list[dict[str, Any]]) -> dict[str, Any]:
    good = [
        p["median_price_per_m2_vnd"]
        for p in points
        if not (p["low_data"] or p["partial"] or p["backlog"])
    ]
    return {
        "first_to_last_pct": _pct(good[-1], good[0]) if len(good) >= 2 else None,
        "last_period_pct": _pct(good[-1], good[-2]) if len(good) >= 2 else None,
        "periods_with_data": len(good),
    }


def market_trend(
    cards: list[dict[str, Any]],
    moves: dict[str, float],
    *,
    ward: str | None,
    property_type: str | None,
    interval: str = "week",
    periods: int = 12,
) -> dict[str, Any]:
    """`ward` must already be a canonical ward name (or None for the whole city)."""
    typed = [c for c in cards if not property_type or c["property_type"] == property_type]
    scoped = [c for c in typed if not ward or c["ward_new"] == ward]

    def dated(items: list[dict[str, Any]]) -> list[tuple[date, float]]:
        out = []
        for c in items:
            d, ppm = _date(c["first_seen_at"]), c["price_per_m2_vnd"]
            if d is not None and ppm:
                out.append((d, ppm))
        return out

    every = [d for d, _ in dated(cards)]
    anchor = max(every) if every else datetime.now(UTC).date()
    earliest = min(every) if every else None
    points = _series(dated(scoped), interval, periods, anchor, earliest)
    city_points = _series(dated(typed), interval, periods, anchor, earliest)

    tracked = [moves[c["listing_id"]] for c in scoped if c["listing_id"] in moves]
    changed = [m for m in tracked if m != 0]
    change = _change(points)
    low = change["periods_with_data"] < MIN_GOOD_POINTS
    notes = [
        text
        for applies, text in (
            (low, NOTE_FEW_WEEKS),
            (any(p["backlog"] for p in points), NOTE_BACKLOG),
            (points[-1]["partial"], NOTE_PARTIAL),
        )
        if applies
    ]
    return {
        "ward": ward,
        "property_type": property_type,
        "interval": interval,
        "points": points,
        "city_points": city_points,
        "change": change,
        "price_changes": {
            "listings_tracked": len(tracked),
            "up": sum(1 for m in changed if m > 0),
            "down": sum(1 for m in changed if m < 0),
            "median_change_pct": float(statistics.median(changed)) if changed else None,
        },
        "low_data": low,
        "note": " ".join([*notes, NOTE_ASKING]) if notes else None,
    }
