import gzip
from pathlib import Path
from typing import Any

import pytest

from dnprice.geo.geocode import CachedGeocoder, GeoQuery
from dnprice.geo.match import match_report
from dnprice.geo.streets import (
    BuildStats,
    OfflineStreetGeocoder,
    StreetTable,
    build_street_table,
)
from dnprice.ingest.bronze import BronzeRecord, write_record
from dnprice.jsonl import read_jsonl_gz
from dnprice.parse.common import ParsedListing
from dnprice.silver.build import build_silver

OSM = """<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6">
  <node id="1" lat="16.0600" lon="108.2200"/>
  <node id="2" lat="16.0610" lon="108.2210"/>
  <node id="3" lat="16.0620" lon="108.2220"/>
  <node id="4" lat="16.0700" lon="108.2300"/>
  <node id="5" lat="16.0710" lon="108.2310"/>
  <node id="6" lat="16.0800" lon="108.2400"/>
  <node id="7" lat="21.0000" lon="105.8000"/>
  <node id="8" lat="21.0010" lon="105.8010"/>
  <way id="10">
    <nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="highway" v="primary"/><tag k="name" v="Đường Nguyễn Văn Linh"/>
  </way>
  <way id="11">
    <nd ref="4"/><nd ref="5"/>
    <tag k="highway" v="residential"/><tag k="name" v="Nguyễn Văn Linh"/>
    <tag k="addr:ward" v="Phường Hải Châu"/>
  </way>
  <way id="12">
    <nd ref="6"/><nd ref="6"/>
    <tag k="highway" v="footway"/><tag k="name" v="Lối đi bộ"/>
  </way>
  <way id="13">
    <nd ref="7"/><nd ref="8"/>
    <tag k="highway" v="primary"/><tag k="name" v="Phố Hà Nội"/>
  </way>
  <way id="14">
    <nd ref="1"/><nd ref="2"/>
    <tag k="highway" v="residential"/>
  </way>
</osm>
"""


def _build(tmp_path: Path, text: str = OSM, gz: bool = False) -> tuple[Path, BuildStats]:
    src = tmp_path / ("x.osm.gz" if gz else "x.osm")
    if gz:
        src.write_bytes(gzip.compress(text.encode()))
    else:
        src.write_text(text, encoding="utf-8")
    out = tmp_path / "ref" / "streets.csv"
    return out, build_street_table(src, out)


def test_builder_writes_folded_streets_and_skips_noise(tmp_path: Path) -> None:
    out, stats = _build(tmp_path)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "street,ward_new,lat,lon,n_ways"
    keys = [tuple(line.split(",")[:2]) for line in lines[1:]]
    # footway, unnamed way and the out-of-scope Hanoi street are absent
    assert keys == [("nguyen van linh", ""), ("nguyen van linh", "hai chau")]
    assert stats.ways_used == 2 and stats.nodes_in_scope == 6 and stats.rows == 2
    assert stats.ways_skipped_no_nodes == 1  # the Hanoi way has no node in scope
    assert not out.with_suffix(".csv.tmp").exists()


def test_builder_reads_gzip(tmp_path: Path) -> None:
    out, _ = _build(tmp_path, gz=True)
    assert len(StreetTable.load(out)) == 2


def test_builder_rejects_pbf_and_unsorted_nodes(tmp_path: Path) -> None:
    pbf = tmp_path / "v.osm.pbf"
    pbf.write_bytes(b"x")
    with pytest.raises(ValueError, match="pbf"):
        build_street_table(pbf, tmp_path / "o.csv")
    bad = OSM.replace('<node id="2"', '<node id="0"')
    with pytest.raises(ValueError, match="sorted"):
        _build(tmp_path, bad)


def test_lookup_ward_then_street_fallback(tmp_path: Path) -> None:
    out, _ = _build(tmp_path)
    table = StreetTable.load(out)
    assert table.lookup("Đường Nguyễn Văn Linh", "Phường Hải Châu") == (16.071, 108.231, True)
    # one point of the street (closest to the mean of its way midpoints), ward unknown
    lat, lon, matched = table.lookup("Nguyễn Văn Linh", "Phường Thanh Khê") or (0, 0, True)
    assert matched is False and 16.06 < lat < 16.08
    assert table.lookup("Lê Duẩn", "Hải Châu") is None
    assert table.lookup(None, "Hải Châu") is None


