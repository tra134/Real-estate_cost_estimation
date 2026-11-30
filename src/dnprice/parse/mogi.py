"""Mogi parser: a Bronze record (offer JSON-LD + trimmed HTML fragment) -> `ParsedListing`.

The JSON-LD offer is preferred for price, area and address because it is machine-written and
stable; the HTML fragment fills the gaps (attribute table, posted date, breadcrumb). Mogi
shows district and ward names from before the July 2025 merger, so `ward_new` stays None.
Anything the page does not state is None, never guessed. The page has no road-width or
floors field, so those two come from the title and description (`text_features`).
"""

import html as html_lib
import re
from datetime import datetime
from typing import Any

from dnprice.ingest.bronze import BronzeRecord
from dnprice.ingest.images import stored_image_urls
from dnprice.parse.common import (
    ParsedListing,
    ParseFailure,
    classify_property_type,
    normalize_legal,
    parse_area_m2,
    parse_dimensions,
    parse_price_vnd,
    split_address,
    to_number,
)
from dnprice.parse.text_features import extract_floors, extract_road_width_m

PARSER_VERSION = "mogi-parse-v3"

_LD_TYPES = {"House": "house", "Apartment": "apartment", "Land": "land"}
_ATTR = re.compile(
    r'<div class="info-attr[^"]*">\s*<span>(.*?)</span>\s*<span>(.*?)</span>\s*</div>', re.DOTALL
)
_TAGS = re.compile(r"<[^>]+>")
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_DESC_DIMS = re.compile(r"di[eệ]n t[ií]ch[^\n(]{0,30}\(([^)]*)\)", re.IGNORECASE)


def _text(fragment: str) -> str:
    return " ".join(html_lib.unescape(_TAGS.sub("", fragment)).split())


def _block(fragment: str, pattern: str) -> str | None:
    match = re.search(pattern, fragment, re.DOTALL)
    return match.group(1) if match else None


def _attrs(fragment: str) -> dict[str, str]:
    """Attribute table as {label: value text}; the first row wins if a label repeats."""
    out: dict[str, str] = {}
    for label, value in _ATTR.findall(fragment):
        # "m<sup>2</sup>" must read as "m2", so the exponent is kept before tags go.
        out.setdefault(_text(label), _text(value.replace("<sup>2</sup>", "2")))
    return out


def _description(fragment: str, offered: dict[str, Any]) -> str | None:
    raw = _block(fragment, r'<div class="info-content-body">(.*?)</div>')
    if raw is None:
        raw = offered.get("description")
    if not isinstance(raw, str):
        return None
    lines = (" ".join(html_lib.unescape(_TAGS.sub("", p)).split()) for p in _BR.split(raw))
    text = "\n".join(line for line in lines if line)
    return text or None


def _iso_date(text: str | None) -> str | None:
    if not text:
        return None
    try:
        return datetime.strptime(text.strip(), "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


def _count(text: str | None) -> float | None:
    return to_number(text) if text else None


def _offer(payload: dict[str, Any]) -> dict[str, Any]:
    for block in payload.get("jsonld") or []:
        offer = block.get("makesOffer") if isinstance(block, dict) else None
        if isinstance(offer, dict):
            return offer
    return {}


def parse_mogi(record: BronzeRecord) -> ParsedListing:
    payload = record["payload"]
    if not isinstance(payload, dict):
        raise ParseFailure("mogi: payload is not an object")
    fragment = str(payload.get("html") or "")
    offer = _offer(payload)
    price_spec = offer.get("priceSpecification")
    offered = offer.get("itemOffered")
    price_spec = price_spec if isinstance(price_spec, dict) else {}
    offered = offered if isinstance(offered, dict) else {}
    attrs = _attrs(fragment)

    price: float | None = None
    ld_price = price_spec.get("price")
    if isinstance(ld_price, int | float) and not isinstance(ld_price, bool) and ld_price > 0:
        price = float(ld_price)
    else:
        price_text = _block(fragment, r'<div class="price">(.*?)</div>')
        price = parse_price_vnd(_text(price_text)) if price_text else None

    area_text = attrs.get("Diện tích đất") or attrs.get("Diện tích sử dụng")
    area: float | None = None
    floor_size = offered.get("floorSize")
    if isinstance(floor_size, str):
        area = parse_area_m2(floor_size)
    if area is None and area_text:
        area = parse_area_m2(area_text)

    if price is None and area is None:
        raise ParseFailure(f"mogi {record['listing_key']}: neither price nor area found")

    title_html = _block(fragment, r"<h1[^>]*>(.*?)</h1>")
    title = _text(title_html) if title_html else offered.get("name")
    title = title or None
    description = _description(fragment, offered)

    # Frontage: the table's "(5x20)" is the plot size; the description is a fallback only
    # where it sits right after the word "diện tích".
    frontage, _ = parse_dimensions(area_text or "")
    if frontage is None and description:
        match = _DESC_DIMS.search(description)
        frontage = parse_dimensions(match.group(1))[0] if match else None

    crumbs = re.findall(r'<span property="name">(.*?)</span>', fragment)
    last_crumb = _text(crumbs[-1]) if crumbs else None
    ld_type = _LD_TYPES.get(str(offered.get("@type")))
    # The breadcrumb is Mogi's own category, so it may refine house -> villa/shophouse. The
    # title may not: "nhà ... khu Biệt thự Euro Village" is a house, not a villa.
    crumb_type = classify_property_type(last_crumb)
    if crumb_type in ("villa", "shophouse"):
        property_type = crumb_type
    else:
        property_type = ld_type or classify_property_type(title, last_crumb)

    address = offered.get("address")
    if not isinstance(address, str) or not address.strip():
        address = _text(_block(fragment, r'<div class="address">(.*?)</div>') or "") or None
    else:
        address = address.strip()
    parts = split_address(address)

    return ParsedListing(
        listing_id=f"mogi:{record['listing_key']}",
        source="mogi",
        listing_key=record["listing_key"],
        source_url=record["url"],
        observed_at=record["fetched_at"],
        parser_version=PARSER_VERSION,
        property_type=property_type,
        price_vnd=price,
        area_m2=area,
        posted_at=_iso_date(attrs.get("Ngày đăng")),
        title=title,
        address_raw=address,
        street=parts["street"],
        ward_old=parts["ward"],
        district_old=parts["district"],
        frontage_m=frontage,
        road_width_m=extract_road_width_m(description, title=title),
        bedrooms=_count(attrs.get("Phòng ngủ")),
        bathrooms=_count(attrs.get("Nhà tắm")),
        floors=extract_floors(description, property_type, title=title),
        legal_status=normalize_legal(attrs.get("Pháp lý")),
        description=description,
        image_urls=stored_image_urls(payload),
    )
