import pytest

from dnprice.parse.common import (
    classify_property_type,
    fold,
    normalize_legal,
    parse_area_m2,
    parse_dimensions,
    parse_price_vnd,
    split_address,
    to_number,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3,5", 3.5), ("3.5", 3.5), ("1.200", 1200.0), ("1,200", 1200.0), ("1.200,5", 1200.5),
     ("1,200.5", 1200.5), ("68.1", 68.1), ("abc", None)],
)  # fmt: skip
def test_to_number(text: str, expected: float | None) -> None:
    assert to_number(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3,5 tỷ", 3.5e9), ("11,5 tỷ", 11.5e9), ("850 triệu", 8.5e8), ("3 tỷ 200 triệu", 3.2e9),
     ("Thỏa thuận", None), ("45 triệu/m²", None), ("5500000000", 5.5e9), ("12", None),
     ("Giá: 2.95 Tỷ", 2.95e9)],
)  # fmt: skip
def test_parse_price_vnd(text: str, expected: float | None) -> None:
    assert (
        parse_price_vnd(text) == pytest.approx(expected)
        if expected
        else (parse_price_vnd(text) is None)
    )


def test_area_and_dimensions() -> None:
    assert parse_area_m2("101 m² (10.0x10.1)") == 101.0
    assert parse_area_m2("68.1m2") == 68.1
    assert parse_dimensions("150 m² (7.5x20.0)") == (7.5, 20.0)
    assert parse_dimensions("5 x 20m") == (5.0, 20.0)
    assert parse_dimensions("100 m²") == (None, None)


def test_fold_and_type() -> None:
    assert fold("  Đất Nền  Hòa Xuân ") == "dat nen hoa xuan"
    assert classify_property_type("Bán biệt thự ven sông") == "villa"
    assert classify_property_type("Bán căn hộ chung cư") == "apartment"
    assert classify_property_type("Bán lô đất 2 mặt tiền") == "land"
    assert classify_property_type("Bán nhà 3 tầng") == "house"
    assert classify_property_type(None, "xyz") == "other"


def test_legal() -> None:
    assert normalize_legal("Sổ đỏ") == "so_do"
    assert normalize_legal("Sổ hồng riêng") == "so_hong"
    assert normalize_legal("Giấy tay") == "other"
    assert normalize_legal(None) is None


def test_split_address() -> None:
    assert split_address("48 Trương Minh Giảng, Phường Hòa Hải, Quận Ngũ Hành Sơn, Đà Nẵng") == {
        "street": "48 Trương Minh Giảng",
        "ward": "Hòa Hải",
        "district": "Ngũ Hành Sơn",
    }
    assert split_address(" Trần Hoành, Khuê Mỹ, Quận Ngũ Hành Sơn, Đà Nẵng") == {
        "street": "Trần Hoành",
        "ward": "Khuê Mỹ",
        "district": "Ngũ Hành Sơn",
    }
    assert split_address("Phường Ngũ Hành Sơn, Đà Nẵng")["ward"] == "Ngũ Hành Sơn"
    assert split_address(None)["ward"] is None
