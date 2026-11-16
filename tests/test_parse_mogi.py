import gzip
from pathlib import Path

import pytest

from dnprice.ingest.bronze import BronzeRecord
from dnprice.ingest.mogi import MogiSource
from dnprice.parse.common import ParsedListing, ParseFailure
from dnprice.parse.mogi import PARSER_VERSION, parse_mogi

FIXTURES = sorted((Path(__file__).parent / "fixtures" / "mogi").glob("2*.html.gz"))


def record_for(path: Path) -> BronzeRecord:
    key = path.name.split(".")[0]
    html = gzip.decompress(path.read_bytes()).decode("utf-8")
    payload_type, payload = MogiSource().extract_payload(html)
    return {
        "source": "mogi",
        "listing_key": key,
        "url": f"https://mogi.vn/x-id{key}",
        "fetched_at": "2026-11-10T01:00:00+00:00",
        "status_code": 200,
        "content_hash": "0",
        "payload_type": payload_type,
        "payload": payload,
    }


@pytest.fixture(scope="module")
def parsed() -> dict[str, ParsedListing]:
    return {p.name.split(".")[0]: parse_mogi(record_for(p)) for p in FIXTURES}


def rate(rows: dict[str, ParsedListing], field: str) -> float:
    return sum(getattr(r, field) is not None for r in rows.values()) / len(rows)


def test_all_fixtures_parse(parsed: dict[str, ParsedListing]) -> None:
    assert len(parsed) >= 20
    for key, row in parsed.items():
        assert row.listing_id == f"mogi:{key}"
        assert row.parser_version == PARSER_VERSION


def test_coverage(parsed: dict[str, ParsedListing]) -> None:
    assert rate(parsed, "price_vnd") >= 0.9
    assert rate(parsed, "area_m2") >= 0.9
    assert rate(parsed, "ward_old") >= 0.8


def test_values_in_sane_ranges(parsed: dict[str, ParsedListing]) -> None:
    for row in parsed.values():
        if row.price_vnd is not None:
            assert 1e8 <= row.price_vnd <= 1e12
        if row.area_m2 is not None:
            assert 5 <= row.area_m2 <= 20000


def test_land_listing(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["22755260"]
    assert r.source_url == "https://mogi.vn/x-id22755260"
    assert r.observed_at == "2026-11-10T01:00:00+00:00"
    assert r.property_type == "land"
    assert r.price_vnd == 5.5e9
    assert r.area_m2 == 69
    assert r.posted_at == "2026-11-09"
    assert r.title == "Bán lô đất 2 mặt tiền 62m2 kiệt oto 5m đường Trần Hoành, Nam Việt Á"
    assert r.address_raw == "Trần Hoành, Khuê Mỹ, Quận Ngũ Hành Sơn, Đà Nẵng"
    assert (r.street, r.ward_old, r.district_old) == ("Trần Hoành", "Khuê Mỹ", "Ngũ Hành Sơn")
    assert r.ward_new is None
    assert r.legal_status == "so_hong"
    assert r.frontage_m == 8.8
    assert r.bedrooms is None and r.bathrooms is None
    assert r.description is not None
    assert "[NAME]" in r.description and "<br" not in r.description


def test_house_listing(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["22755261"]
    assert r.property_type == "house"
    assert r.price_vnd == 7.8e9
    assert r.area_m2 == 99
    assert r.frontage_m == 5
    assert r.bedrooms == 3 and r.bathrooms == 3
    assert (r.street, r.ward_old, r.district_old) == ("Thanh Lương 11", "Hòa Xuân", "Cẩm Lệ")
    assert r.legal_status == "so_hong"
    assert r.posted_at == "2026-11-09"


def test_apartment_listing(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["22755263"]
    assert r.property_type == "apartment"
    assert r.price_vnd == 15.8e9
    assert r.area_m2 == 90
    assert (r.ward_old, r.district_old) == ("Hòa Hải", "Ngũ Hành Sơn")
    assert r.street == "sơn thủy đông 1"


def test_html_price_fallback() -> None:
    rec = record_for(FIXTURES[0])
    rec["payload"] = {**rec["payload"], "jsonld": []}
    row = parse_mogi(rec)
    assert row.price_vnd == 5.5e9
    assert row.area_m2 == 69  # from the attribute table
    assert row.ward_old == "Khuê Mỹ"  # from the address div


def test_failure_without_price_and_area() -> None:
    rec = record_for(FIXTURES[0])
    rec["payload"] = {"jsonld": [], "html": "<h1>Bán nhà</h1>", "parser": "mogi-extract-v1"}
    with pytest.raises(ParseFailure):
        parse_mogi(rec)


def test_text_fills_road_width_and_floors() -> None:
    rec = record_for(FIXTURES[0])
    html = '<h1>Bán nhà 3 tầng</h1><div class="info-content-body">Đường 5m5, mặt tiền 4m</div>'
    rec["payload"] = {**rec["payload"], "html": html}
    row = parse_mogi(rec)
    assert row.property_type == "land"  # from JSON-LD: floors are not read for land
    assert (row.road_width_m, row.floors) == (5.5, None)
    rec["payload"]["jsonld"][0]["makesOffer"]["itemOffered"]["@type"] = "House"
    assert parse_mogi(rec).floors == 3
