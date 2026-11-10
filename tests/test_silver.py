import gzip
import json
from pathlib import Path
from typing import Any

from dnprice.ingest.bronze import BronzeRecord, write_record
from dnprice.jsonl import read_jsonl_gz
from dnprice.parse.common import ParsedListing, ParseFailure
from dnprice.silver.build import build_current, build_silver


def _bronze(root: Path, source: str, key: str, day: str, payload: Any = "ok") -> None:
    rec: BronzeRecord = {
        "source": source,
        "listing_key": key,
        "url": f"https://x/{key}",
        "fetched_at": f"{day}T03:00:00+00:00",
        "status_code": 200,
        "content_hash": "h",
        "payload_type": "json",
        "payload": payload,
    }
    write_record(root, rec)


def _parse(record: BronzeRecord) -> ParsedListing:
    if record["payload"] == "bad":
        raise ParseFailure("no price")
    if record["payload"] == "boom":
        raise KeyError("x")
    price = record["payload"].get("price", 2e9) if isinstance(record["payload"], dict) else 2e9
    return ParsedListing(
        listing_id=f"{record['source']}:{record['listing_key']}",
        source=record["source"],
        listing_key=record["listing_key"],
        source_url=record["url"],
        observed_at=record["fetched_at"],
        parser_version="t1",
        property_type="house",
        price_vnd=price,
        area_m2=100.0,
    )


PARSERS = {"a": _parse, "b": _parse}


def test_publish_quarantine_manifest_and_idempotence(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    for k in ("2", "1", "3"):
        _bronze(bronze, "a", k, "2026-05-01")
    for i in range(19):
        _bronze(bronze, "b", f"k{i}", "2026-05-01")
    _bronze(bronze, "b", "bad1", "2026-05-01", "bad")
    report = build_silver(bronze, silver, "2026-05-01", PARSERS)
    assert report.ok
    part = silver / "listing_observations" / "dt=2026-05-01" / "part.jsonl.gz"
    rows = list(read_jsonl_gz(part))
    assert [r["listing_id"] for r in rows] == sorted(r["listing_id"] for r in rows)
    assert len(rows) == 22
    quarantine = list(read_jsonl_gz(silver / "_quarantine/dt=2026-05-01/b.jsonl.gz"))
    assert quarantine == [
        {"listing_id": "b:bad1", "source": "b", "error": "ParseFailure: no price"}
    ]
    manifest = json.loads((silver / "_manifests/dt=2026-05-01.json").read_text())
    assert manifest["sources"]["a"]["input_files"] == 3
    assert len(manifest["sources"]["a"]["input_sha256"]) == 64
    assert manifest["sources"]["b"]["rows"] == 19
    assert manifest["sources"]["b"]["status"] == "published"
    assert manifest["sources"]["a"]["parser_versions"] == ["t1"]
    first = part.read_bytes()
    manifest_bytes = (silver / "_manifests/dt=2026-05-01.json").read_bytes()
    build_silver(bronze, silver, "2026-05-01", PARSERS)
    assert part.read_bytes() == first
    assert (silver / "_manifests/dt=2026-05-01.json").read_bytes() == manifest_bytes
    assert not (silver / "_staging" / "dt=2026-05-01").exists()


def test_halted_source_does_not_block_others(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    for i in range(3):
        _bronze(bronze, "a", f"k{i}", "2026-05-01")
    _bronze(bronze, "b", "g", "2026-05-01")
    _bronze(bronze, "b", "x", "2026-05-01", "boom")  # 50% < 95%
    report = build_silver(bronze, silver, "2026-05-01", PARSERS)
    assert not report.ok
    assert report.halted == ["b"]
    assert "HALTED" in report.format()
    rows = list(read_jsonl_gz(silver / "listing_observations/dt=2026-05-01/part.jsonl.gz"))
    assert {r["source"] for r in rows} == {"a"}
    manifest = json.loads((silver / "_manifests/dt=2026-05-01.json").read_text())
    assert manifest["sources"]["b"]["status"] == "halted"
    assert manifest["sources"]["b"]["rows"] == 0
    assert (silver / "_quarantine/dt=2026-05-01/b.jsonl.gz").exists()


def test_configurable_threshold_and_missing_parser(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    _bronze(bronze, "a", "g", "2026-05-01")
    _bronze(bronze, "a", "x", "2026-05-01", "bad")
    _bronze(bronze, "zzz", "q", "2026-05-01")
    report = build_silver(bronze, silver, "2026-05-01", PARSERS, min_parse_rate=0.5)
    assert report.sources["a"].published
    assert report.halted == ["zzz"]  # no parser registered -> quarantined -> halted
    err = next(read_jsonl_gz(silver / "_quarantine/dt=2026-05-01/zzz.jsonl.gz"))["error"]
    assert "no parser" in err


def test_current_first_last_seen(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    _bronze(bronze, "a", "1", "2026-05-01", {"price": 2e9})
    _bronze(bronze, "a", "2", "2026-05-01", {"price": 3e9})
    _bronze(bronze, "a", "1", "2026-05-02", {"price": 2.5e9})
    build_silver(bronze, silver, "2026-05-01", PARSERS)
    build_silver(bronze, silver, "2026-05-02", PARSERS)
    out = build_current(silver)
    rows = {r["listing_id"]: r for r in read_jsonl_gz(out)}
    assert set(rows) == {"a:1", "a:2"}
    one = rows["a:1"]
    assert one["price_vnd"] == 2.5e9  # latest observation wins
    assert one["first_seen_at"].startswith("2026-05-01")
    assert one["last_seen_at"].startswith("2026-05-02")
    assert one["days_observed"] == 2
    assert rows["a:2"]["days_observed"] == 1
    assert gzip.decompress(out.read_bytes()).count(b"\n") == 2
    before = out.read_bytes()
    assert build_current(silver) == out and out.read_bytes() == before
