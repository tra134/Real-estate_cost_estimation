"""Listing cards for the "Tin rao mới" grid. Standard library only.

Built once from Silver when the app loads. One card per dedup cluster: the member seen most
recently (same pick as the RAG documents). Cards carry no description and no contact fields.

There is no "active" flag in Silver: `listings_current` keeps every listing ever observed, and a
listing that is missing from one crawl may only be a crawl gap. So nothing is filtered as
inactive; `first_seen_at` ordering already puts fresh posts first.
"""

from collections import defaultdict
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz
from dnprice.parse.common import fold
from dnprice.silver.clusters import read_clusters
from dnprice.silver.wards import resolve_ward

PROPERTY_TYPES = frozenset({"house", "apartment", "land", "villa", "shophouse", "other"})
CITY = "Đà Nẵng"


def _num(value: Any) -> float | None:
    ok = isinstance(value, int | float) and not isinstance(value, bool)
    return float(value) if ok and value > 0 else None


def _int(value: Any) -> int | None:
    n = _num(value)
    return int(n) if n is not None else None


def _text(value: Any) -> str | None:
    return (str(value).strip() or None) if value else None


def _images(value: Any) -> list[str]:
    if not isinstance(value, list | tuple):
        return []
    return [u for u in value if isinstance(u, str) and u.startswith(("http://", "https://"))]


def _card(row: dict[str, Any]) -> dict[str, Any]:
    price, area = _num(row.get("price_vnd")), _num(row.get("area_m2"))
    ward = resolve_ward(row)[0]
    if ward is not None and (ward.startswith("old:") or ward.lower() == "unknown"):
        ward = None
    street = _text(row.get("street"))
    images = _images(row.get("image_urls"))
    ptype = str(row.get("property_type") or "other")
    return {
        "listing_id": str(row["listing_id"]),
        "source": str(row.get("source") or ""),
        "source_url": _text(row.get("source_url")),
        "title": str(row.get("title") or ""),
        "property_type": ptype if ptype in PROPERTY_TYPES else "other",
        "price_vnd": price,
        "area_m2": area,
        "price_per_m2_vnd": price / area if price and area else None,
        "bedrooms": _int(row.get("bedrooms")),
        "floors": _int(row.get("floors")),
        "ward_new": ward,
        "street": street,
        "address": ", ".join(p for p in (street, ward, CITY) if p),
        "first_seen_at": _text(row.get("first_seen_at")),
        "image_url": images[0] if images else None,
        "image_urls": images,
    }


def build_cards(silver_root: Path) -> list[dict[str, Any]]:
    path = silver_root / "listings_current" / "part.jsonl.gz"
    if not path.exists():
        return []
    clusters = read_clusters(silver_root)
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in read_jsonl_gz(path):
        lid = str(row["listing_id"])
        groups[clusters.get(lid, lid)].append(row)
    cards = []
    for members in groups.values():
        members.sort(key=lambda r: (str(r.get("last_seen_at") or ""), str(r["listing_id"])))
        cards.append(_card(members[-1]))
    return cards


def canonical_ward(wards: list[str], value: str) -> str | None:
    """Match a ward ignoring case and accents; None when it is not a known ward."""
    folded = fold(value)
    return next((w for w in wards if fold(w) == folded), None)


def query_cards(
    cards: list[dict[str, Any]],
    *,
    property_type: str | None = None,
    ward: str | None = None,
    min_price_vnd: float | None = None,
    max_price_vnd: float | None = None,
    sort: str = "newest",
    limit: int = 12,
    offset: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    """Filter, sort and page. `ward` must already be a canonical ward name."""
    hits = []
    for c in cards:
        price = c["price_vnd"]
        if property_type and c["property_type"] != property_type:
            continue
        if ward and c["ward_new"] != ward:
            continue
        if (min_price_vnd is not None or max_price_vnd is not None) and price is None:
            continue
        if min_price_vnd is not None and price < min_price_vnd:
            continue
        if max_price_vnd is not None and price > max_price_vnd:
            continue
        hits.append(c)
    hits.sort(key=lambda c: c["listing_id"])  # tie-break; the sorts below are stable
    if sort == "newest":
        hits.sort(key=lambda c: c["first_seen_at"] or "", reverse=True)
        hits.sort(key=lambda c: c["first_seen_at"] is None)  # undated last
    else:
        hits.sort(key=lambda c: c["price_vnd"] or 0, reverse=sort == "price_desc")
        hits.sort(key=lambda c: c["price_vnd"] is None)  # unpriced last
    return len(hits), hits[offset : offset + limit]
