import copy
import gzip
from pathlib import Path
from typing import Any

import pytest

from dnprice.ingest.bronze import BronzeRecord
from dnprice.ingest.muaban import MuabanSource
from dnprice.parse.common import PROPERTY_TYPES, ParsedListing, ParseFailure
from dnprice.parse.muaban import PARSER_VERSION, parse_muaban

FIXTURES = Path(__file__).parent / "fixtures" / "muaban"
PATHS = sorted(p for p in FIXTURES.glob("*.json.gz") if p.name != "listing_page.json.gz")


def record_for(path: Path) -> BronzeRecord:
    html = gzip.decompress(path.read_bytes()).decode("utf-8")
    payload_type, payload = MuabanSource().extract_payload(html)
    return {
        "source": "muaban",
        "listing_key": path.name.split(".")[0],
        "url": "https://muaban.net" + payload["listing"]["url"],
        "fetched_at": "2026-11-10T03:00:00+00:00",
        "status_code": 200,
        "content_hash": "x",
        "payload_type": payload_type,
        "payload": payload,
    }


@pytest.fixture(scope="module")
def parsed() -> dict[str, ParsedListing]:
    return {p.name.split(".")[0]: parse_muaban(record_for(p)) for p in PATHS}


def share(rows: dict[str, ParsedListing], field: str) -> float:
    return sum(getattr(r, field) is not None for r in rows.values()) / len(rows)


def test_all_fixtures_parse(parsed: dict[str, ParsedListing]) -> None:
    assert len(parsed) == 26
    for key, row in parsed.items():
        assert row.listing_id == f"muaban:{key}"
        assert row.parser_version == PARSER_VERSION
        assert row.property_type in PROPERTY_TYPES


@pytest.mark.parametrize(
    ("field", "minimum"),
    [("price_vnd", 0.9), ("area_m2", 0.9), ("ward_old", 0.8), ("ward_new", 0.8)],
)
def test_coverage(parsed: dict[str, ParsedListing], field: str, minimum: float) -> None:
    assert share(parsed, field) >= minimum


def test_values_are_in_sane_ranges(parsed: dict[str, ParsedListing]) -> None:
    for row in parsed.values():
        if row.price_vnd is not None:
            assert 1e8 <= row.price_vnd <= 1e12
        if row.area_m2 is not None:
            assert 5 <= row.area_m2 <= 20000


