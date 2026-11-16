from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.silver.versions import build_versions, read_versions


def _obs(
    silver: Path, day: str, lid: str = "a:1", price: float = 1e9, at: str | None = None, **kw: Any
) -> None:
    row = {
        "listing_id": lid,
        "observed_at": at or f"{day}T03:00:00+00:00",
        "price_vnd": price,
        "area_m2": 50.0,
        "title": "t",
        "description": "d",
        **kw,
    }
    path = silver / "listing_observations" / f"dt={day}" / "part.jsonl.gz"
    rows = list(read_jsonl_gz(path)) if path.exists() else []
    write_jsonl_gz(path, [*rows, row])


def test_unchanged_collapses(tmp_path: Path) -> None:
    for d in ("2026-05-01", "2026-05-02", "2026-05-03"):
        _obs(tmp_path, d)
    report = build_versions(tmp_path)
    rows = read_versions(tmp_path)
    assert (report.listings, report.versions) == (1, 1)
    assert rows[0]["change"] == ["new"] and rows[0]["observations"] == 3
    assert rows[0]["valid_to"] is None


def test_price_change_makes_v2(tmp_path: Path) -> None:
    _obs(tmp_path, "2026-05-01")
    _obs(tmp_path, "2026-05-02", price=9e8)
    report = build_versions(tmp_path)
    v1, v2 = read_versions(tmp_path)
    assert v2["version"] == 2 and v2["change"] == ["price"]
    assert v1["valid_to"] == v2["valid_from"] and v2["valid_to"] is None
    assert report.listings_with_price_change == 1


def test_area_and_text_changes(tmp_path: Path) -> None:
    _obs(tmp_path, "2026-05-01")
    _obs(tmp_path, "2026-05-02", area_m2=60.0, title="new")
    build_versions(tmp_path)
    assert read_versions(tmp_path)[1]["change"] == ["area", "text"]


def test_out_of_order_partitions_sort_by_time(tmp_path: Path) -> None:
    # The later partition name holds the earlier instant (05-02 03:00 +07 is 05-01 20:00 UTC).
    _obs(tmp_path, "2026-05-02", price=9e8, at="2026-05-02T03:00:00+07:00")
    _obs(tmp_path, "2026-05-03", price=1e9, at="2026-05-01T03:00:00+00:00")
    build_versions(tmp_path)
    v1, v2 = read_versions(tmp_path)
    assert v1["price_vnd"] == 1e9 and v2["price_vnd"] == 9e8
    assert v2["valid_from"].startswith("2026-05-01T20:00")


def test_idempotent_bytes(tmp_path: Path) -> None:
    _obs(tmp_path, "2026-05-01")
    _obs(tmp_path, "2026-05-02", price=9e8)
    _obs(tmp_path, "2026-05-02", lid="a:0")
    path = build_versions(tmp_path).path
    assert path is not None
    first = path.read_bytes()
    build_versions(tmp_path)
    assert path.read_bytes() == first
    assert [r["listing_id"] for r in read_versions(tmp_path)] == ["a:0", "a:1", "a:1"]


def test_flip_flop_is_three_versions(tmp_path: Path) -> None:
    for d, p in (("2026-05-01", 1e9), ("2026-05-02", 9e8), ("2026-05-03", 1e9)):
        _obs(tmp_path, d, price=p)
    report = build_versions(tmp_path)
    assert report.versions == 3
    assert [r["change"] for r in read_versions(tmp_path)] == [["new"], ["price"], ["price"]]
