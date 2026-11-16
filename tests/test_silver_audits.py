import json
from pathlib import Path
from typing import Any

from dnprice.ingest.bronze import BronzeRecord, write_record
from dnprice.jsonl import read_jsonl_gz
from dnprice.parse.common import ParsedListing
from dnprice.silver import audits as aud
from dnprice.silver.build import build_silver

DAYS = [f"2026-05-{d:02d}" for d in range(1, 8)]
FAULT_DAY = "2026-05-08"
SOURCES = ("ok", "crash", "nulls", "units")


def _bronze(root: Path, source: str, key: str, day: str, payload: dict[str, Any]) -> None:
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
    p = record["payload"]
    assert isinstance(p, dict)
    return ParsedListing(
        listing_id=f"{record['source']}:{record['listing_key']}",
        source=record["source"],
        listing_key=record["listing_key"],
        source_url=record["url"],
        observed_at=record["fetched_at"],
        parser_version="t1",
        property_type=p.get("type", "house"),
        price_vnd=p.get("price"),
        area_m2=p.get("area"),
        ward_new=p.get("ward"),
    )


PARSERS = {s: _parse for s in SOURCES}


def _day(
    bronze: Path,
    day: str,
    source: str,
    n: int = 20,
    *,
    price_mult: float = 1.0,
    area: float | None = 100.0,
) -> None:
    for i in range(n):
        payload = {
            "price": (2e9 + i * 1e7) * price_mult,
            "area": area,
            "type": "house",
            "ward": "Hai Chau",
        }
        _bronze(bronze, source, f"k{i}", day, payload)


def _manifest(silver: Path, day: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((silver / f"_manifests/dt={day}.json").read_text())
    return data


def _by_name(manifest: dict[str, Any], source: str) -> dict[str, dict[str, Any]]:
    return {a["name"]: a for a in manifest["sources"][source]["audits"]}


def _history(bronze: Path, silver: Path) -> None:
    for day in DAYS:
        for source in SOURCES:
            _day(bronze, day, source)
        assert build_silver(bronze, silver, day, PARSERS).ok


def test_insufficient_history_is_skipped_not_halted(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    _day(bronze, DAYS[0], "ok")
    report = build_silver(bronze, silver, DAYS[0], PARSERS)
    assert report.ok
    audits = _by_name(_manifest(silver, DAYS[0]), "ok")
    assert audits["volume_vs_median"]["status"] == "skipped"
    assert audits["volume_vs_median"]["detail"] == "insufficient_history"
    assert audits["null_rate:ward"]["status"] == "skipped"
    assert "skipped (insufficient_history)" in report.format()


def test_manifest_stores_null_rates_for_later_days(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    _day(bronze, DAYS[0], "ok", area=None)
    build_silver(bronze, silver, DAYS[0], PARSERS)
    entry = _manifest(silver, DAYS[0])["sources"]["ok"]
    assert entry["null_rates"] == {
        "price_vnd": 0.0,
        "area_m2": 1.0,
        "property_type": 0.0,
        "ward": 0.0,
    }


def test_row_level_checks_quarantine_only_bad_rows(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    _day(bronze, DAYS[0], "ok", n=18)
    _bronze(bronze, "ok", "neg", DAYS[0], {"price": 1e9, "area": -5.0})
    _bronze(bronze, "ok", "zero", DAYS[0], {"price": 1e9, "area": 0.0})
    _bronze(bronze, "ok", "str", DAYS[0], {"price": "2 ty", "area": 50.0})
    _bronze(bronze, "ok", "type", DAYS[0], {"price": 1e9, "area": 50.0, "type": "castle"})
    report = build_silver(bronze, silver, DAYS[0], PARSERS)
    assert report.sources["ok"].published
    rows = list(read_jsonl_gz(silver / f"listing_observations/dt={DAYS[0]}/part.jsonl.gz"))
    assert len(rows) == 18
    bad = list(read_jsonl_gz(silver / f"_quarantine/dt={DAYS[0]}/ok.jsonl.gz"))
    assert sorted(b["listing_id"] for b in bad) == ["ok:neg", "ok:str", "ok:type", "ok:zero"]
    assert all(b["error"].startswith("InvalidRow") for b in bad)
    assert _manifest(silver, DAYS[0])["sources"]["ok"]["invalid_rows"] == 4


def test_healthy_day_passes_all_audits(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    _history(bronze, silver)
    for source in SOURCES:
        _day(bronze, FAULT_DAY, source)
    report = build_silver(bronze, silver, FAULT_DAY, PARSERS)
    assert report.ok
    for source in SOURCES:
        statuses = {a["status"] for a in _by_name(_manifest(silver, FAULT_DAY), source).values()}
        assert statuses == {"ok"}


def test_fault_injection(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    _history(bronze, silver)
    _day(bronze, FAULT_DAY, "ok")
    _day(bronze, FAULT_DAY, "crash", n=5)  # (a) volume crash: 5 vs median 20
    _day(bronze, FAULT_DAY, "nulls", area=None)  # (b) parser nulls a required field
    _day(bronze, FAULT_DAY, "units", price_mult=1000)  # (c) unit bug
    report = build_silver(bronze, silver, FAULT_DAY, PARSERS)

    assert report.halted == ["crash", "nulls"]
    manifest = _manifest(silver, FAULT_DAY)
    sources = manifest["sources"]
    assert (sources["ok"]["status"], sources["units"]["status"]) == ("published", "published")
    assert sources["crash"]["status"] == "halted" and sources["crash"]["rows"] == 0
    assert sources["nulls"]["status"] == "halted"

    assert _by_name(manifest, "crash")["volume_vs_median"]["status"] == "halt"
    assert _by_name(manifest, "crash")["volume_vs_median"]["value"] == 0.25
    assert _by_name(manifest, "nulls")["null_rate:area_m2"]["status"] == "halt"
    assert _by_name(manifest, "nulls")["null_rate:area_m2"]["value"] == 1.0
    shift = _by_name(manifest, "units")["median_ppm2_shift:house"]
    assert shift["status"] == "warn" and shift["value"] > 100
    assert _by_name(manifest, "units")["volume_vs_median"]["status"] == "ok"

    rows = list(read_jsonl_gz(silver / f"listing_observations/dt={FAULT_DAY}/part.jsonl.gz"))
    assert {r["source"] for r in rows} == {"ok", "units"}  # others still published
    text = report.format()
    assert "WARN" in text and "HALT" in text


def test_halted_days_do_not_poison_history(tmp_path: Path) -> None:
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    _history(bronze, silver)
    _day(bronze, FAULT_DAY, "nulls", area=None)
    build_silver(bronze, silver, FAULT_DAY, PARSERS)
    next_day = "2026-05-09"
    _day(bronze, next_day, "nulls", area=None)
    report = build_silver(bronze, silver, next_day, PARSERS)
    assert "nulls" in report.halted  # still compared against the healthy days


def test_unit_helpers() -> None:
    assert aud.row_problem({"property_type": "house", "price_vnd": None, "area_m2": None}) is None
    assert aud.row_problem({"property_type": "house", "price_vnd": True, "area_m2": 5}) is not None
    assert aud.null_rates([{"property_type": "house", "ward_old": "x"}])["ward"] == 0.0
