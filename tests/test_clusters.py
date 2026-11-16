from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.silver.clusters import build_clusters, clusters_path, read_clusters, shingles

TEXT_A = "Ban nha mat tien duong Le Duan gan cho Han, 3 tang, so hong rieng, hem xe hoi rong rai"
TEXT_B = (
    "Cho thue can ho view bien Son Tra day du noi that, an ninh 24h, gan truong hoc va sieu thi"
)
TEXT_C = (
    "Dat nen khu do thi Hoa Xuan, duong 10m5, gan song Cu De, phap ly ro rang, thanh toan nhanh"
)


def _row(lid: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "listing_id": lid,
        "property_type": "house",
        "price_vnd": 3e9,
        "area_m2": 100.0,
        "first_seen_at": "2026-05-01T03:00:00+00:00",
    }
    return {**base, **kw}


def _write(silver: Path, rows: list[dict[str, Any]]) -> None:
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", rows)


def _build(tmp_path: Path, rows: list[dict[str, Any]]) -> Any:
    silver = tmp_path / "silver"
    _write(silver, rows)
    report = build_clusters(silver)
    return report, silver


def _entries(silver: Path) -> dict[str, dict[str, Any]]:
    return {str(r["listing_id"]): r for r in read_jsonl_gz(clusters_path(silver))}


def test_cross_source_text_duplicate(tmp_path: Path) -> None:
    rows = [
        _row(
            "muaban:2",
            title="Nha dep",
            description=TEXT_A,
            first_seen_at="2026-05-02T00:00:00+00:00",
        ),
        _row(
            "mogi:1", title="Nha dep", description=TEXT_A, first_seen_at="2026-05-01T00:00:00+00:00"
        ),
    ]
    report, silver = _build(tmp_path, rows)
    entries = _entries(silver)
    assert entries["mogi:1"]["cluster_id"] == "mogi:1"
    assert entries["muaban:2"]["cluster_id"] == "mogi:1"
    assert entries["muaban:2"]["rule"] == "text"
    assert entries["muaban:2"]["matched_to"] == "mogi:1"
    assert report.cross_source == 1
    assert report.multi_member == 1
    assert report.joined["text"] == 1
    assert "text=1" in report.format()


def _structured_rows(property_type: str) -> list[dict[str, Any]]:
    return [
        _row(
            "mogi:1",
            property_type=property_type,
            title="Nha A",
            description=TEXT_A,
            ward_new="Hai Chau",
            street="Đường Lê Độ",
            first_seen_at="2026-05-01T00:00:00+00:00",
        ),
        _row(
            "muaban:2",
            property_type=property_type,
            title="Nha B",
            description=TEXT_B,
            ward_new="Hai Chau",
            street="Lê Độ",
            price_vnd=3.04e9,
            first_seen_at="2026-05-02T00:00:00+00:00",
        ),
    ]


def test_structured_match_with_street_prefix_folding(tmp_path: Path) -> None:
    report, silver = _build(tmp_path, _structured_rows("house"))
    entries = _entries(silver)
    assert entries["muaban:2"]["cluster_id"] == "mogi:1"
    assert entries["muaban:2"]["rule"] == "structured"
    assert report.joined["structured"] == 1


def test_structured_match_not_used_for_apartments(tmp_path: Path) -> None:
    _, silver = _build(tmp_path, _structured_rows("apartment"))
    entries = _entries(silver)
    assert entries["muaban:2"]["cluster_id"] == "muaban:2"
    assert entries["muaban:2"]["rule"] is None


def test_structured_needs_tight_price(tmp_path: Path) -> None:
    rows = _structured_rows("house")
    rows[1]["price_vnd"] = 3.12e9  # 3.8% apart: fine for blocking, too far for structured
    _, silver = _build(tmp_path, rows)
    assert _entries(silver)["muaban:2"]["cluster_id"] == "muaban:2"


def test_blocking_beats_identical_text(tmp_path: Path) -> None:
    base = _row("a:1", title="T", description=TEXT_A, first_seen_at="2026-05-01T00:00:00+00:00")
    variants = {
        "type": {"property_type": "land"},
        "area": {"area_m2": 103.0},  # 2.9% apart
        "price": {"price_vnd": 3.3e9},  # 9% apart
    }
    for name, change in variants.items():
        other = _row(
            "b:2",
            title="T",
            description=TEXT_A,
            first_seen_at="2026-05-02T00:00:00+00:00",
            **change,
        )
        _, silver = _build(tmp_path / name, [base, other])
        assert _entries(silver)["b:2"]["cluster_id"] == "b:2", name


