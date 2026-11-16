"""One searchable document per dedup cluster, built from Silver."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz
from dnprice.parse.common import fold
from dnprice.silver.clusters import read_clusters
from dnprice.silver.wards import resolve_ward

EXCERPT_CHARS = 600


@dataclass(frozen=True)
class ListingDoc:
    listing_id: str
    title: str
    ward: str | None
    street: str | None
    property_type: str
    price_vnd: float
    area_m2: float
    price_per_m2_vnd: float
    bedrooms: int | None
    floors: int | None
    road_width_m: float | None
    legal_status: str | None
    source_urls: tuple[str, ...]
    first_seen_at: str | None
    description_excerpt: str
    search_text: str

    def to_dict(self) -> dict[str, Any]:
        """Prompt-ready dict. No contact fields exist on the doc; the search text is left out."""
        d = asdict(self)
        d.pop("search_text")
        d["source_urls"] = list(self.source_urls)
        return d


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _int(value: Any) -> int | None:
    n = _num(value)
    return int(n) if n is not None else None


def build_documents(silver_root: Path) -> list[ListingDoc]:
    path = silver_root / "listings_current" / "part.jsonl.gz"
    if not path.exists():
        return []
    clusters = read_clusters(silver_root)
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in read_jsonl_gz(path):
        price, area = _num(row.get("price_vnd")), _num(row.get("area_m2"))
        if not price or not area or price <= 0 or area <= 0:
            continue
        lid = str(row["listing_id"])
        groups[clusters.get(lid, lid)].append(row)

    docs = []
    for members in groups.values():
        members.sort(key=lambda r: (str(r.get("last_seen_at") or ""), str(r["listing_id"])))
        rep = members[-1]
        price, area = float(rep["price_vnd"]), float(rep["area_m2"])
        ward = resolve_ward(rep)[0]
        title = str(rep.get("title") or "")
        desc = str(rep.get("description") or "")
        street = rep.get("street")
        urls = tuple(sorted({str(r["source_url"]) for r in members if r.get("source_url")}))
        firsts = [str(r["first_seen_at"]) for r in members if r.get("first_seen_at")]
        docs.append(
            ListingDoc(
                listing_id=str(rep["listing_id"]),
                title=title,
                ward=ward,
                street=str(street) if street else None,
                property_type=str(rep.get("property_type") or "other"),
                price_vnd=price,
                area_m2=area,
                price_per_m2_vnd=price / area,
                bedrooms=_int(rep.get("bedrooms")),
                floors=_int(rep.get("floors")),
                road_width_m=_num(rep.get("road_width_m")),
                legal_status=str(rep["legal_status"]) if rep.get("legal_status") else None,
                source_urls=urls,
                first_seen_at=min(firsts) if firsts else None,
                description_excerpt=desc[:EXCERPT_CHARS],
                search_text=fold(f"{title} {desc} {street or ''} {ward or ''}"),
            )
        )
    docs.sort(key=lambda d: d.listing_id)
    return docs
