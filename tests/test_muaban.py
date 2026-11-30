import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from dnprice.ingest.muaban import EXTRA_DROPPED_KEYS, MuabanSource
from dnprice.ingest.pii import contains_pii, is_contact_key
from dnprice.ingest.sources import ParseError

FIXTURES = Path(__file__).parent / "fixtures" / "muaban"
DETAIL_FIXTURES = sorted(FIXTURES.glob("[0-9]*.json.gz"))
SOURCE = MuabanSource()


def load(path: Path) -> str:
    return gzip.decompress(path.read_bytes()).decode("utf-8")


def page_with(data: Any) -> str:
    body = json.dumps(data)
    return f'<script id="__NEXT_DATA__" type="application/json">{body}</script>'


def all_keys(node: Any) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {k for v in node.values() for k in all_keys(v)}
    if isinstance(node, list):
        return {k for v in node for k in all_keys(v)}
    return set()


def test_fixture_set_is_large_enough() -> None:
    assert len(DETAIL_FIXTURES) >= 20


def test_listing_page_url() -> None:
    assert SOURCE.listing_page_url(1) == "https://muaban.net/bat-dong-san/ban-nha-da-nang"
    assert SOURCE.listing_page_url(3).endswith("/ban-nha-da-nang?page=3")


def test_feeds_are_the_da_nang_sale_categories() -> None:
    assert SOURCE.feeds == (
        "ban-nha-da-nang",
        "ban-can-ho-chung-cu-da-nang",
        "ban-dat-da-nang",
    )
    assert SOURCE.listing_page_url(1, 1) == (
        "https://muaban.net/bat-dong-san/ban-can-ho-chung-cu-da-nang"
    )
    assert SOURCE.listing_page_url(2, 2) == (
        "https://muaban.net/bat-dong-san/ban-dat-da-nang?page=2"
    )
    for feed in range(len(SOURCE.feeds)):  # no rentals, and every feed is Da Nang
        url = SOURCE.listing_page_url(1, feed)
        assert "thue" not in url and url.endswith("da-nang")


def test_parse_listing_page_gives_ids_and_absolute_urls() -> None:
    found = SOURCE.parse_listing_page(load(FIXTURES / "listing_page.json.gz"))
    assert len(found) == 5
    for key, url in found.items():
        assert key.isdigit()
        assert url.startswith("https://muaban.net/bat-dong-san/")
        assert url.endswith(f"-id{key}")


def test_parse_listing_page_without_data_raises() -> None:
    with pytest.raises(ParseError):
        SOURCE.parse_listing_page("<html>no data</html>")


def test_parse_listing_page_without_listings_raises() -> None:
    with pytest.raises(ParseError):
        SOURCE.parse_listing_page(page_with({"props": {"pageProps": {"classified": {}}}}))


@pytest.mark.parametrize("path", DETAIL_FIXTURES, ids=lambda p: p.name.split(".")[0])
def test_extract_payload_on_real_fixture(path: Path) -> None:
    kind, payload = SOURCE.extract_payload(load(path))
    assert kind == "json"
    assert payload["parser"] == "muaban-extract-v2"
    listing = payload["listing"]
    assert str(listing["id"]) == path.name.split(".")[0]
    assert listing["price"] > 0
    assert listing["address"]
    assert not contains_pii(json.dumps(payload, ensure_ascii=False))
    keys = all_keys(listing)
    assert not {k for k in keys if is_contact_key(k)}
    assert not keys & EXTRA_DROPPED_KEYS
    assert set(payload) == {"listing", "image_urls", "parser"}


def test_extract_payload_drops_seller_fields_and_masks_text() -> None:
    listing = {
        "id": 1,
        "price": 5,
        "title": "Nha",
        "body": "Gia tot. Lien he 0905 123 456 hoac 033266**** ; Liên hệ ngay Hùng: x",
        "phone_display": "091 532 ****",
        "phone_enc": "abc",
        "contact_name": "Nguyen Van A",
        "user_id": 99,
        "images": [{"url": "x"}],
        "covers": ["c"],
    }
    page = page_with({"props": {"pageProps": {"classified": listing, "similars": {"a": 1}}}})
    _, payload = SOURCE.extract_payload(page)
    out = payload["listing"]
    assert set(out) == {"id", "price", "title", "body", "covers"}
    assert "0905" not in out["body"]
    assert "033266" not in out["body"]
    assert "Hùng" not in out["body"]
    assert "[NAME]" in out["body"]


def test_extract_payload_without_data_raises() -> None:
    with pytest.raises(ParseError):
        SOURCE.extract_payload("<html>no data</html>")


@pytest.mark.parametrize(
    "data",
    [{"props": {}}, {"props": {"pageProps": {"classified": None}}}, {"props": {"pageProps": {}}}],
)
def test_extract_payload_without_listing_raises(data: dict[str, Any]) -> None:
    with pytest.raises(ParseError):
        SOURCE.extract_payload(page_with(data))


def test_committed_fixtures_hold_no_contact_details() -> None:
    """The fixture files themselves are committed, so they must pass the PII audit as-is."""
    files = sorted(FIXTURES.glob("*.json.gz"))
    assert files
    for path in files:
        assert not contains_pii(gzip.decompress(path.read_bytes()).decode("utf-8")), path.name
