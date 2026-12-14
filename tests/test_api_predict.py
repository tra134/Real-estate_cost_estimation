from pathlib import Path
from typing import Any

import pytest

from dnprice.api import predict as predict_mod
from dnprice.api.predict import MODEL_VERSION, predict
from dnprice.jsonl import write_jsonl_gz
from dnprice.rag.search import Retriever


def _row(lid: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "listing_id": lid,
        "source": "mogi",
        "source_url": f"https://example.test/{lid}",
        "title": f"T {lid}",
        "description": "synthetic",
        "property_type": "house",
        "price_vnd": 5e9,
        "area_m2": 50.0,  # 100 million / m2
        "ward_new": "Hải Châu",
        "first_seen_at": "2026-05-01T00:00:00+00:00",
        "last_seen_at": "2026-05-02T00:00:00+00:00",
    }
    return {**base, **kw}


def _retriever(tmp_path: Path, rows: list[dict[str, Any]]) -> Retriever:
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", rows)
    write_jsonl_gz(
        silver / "property_clusters" / "part.jsonl.gz",
        [{"listing_id": r["listing_id"], "cluster_id": r["listing_id"]} for r in rows],
    )
    return Retriever.from_silver(silver)


def _hc_rows(n: int = 10, **kw: Any) -> list[dict[str, Any]]:
    # ppm2 = 100M .. 100M + (n-1)*10M ; price = ppm2 * 50
    return [
        _row(f"h{i:02d}", price_vnd=(100e6 + i * 10e6) * 50, area_m2=50.0, **kw) for i in range(n)
    ]


REQ: dict[str, Any] = {"property_type": "house", "ward_new": "hai chau", "area_m2": 100.0}
_SHIPPED_CALIBRATION = predict_mod.interval_calibration