def test_provider_plugs_into_cached_geocoder(tmp_path: Path) -> None:
    import sqlite3
    from datetime import UTC, datetime

    out, _ = _build(tmp_path)
    geo = CachedGeocoder(OfflineStreetGeocoder(StreetTable.load(out)), sqlite3.connect(":memory:"))
    now = datetime(2026, 11, 17, tzinfo=UTC)
    res = geo.geocode(GeoQuery(street="Nguyễn Văn Linh", ward="Hải Châu"), now=now)
    assert res is not None and res.precision == "street" and res.provider == "osm-street-centroid"
    assert geo.geocode(GeoQuery(street="Không Có", ward="Hải Châu"), now=now) is None


def _parse_street(record: BronzeRecord) -> ParsedListing:
    street = record["payload"]["street"]
    return ParsedListing(
        listing_id=f"{record['source']}:{record['listing_key']}",
        source=record["source"],
        listing_key=record["listing_key"],
        source_url=record["url"],
        observed_at=record["fetched_at"],
        parser_version="t1",
        property_type="house",
        price_vnd=2e9,
        area_m2=100.0,
        street=street,
        ward_new="Hải Châu",
    )


def _write_bronze(root: Path) -> None:
    for key, street in (("1", "Nguyễn Văn Linh"), ("2", "Phố Lạ"), ("3", None)):
        write_record(
            root,
            {
                "source": "a",
                "listing_key": key,
                "url": f"https://x/{key}",
                "fetched_at": "2026-05-01T03:00:00+00:00",
                "status_code": 200,
                "content_hash": "h",
                "payload_type": "json",
                "payload": {"street": street},
            },
        )


def test_silver_fills_geo_only_when_table_exists(tmp_path: Path) -> None:
    bronze = tmp_path / "bronze"
    _write_bronze(bronze)
    table, _ = _build(tmp_path)
    part = "listing_observations/dt=2026-05-01/part.jsonl.gz"

    plain = tmp_path / "s1"
    build_silver(bronze, plain, "2026-05-01", {"a": _parse_street}, geo_table=tmp_path / "none.csv")
    rows = list(read_jsonl_gz(plain / part))
    assert all("lat" not in r and "geo_precision" not in r for r in rows)

    geo = tmp_path / "s2"
    build_silver(bronze, geo, "2026-05-01", {"a": _parse_street}, geo_table=table)
    by_id = {r["listing_id"]: r for r in read_jsonl_gz(geo / part)}
    hit = by_id["a:1"]
    assert hit["geo_precision"] == "street" and hit["lat"] == 16.071
    assert "h3_r9" in hit  # None unless the optional h3 package is installed
    for k in ("a:2", "a:3"):
        assert (by_id[k]["lat"], by_id[k]["lon"], by_id[k]["geo_precision"]) == (None,) * 3
    # without the table, every other column is identical
    base = {r["listing_id"]: r for r in read_jsonl_gz(plain / part)}
    for lid, row in by_id.items():
        assert {k: v for k, v in row.items() if k in base[lid]} == base[lid]


def test_match_report(tmp_path: Path) -> None:
    out, _ = _build(tmp_path)
    rows: list[dict[str, Any]] = [
        {"street": "Nguyễn Văn Linh", "ward_new": "Hải Châu"},
        {"street": "Nguyễn Văn Linh", "ward_old": "Không Rõ", "district_old": "Hải Châu"},
        {"street": "Phố Lạ", "ward_new": "Hải Châu"},
        {"street": None, "ward_new": "Hải Châu"},
    ]
    text = match_report(rows, StreetTable.load(out))
    assert "with_street=3" in text
    assert "street match: 2/3 (66.7%)" in text
    assert "ward-specific match: 1" in text
    assert "Phố Lạ" in text
