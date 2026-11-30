"""Mogi: listing pages and detail-page extraction (docs/sources.md).

`extract_payload` keeps only what describes the property: the breadcrumb, the title/address/
price block, the attribute table, the description and the schema.org offer. The seller box,
navigation, related listings and scripts are dropped before anything is stored; the gallery
is reduced to photo URLs.

Seller and agent names are personal data that `scrub_html` cannot recognise, so they are
read from the seller blocks and removed from every kept string. The extractor accepts both a
full page and the fragment it produced earlier (which is what the test fixtures hold).

The gallery's photo URLs (not the files) are kept as `image_urls`, taken from the top gallery
block only and only from Mogi's photo host (`images.py`).
"""

import html as html_lib
import json
import re
from collections.abc import Callable
from typing import Any, Literal

from dnprice.ingest.images import clean_image_urls
from dnprice.ingest.pii import PHONE_MASK, scrub_html, scrub_payload
from dnprice.ingest.sources import ParseError

PARSER_VERSION = "mogi-extract-v2"
NAME_MASK = "[NAME]"

_LISTING_LINK = re.compile(r'(https://mogi\.vn/[^"\s<>]*-id(\d+))(?=["\s<>?#]|$)')
_LD_JSON = re.compile(
    r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE
)
_BREADCRUMB = re.compile(r'<ul class="breadcrumb.*?</ul>', re.DOTALL)
_MAIN_START = '<div class="title">'
_MAIN_END_MARKERS = (
    "<!--bao vi pham-->",
    '<div class="report"',
    "<!--Agent-->",
    '<div class="agent-info"',
    '<div id="project-info"',
)
_SOCIAL_BLOCK = re.compile(r"<!--Social and favorite-->.*?(?=<!--Thong tin chinh-->)", re.DOTALL)
_REQUIRED = ("<h1", 'class="price"', "info-attrs")
_AGENT_NAME = re.compile(r'class="agent-name"[^>]*>\s*(?:<a[^>]*>)?\s*([^<]+?)\s*<')
_AGENT_ALT = re.compile(r'<div class="agent-info"[^>]*>\s*<img[^>]*\balt="([^"]*)"')
_TOP_MEDIA = re.compile(r'id="top-media".*?(?=<div class="title">)', re.DOTALL)
_PHOTO_SRC = re.compile(r'<img[^>]*?\b(?:data-src|src)="([^"]+)"')
_PHOTO_HOSTS = (("cloud.mogi.vn", "/images/"),)
_TAG_GAP = re.compile(r">\s+<")
_SPACES = re.compile(r"[ \t]{2,}")
_DISGUISED_PHONE = re.compile(r"(?<![\w.,])0[\d oO.\-]{8,14}[\dOo](?!\w)")
_WORD = re.compile(r"[^\W\d_]+")
_TITLE = r"(?:(?:mr|ms|mrs)\.?|miss|anh|chị|em|cô|chú|bác)"
_CONTACT_NAME = re.compile(
    r"(?P<cue>(?:\[PHONE\][\s\-–(]*|\b(?:liên hệ|lh)\b[\s:.]*|\b"
    + _TITLE
    + r"\s+)(?:"
    + _TITLE
    + r"\s+)?)(?P<rest>[^\W\d_][^\n<\[(|:,;!]{0,30})",
    re.IGNORECASE,
)
# Capitalised words that follow a contact cue but are not names.
_NOT_NAMES = {
    "zalo", "call", "xem", "nhà", "hotline", "fb", "facebook", "lvcc", "để", "tư", "vấn",
    "trực", "tiếp", "chính", "chủ", "ngay", "mr", "ms", "mrs", "miss", "anh", "chị", "em",
}  # fmt: skip


class MogiSource:
    name = "mogi"
    feeds = ("mua-nha-dat",)  # one feed already covers every property type

    def listing_page_url(self, page: int, feed: int = 0) -> str:
        base = "https://mogi.vn/da-nang/mua-nha-dat"
        return base if page == 1 else f"{base}?cp={page}"

    def parse_listing_page(self, html: str) -> dict[str, str]:
        links = {key: url for url, key in _LISTING_LINK.findall(html)}
        if not links:
            raise ParseError("mogi: no listing links found")
        return links

    def extract_payload(self, html: str) -> tuple[Literal["json", "html"], Any]:
        names = _seller_names(html)
        fragment = _fragment(html)
        offers = _offers(html)
        patterns = [re.compile(re.escape(name), re.IGNORECASE) for name in names]

        def clean(text: str) -> str:
            for pattern in patterns:
                text = pattern.sub(NAME_MASK, text)
            return _mask_contact_names(_mask_disguised_phones(text))

        payload = {
            "jsonld": _map_strings(scrub_payload(offers), clean),
            "html": clean(scrub_html(fragment)),
            "image_urls": _photo_urls(html),
            "parser": PARSER_VERSION,
        }
        return "json", payload


