from datetime import UTC, datetime
from typing import Any

from dnprice.api.market import trends, ward_market
from dnprice.rag.store import ListingDoc


def _doc(
    lid: str,
    first: str | None,
    ppm: float = 50e6,
    ward: str | None = "Hải Châu",
    ptype: str = "house",
) -> ListingDoc:
    return ListingDoc(
        listing_id=lid,
        title="t",
        ward=ward,
        street=None,
        property_type=ptype,
        price_vnd=ppm * 100,
        area_m2=100.0,
        price_per_m2_vnd=ppm,
        bedrooms=None,
        floors=None,
        road_width_m=None,
        legal_status=None,
        source_urls=(),
        first_seen_at=first,
        description_excerpt="",
        search_text="",
    )


def _by_key(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(r["ward_new"], r["property_type"]): r for r in rows}


def test_ward_market_median_and_count() -> None:
    docs = [_doc(f"a{i}", "2026-05-01T00:00:00+00:00", ppm=p) for i, p in enumerate([10, 20, 60])]
    docs.append(_doc("b", "2026-05-01T00:00:00+00:00", ward="Sơn Trà", ptype="land"))
    rows = _by_key(ward_market(docs))
    hc = rows[("Hải Châu", "house")]
    assert hc["listings"] == 3
    assert hc["median_price_per_m2_vnd"] == 20
    assert hc["change_28d"] is None  # no windows with enough listings
    assert rows[("Sơn Trà", "land")]["listings"] == 1


def test_ward_market_excludes_fallback_unknown_and_other_types() -> None:
    docs = [
        _doc("a", None, ward="old:Hòa Khánh"),
        _doc("b", None, ward="unknown"),
        _doc("c", None, ward=None),
        _doc("d", None, ptype="other"),
        _doc("e", None),
    ]
    rows = ward_market(docs)
    assert [(r["ward_new"], r["listings"]) for r in rows] == [("Hải Châu", 1)]


def test_change_28d_relative_median_of_windows() -> None:
    recent = [_doc(f"r{i}", f"2026-05-{20 + i:02d}T00:00:00+00:00", ppm=66e6) for i in range(5)]
    prior = [_doc(f"p{i}", f"2026-04-{10 + i:02d}T00:00:00+00:00", ppm=60e6) for i in range(5)]
    rows = ward_market(recent + prior)
    change = rows[0]["change_28d"]
    assert change is not None and abs(change - 0.1) < 1e-9


def test_change_28d_needs_five_on_each_side() -> None:
    recent = [_doc(f"r{i}", f"2026-05-{20 + i:02d}T00:00:00+00:00", ppm=66e6) for i in range(5)]
    prior = [_doc(f"p{i}", f"2026-04-{10 + i:02d}T00:00:00+00:00", ppm=60e6) for i in range(4)]
    assert ward_market(recent + prior)[0]["change_28d"] is None


def test_change_28d_uses_as_of() -> None:
    docs = [_doc(f"r{i}", "2026-05-20T00:00:00+00:00", ppm=66e6) for i in range(5)]
    docs += [_doc(f"p{i}", "2026-04-20T00:00:00+00:00", ppm=60e6) for i in range(5)]
    later = datetime(2026, 9, 1, tzinfo=UTC)
    assert ward_market(docs, as_of=later)[0]["change_28d"] is None


def test_trends_weekly_buckets_start_on_monday() -> None:
    docs = [
        _doc("a", "2026-05-04T10:00:00+00:00", ppm=10),  # Monday
        _doc("b", "2026-05-10T23:00:00+00:00", ppm=30),  # Sunday, same week
        _doc("c", "2026-05-11T00:00:00+00:00", ppm=40),  # next Monday
        _doc("d", "2026-05-05T00:00:00+00:00", ppm=99, ptype="land"),
        _doc("e", None),
        _doc("f", "2026-05-05T00:00:00+00:00", ward="old:x"),
    ]
    assert trends(docs) == [
        {
            "date": "2026-05-04",
            "property_type": "house",
            "median_price_per_m2_vnd": 20,
            "listings": 2,
        },
        {
            "date": "2026-05-04",
            "property_type": "land",
            "median_price_per_m2_vnd": 99,
            "listings": 1,
        },
        {
            "date": "2026-05-11",
            "property_type": "house",
            "median_price_per_m2_vnd": 40,
            "listings": 1,
        },
    ]
