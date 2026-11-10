import gzip
import json
from pathlib import Path

import pytest

from dnprice.ingest.mogi import PARSER_VERSION, MogiSource, render_fixture
from dnprice.ingest.pii import contains_pii
from dnprice.ingest.sources import ParseError

FIXTURES = Path(__file__).parent / "fixtures" / "mogi"
DETAIL_FIXTURES = sorted(FIXTURES.glob("2*.html.gz"))
SOURCE = MogiSource()


def read(path: Path) -> str:
    return gzip.decompress(path.read_bytes()).decode("utf-8")


def test_there_are_enough_fixtures() -> None:
    assert len(DETAIL_FIXTURES) >= 20


def test_listing_page_urls() -> None:
    assert SOURCE.listing_page_url(1) == "https://mogi.vn/da-nang/mua-nha-dat"
    assert SOURCE.listing_page_url(3) == "https://mogi.vn/da-nang/mua-nha-dat?cp=3"


def test_parse_listing_page() -> None:
    links = SOURCE.parse_listing_page(read(FIXTURES / "listing-page.html.gz"))
    assert len(links) == 15
    for key, url in links.items():
        assert key.isdigit()
        assert url.startswith("https://mogi.vn/") and url.endswith(f"-id{key}")


def test_parse_listing_page_ignores_other_links() -> None:
    html = '<a href="https://mogi.vn/trang-ca-nhan/x">me</a> <a href="https://mogi.vn/a-id12">'
    assert SOURCE.parse_listing_page(html) == {"12": "https://mogi.vn/a-id12"}


def test_parse_listing_page_without_listings_is_an_error() -> None:
    with pytest.raises(ParseError):
        SOURCE.parse_listing_page("<html>nothing here</html>")


@pytest.mark.parametrize("path", DETAIL_FIXTURES, ids=lambda p: p.name[:8])
def test_extract_payload_on_every_fixture(path: Path) -> None:
    payload_type, payload = SOURCE.extract_payload(read(path))
    assert payload_type == "json"
    assert payload["parser"] == PARSER_VERSION
    assert 'class="price"' in payload["html"] and "info-attrs" in payload["html"]
    assert path.name.split(".")[0] in payload["html"]  # the listing's own Mã BĐS
    text = json.dumps(payload, ensure_ascii=False)
    assert not contains_pii(text)
    assert "agent" not in payload["html"] and "/moi-gioi/" not in text
    assert "<script" not in text and "owl-carousel" not in text


@pytest.mark.parametrize("path", DETAIL_FIXTURES, ids=lambda p: p.name[:8])
def test_extract_is_stable_when_applied_twice(path: Path) -> None:
    _, once = SOURCE.extract_payload(read(path))
    _, twice = SOURCE.extract_payload(render_fixture(once))
    assert twice == once


@pytest.mark.parametrize("path", DETAIL_FIXTURES, ids=lambda p: p.name[:8])
def test_fixtures_hold_no_contact_details(path: Path) -> None:
    assert not contains_pii(read(path))


FULL_PAGE = """<html><head>
<script type="application/ld+json">{"@type": "RealEstateAgent", "telephone": "+84-28-1"}</script>
<script type="application/ld+json">{"@type": "Person", "name": "Thiện Chí",
 "telephone": "0938081133", "makesOffer": {"@type": "Offer", "itemOffered":
 {"name": "Nhà đẹp", "description": "Gọi Thiện Chí 0938 081 133"}}}</script></head><body>
<nav>Menu Đăng nhập</nav>
<div class="title"><h1>Nhà đẹp</h1></div><div class="address">Hải Châu</div>
<div class="price">3 tỷ</div>
<div class="info-attrs"><div class="info-attr"><span>Mã BĐS</span><span>1</span></div></div>
<div class="info-content-body">Nhà đẹp. Liên hệ Thiện Chí 0938 081 133, hoặc 0774 567 9o9</div>
<div class="report">Báo vi phạm</div>
<div class="agent-info"><img src="/a.png" alt="Thiện Chí">
<div class="agent-name"><a href="/moi-gioi/0938081133-uid1">Thiện Chí</a></div></div>
<footer>Mogi footer</footer></body></html>"""


def test_seller_name_phone_and_page_chrome_are_removed() -> None:
    _, payload = SOURCE.extract_payload(FULL_PAGE)
    text = json.dumps(payload, ensure_ascii=False)
    assert "Thiện Chí" not in text and "Chí" not in text
    assert "0938" not in text and "9o9" not in text
    assert "[NAME]" in payload["html"] and "[PHONE]" in payload["html"]
    assert "Menu" not in text and "footer" not in text and "agent-info" not in text
    assert payload["jsonld"][0].keys() == {"makesOffer"}  # the RealEstateAgent block is dropped
    assert "Nhà đẹp" in payload["html"]


def test_name_after_a_contact_cue_is_masked_but_places_are_not() -> None:
    page = FULL_PAGE.replace(
        "Liên hệ Thiện Chí 0938 081 133", "LH: 0938 081 133 - Dung (Zalo), gần Hải Châu"
    )
    _, payload = SOURCE.extract_payload(page)
    assert "- [NAME] (Zalo), gần Hải Châu" in payload["html"]


@pytest.mark.parametrize(
    "html",
    [
        "<html><body>Not found</body></html>",
        '<div class="title"><h1>x</h1></div>',  # price and attributes missing
        FULL_PAGE.replace('class="price"', 'class="gone"'),
    ],
)
def test_unrelated_or_redesigned_pages_are_a_parse_error(html: str) -> None:
    with pytest.raises(ParseError):
        SOURCE.extract_payload(html)