def render_fixture(payload: dict[str, Any]) -> str:
    """Turn a stored payload back into a page `extract_payload` accepts (for test fixtures)."""
    scripts = "".join(
        f'<script type="application/ld+json">{json.dumps(item, ensure_ascii=False)}</script>'
        for item in payload["jsonld"]
    )
    gallery = "".join(
        f'<div class="media-item"><img src="{u}" alt="x" /></div>'
        for u in payload.get("image_urls") or []
    )
    top = f'<div id="top-media" class="top-media">{gallery}</div>' if gallery else ""
    return f"<html><body>{scripts}{top}{payload['html']}</body></html>"


def _photo_urls(html: str) -> list[str]:
    """Listing photos from the top gallery only (the seller avatar and logos sit elsewhere)."""
    gallery = _TOP_MEDIA.search(html)
    if gallery is None:
        return []
    return clean_image_urls(_PHOTO_SRC.findall(gallery.group(0)), _PHOTO_HOSTS)


def _fragment(html: str) -> str:
    start = html.find(_MAIN_START)
    if start < 0:
        raise ParseError("mogi: title block not found")
    end = _main_end(html, start)
    main = _SOCIAL_BLOCK.sub("", html[start:end])
    if any(marker not in main for marker in _REQUIRED):
        raise ParseError("mogi: price, title or attribute table missing")
    crumbs = _BREADCRUMB.search(html)
    fragment = (crumbs.group(0) if crumbs else "") + main
    return _SPACES.sub(" ", _TAG_GAP.sub("><", fragment)).strip()


def _main_end(html: str, start: int) -> int:
    """End of the info block: after the description, or before the seller box if there is none."""
    body = html.find('class="info-content-body"', start)
    if body >= 0:
        close = html.find("</div>", body)
        if close >= 0:
            return close + len("</div>")
    ends = [i for m in _MAIN_END_MARKERS if (i := html.find(m, start)) >= 0]
    if not ends:
        raise ParseError("mogi: end of the listing info not found")
    return min(ends)


def _ld_blocks(html: str) -> list[Any]:
    blocks = []
    for raw in _LD_JSON.findall(html):
        try:
            blocks.append(json.loads(raw, strict=False))
        except ValueError:
            continue  # A broken block on one page must not lose the whole listing.
    return blocks


def _offers(html: str) -> list[dict[str, Any]]:
    """Keep only the offer inside each block. The Person around it is the seller."""
    return [
        {"makesOffer": block["makesOffer"]}
        for block in _ld_blocks(html)
        if isinstance(block, dict) and "makesOffer" in block
    ]


def _seller_names(html: str) -> list[str]:
    found = _AGENT_NAME.findall(html) + _AGENT_ALT.findall(html)
    for block in _ld_blocks(html):
        if isinstance(block, dict) and block.get("@type") == "Person":
            found.append(str(block.get("name", "")))
    names = {html_lib.unescape(n).strip() for n in found}
    # Longest first, so "Thien Chi" is masked before a shorter name inside it.
    return sorted((n for n in names if len(n) >= 3), key=len, reverse=True)


def _map_strings(value: Any, fn: Callable[[str], str]) -> Any:
    if isinstance(value, dict):
        return {k: _map_strings(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        return [_map_strings(v, fn) for v in value]
    if isinstance(value, str):
        return fn(value)
    return value


def _mask_disguised_phones(text: str) -> str:
    """Mask numbers typed with a letter o for zero, which the shared phone pattern misses."""

    def repl(match: re.Match[str]) -> str:
        digits = re.sub(r"[ .\-]", "", match.group(0)).replace("o", "0").replace("O", "0")
        return PHONE_MASK if digits.isdigit() and len(digits) in (10, 11) else match.group(0)

    return _DISGUISED_PHONE.sub(repl, text)


def _mask_contact_names(text: str) -> str:
    """Mask the first name a seller signs with, e.g. "LH: [PHONE] - Dung" or "Liên hệ Minh".

    Only names right after a contact cue are touched, so place names and common words that
    happen to be capitalised elsewhere in the text are left alone.
    """

    def repl(match: re.Match[str]) -> str:
        rest = match.group("rest")
        words = _WORD.findall(rest)
        kept = 0
        for word in words[:2]:
            if not word[0].isupper() or word.lower() in _NOT_NAMES:
                break
            kept += 1
        if kept == 0:
            return match.group(0)
        end = 0
        for found in list(_WORD.finditer(rest))[:kept]:
            end = found.end()
        return match.group("cue") + NAME_MASK + rest[end:]

    return _CONTACT_NAME.sub(repl, text)
