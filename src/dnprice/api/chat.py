"""Glue between the HTTP `/chat` route and the RAG advisor (stdlib only)."""

from collections.abc import Mapping
from typing import Any

_ROLES = ("user", "assistant")


def _first(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if row.get(name) not in (None, ""):
            return row[name]
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _source_url(row: Mapping[str, Any]) -> str | None:
    urls = row.get("source_urls")
    if isinstance(urls, list | tuple) and urls:
        return str(urls[0]) if urls[0] else None
    single = row.get("source_url")
    return str(single) if single else None


def _listing(row: Mapping[str, Any]) -> dict[str, Any]:
    ward = _first(row, "ward_new", "ward")
    title = row.get("title")
    ptype = row.get("property_type")
    return {
        "listing_id": str(row.get("listing_id", "")),
        "title": str(title) if title is not None else "",
        "ward_new": str(ward) if ward is not None else None,
        "property_type": str(ptype) if ptype is not None else None,
        "price_vnd": _number(row.get("price_vnd")),
        "area_m2": _number(row.get("area_m2")),
        "source_url": _source_url(row),
    }


def _clean_messages(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    kept = [
        {"role": m["role"], "content": str(m.get("content", ""))}
        for m in messages
        if isinstance(m, Mapping) and m.get("role") in _ROLES
    ]
    if not kept or kept[-1]["role"] != "user":
        raise ValueError("The last message must come from the user.")
    return kept


def chat(messages: list[dict[str, str]], advisor: Any) -> dict[str, Any]:
    """Run the advisor on a conversation and return the `ChatResponse` dict."""
    convo = _clean_messages(messages)
    result = advisor.answer(convo)
    return {
        "answer": result.text,
        "mode": "offline" if result.mode == "offline" else "llm",
        "model": result.model,
        "listing_ids": [str(i) for i in result.listing_ids],
        "listings": [_listing(r) for r in result.listings if isinstance(r, Mapping)],
        "notice": result.notice,
    }
