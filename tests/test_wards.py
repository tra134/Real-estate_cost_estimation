import pytest

from dnprice.silver.wards import map_ward

# (district_old, ward_old, expected) observed on real Muaban listings with the new ward shown.
MUABAN_PAIRS = [
    ("Cẩm Lệ", "Hòa An", "An Khê"), ("Cẩm Lệ", "Hòa Phát", "An Khê"),
    ("Cẩm Lệ", "Hòa Thọ Đông", "Cẩm Lệ"), ("Cẩm Lệ", "Hòa Xuân", "Hòa Xuân"),
    ("Cẩm Lệ", "Khuê Trung", "Cẩm Lệ"), ("Hòa Vang", "Hòa Tiến", "Hòa Tiến"),
    ("Hòa Vang", "Hòa Châu", "Hòa Xuân"),
    ("Hải Châu", "Bình Thuận", "Hòa Cường"), ("Hải Châu", "Hòa Cường Bắc", "Hòa Cường"),
    ("Hải Châu", "Hòa Cường Nam", "Hòa Cường"), ("Hải Châu", "Hòa Thuận Tây", "Hòa Cường"),
    ("Hải Châu", "Hải Châu", "Hải Châu"), ("Hải Châu", "Thanh Bình", "Hải Châu"),
    ("Hải Châu", "Thuận Phước", "Hải Châu"), ("Hải Châu", "Thạch Thang", "Hải Châu"),
    ("Liên Chiểu", "Hòa Hiệp Bắc", "Hải Vân"), ("Liên Chiểu", "Hòa Hiệp Nam", "Hải Vân"),
    ("Liên Chiểu", "Hòa Khánh Bắc", "Liên Chiểu"), ("Liên Chiểu", "Hòa Khánh Nam", "Hòa Khánh"),
    ("Liên Chiểu", "Hòa Minh", "Hòa Khánh"),
    ("Ngũ Hành Sơn", "Hòa Hải", "Ngũ Hành Sơn"), ("Ngũ Hành Sơn", "Hòa Quý", "Ngũ Hành Sơn"),
    ("Ngũ Hành Sơn", "Khuê Mỹ", "Ngũ Hành Sơn"), ("Ngũ Hành Sơn", "Mỹ An", "Ngũ Hành Sơn"),
    ("Sơn Trà", "An Hải Bắc", "An Hải"), ("Sơn Trà", "An Hải Đông", "An Hải"),
    ("Sơn Trà", "Mân Thái", "Sơn Trà"), ("Sơn Trà", "Nại Hiên Đông", "Sơn Trà"),
    ("Sơn Trà", "Phước Mỹ", "An Hải"), ("Sơn Trà", "Thọ Quang", "Sơn Trà"),
    ("Thanh Khê", "An Khê", "An Khê"), ("Thanh Khê", "Chính Gián", "Thanh Khê"),
    ("Thanh Khê", "Thanh Khê Tây", "Thanh Khê"), ("Thanh Khê", "Thanh Khê Đông", "Thanh Khê"),
    ("Thanh Khê", "Thạc Gián", "Thanh Khê"), ("Thanh Khê", "Xuân Hà", "Thanh Khê"),
]  # fmt: skip

# Old wards seen in Mogi listings, several renamed by the early-2025 mergers.
MOGI_NAMES = [
    ("Hải Châu", "Hải Châu I", "Hải Châu"), ("Hải Châu", "Hải Châu II", "Hải Châu"),
    ("Hải Châu", "Bình Hiên", "Hải Châu"), ("Hải Châu", "Phước Ninh", "Hải Châu"),
    ("Hải Châu", "Hòa Thuận Đông", "Hòa Cường"), ("Sơn Trà", "An Hải Tây", "An Hải"),
    ("Thanh Khê", "Tam Thuận", "Thanh Khê"), ("Thanh Khê", "Tân Chính", "Thanh Khê"),
    ("Thanh Khê", "Vĩnh Trung", "Thanh Khê"), ("Hòa Vang", "Hòa Khương", "Hòa Tiến"),
    ("Hòa Vang", "Hòa Nhơn", "Bà Nà"), ("Hòa Vang", "Hòa Phong", "Hòa Vang"),
    ("Hòa Vang", "Hòa Phú", "Hòa Vang"),
]  # fmt: skip


@pytest.mark.parametrize(("district", "ward", "expected"), MUABAN_PAIRS + MOGI_NAMES)
def test_known_pairs(district: str, ward: str, expected: str) -> None:
    assert map_ward(district, ward) == expected


def test_accent_and_prefix_tolerance() -> None:
    assert map_ward("Hoà Vang", "Hoà Tiến") == "Hòa Tiến"
    assert map_ward("Huyện Hòa Vang", "Xã Hòa Tiến") == "Hòa Tiến"
    assert map_ward("Quận Hải Châu", "Phường Hòa Cường Bắc") == "Hòa Cường"
    assert map_ward("Q. Sơn Trà", "P. Thọ Quang") == "Sơn Trà"
    assert map_ward("hai chau", "  hoa   cuong nam ") == "Hòa Cường"


def test_split_ward_returns_primary() -> None:
    assert map_ward("Hòa Vang", "Hòa Liên") in {"Liên Chiểu", "Hải Vân"}


def test_unmapped_is_none() -> None:
    assert map_ward("Ngũ Hành Sơn", "Bắc Mỹ An") is None
    assert map_ward("Hòa Vang", "Hòa Thọ") is None
    assert map_ward("Hải Châu", "Khuê Mỹ") is None  # right ward name, wrong district
    assert map_ward("Hải Châu", None) is None
    assert map_ward(None, "") is None


def test_missing_district_uses_ward_only_when_unambiguous() -> None:
    assert map_ward(None, "Khuê Mỹ") == "Ngũ Hành Sơn"
    assert map_ward(None, "Hòa Xuân") == "Hòa Xuân"  # Cẩm Lệ and Hòa Vang agree
    assert map_ward(None, "Hòa Tiến") == "Hòa Tiến"