def test_close_area_and_price_still_text_match(tmp_path: Path) -> None:
    rows = [
        _row("a:1", description=TEXT_A, first_seen_at="2026-05-01T00:00:00+00:00"),
        _row(
            "b:2",
            description=TEXT_A,
            area_m2=101.5,
            price_vnd=3.1e9,
            first_seen_at="2026-05-02T00:00:00+00:00",
        ),
    ]
    _, silver = _build(tmp_path, rows)
    assert _entries(silver)["b:2"]["cluster_id"] == "a:1"


def test_short_texts_never_text_match(tmp_path: Path) -> None:
    short = "Nha dep gia re lien he"  # 6 words -> 4 shingles
    assert len(shingles(short)) < 5
    rows = [
        _row("a:1", title=short, first_seen_at="2026-05-01T00:00:00+00:00"),
        _row("b:2", title=short, first_seen_at="2026-05-02T00:00:00+00:00"),
    ]
    _, silver = _build(tmp_path, rows)
    assert _entries(silver)["b:2"]["cluster_id"] == "b:2"


def test_missing_price_or_area_stays_alone(tmp_path: Path) -> None:
    rows = [
        _row("a:1", description=TEXT_A, first_seen_at="2026-05-01T00:00:00+00:00"),
        _row("b:2", description=TEXT_A, price_vnd=None, first_seen_at="2026-05-02T00:00:00+00:00"),
        _row("c:3", description=TEXT_A, area_m2=None, first_seen_at="2026-05-03T00:00:00+00:00"),
        _row("d:4", description=TEXT_A, price_vnd=None, first_seen_at="2026-05-04T00:00:00+00:00"),
    ]
    report, silver = _build(tmp_path, rows)
    entries = _entries(silver)
    for lid in ("b:2", "c:3", "d:4"):
        assert entries[lid]["cluster_id"] == lid
    assert report.clusters == 4
    assert report.multi_member == 0


def test_incremental_stability_and_idempotence(tmp_path: Path) -> None:
    rows = [
        _row("mogi:1", description=TEXT_A, first_seen_at="2026-05-01T00:00:00+00:00"),
        _row("muaban:2", description=TEXT_A, first_seen_at="2026-05-02T00:00:00+00:00"),
        _row(
            "mogi:3", description=TEXT_C, price_vnd=5e9, first_seen_at="2026-05-03T00:00:00+00:00"
        ),
    ]
    silver = tmp_path / "silver"
    _write(silver, rows)
    build_clusters(silver)
    path = clusters_path(silver)
    first = path.read_bytes()

    again = build_clusters(silver)
    assert path.read_bytes() == first
    assert again.new == 0 and again.kept == 3

    before = _entries(silver)
    newcomer = _row("muaban:9", description=TEXT_A, first_seen_at="2026-06-01T00:00:00+00:00")
    _write(silver, [*rows, newcomer])
    report = build_clusters(silver)
    after = _entries(silver)
    assert report.new == 1 and report.kept == 3
    for lid, entry in before.items():
        assert after[lid] == entry
    assert after["muaban:9"]["cluster_id"] == "mogi:1"
    assert after["muaban:9"]["rule"] == "text"


def test_old_clusters_are_not_merged_by_a_bridge(tmp_path: Path) -> None:
    # A and B do not match each other. C matches A by text (score 1.0) and B by structure.
    a = _row(
        "a:1",
        description=TEXT_A,
        ward_new="Hai Chau",
        street="Nguyen Van Linh",
        price_vnd=3.1e9,
        first_seen_at="2026-05-01T00:00:00+00:00",
    )
    b = _row(
        "b:2",
        description=TEXT_B,
        ward_new="Hai Chau",
        street="Le Duan",
        first_seen_at="2026-05-02T00:00:00+00:00",
    )
    c = _row(
        "c:3",
        description=TEXT_A,
        ward_new="Hai Chau",
        street="Le Duan",
        first_seen_at="2026-05-03T00:00:00+00:00",
    )
    _, silver = _build(tmp_path, [a, b])
    assert _entries(silver)["b:2"]["cluster_id"] == "b:2"
    _write(silver, [a, b, c])
    build_clusters(silver)
    entries = _entries(silver)
    assert entries["c:3"]["cluster_id"] == "a:1"
    assert entries["c:3"]["rule"] == "text"
    assert entries["b:2"]["cluster_id"] == "b:2"
    assert entries["a:1"]["cluster_id"] == "a:1"


def test_read_clusters(tmp_path: Path) -> None:
    silver = tmp_path / "silver"
    assert read_clusters(silver) == {}
    _write(silver, [_row("a:1"), _row("b:2")])
    build_clusters(silver)
    assert read_clusters(silver) == {"a:1": "a:1", "b:2": "b:2"}
