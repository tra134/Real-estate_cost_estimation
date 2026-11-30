"""Rule-based parser for Vietnamese property questions (the advisor's offline mode).

It turns "Tôi có 3 tỷ, muốn mua nhà 2 phòng ngủ ở Sơn Trà" into search filters without any
language model, so the advisor still works with no API key. It is deliberately small: money
("3 tỷ", "2,5 tỷ", "800 triệu", "3 tỷ rưỡi"), property type, ward names, bedrooms, floors
and area. Anything it cannot read is ignored and stays in the free-text `query`.
"""

import csv
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

_BILLION = 1_000_000_000
_MILLION = 1_000_000

_WORD_NUMBERS = {
    "mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5, "sau": 6, "bay": 7, "tam": 8,
}  # fmt: skip

# Property type from the wording. "nhà" alone is ambiguous in Vietnamese, so house has two rules:
#  - _HOUSE_STRONG: a house-specific qualifier ("nhà phố", "nhà hẻm", "nhà 3 tầng"); always a
#    house.
#  - bare "nhà": a house only when the question is also a search (a ward or a number filter was
#    found). "Mua nhà cần giấy tờ gì?" is a how-to question, so it sets no type.
# "nhà đất" is the generic "real estate" and is blanked out before matching, so it sets neither
# house nor land. Compounds such as "nhà đầu tư" or "nhà hàng" are not properties at all.
_NUMWORD = "|".join(_WORD_NUMBERS)
_HOUSE_STRONG = re.compile(
    r"\bnha\s+(?:pho|rieng|mat\s+tien|mat\s+pho|hem|kiet|ngo|cap\s+\d|"
    rf"(?:\d+|{_NUMWORD})\s*(?:tang|lau|me|phong\s+ngu|pn))\b"
)
_GENERIC = re.compile(r"\bnha\s+dat\b(?!\s+(?:nen|tho))")
_BARE_HOUSE = re.compile(
    r"\b(?:nha(?!\s+(?:dau\s+tu|hang|trang|tho|xe|may|thau|nuoc|cung\s+cap|moi\s+gioi"
    r"|ve\s+sinh|bao|van\s+hoa|sach|ga|tro)\b)|house)\b"
)
_PROCEDURE = re.compile(
    r"\b(?:giay\s+to|thu\s+tuc|phap\s+ly|sang\s+ten|cong\s+chung|thue|phi|vay|lai\s+suat)\b"
)
_TYPE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("villa", re.compile(r"\b(?:biet thu|villa)\b")),
    ("house", _HOUSE_STRONG),
    ("apartment", re.compile(r"\b(?:can ho|chung cu|condotel|penthouse|officetel)\b")),
    ("shophouse", re.compile(r"\bshophouse\b")),
    ("land", re.compile(r"\b(?:dat nen|dat tho cu|lo dat|dat)\b")),
)

_NUM = r"(\d+(?:[.,]\d+)*)"
_MONEY = re.compile(rf"{_NUM}\s*(ty|ti|trieu|tr)\b(?:\s*(ruoi))?(?:\s*(\d{{1,3}})\s*(trieu|tr)\b)?")
_BEDROOMS = re.compile(r"(?<![\w.,])(\d+|" + "|".join(_WORD_NUMBERS) + r")\s*(?:phong ngu|pn)\b")
_FLOORS = re.compile(r"(?<![\w.,])(\d+)\s*(?:tang|lau)\b")
_AREA = re.compile(rf"{_NUM}\s*(?:m2|m²|met vuong|m vuong)(?!\w)")
# Words right before an amount that make it a floor or a ceiling.
_MIN_TAIL = re.compile(
    r"(?<!\w)(?:tren|hon|lon hon|it nhat|toi thieu|tu)\s*(?:khoang\s*)?$|>=?\s*$"
)
_MAX_TAIL = re.compile(r"(?<!\w)(?:duoi|nho hon|toi da|khong qua|den)\s*(?:khoang\s*)?$|<=?\s*$")


