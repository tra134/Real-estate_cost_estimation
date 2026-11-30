"""Listing detail for the in-site preview. Standard library only.

Built once from Silver when the app loads. Every listing in `listings_current` gets a detail
(not only the cluster card), so a link to any member works. No description, no contact fields.
"""

import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from dnprice.api.listings import _card, _int, _num, _text
from dnprice.jsonl import read_jsonl_gz
from dnprice.silver.clusters import read_clusters
from dnprice.silver.versions import read_versions

MIN_WARD_LISTINGS = 3


def _price_history(versions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One point per price (consecutive versions with the same price collapse)."""
    out: list[dict[str, Any]] = []
    for v in sorted(versions, key=lambda v: v["version"]):
        price = _num(v.get("price_vnd"))
        if out and out[-1]["price_vnd"] == price:
            continue
        out.append({"date": str(v["valid_from"])[:10], "price_vnd": price})
    return out


def build_details(silver_root: Path, cards: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    path = silver_root / "listings_current" / "part.jsonl.gz"
    if not path.exists():
        return {}
    clusters = read_clusters(silver_root)
    rows = list(read_jsonl_gz(path))
    members: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        lid = str(row["listing_id"])
        members[clusters.get(lid, lid)].append(row)
    versions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in read_versions(silver_root):
        versions[str(v["listing_id"])].append(v)

    ward_ppm: dict[tuple[str, str], list[float]] = defaultdict(list)
    for c in cards:
        if c["ward_new"] and c["price_per_m2_vnd"]:
            ward_ppm[(c["ward_new"], c["property_type"])].append(c["price_per_m2_vnd"])

    details: dict[str, dict[str, Any]] = {}
    for row in rows:
        lid = str(row["listing_id"])
        card = _card(row)
        vals = ward_ppm.get((card["ward_new"], card["property_type"]), [])
        median = float(statistics.median(vals)) if len(vals) >= MIN_WARD_LISTINGS else None
        own = card["price_per_m2_vnd"]
        others = [m for m in members[clusters.get(lid, lid)] if str(m["listing_id"]) != lid]
        details[lid] = {
            **card,
            "bathrooms": _int(row.get("bathrooms")),
            "frontage_m": _num(row.get("frontage_m")),
            "road_width_m": _num(row.get("road_width_m")),
            "direction": _text(row.get("direction")),
            "legal_status": _text(row.get("legal_status")),
            "ward_old": _text(row.get("ward_old")),
            "posted_at": _text(row.get("posted_at")),
            "last_seen_at": _text(row.get("last_seen_at")),
            "days_observed": _int(row.get("days_observed")),
            "price_history": _price_history(versions.get(lid, [])),
            "ward_median_price_per_m2_vnd": median,
            "vs_ward_pct": (own / median - 1) * 100 if own and median else None,
            "other_sources": [
                {
                    "listing_id": str(m["listing_id"]),
                    "source": str(m.get("source") or ""),
                    "source_url": _text(m.get("source_url")),
                    "price_vnd": _num(m.get("price_vnd")),
                }
                for m in sorted(others, key=lambda m: str(m["listing_id"]))
            ],
        }
    return details
