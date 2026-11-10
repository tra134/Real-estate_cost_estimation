"""Listing-page definitions for sources approved in docs/sources.md."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ParseError(Exception):
    """A page no longer has the expected structure, usually after a site redesign."""


@dataclass(frozen=True)
class Source:
    name: str
    page_url: Callable[[int], str]
    parse_ids: Callable[[str], set[str]]


_MOGI_LISTING = re.compile(r'https://mogi\.vn/[^"\s]*-id(\d+)')
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)


def _mogi_page_url(page: int) -> str:
    base = "https://mogi.vn/da-nang/mua-nha-dat"
    return base if page == 1 else f"{base}?cp={page}"


def parse_mogi_ids(html: str) -> set[str]:
    ids = set(_MOGI_LISTING.findall(html))
    if not ids:
        raise ParseError("mogi: no listing links found")
    return ids


def _muaban_page_url(page: int) -> str:
    base = "https://muaban.net/bat-dong-san/ban-nha-da-nang"
    return base if page == 1 else f"{base}?page={page}"


def parse_muaban_ids(html: str) -> set[str]:
    match = _NEXT_DATA.search(html)
    if match is None:
        raise ParseError("muaban: page data not found")
    ids = _find_listing_ids(json.loads(match.group(1)))
    if not ids:
        raise ParseError("muaban: no listings found in page data")
    return ids


def _find_listing_ids(node: Any) -> set[str]:
    if isinstance(node, list):
        if node and all(isinstance(i, dict) and {"id", "price", "url"} <= set(i) for i in node):
            return {str(item["id"]) for item in node}
        children: list[Any] = node
    elif isinstance(node, dict):
        children = list(node.values())
    else:
        return set()
    return max((_find_listing_ids(child) for child in children), key=len, default=set())


SOURCES = (
    Source("mogi", _mogi_page_url, parse_mogi_ids),
    Source("muaban", _muaban_page_url, parse_muaban_ids),
)