@pytest.fixture(autouse=True)
def _no_calibration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tests check the pool-spread range; the shipped calibration is tested on its own."""
    monkeypatch.setattr(predict_mod, "interval_calibration", lambda: None)


def test_calibrated_range(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cal = {"types": {"house": {"low": 0.7, "high": 1.5}}, "_all": {"low": 0.5, "high": 2.0}}
    monkeypatch.setattr(predict_mod, "interval_calibration", lambda: cal)
    out = predict(REQ, _retriever(tmp_path, _hc_rows(11)), [])
    assert out["price_vnd"] == 14e9
    assert out["interval_low_vnd"] == pytest.approx(14e9 * 0.7, abs=1e7)
    assert out["interval_high_vnd"] == pytest.approx(14e9 * 1.5, abs=1e7)
    # Too few comparables: the wide fallback band still applies.
    small = predict(REQ, _retriever(tmp_path / "s", _hc_rows(3)), [])
    assert small["interval_low_vnd"] == pytest.approx(11e9 * 0.6, abs=1e7)


def test_shipped_calibration_matches_model() -> None:
    _SHIPPED_CALIBRATION.cache_clear()
    cal = _SHIPPED_CALIBRATION()
    assert cal is not None and cal["level"] == 0.8
    for entry in [*cal["types"].values(), cal["_all"]]:
        assert 0 < entry["low"] < 1 < entry["high"]


def test_neighbours_and_interval(tmp_path: Path) -> None:
    # 11 identical-looking listings, ppm2 100..200M: the 10 nearest (ties by id) are h00..h09,
    # whose equal-weight median is 140M. The pool's p10/p90 (110M/190M around its 150M median)
    # set the interval's width around that estimate.
    r = _retriever(tmp_path, _hc_rows(11))
    out = predict(REQ, r, [])
    assert out["model_version"] == MODEL_VERSION
    assert out["price_vnd"] == 14e9
    assert out["interval_level"] == 0.8
    assert out["interval_low_vnd"] == pytest.approx(14e9 * 110 / 150, abs=1e7)
    assert out["interval_high_vnd"] == pytest.approx(14e9 * 190 / 150, abs=1e7)
    assert out["price_per_m2_vnd"] == 140e6
    assert out["comparable_level"] == "ward_type"
    assert out["comparable_count"] == 11
    assert out["neighbour_count"] == 10


def test_closest_area_dominates(tmp_path: Path) -> None:
    # 5 listings the same size as the request at 200M/m2, 10 much smaller ones at 100M/m2.
    rows = [_row(f"a{i}", area_m2=100.0, price_vnd=200e6 * 100) for i in range(5)]
    rows += [_row(f"b{i:02d}", area_m2=30.0, price_vnd=100e6 * 30) for i in range(10)]
    out = predict(REQ, _retriever(tmp_path, rows), [])
    assert out["price_vnd"] == 20e9
    assert [c["listing_id"] for c in out["comparables"]] == [f"a{i}" for i in range(5)]
    assert out["comparables"][0]["similarity"] == 1.0
    assert out["comparables"][0]["price_per_m2_vnd"] == 200e6


def test_same_ward_preferred_over_other_ward(tmp_path: Path) -> None:
    rows = [_row(f"h{i}", price_vnd=150e6 * 50) for i in range(5)]
    rows += [_row(f"s{i:02d}", ward_new="Sơn Trà", price_vnd=60e6 * 50) for i in range(10)]
    out = predict({**REQ, "area_m2": 50.0}, _retriever(tmp_path, rows), [])
    assert out["price_vnd"] == 150e6 * 50
    assert {c["ward_new"] for c in out["comparables"]} == {"Hải Châu"}


def test_same_street_and_rooms_rank_first(tmp_path: Path) -> None:
    rows = [_row(f"x{i}", street="Lê Lợi", bedrooms=3) for i in range(2)]
    rows += [_row(f"y{i}", street="Trần Phú", bedrooms=6) for i in range(6)]
    req = {**REQ, "area_m2": 50.0, "street": "le loi", "bedrooms": 3}
    out = predict(req, _retriever(tmp_path, rows), [])
    assert [c["listing_id"] for c in out["comparables"][:2]] == ["x0", "x1"]


def test_backoff_levels(tmp_path: Path) -> None:
    rows = _hc_rows(3) + [_row(f"s{i}", ward_new="Sơn Trà") for i in range(4)]
    rows += [_row(f"l{i}", property_type="land", ward_new="Sơn Trà") for i in range(10)]
    r = _retriever(tmp_path, rows)
    assert predict(REQ, r, [])["comparable_level"] == "city_type"  # 7 houses city-wide
    r2 = _retriever(
        tmp_path / "b", _hc_rows(2) + [_row(f"l{i}", property_type="land") for i in range(6)]
    )
    assert predict(REQ, r2, [])["comparable_level"] == "city_all"


def test_small_sample_widens_band(tmp_path: Path) -> None:
    r = _retriever(tmp_path, _hc_rows(3))  # median 110M
    out = predict(REQ, r, [])
    assert out["price_vnd"] == 11e9
    assert out["interval_low_vnd"] == pytest.approx(11e9 * 0.6, abs=1e7)
    assert out["interval_high_vnd"] == pytest.approx(11e9 * 1.4, abs=1e7)
    assert "Ít dữ liệu so sánh" in [f["name"] for f in out["factors"]]


def test_road_adjustment_and_cap(tmp_path: Path) -> None:
    r = _retriever(tmp_path, _hc_rows(10, road_width_m=4.0))
    base = predict(REQ, r, [])["price_vnd"]
    out = predict({**REQ, "road_width_m": 6.0}, r, [])  # +2 m -> +6%
    assert out["price_vnd"] == pytest.approx(base * 1.06, abs=1e7)
    road = next(f for f in out["factors"] if f["name"] == "Chiều rộng đường")
    assert road["effect_vnd"] == pytest.approx(base * 0.06, abs=1e7)
    big = predict({**REQ, "road_width_m": 40.0}, r, [])
    assert big["price_vnd"] == pytest.approx(base * 1.15, abs=1e7)
    low = predict({**REQ, "road_width_m": 0.5}, r, [])
    assert low["price_vnd"] == pytest.approx(base * (1 - 0.105), abs=1e7)


def test_road_ignored_without_comparable_data(tmp_path: Path) -> None:
    r = _retriever(tmp_path, _hc_rows(10))
    out = predict({**REQ, "road_width_m": 9.0}, r, [])
    assert "Chiều rộng đường" not in [f["name"] for f in out["factors"]]


def test_floors_and_legal(tmp_path: Path) -> None:
    r = _retriever(tmp_path, _hc_rows(10, floors=2))
    base = predict(REQ, r, [])["price_vnd"]
    out = predict({**REQ, "floors": 4}, r, [])
    assert out["price_vnd"] == pytest.approx(base * 1.08, abs=1e7)
    assert predict({**REQ, "floors": 20}, r, [])["price_vnd"] == pytest.approx(base * 1.2, abs=1e7)
    weak = predict({**REQ, "legal_status": "hdmb"}, r, [])
    assert weak["price_vnd"] == pytest.approx(base * 0.9, abs=1e7)
    clean = predict({**REQ, "legal_status": "so_do"}, r, [])
    assert clean["price_vnd"] == base


def test_floors_not_applied_to_land(tmp_path: Path) -> None:
    r = _retriever(tmp_path, _hc_rows(10, floors=2, property_type="land"))
    out = predict({**REQ, "property_type": "land", "floors": 6}, r, [])
    assert "Số tầng" not in [f["name"] for f in out["factors"]]


def test_factors_sorted_and_ward_effect(tmp_path: Path) -> None:
    rows = _hc_rows(10, road_width_m=4.0) + [
        _row(f"s{i}", ward_new="Sơn Trà", price_vnd=1e9) for i in range(10)
    ]
    r = _retriever(tmp_path, rows)
    out = predict({**REQ, "road_width_m": 5.0, "legal_status": "hdmb"}, r, [])
    effects = [abs(f["effect_vnd"]) for f in out["factors"]]
    assert effects == sorted(effects, reverse=True)
    ward = next(f for f in out["factors"] if f["name"] == "Phường")
    assert ward["effect_vnd"] > 0  # Hải Châu median above the city median
    assert next(f for f in out["factors"] if f["name"] == "Diện tích")["effect_vnd"] == 0


def test_errors(tmp_path: Path) -> None:
    r = _retriever(tmp_path, _hc_rows(6))
    with pytest.raises(ValueError, match="unknown ward"):
        predict({**REQ, "ward_new": "Atlantis"}, r, [])
    with pytest.raises(ValueError, match="area"):
        predict({**REQ, "area_m2": 0}, r, [])


def test_comparables_sorted_by_similarity(tmp_path: Path) -> None:
    areas = [30.0, 45.0, 90.0, 100.0, 110.0, 150.0, 300.0]
    rows = [_row(f"c{int(a)}", area_m2=a, price_vnd=a * 100e6) for a in areas]
    r = _retriever(tmp_path, rows)
    out = predict(REQ, r, [])
    got = [c["area_m2"] for c in out["comparables"]]
    assert got == [100.0, 110.0, 90.0, 150.0, 45.0]
    sims = [c["similarity"] for c in out["comparables"]]
    assert sims == sorted(sims, reverse=True)
    c = out["comparables"][0]
    assert c["source_url"] == "https://example.test/c100"
    assert c["first_seen_at"] == "2026-05-01"
    assert c["ward_new"] == "Hải Châu"
