"""Hard filters, then BM25 (or a good-value ordering) over the listing documents."""

import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dnprice.parse.common import fold
from dnprice.rag.bm25 import BM25
from dnprice.rag.store import ListingDoc, build_documents


@dataclass
class SearchFilters:
    property_type: str | None = None
    wards: list[str] = field(default_factory=list)
    min_price_vnd: float | None = None
    max_price_vnd: float | None = None
    min_area_m2: float | None = None
    max_area_m2: float | None = None
    min_bedrooms: int | None = None
    min_floors: int | None = None
    min_road_width_m: float | None = None
    legal_status: str | None = None


def _quantile(values: list[float], q: float) -> float:
    s = sorted(values)
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


class Retriever:
    def __init__(self, docs: list[ListingDoc]) -> None:
        self._docs = docs
        self._by_id = {d.listing_id: d for d in docs}
        self._index = {d.listing_id: i for i, d in enumerate(docs)}
        self._bm25 = BM25([d.search_text for d in docs])
        groups: dict[tuple[str | None, str], list[float]] = {}
        for d in docs:
            groups.setdefault((d.ward, d.property_type), []).append(d.price_per_m2_vnd)
        self._median = {k: statistics.median(v) for k, v in groups.items()}

    @classmethod
    def from_silver(cls, silver_root: Path) -> "Retriever":
        return cls(build_documents(silver_root))

    def __len__(self) -> int:
        return len(self._docs)

    def wards(self) -> list[str]:
        return sorted({d.ward for d in self._docs if d.ward and not d.ward.startswith("old:")})

    def get_listing(self, listing_id: str) -> dict[str, Any] | None:
        doc = self._by_id.get(listing_id)
        return doc.to_dict() if doc else None

    @staticmethod
    def _passes(d: ListingDoc, f: SearchFilters, wards: set[str]) -> bool:
        checks = (
            f.property_type is None or d.property_type == f.property_type,
            not wards or (d.ward is not None and fold(d.ward) in wards),
            f.min_price_vnd is None or d.price_vnd >= f.min_price_vnd,
            f.max_price_vnd is None or d.price_vnd <= f.max_price_vnd,
            f.min_area_m2 is None or d.area_m2 >= f.min_area_m2,
            f.max_area_m2 is None or d.area_m2 <= f.max_area_m2,
            f.min_bedrooms is None or (d.bedrooms is not None and d.bedrooms >= f.min_bedrooms),
            f.min_floors is None or (d.floors is not None and d.floors >= f.min_floors),
            f.min_road_width_m is None
            or (d.road_width_m is not None and d.road_width_m >= f.min_road_width_m),
            f.legal_status is None or d.legal_status == f.legal_status,
        )
        return all(checks)

    def _filtered(self, f: SearchFilters) -> list[ListingDoc]:
        wards = {fold(w) for w in f.wards}
        return [d for d in self._docs if self._passes(d, f, wards)]

    def search_listings(
        self, query: str | None, filters: SearchFilters, k: int = 8
    ) -> list[dict[str, Any]]:
        pool = self._filtered(filters)
        if query and query.strip():
            scored = [(self._bm25.score(query, self._index[d.listing_id]), d) for d in pool]
            scored = [(s, d) for s, d in scored if s > 0]
        else:
            # "good value" first: furthest below the ward x type median price per m2
            scored = [
                (1.0 - d.price_per_m2_vnd / self._median[(d.ward, d.property_type)], d)
                for d in pool
            ]
        scored.sort(key=lambda t: (-t[0], t[1].listing_id))
        out = []
        for score, d in scored[:k]:
            item = d.to_dict()
            item["score"] = round(score, 4)
            out.append(item)
        return out

    def market_stats(self, ward: str | None, property_type: str | None) -> dict[str, Any]:
        f = SearchFilters(property_type=property_type, wards=[ward] if ward else [])
        docs = self._filtered(f)
        if not docs:
            return {"count": 0, "ward": ward, "property_type": property_type}
        ppm = [d.price_per_m2_vnd for d in docs]
        return {
            "count": len(docs),
            "ward": ward,
            "property_type": property_type,
            "median_price_per_m2_vnd": statistics.median(ppm),
            "p25_price_per_m2_vnd": _quantile(ppm, 0.25),
            "p75_price_per_m2_vnd": _quantile(ppm, 0.75),
            "median_price_vnd": statistics.median(d.price_vnd for d in docs),
            "median_area_m2": statistics.median(d.area_m2 for d in docs),
        }
