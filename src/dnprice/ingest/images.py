"""Listing photo URLs: the one place that decides which image links may be stored.

Decision of 2026-11-30 (docs/sources.md): only the URLs of the listing's own photos are
kept, so the local UI can hotlink them next to a link to the original listing. No image file
is ever downloaded. Avatars, seller or agent pictures, logos and anything that could
identify a person are never kept, so each source names the one photo host and path it
trusts and everything else is dropped.
"""

from collections.abc import Iterable
from urllib.parse import urlsplit

MAX_IMAGES = 8


def clean_image_urls(urls: Iterable[object], allowed: tuple[tuple[str, str], ...]) -> list[str]:
    """Keep https URLs on an allowed (host, path prefix), deduplicated, first `MAX_IMAGES`.

    The query string and fragment are dropped, so a URL cannot carry a token or an id.
    """
    out: list[str] = []
    for url in urls:
        if not isinstance(url, str):
            continue
        parts = urlsplit(url.strip())
        if parts.scheme != "https" or "@" in parts.netloc:
            continue
        if not any(parts.hostname == h and parts.path.startswith(p) for h, p in allowed):
            continue
        clean = f"https://{parts.netloc}{parts.path}"
        if clean not in out:
            out.append(clean)
        if len(out) == MAX_IMAGES:
            break
    return out


def stored_image_urls(payload: object) -> list[str]:
    """Read `image_urls` back from a Bronze payload for a parser: strings only, http(s), capped.

    Old Bronze records have no such key, which gives an empty list.
    """
    raw = payload.get("image_urls") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for url in raw:
        if isinstance(url, str) and url.startswith(("https://", "http://")) and url not in out:
            out.append(url)
    return out[:MAX_IMAGES]