@dataclass
class ParsedQuery:
    """What the rules found. `filter_kwargs()` feeds `SearchFilters(**kwargs)`."""

    query: str | None = None
    property_type: str | None = None
    wards: list[str] = field(default_factory=list)
    min_price_vnd: float | None = None
    max_price_vnd: float | None = None
    min_area_m2: float | None = None
    max_area_m2: float | None = None
    min_bedrooms: int | None = None
    min_floors: int | None = None

    def filter_kwargs(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.property_type:
            out["property_type"] = self.property_type
        if self.wards:
            out["wards"] = tuple(self.wards)
        for name in (
            "min_price_vnd",
            "max_price_vnd",
            "min_area_m2",
            "max_area_m2",
            "min_bedrooms",
            "min_floors",
        ):
            value = getattr(self, name)
            if value is not None:
                out[name] = value
        return out

    def has_constraints(self) -> bool:
        return bool(self.filter_kwargs())

    def merged_over(self, older: "ParsedQuery") -> "ParsedQuery":
        """Use this query's fields and fall back to `older` for anything it left unset."""
        merged = ParsedQuery(query=self.query or older.query)
        for name in (
            "property_type",
            "min_price_vnd",
            "max_price_vnd",
            "min_area_m2",
            "max_area_m2",
            "min_bedrooms",
            "min_floors",
        ):
            setattr(merged, name, getattr(self, name) or getattr(older, name))
        merged.wards = list(self.wards or older.wards)
        return merged


def fold_same_length(text: str) -> str:
    """Lowercase and strip diacritics while keeping one output character per input character.

    `dnprice.parse.common.fold` collapses spaces, which shifts positions. Here the folded text
    and the original line up, so a match found in one can be cut out of the other.
    """
    out: list[str] = []
    for ch in unicodedata.normalize("NFC", text):
        if ch in "đĐ":
            out.append("d")
            continue
        base = "".join(
            c for c in unicodedata.normalize("NFD", ch) if unicodedata.category(c) != "Mn"
        )
        out.append(base.lower() if len(base) == 1 else ch.lower())
    return "".join(out)


def _amount(number: str, unit: str, *, thousands_ok: bool) -> float | None:
    """Read "2,5" or "1.200" followed by a unit. A group of exactly three digits after a
    separator is a thousands mark for millions ("1.200 triệu") and a decimal for billions."""
    parts = re.split(r"[.,]", number)
    try:
        if len(parts) > 1 and thousands_ok and all(len(p) == 3 for p in parts[1:]):
            value = float("".join(parts))
        else:
            value = float(parts[0] + ("." + "".join(parts[1:]) if len(parts) > 1 else ""))
    except ValueError:
        return None
    return value * (_BILLION if unit in ("ty", "ti") else _MILLION)


def _money_matches(folded: str) -> list[tuple[int, int, float]]:
    found: list[tuple[int, int, float]] = []
    for m in _MONEY.finditer(folded):
        unit = m.group(2)
        value = _amount(m.group(1), unit, thousands_ok=unit in ("trieu", "tr"))
        if value is None:
            continue
        if unit in ("ty", "ti"):
            if m.group(3):  # "3 tỷ rưỡi"
                value += 0.5 * _BILLION
            elif m.group(4):  # "3 tỷ 500 triệu"
                value += float(m.group(4)) * _MILLION
        found.append((m.start(), m.end(), value))
    return found


def _cue(folded: str, start: int) -> str | None:
    """ "min" or "max" when a cue word sits right before the number at `start`."""
    before = folded[max(0, start - 20) : start].rstrip()
    if _MAX_TAIL.search(before):
        return "max"
    if _MIN_TAIL.search(before):
        return "min"
    return None


def _apply_money(folded: str, parsed: ParsedQuery) -> list[tuple[int, int]]:
    spans = _money_matches(folded)
    if not spans:
        return []
    if len(spans) >= 2:
        (s1, e1, v1), (s2, e2, v2) = spans[0], spans[1]
        if _cue(folded, s1) == "min" and re.fullmatch(r"\s*(?:den|toi|-)\s*", folded[e1:s2]):
            parsed.min_price_vnd, parsed.max_price_vnd = sorted((v1, v2))
            return [(s1, e1), (s2, e2)]
    start, end, value = spans[0]
    if _cue(folded, start) == "min":
        parsed.min_price_vnd = value
    else:
        parsed.max_price_vnd = value  # "tôi có 3 tỷ" is a budget, so a ceiling
    return [(start, end)]


def _apply_area(folded: str, parsed: ParsedQuery) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for m in _AREA.finditer(folded):
        value = _amount_plain(m.group(1))
        if value is None:
            continue
        cue = _cue(folded, m.start())
        if cue == "min":
            parsed.min_area_m2 = value
        elif cue == "max":
            parsed.max_area_m2 = value
        else:
            continue
        spans.append((m.start(), m.end()))
    return spans


def _amount_plain(number: str) -> float | None:
    try:
        return float(number.replace(",", "."))
    except ValueError:
        return None


def _apply_rooms(folded: str, parsed: ParsedQuery) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    m = _BEDROOMS.search(folded)
    if m:
        raw = m.group(1)
        parsed.min_bedrooms = int(raw) if raw.isdigit() else _WORD_NUMBERS[raw]
        spans.append((m.start(), m.end()))
    f = _FLOORS.search(folded)
    if f:
        parsed.min_floors = int(f.group(1))
        spans.append((f.start(), f.end()))
    return spans


def _apply_type(folded: str, parsed: ParsedQuery) -> None:
    folded = _GENERIC.sub(lambda m: " " * len(m.group()), folded)
    for property_type, pattern in _TYPE_RULES:
        if pattern.search(folded):
            parsed.property_type = property_type
            return
    if _BARE_HOUSE.search(folded) and parsed.has_constraints() and not _PROCEDURE.search(folded):
        parsed.property_type = "house"


def _ward_pattern(ward: str) -> re.Pattern[str]:
    words = fold_same_length(ward).split()
    return re.compile(r"(?<!\w)" + r"\s+".join(re.escape(w) for w in words) + r"(?!\w)")


_WARD_MAP = Path(__file__).resolve().parents[1] / "reference" / "ward_map_danang.csv"


@lru_cache(maxsize=1)
def old_districts() -> dict[str, tuple[str, ...]]:
    """Old (pre-2025) district name -> the new wards its old wards moved into."""
    out: dict[str, list[str]] = {}
    with _WARD_MAP.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            new = out.setdefault(row["district_old"], [])
            if row["ward_new"] not in new:
                new.append(row["ward_new"])
    return {k: tuple(v) for k, v in out.items()}


def _apply_old_districts(
    folded: str, valid: list[str], taken: list[tuple[int, int]], parsed: ParsedQuery
) -> None:
    """Expand an old district name ("huyện Hòa Vang", "quận Cẩm Lệ") to its new wards.

    Several district names are also new ward names ("Hòa Vang", "Sơn Trà"), so a bare
    mention keeps meaning the ward. The district reading needs "huyện"/"quận" in front, or
    a name that is no longer a ward at all.
    """
    valid_set = set(valid)
    for district, new_wards in old_districts().items():
        words = fold_same_length(district).split()
        name = r"\s+".join(re.escape(w) for w in words)
        marked = re.search(rf"(?<!\w)(?:huyen|quan)\s+{name}(?!\w)", folded)
        bare = None if district in valid_set else re.search(rf"(?<!\w){name}(?!\w)", folded)
        m = marked or bare
        if not m or any(m.start() < e and s < m.end() for s, e in taken):
            continue
        taken.append((m.start(), m.end()))
        for ward in new_wards:
            if (not valid_set or ward in valid_set) and ward not in parsed.wards:
                parsed.wards.append(ward)


def _apply_wards(folded: str, wards: Iterable[str], parsed: ParsedQuery) -> None:
    # Longest names first, so "Hòa Cường" wins over a shorter ward that is a prefix of it.
    valid = [w for w in wards if w and not w.startswith("old:")]
    names = sorted(valid, key=lambda w: len(w), reverse=True)
    taken: list[tuple[int, int]] = []
    _apply_old_districts(folded, valid, taken, parsed)
    for ward in names:
        if not fold_same_length(ward).split():
            continue
        m = _ward_pattern(ward).search(folded)
        if m and not any(m.start() < e and s < m.end() for s, e in taken):
            taken.append((m.start(), m.end()))
            if ward not in parsed.wards:
                parsed.wards.append(ward)


def parse_query(text: str, wards: Iterable[str] = ()) -> ParsedQuery:
    """Parse one Vietnamese question. `wards` is the list of valid ward names to look for."""
    folded = fold_same_length(text)
    parsed = ParsedQuery()
    spans = _apply_money(folded, parsed)
    spans += _apply_area(folded, parsed)
    spans += _apply_rooms(folded, parsed)
    _apply_wards(folded, wards, parsed)
    _apply_type(folded, parsed)  # after wards: a bare "nhà" needs a search context

    # Free text for keyword search: the original wording minus the numbers already turned
    # into filters (a leftover "3 tỷ" would only add noise to BM25).
    nfc = unicodedata.normalize("NFC", text)
    chars = list(nfc if len(nfc) == len(folded) else folded)
    for start, end in spans:
        for i in range(start, min(end, len(chars))):
            chars[i] = " "
    leftover = " ".join("".join(chars).split()).strip(" ,.;!?")
    parsed.query = leftover or None
    return parsed


def format_vnd(value: float | int | None) -> str:
    """Short Vietnamese money text: 2900000000 -> "2,9 tỷ", 850000000 -> "850 triệu"."""
    if value is None:
        return "thỏa thuận"
    value = float(value)
    if value >= _BILLION:
        return f"{value / _BILLION:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " tỷ"
    if value >= _MILLION:
        return f"{value / _MILLION:.0f} triệu"
    return f"{value:,.0f} đ".replace(",", ".")
