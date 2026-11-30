"""Parse one Muaban Bronze record into the common `ParsedListing` row.

Muaban's stored payload is the page's own classified object, so the values are already
structured: an integer VND price and a list of label/value `parameters`. Labels are matched
with `fold`, so a change of accents or case on the site does not silently null a field.
Fields the page does not give stay None (never guessed). Muaban shows no road width, and
only some listings give the number of floors, so `road_width_m` is read from the title and
description and `floors` falls back to them when the page has no value (`text_features`).
"""

import html
import re
from typing import Any

from dnprice.ingest.bronze import BronzeRecord
from dnprice.ingest.images import stored_image_urls
from dnprice.parse.common import (
    ParsedListing,
    ParseFailure,
    classify_property_type,
    fold,
    normalize_legal,
    parse_area_m2,
    parse_dimensions,
    parse_price_vnd,
    split_address,
    to_number,
)
from dnprice.parse.text_features import extract_floors, extract_road_width_m

PARSER_VERSION = "muaban-parse-v3"

_TAG = re.compile(r"<[^>]+>")
_BREAK = re.compile(r"<\s*(br\s*/?|/p|/li)\s*>", re.IGNORECASE)


def _params(listing: dict[str, Any]) -> dict[str, str]:
    """Folded label -> value; the first occurrence of a label wins."""
    out: dict[str, str] = {}
    for item in listing.get("parameters") or []:
        label, value = item.get("label"), item.get("value")
        if isinstance(label, str) and isinstance(value, str):
            out.setdefault(fold(label), value)
    return out


def _first(params: dict[str, str], *prefixes: str) -> str | None:
    for label, value in params.items():
        if label.startswith(prefixes):
            return value
    return None


def _price(listing: dict[str, Any]) -> float | None:
    price = listing.get("price")
    if isinstance(price, int | float) and not isinstance(price, bool) and price > 0:
        return float(price)
    display = listing.get("price_display")
    return parse_price_vnd(display) if isinstance(display, str) else None


def _description(body: object) -> str | None:
    if not isinstance(body, str):
        return None
    text = html.unescape(_TAG.sub("", _BREAK.sub("\n", body)))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return cleaned or None


def _count(params: dict[str, str], *prefixes: str) -> float | None:
    value = _first(params, *prefixes)
    return to_number(value) if value else None


def _street(address: str, fallback: str | None) -> str | None:
    """Prefer the 'Đường ...' part: the first part is often a house number or plot code."""
    for part in address.split(","):
        if fold(part).startswith("duong "):
            return part.strip()
    return fallback


def parse_muaban(record: BronzeRecord) -> ParsedListing:
    payload = record["payload"]
    listing = payload.get("listing") if isinstance(payload, dict) else None
    if not isinstance(listing, dict):
        raise ParseFailure("muaban payload has no listing object")
    params = _params(listing)

    area_text = _first(params, "dien tich dat") or _first(params, "dien tich")
    area = parse_area_m2(area_text) if area_text else None
    price = _price(listing)
    if price is None and area is None:
        raise ParseFailure("muaban listing has neither price nor area")

    frontage = parse_dimensions(area_text)[0] if area_text else None

    address = listing.get("address") or listing.get("location") or ""
    old = split_address(address)
    merged = listing.get("merge_address")
    new = split_address(merged if isinstance(merged, str) else None)

    type_text = _first(params, "loai hinh")
    url_path = record["url"].split("?")[0].replace("-", " ").replace("/", " ")
    property_type = classify_property_type(type_text)
    if property_type == "other":
        property_type = classify_property_type(listing.get("title"))
    if property_type == "other":
        property_type = classify_property_type(url_path)

    publish_at = listing.get("publish_at")
    title = listing.get("title")
    title = title if isinstance(title, str) and title else None
    description = _description(listing.get("body"))
    floors = _count(params, "tong so tang", "so tang")
    if floors is None:
        floors = extract_floors(description, property_type, title=title)
    return ParsedListing(
        listing_id=f"muaban:{record['listing_key']}",
        source="muaban",
        listing_key=record["listing_key"],
        source_url=record["url"],
        observed_at=record["fetched_at"],
        parser_version=PARSER_VERSION,
        property_type=property_type,
        price_vnd=price,
        area_m2=area,
        posted_at=publish_at if isinstance(publish_at, str) and publish_at else None,
        title=title,
        address_raw=address or None,
        street=_street(address, old["street"]),
        ward_old=old["ward"],
        district_old=old["district"],
        ward_new=new["ward"],
        frontage_m=frontage,
        road_width_m=extract_road_width_m(description, title=title),
        bedrooms=_count(params, "so phong ngu"),
        bathrooms=_count(params, "so phong ve sinh", "so phong tam"),
        floors=floors,
        direction=_first(params, "huong cua chinh", "huong nha", "huong"),
        legal_status=normalize_legal(_first(params, "giay to phap ly", "phap ly")),
        description=description,
        image_urls=stored_image_urls(payload),
    )
