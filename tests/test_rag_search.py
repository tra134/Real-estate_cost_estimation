from pathlib import Path
from typing import Any

from dnprice.jsonl import write_jsonl_gz
from dnprice.rag.search import Retriever, SearchFilters
from dnprice.rag.store import build_documents


def _row(lid: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "listing_id": lid,
        "source": "mogi",
        "source_url": f"https://example.test/{lid}",
        "title": "Nha pho",
        "description": "synthetic",
        "property_type": "house",
        "price_vnd": 3e9,
        "area_m2": 100.0,
        "ward_new": "Hải Châu",
        "first_seen_at": "2026-05-01T00:00:00+00:00",
        "last_seen_at": "2026-05-02T00:00:00+00:00",
    }
    return {**base, **kw}


def _silver(tmp_path: Path, rows: list[dict[str, Any]], clusters: dict[str, str] | None) -> Path:
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", rows)
    mapping = clusters if clusters is not None else {r["listing_id"]: r["listing_id"] for r in rows}
    write_jsonl_gz(
        silver / "property_clusters" / "part.jsonl.gz",
        [{"listing_id": k, "cluster_id": v} for k, v in mapping.items()],
    )
    return silver


def _simple(tmp_path: Path, rows: list[dict[str, Any]]) -> Retriever:
    return Retriever.from_silver(_silver(tmp_path, rows, None))


def _retriever(tmp_path: Path) -> Retriever:
    rows = [
        _row("a1", price_vnd=2e9, bedrooms=2, description="gần biển, đẹp"),
        _row("a2", price_vnd=2e9, last_seen_at="2026-06-01T00:00:00+00:00", title="Dup"),
        _row("b1", price_vnd=4e9, ward_new="Sơn Trà", bedrooms=4, description="ngõ rộng"),
        _row("c1", price_vnd=1e9, property_type="land", ward_new="Sơn Trà"),
        _row("d1", price_vnd=None),
        _row("e1", price_vnd=3e9, ward_new="Sơn Trà", description="nhà gần biển Mỹ Khê"),
    ]
    clusters = {r["listing_id"]: r["listing_id"] for r in rows}
    clusters["a2"] = "a1"
    return Retriever.from_silver(_silver(tmp_path, rows, clusters))


def _ids(r: Retriever, f: SearchFilters) -> set[str]:
    return {x["listing_id"] for x in r.search_listings(None, f, k=20)}


def test_cluster_dedup_keeps_latest_and_all_urls(tmp_path: Path) -> None:
    rows = [_row("a1"), _row("a2", last_seen_at="2026-06-01T00:00:00+00:00")]
    docs = build_documents(_silver(tmp_path, rows, {"a1": "a1", "a2": "a1"}))
    assert len(docs) == 1
    assert docs[0].listing_id == "a2"
    assert len(docs[0].source_urls) == 2


def test_skips_rows_without_price(tmp_path: Path) -> None:
    r = _retriever(tmp_path)
    assert len(r) == 4
    assert r.get_listing("d1") is None


def test_hard_filters(tmp_path: Path) -> None:
    r = _retriever(tmp_path)
    assert _ids(r, SearchFilters(max_price_vnd=2.5e9, property_type="house")) == {"a2"}
    assert _ids(r, SearchFilters(wards=["hai chau"])) == {"a2"}
    assert _ids(r, SearchFilters(wards=["SON TRA"], property_type="house")) == {"b1", "e1"}
    assert _ids(r, SearchFilters(min_bedrooms=3)) == {"b1"}
    assert _ids(r, SearchFilters(property_type="land")) == {"c1"}
    assert r.search_listings(None, SearchFilters(max_price_vnd=1), k=5) == []


def test_bm25_phrase_match(tmp_path: Path) -> None:
    r = _retriever(tmp_path)
    res = r.search_listings("gan bien", SearchFilters(property_type="house"))
    assert [x["listing_id"] for x in res] == ["e1"]
    assert r.search_listings("khong co tu nay", SearchFilters()) == []


def test_bm25_orders_by_relevance(tmp_path: Path) -> None:
    r = _simple(
        tmp_path,
        [
            _row("x1", description="nha gan bien"),
            _row("x2", description="nha gan cho, bien xa"),
            _row("x3", description="nha trong hem"),
        ],
    )
    res = r.search_listings("gan bien", SearchFilters())
    assert [x["listing_id"] for x in res] == ["x1", "x2"]


def test_good_value_when_no_query(tmp_path: Path) -> None:
    r = _simple(tmp_path, [_row(f"v{i}", price_vnd=p) for i, p in enumerate([2e9, 3e9, 4e9])])
    assert r.search_listings(None, SearchFilters())[0]["listing_id"] == "v0"


def test_market_stats(tmp_path: Path) -> None:
    r = _simple(
        tmp_path, [_row(f"m{i}", price_vnd=p * 1e8) for i, p in enumerate(range(10, 60, 10))]
    )
    s = r.market_stats("hai chau", "house")
    assert s["count"] == 5
    assert s["median_price_per_m2_vnd"] == 3e7
    assert s["p25_price_per_m2_vnd"] == 2e7
    assert s["p75_price_per_m2_vnd"] == 4e7
    assert s["median_area_m2"] == 100.0
    assert r.market_stats("nowhere", None)["count"] == 0


def test_wards_and_to_dict(tmp_path: Path) -> None:
    r = _retriever(tmp_path)
    assert r.wards() == ["Hải Châu", "Sơn Trà"]
    d = r.get_listing("e1")
    assert d is not None
    assert "search_text" not in d
    assert len(d["description_excerpt"]) <= 600
