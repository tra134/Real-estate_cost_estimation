from typing import Any

from dnprice.ml.loo_eval import evaluate
from dnprice.rag.store import ListingDoc


def _doc(lid: str, area: float, ppm: float, **kw: Any) -> ListingDoc:
    base: dict[str, Any] = {
        "listing_id": lid,
        "title": lid,
        "ward": "Hải Châu",
        "street": None,
        "property_type": "house",
        "price_vnd": area * ppm,
        "area_m2": area,
        "price_per_m2_vnd": ppm,
        "bedrooms": None,
        "floors": None,
        "road_width_m": None,
        "legal_status": None,
        "source_urls": (),
        "first_seen_at": None,
        "description_excerpt": "",
        "search_text": lid,
    }
    return ListingDoc(**{**base, **kw})


def test_comparables_beat_median_when_size_drives_price() -> None:
    # Small homes cost more per m2: the median over all sizes is wrong for both groups,
    # while the nearest comparables match each listing with its own size group.
    docs = [_doc(f"s{i}", 40.0 + i, 150e6) for i in range(8)]
    docs += [_doc(f"b{i}", 200.0 + i, 50e6) for i in range(8)]
    out = evaluate(docs)
    assert out["all/comparables"]["n"] == 16
    assert out["all/comparables"]["mdape"] < 0.05
    assert out["all/ward_type_median"]["mdape"] > 0.3
    assert set(out) == {
        "all/comparables",
        "all/ward_type_median",
        "house/comparables",
        "house/ward_type_median",
    }