def test_hand_checked_villa(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["71280825"]
    assert r.source_url.startswith("https://muaban.net/bat-dong-san/ban-biet-thu")
    assert r.observed_at == "2026-11-10T03:00:00+00:00"
    assert r.property_type == "villa"
    assert r.price_vnd == 11_500_000_000
    assert r.area_m2 == 150
    assert r.frontage_m == 7.5
    assert r.bedrooms == 5
    assert r.bathrooms == 4
    assert r.floors == 3
    assert r.direction == "Đông Nam"
    assert r.legal_status == "so_do"
    assert r.ward_old == "Hòa Hải"
    assert r.district_old == "Ngũ Hành Sơn"
    assert r.ward_new == "Ngũ Hành Sơn"
    assert r.street == "Đường Vũ Duy Đoán"
    assert r.posted_at == "2026-11-10T00:00:14.715158+07:00"
    assert r.road_width_m == 7.5  # mined from the description


def test_hand_checked_house_lien_chieu(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["71290304"]
    assert r.property_type == "house"
    assert r.price_vnd == 5_700_000_000
    assert r.area_m2 == 125
    assert r.frontage_m == 5.0
    assert r.ward_old == "Hòa Hiệp Nam"
    assert r.district_old == "Liên Chiểu"
    assert r.ward_new == "Hải Vân"
    assert r.legal_status == "so_hong"
    assert r.description is not None
    assert "<br" not in r.description
    assert r.description.startswith("NHÀ ĐẸP")


def test_hand_checked_house_hai_chau(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["71306837"]
    assert r.price_vnd == 32_000_000_000
    assert r.area_m2 == 157
    assert r.frontage_m == 5.0
    assert r.ward_old == "Hải Châu"
    assert r.ward_new == "Hải Châu"
    assert r.street == "Đường Nguyễn Trãi"
    assert r.legal_status == "so_hong"


def minimal(**listing: Any) -> BronzeRecord:
    base: dict[str, Any] = {"id": 1, "url": "/x", "title": "Bán nhà"}
    base.update(listing)
    return {
        "source": "muaban",
        "listing_key": "1",
        "url": "https://muaban.net/x",
        "fetched_at": "2026-11-10T03:00:00+00:00",
        "status_code": 200,
        "content_hash": "x",
        "payload_type": "json",
        "payload": {"listing": base, "parser": "muaban-extract-v1"},
    }


def test_missing_price_and_area_raises() -> None:
    with pytest.raises(ParseFailure):
        parse_muaban(minimal(price=0, price_display="Thỏa thuận"))


def test_price_falls_back_to_display_text() -> None:
    row = parse_muaban(minimal(price=0, price_display="3,5 tỷ"))
    assert row.price_vnd == 3.5e9
    assert row.area_m2 is None


def test_area_only_is_enough_and_price_is_none() -> None:
    row = parse_muaban(
        minimal(price=0, parameters=[{"label": "DIỆN TÍCH SỬ DỤNG", "value": "80 m²"}])
    )
    assert row.price_vnd is None
    assert row.area_m2 == 80


def test_payload_is_not_mutated() -> None:
    rec = record_for(PATHS[0])
    before = copy.deepcopy(rec)
    parse_muaban(rec)
    assert rec == before


def test_text_fills_road_width_and_floors_when_page_has_none() -> None:
    row = parse_muaban(
        minimal(price=3e9, body="Bán nhà 3 tầng, đường 5m5 thông thoáng", title="Bán nhà")
    )
    assert row.property_type == "house"
    assert (row.road_width_m, row.floors) == (5.5, 3)


def test_page_floors_win_over_text() -> None:
    row = parse_muaban(
        minimal(
            price=3e9,
            body="nhà 4 tầng",
            parameters=[{"label": "Tổng số tầng", "value": "2"}],
        )
    )
    assert row.floors == 2


def test_text_without_numbers_leaves_both_none() -> None:
    row = parse_muaban(minimal(price=3e9, body="nhà đẹp, cách đường lớn 50m"))
    assert (row.road_width_m, row.floors) == (None, None)


def test_hand_checked_apartment(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["71399684"]
    assert r.source_url.startswith("https://muaban.net/bat-dong-san/ban-can-ho-chung-cu-")
    assert r.property_type == "apartment"
    assert r.price_vnd == 6_500_000_000
    assert r.area_m2 == 92
    assert r.bedrooms == 2
    assert r.bathrooms == 2
    assert r.legal_status == "so_hong"
    assert r.ward_old == "Thuận Phước"
    assert r.district_old == "Hải Châu"
    assert r.ward_new == "Hải Châu"


def test_second_apartment_is_an_apartment(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["71387163"]
    assert r.property_type == "apartment"
    assert r.price_vnd == 4_600_000_000
    assert r.area_m2 == 73
    assert r.bedrooms == 2
    assert r.ward_new == "Ngũ Hành Sơn"


def test_hand_checked_land_lot(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["71384127"]
    assert r.source_url.startswith("https://muaban.net/bat-dong-san/ban-dat-tho-cu-")
    assert r.property_type == "land"
    assert r.price_vnd == 5_200_000_000
    assert r.area_m2 == 110
    assert r.frontage_m == 5.0
    assert r.direction == "Đông Nam"
    assert r.street == "Đường Đặng Hồi Xuân"
    assert r.ward_old == "Hoà Quý"
    assert r.district_old == "Ngũ Hành Sơn"
    assert r.ward_new == "Ngũ Hành Sơn"
    assert r.bedrooms is None


def test_land_in_a_residential_project(parsed: dict[str, ParsedListing]) -> None:
    r = parsed["71384998"]
    assert r.source_url.startswith("https://muaban.net/bat-dong-san/ban-dat-du-an-khu-dan-cu-")
    assert r.property_type == "land"
    assert r.price_vnd == 5_450_000_000
    assert r.area_m2 == 145
    assert r.ward_new == "Liên Chiểu"
