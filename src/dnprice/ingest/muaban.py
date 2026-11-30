"""Muaban: listing-page parsing and detail-payload extraction (docs/sources.md).

Muaban pages are Next.js pages whose data sits in a `__NEXT_DATA__` JSON block. We store
only that JSON's listing object, never the page, because `scrub_html` cannot see inside
embedded JSON and the page props also carry related listings and session data we do not need.
"""

import json
import re
from typing import Any, Literal
from urllib.parse import urljoin

from dnprice.ingest.images import clean_image_urls
from dnprice.ingest.pii import scrub_payload
from dnprice.ingest.sources import ParseError

BASE_URL = "https://muaban.net"
PARSER_VERSION = "muaban-extract-v2"

_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)

# Dropped on top of the shared contact denylist in pii.py. That list already catches
# phone_*, contact_name and contact; these are fields it can miss but that identify the
# seller (account id, names, avatars) or only bulk up the record (full image list; the
# cover and image count stay). The photo URLs are rebuilt separately by `photo_urls`, so the
# raw `images` records (ids, source paths) never reach storage.
EXTRA_DROPPED_KEYS = frozenset(
    {
        "user_id", "userid", "user_name", "full_name", "display_name", "seller_name",
        "contact_name", "contact_phone", "avatar", "avatar_url", "images",
    }
)  # fmt: skip


_PHOTO_HOSTS = (("cloud.muaban.net", "/images/"),)


def photo_urls(listing: dict[str, Any]) -> list[str]:
    """Listing photo URLs from `images[*].url` (or `covers` if absent), on Muaban's photo host.

    Only the `url` strings are read, never the other fields of an image record, and the
    seller's avatar lives under other keys that are dropped by `EXTRA_DROPPED_KEYS`.
    """
    images = listing.get("images")
    urls: list[object] = []
    if isinstance(images, list):
        urls = [i.get("url") for i in images if isinstance(i, dict)]
    if not urls and isinstance(listing.get("covers"), list):
        urls = list(listing["covers"])
    return clean_image_urls(urls, _PHOTO_HOSTS)


# The site half-masks phone numbers in free text ("033266****"); the visible prefix still
# narrows down a person, so mask it too. Sellers also sign with a first name.
_MASKED_PHONE = re.compile(r"\b0\d{4,7}\s?\*{3,}")
_SIGNED_NAME = re.compile(
    r"(?P<lead>\b(?i:liên hệ|lh)(?: (?i:ngay))?\s+)"
    r"[A-ZÀ-Ỹ][^\W\d_]+(?: [A-ZÀ-Ỹ][^\W\d_]+){0,2}(?=\s*:)",
)


def load_next_data(html: str) -> Any:
    """Return the parsed `__NEXT_DATA__` JSON, or raise ParseError if it is absent."""
    match = _NEXT_DATA.search(html)
    if match is None:
        raise ParseError("muaban: page data not found")
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise ParseError(f"muaban: page data is not valid JSON: {exc}") from exc


def find_listing_items(node: Any) -> list[dict[str, Any]]:
    """Find the largest list of listing summaries (dicts with id, price, url) in page data."""
    if isinstance(node, list):
        if node and all(isinstance(i, dict) and {"id", "price", "url"} <= set(i) for i in node):
            return list(node)
        children: list[Any] = node
    elif isinstance(node, dict):
        children = list(node.values())
    else:
        return []
    return max((find_listing_items(child) for child in children), key=len, default=[])


def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k.lower() not in EXTRA_DROPPED_KEYS}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    if isinstance(value, str):
        return _SIGNED_NAME.sub(r"\g<lead>[NAME]", _MASKED_PHONE.sub("[PHONE]", value))
    return value


def scrub_listing(listing: dict[str, Any]) -> dict[str, Any]:
    """Drop seller-identifying fields and mask contact details in the listing's text."""
    cleaned: dict[str, Any] = scrub_payload(_strip(listing))
    return cleaned


# Da Nang sale categories (checked 2026-11-30; rentals are other paths and are not crawled).
# Houses and villas share one category; `ban-nha-dat-chung-cu` is national, so it is not used.
CATEGORIES = ("ban-nha-da-nang", "ban-can-ho-chung-cu-da-nang", "ban-dat-da-nang")


class MuabanSource:
    name = "muaban"
    feeds = CATEGORIES

    def listing_page_url(self, page: int, feed: int = 0) -> str:
        base = f"{BASE_URL}/bat-dong-san/{self.feeds[feed]}"
        return base if page == 1 else f"{base}?page={page}"

    def parse_listing_page(self, html: str) -> dict[str, str]:
        items = find_listing_items(load_next_data(html))
        if not items:
            raise ParseError("muaban: no listings found in page data")
        return {str(i["id"]): urljoin(BASE_URL, str(i["url"])) for i in items}

    def extract_payload(self, html: str) -> tuple[Literal["json", "html"], Any]:
        data = load_next_data(html)
        try:
            listing = data["props"]["pageProps"]["classified"]
        except (KeyError, TypeError) as exc:
            raise ParseError("muaban: listing object not found in page data") from exc
        if not isinstance(listing, dict) or "id" not in listing:
            raise ParseError("muaban: listing object not found in page data")
        payload = {
            "listing": scrub_listing(listing),
            "image_urls": photo_urls(listing),
            "parser": PARSER_VERSION,
        }
        return "json", payload
