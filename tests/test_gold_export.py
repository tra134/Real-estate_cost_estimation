from pathlib import Path
from typing import Any

from dnprice.gold.export import TRAIN_COLUMNS, ExportReport, export_training
from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz


def _row(lid: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "listing_id": lid,
        "property_type": "house",
        "price_vnd": 3e9,
        "area_m2": 100.0,
        "first_seen_at": "2026-05-01T03:00:00+00:00",
    }
    return {**base, **kw}


def _export(
    tmp_path: Path, rows: list[dict[str, Any]]
) -> tuple[ExportReport, list[dict[str, Any]]]:
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", rows)
    out = tmp_path / "gold" / "train.jsonl.gz"
    report = export_training(silver, out)
    return report, list(read_jsonl_gz(out))


def test_validity_drops_are_counted(tmp_path: Path) -> None:
    rows = [
        _row("ok"),
        _row("np", price_vnd=None),
        _row("na", area_m2=None),
        _row("cheap", price_vnd=5e7, area_m2=20.0),
        _row("huge", price_vnd=2e12, area_m2=3000.0),
        _row("tiny", area_m2=2.0),
        _row("vast", area_m2=30000.0),
        _row("ppm_low", price_vnd=2e8, area_m2=1000.0),  # 2e5 / m2
        _row("ppm_high", price_vnd=9e11, area_m2=100.0),  # 9e9 / m2
    ]
    report, out = _export(tmp_path, rows)
    assert [r["listing_id"] for r in out] == ["ok"]
    assert report.rows_in == 9 and report.rows_out == 1
    assert dict(report.dropped) == {
        "no_price": 1,
        "no_area": 1,
        "price_out_of_range": 2,
        "area_out_of_range": 2,
        "price_per_m2_out_of_range": 2,
    }
    assert "no_price=1" in report.format()


def test_ward_fallback_and_geo_precision(tmp_path: Path) -> None:
    rows = [
        _row("a", ward_new="Hai Chau", street="Le Duan"),
        _row("b", ward_old="Nowhere", district_old="Ngu Hanh Son"),
        _row("c", ward_old="Nowhere"),
        _row("d"),
    ]
    _, out = _export(tmp_path, rows)
    by_id = {r["listing_id"]: r for r in out}
    assert (by_id["a"]["ward_new"], by_id["a"]["geo_precision"]) == ("Hai Chau", "street")
    assert (by_id["b"]["ward_new"], by_id["b"]["geo_precision"]) == (
        "old:Ngu Hanh Son/Nowhere",
        "ward",
    )
    assert by_id["c"]["ward_new"] == "old:Nowhere"
    assert (by_id["d"]["ward_new"], by_id["d"]["geo_precision"]) == ("unknown", "unknown")
    assert by_id["d"]["legal_status"] == "unknown"
    assert all(r["cluster_id"] == r["listing_id"] for r in out)


def test_ward_map_is_used_and_counted(tmp_path: Path) -> None:
    rows = [
        _row("src", ward_new="Hải Châu", ward_old="Khuê Mỹ", district_old="Ngũ Hành Sơn"),
        _row("map", ward_old="Khuê Mỹ", district_old="Ngũ Hành Sơn"),
        _row("fb", ward_old="Bắc Mỹ An", district_old="Ngũ Hành Sơn"),
        _row("none"),
    ]
    report, out = _export(tmp_path, rows)
    by_id = {r["listing_id"]: r["ward_new"] for r in out}
    assert by_id["src"] == "Hải Châu"  # the source's own value wins over the map
    assert by_id["map"] == "Ngũ Hành Sơn"
    assert by_id["fb"] == "old:Ngũ Hành Sơn/Bắc Mỹ An"
    assert dict(report.ward_paths) == {"source": 1, "mapped": 1, "fallback": 1, "none": 1}
    assert "source=1 mapped=1 fallback=1 none=1" in report.format()


def test_columns_exact(tmp_path: Path) -> None:
    _, out = _export(tmp_path, [_row("x")])
    assert list(out[0]) == sorted(TRAIN_COLUMNS)  # keys are written sorted
    assert set(out[0]) == set(TRAIN_COLUMNS)


def test_cluster_id_from_table_with_fallback(tmp_path: Path) -> None:
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", [_row("a"), _row("b")])
    write_jsonl_gz(
        silver / "property_clusters" / "part.jsonl.gz",
        [{"listing_id": "a", "cluster_id": "c1"}],
    )
    out = tmp_path / "gold" / "train.jsonl.gz"
    report = export_training(silver, out)
    assert {r["listing_id"]: r["cluster_id"] for r in read_jsonl_gz(out)} == {"a": "c1", "b": "b"}
    assert report.unclustered == 1
    assert "table=1 fallback=1" in report.format()


def test_cluster_id_falls_back_without_table(tmp_path: Path) -> None:
    report, out = _export(tmp_path, [_row("a"), _row("b")])
    assert [r["cluster_id"] for r in out] == ["a", "b"]
    assert report.unclustered == 2
