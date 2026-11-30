"""The common parsed-listing row and the text normalizers every source parser shares.

Each source parser turns one Bronze record into a `ParsedListing`. Fields a page does not
give are None, never guessed: the Silver audits measure null rates, and a guessed value
would hide a broken parser. Only stdlib here, so parsing runs on the laptop without pandas.
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

PROPERTY_TYPES = ("house", "apartment", "land", "villa", "shophouse", "other")
LEGAL_STATUSES = ("so_do", "so_hong", "so_chung", "hdmb", "dang_cho_so", "other")


class ParseFailure(ValueError):
    """The payload lacks a field every listing must have (price or area)."""


@dataclass(frozen=True)
class ParsedListing:
    listing_id: str  # "<source>:<listing_key>", unique across sources
    source: str
    listing_key: str
    source_url: str
    observed_at: str  # Bronze fetched_at, ISO-8601 UTC
    parser_version: str
    property_type: str  # one of PROPERTY_TYPES
    price_vnd: float | None  # None for "thỏa thuận" (negotiable) and similar
    area_m2: float | None
    posted_at: str | None = None
    title: str | None = None
    address_raw: str | None = None
    street: str | None = None
    ward_old: str | None = None  # ward name before the July 2025 merger, if given
    district_old: str | None = None
    ward_new: str | None = None  # ward name after the merger, if the source gives it
    frontage_m: float | None = None
    road_width_m: float | None = None
    bedrooms: float | None = None
    bathrooms: float | None = None
    floors: float | None = None
    direction: str | None = None
    legal_status: str | None = None  # one of LEGAL_STATUSES
    description: str | None = None
    image_urls: list[str] = field(default_factory=list)  # hotlink URLs only, never files

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def fold(text: str) -> str:
    """Lowercase, strip Vietnamese diacritics and collapse spaces, for keyword matching."""
    text = text.replace("đ", "d").replace("Đ", "D")
    stripped = "".join(
        c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn"
    )
    return " ".join(stripped.lower().split())


_NUMBER = r"(\d+(?:[.,]\d+)*)"


def to_number(text: str) -> float | None:
    """Parse '3,5' / '3.5' / '1.200' / '1,200.5' as Vietnamese sites write them."""
    match = re.search(_NUMBER, text)
    if match is None:
        return None
    raw = match.group(1)
    if "," in raw and "." in raw:  # the last separator is the decimal one
        dec = "," if raw.rfind(",") > raw.rfind(".") else "."
        raw = raw.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in raw:
        # "3,5" is a decimal; "1,200" with exactly three trailing digits is thousands
        head, _, tail = raw.rpartition(",")
        raw = raw.replace(",", "") if len(tail) == 3 and "," not in head else raw.replace(",", ".")
    elif raw.count(".") > 1 or (raw.count(".") == 1 and len(raw.rpartition(".")[2]) == 3):
        raw = raw.replace(".", "")  # "1.200" or "1.200.000": thousands separators
    try:
        return float(raw)
    except ValueError:
        return None


_PRICE_UNITS = {"ty": 1e9, "trieu": 1e6, "tr": 1e6, "nghin": 1e3, "ngan": 1e3}


def parse_price_vnd(text: str) -> float | None:
    """'3,5 tỷ' -> 3.5e9, '3 tỷ 200 triệu' -> 3.2e9, '850 triệu' -> 8.5e8, 'Thỏa thuận' -> None.

    A bare number is taken as VND. Prices per m2 ('/m2', '/m²') return None, because they
    are not a total price and would silently corrupt the target.
    """
    folded = fold(text)
    if not folded or "thoa thuan" in folded or "lien he" in folded:
        return None
    if re.search(r"/\s*m(2|²)", folded):
        return None
    total = 0.0
    found = False
    for number, unit in re.findall(rf"{_NUMBER}\s*(ty|trieu|tr|nghin|ngan)\b", folded):
        value = to_number(number)
        if value is not None:
            total += value * _PRICE_UNITS[unit]
            found = True
    if found:
        return total
    value = to_number(folded)
    return value if value and value >= 1e7 else None  # a bare small number is not a VND price


def parse_area_m2(text: str) -> float | None:
    """'101 m²', '68.1m2', '1.200 m2' -> square metres; None if no number."""
    value = to_number(text)
    return value if value and value > 0 else None


def parse_dimensions(text: str) -> tuple[float | None, float | None]:
    """'(7.5x20.0)' / '5 x 20m' -> (width, length) in metres; width is the frontage."""
    match = re.search(rf"{_NUMBER}\s*[x×*]\s*{_NUMBER}", text)
    if match is None:
        return None, None
    return to_number(match.group(1)), to_number(match.group(2))


_TYPE_KEYWORDS = (
    ("villa", ("biet thu", "villa")),
    ("shophouse", ("shophouse", "nha pho thuong mai")),
    ("apartment", ("can ho", "chung cu", "condotel", "penthouse", "officetel")),
    ("land", ("dat nen", "dat tho cu", "ban dat", "lo dat", "dat o", "dat ")),
    ("house", ("nha", "house")),
)


def classify_property_type(*texts: str | None) -> str:
    """First matching keyword group over the given texts, most specific first."""
    joined = " ".join(fold(t) for t in texts if t)
    for kind, keywords in _TYPE_KEYWORDS:
        if any(k in joined for k in keywords):
            return kind
    return "other"


def normalize_legal(text: str | None) -> str | None:
    if not text:
        return None
    f = fold(text)
    for status, keys in (
        ("so_hong", ("so hong",)),
        ("so_do", ("so do",)),
        ("so_chung", ("so chung", "dong so huu")),
        ("hdmb", ("hop dong mua ban", "hdmb")),
        ("dang_cho_so", ("cho so", "dang lam so")),
    ):
        if any(k in f for k in keys):
            return status
    return "other"


def split_address(address: str | None) -> dict[str, str | None]:
    """Best-effort split of 'street, Phường X, Quận Y, Đà Nẵng' into named parts.

    Returns original-case names without the 'Phường'/'Quận' prefix. Names without a
    prefix ('Khuê Mỹ, Quận Ngũ Hành Sơn') are taken positionally: the part before the
    district is the ward.
    """
    out: dict[str, str | None] = {"street": None, "ward": None, "district": None}
    if not address:
        return out
    parts = [p.strip() for p in address.split(",") if p.strip()]
    rest: list[str] = []
    for part in parts:
        f = fold(part)
        if f.startswith(("phuong ", "xa ", "p.", "p ")) and out["ward"] is None:
            out["ward"] = re.sub(r"^(?i:phường|xã|p\.?)\s*", "", part).strip()
        elif f.startswith(("quan ", "huyen ", "q.")) and out["district"] is None:
            out["district"] = re.sub(r"^(?i:quận|huyện|q\.?)\s*", "", part).strip()
        elif f in ("da nang", "tp da nang", "thanh pho da nang", "viet nam"):
            continue
        else:
            rest.append(part)
    if out["ward"] is None and out["district"] is not None and rest:
        out["ward"] = rest.pop()
    if rest:
        out["street"] = rest[0]
    return out
