"""Road width and building floors mined from listing free text (title, then description).

Only a fallback: both parsers keep a value the page states in a structured field and call
this module when that field is missing. The common rule applies here too: when the text is
unsure, return None rather than a guess. "Unsure" means any of:

* the text gives two different values (a conflict, e.g. a corner plot with two roads);
* the number sits next to a word that makes it something else (frontage, distance from the
  road, plot size, "can be built up to N floors", a floor of an apartment);
* the value is outside a plausible range.

Text is matched after `fold` (lowercase, no diacritics), so "đường 5m5" is "duong 5m5".
Only stdlib, so it runs on the laptop.
"""

import re

from dnprice.parse.common import fold

ROAD_WIDTH_RANGE_M = (1.0, 60.0)
FLOORS_RANGE = (1, 10)
# Floors are only read for these types. A flat's "tầng 12" is the unit's own level and a
# plot of land has no storeys, so apartment/land/other return None.
FLOOR_TYPES = ("house", "villa", "shophouse")

# --- road width -------------------------------------------------------------------------

# Words that name the road the property is on. "ngo" and "hem" are alleys, "kiet" is the
# Da Nang word for an alley.
_ROAD_WORD = r"\b(?:duong|hem|kiet|ngo)\b"
# Only these descriptive words may sit between the road word and the number, so a street
# name ("đường Nguyễn Văn Linh 10m ra biển") or a distance ("đường chính 50m") never
# matches. Commas are allowed between them ("đường thông, bê tông 5m").
_FILLER_WORDS = (
    "rong|nhua|be|tong|betong|bt|truoc|nha|vao|thong|thoang|chinh|oto|o|to|xe|may|hoi|"
    "lon|quy|hoach|rai|tran|hoan|ngay|sat"
)
_FILLER = rf"(?:[\s,]+(?:{_FILLER_WORDS})\b)*[\s:]*"
# "5m5" means 5.5 m; "7,5m", "7.5 m", "5 met" are plain decimals. The unit must follow
# the number directly and must not be a square metre ("m2", "m²" glue onto the m).
_WIDTH_M5 = r"(?P<a>\d{1,2})m(?P<b>[013-9])\b"
_WIDTH_DEC = r"(?P<d>\d{1,2}(?:[.,]\d{1,2})?)\s*(?:m|met)\b"
_ROAD = re.compile(rf"{_ROAD_WORD}{_FILLER}(?:{_WIDTH_M5}|{_WIDTH_DEC})")
# A distance, not a width: "5m ra đường lớn", "cách đường 50m".
_DISTANCE_AFTER = re.compile(r"\s*(?:ra|toi|den|di|ve)\b")
# A second number straight after ("10,5m và 7,5m"): two roads, so the width is ambiguous.
_SECOND_AFTER = re.compile(r"\s*(?:va|\+|/|-)\s*\d")
_CONFLICT = -1.0


def _road_values(folded: str) -> list[float]:
    values: list[float] = []
    for match in _ROAD.finditer(folded):
        if re.search(r"\bcach\b", folded[max(0, match.start() - 20) : match.start()]):
            continue
        tail = folded[match.end() :]
        if _DISTANCE_AFTER.match(tail):
            continue
        if _SECOND_AFTER.match(tail):
            values.append(_CONFLICT)
            continue
        if match.group("a") is not None:
            value = int(match.group("a")) + int(match.group("b")) / 10
        else:
            value = float(match.group("d").replace(",", "."))
        values.append(value)
    return values


def _single(values: list[float]) -> float | None:
    """The one distinct value, or None for no value or a conflict."""
    distinct = set(values)
    return distinct.pop() if len(distinct) == 1 else None


def extract_road_width_m(text: str | None, *, title: str | None = None) -> float | None:
    """Width in metres of the road/alley in front of the property, or None.

    `title` is tried before `text` (the description): the first of the two that names any
    width decides, and a conflict inside it gives None rather than falling through.
    """
    for part in (title, text):
        if not part:
            continue
        values = _road_values(fold(part))
        if values:
            value = _single(values)
            low, high = ROAD_WIDTH_RANGE_M
            return value if value is not None and low <= value <= high else None
    return None


# --- floors -----------------------------------------------------------------------------

_WORD_NUMBERS = {
    "mot": 1,
    "hai": 2,
    "ba": 3,
    "bon": 4,
    "sau": 6,
    "bay": 7,
    "tam": 8,
    "chin": 9,
}
_WORDS = "|".join(_WORD_NUMBERS)
# "3 tầng", "2 mê" (Da Nang slang for storeys). A decimal ("2,5 mê") is not matched: the
# lookbehind refuses a number glued to a separator.
_TANG = re.compile(
    rf"(?<![\d.,])(?:(?P<n>\d{{1,2}})\s*(?:tang|me)|(?P<w>{_WORDS})\s+tang)\b"
    r"(?P<after>\s*(?:thuong|ham)\b)?"
)
# "1 trệt 2 lầu" = ground floor + 2 upper floors = 3 storeys.
_TRET_LAU = re.compile(r"\btret\b[\s,+]*(?P<n>\d{1,2})\s*lau\b")
# Words just before the number that make it a possible or maximum height, not the
# building's own: "nâng lên 5 tầng", "có thể xây 4 tầng", "tối đa 7 tầng".
# "tòa nhà 10 tầng"/"chung cư 30 tầng" name a whole building, which may be a neighbour or the
# sale of an entire block rather than a house, so they are not read either.
_POTENTIAL = re.compile(
    r"\b(?:len|nang|them|toi da|co the|xay duoc|duoc xay|cho phep|phep|toa nha|chung cu|can ho)\b"
)


def _floor_values(folded: str) -> list[float]:
    values: list[float] = []
    for match in _TANG.finditer(folded):
        if match.group("after"):  # "1 tầng thượng"/"1 tầng hầm": an extra level, not a storey
            continue
        if _POTENTIAL.search(folded[max(0, match.start() - 18) : match.start()]):
            continue
        word = match.group("w")
        values.append(float(_WORD_NUMBERS[word] if word else int(match.group("n"))))
    for match in _TRET_LAU.finditer(folded):
        values.append(float(int(match.group("n")) + 1))
    return values


def extract_floors(
    text: str | None, property_type: str, *, title: str | None = None
) -> float | None:
    """Number of storeys of the building, or None.

    Counts full storeys only: "3 tầng 1 lửng", "3 tầng + tum" and "3 tầng 1 tầng thượng"
    are 3; a trệt + lầu count is ground + upper ("1 trệt 2 lầu" = 3); "2,5 mê" and a bare
    "1 trệt 1 lửng" are None. Only for house/villa/shophouse, range 1-10. `title` is tried
    before `text`, as in `extract_road_width_m`.
    """
    if property_type not in FLOOR_TYPES:
        return None
    for part in (title, text):
        if not part:
            continue
        values = _floor_values(fold(part))
        if values:
            value = _single(values)
            low, high = FLOORS_RANGE
            return value if value is not None and low <= value <= high else None
    return None
