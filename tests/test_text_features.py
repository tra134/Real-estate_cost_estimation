"""Road width and floors from free text. All phrases here are short synthetic ones."""

import pytest

from dnprice.parse.text_features import extract_floors, extract_road_width_m


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Nhà đường 5m5 thông thoáng", 5.5),
        ("đường rộng 7,5m", 7.5),
        ("Đường 7.5 m, vỉa hè 3m", 7.5),
        ("kiệt ô tô 4m vào tận nhà", 4.0),
        ("mặt tiền đường 10m5", 10.5),
        ("lòng đường 5.5m", 5.5),
        ("đường rộng 5,5 mét", 5.5),
        ("đường bê tông 5m", 5.0),
        ("đường thông, bê tông 5m", 5.0),
        ("hẻm xe hơi 3m", 3.0),
        ("ngõ vào rộng 3,5m", 3.5),
        ("đường trước nhà: 7m5 - hướng đông", 7.5),
        ("kiệt ô tô – 10m ra đường 5m5", 5.5),
        ("đường 5m5 lề 3m", 5.5),
    ],
)
def test_road_width_positive(text: str, expected: float) -> None:
    assert extract_road_width_m(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "mặt tiền 5m",  # frontage
        "ngang 5m, dài 20m",
        "MT 4.5m",
        "lô đất 5x20m",
        "cách biển 300m",
        "cách đường 50m",
        "cách Võ Văn Kiệt 20m",
        "đường 5m ra biển",  # a distance
        "đường 2 làn",  # lanes, not metres
        "đường 100m2",  # square metres
        "đường 5m2",
        "đường Nguyễn Văn Linh 10m",  # a street name between the word and the number
        "đường 70m",  # out of range
        "đường 0,5m",
        "",
        "nhà đẹp giá tốt",
    ],
)
def test_road_width_traps_give_none(text: str) -> None:
    assert extract_road_width_m(text) is None


def test_road_width_conflicts_give_none() -> None:
    assert extract_road_width_m("đường 5m và hẻm 3m") is None
    assert extract_road_width_m("nhà 2 mặt tiền: đường 10,5m và 7,5m") is None


def test_road_width_repeated_same_value_is_fine() -> None:
    assert extract_road_width_m("đường 5m5, trục đường 5m5 thông thoáng") == 5.5


def test_road_width_title_first_then_description() -> None:
    assert extract_road_width_m("đường 7m5", title="nhà đường 5m5") == 5.5
    assert extract_road_width_m("đường 7m5", title="nhà đẹp") == 7.5
    assert extract_road_width_m("đường 7m5", title=None) == 7.5
    # a conflict inside the title does not fall through to the description
    assert extract_road_width_m("đường 7m5", title="đường 5m và hẻm 3m") is None


@pytest.mark.parametrize(
    ("text", "kind", "expected"),
    [
        ("Bán nhà 3 tầng kiệt ô tô", "house", 3),
        ("3 tầng 1 lửng", "house", 3),  # full storeys only: the mezzanine is not counted
        ("3 tầng + tum", "house", 3),
        ("nhà 2 tầng kiên cố", "house", 2),
        ("nhà 2 mê", "house", 2),
        ("ba tầng đúc", "shophouse", 3),
        ("biệt thự 4 tầng", "villa", 4),
        ("1 trệt 2 lầu", "house", 3),  # ground floor plus upper floors
        ("1 trệt, 2 lầu, 1 tầng thượng", "house", 3),
        ("3 tầng 1 tầng hầm", "house", 3),
    ],
)
def test_floors_positive(text: str, kind: str, expected: int) -> None:
    assert extract_floors(text, kind) == expected


@pytest.mark.parametrize(
    "text",
    [
        "tầng 12 view biển",  # the flat's own level
        "tầng 5 hướng đông",
        "nhà gần chung cư 30 tầng",  # another building
        "tòa nhà 10 tầng",
        "có thể nâng lên 5 tầng",  # potential, not built
        "đất xây tối đa 7 tầng",
        "nhà 1 trệt 1 lửng",  # no storey count we can trust
        "nhà 2,5 mê lệch",  # half storeys
        "tầng 1: phòng khách, tầng 2: 3 phòng ngủ",  # a layout, not a count
        "nhà 20 tầng",  # out of range
        "nhà đẹp giá tốt",
        "",
    ],
)
def test_floors_traps_give_none(text: str) -> None:
    assert extract_floors(text, "house") is None


def test_floors_conflicts_give_none() -> None:
    assert extract_floors("nhà 2 tầng, bên cạnh nhà 4 tầng", "house") is None


@pytest.mark.parametrize("kind", ["apartment", "land", "other"])
def test_floors_only_for_houses(kind: str) -> None:
    assert extract_floors("nhà 3 tầng", kind) is None


def test_floors_title_first() -> None:
    assert extract_floors("nhà 4 tầng", "house", title="bán nhà 3 tầng") == 3
    assert extract_floors("nhà 4 tầng", "house", title="bán nhà đẹp") == 4
