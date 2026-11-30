"""Listing photo URLs: kept as links only, never avatars or seller pictures (2026-11-30)."""

import json
from pathlib import Path
from typing import Any

from dnprice.ingest.images import MAX_IMAGES, clean_image_urls, stored_image_urls
from dnprice.ingest.mogi import MogiSource, render_fixture
from dnprice.ingest.muaban import MuabanSource
from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.parse.mogi import parse_mogi
from dnprice.parse.muaban import parse_muaban
from dnprice.silver.build import build_current
from dnprice.silver.versions import build_versions, read_versions

MOGI = "https://cloud.mogi.vn/images/2026/10/12/312/aaa.jpg"
MOGI_2 = "https://cloud.mogi.vn/images/2026/10/12/314/bbb.jpg"
MUABAN = "https://cloud.muaban.net/images/thumb-detail/2026/10/12/527/aaa.jpg"
ALLOWED = (("cloud.mogi.vn", "/images/"),)

MOGI_PAGE = f"""<html><body>
<img src="/content/Images/logo.svg" alt="Mogi.vn" />
<div id="top-media" class="top-media owl-carousel" ng-non-bindable>
<div class="media-item"><img src="{MOGI}?token=1" alt="Hình ảnh" /></div>
<div class="media-item"><img class="lozad" data-src="{MOGI_2}" alt="Hình ảnh" /></div>
<div class="media-item"><img class="lozad" data-src="{MOGI_2}" alt="dup" /></div>
<div class="media-item"><img src="https://evil.example/images/x.jpg" alt="other host" /></div>
<div class="media-item"><img src="http://cloud.mogi.vn/images/plain-http.jpg" alt="http" /></div>
</div>
<div class="gallery-counter"></div>
<div class="title"><h1>Bán nhà</h1></div><div class="address">Đà Nẵng</div>
<div class="price">3 tỷ</div><div class="info-attrs"><div class="info-attr"><span>Mã BĐS</span>
<span>1</span></div></div><div class="info-content-body">Nhà đẹp</div>
<div class="agent-info">
<img src="https://cloud.mogi.vn/images/avatars/seller.jpg" alt="Dung Tran" />
<a class="agent-name">Dung Tran</a></div>
</body></html>"""


def test_clean_image_urls_rules() -> None:
    urls = [
        "https://cloud.mogi.vn/images/a.jpg?x=1#f",
        "https://cloud.mogi.vn/images/a.jpg",  # duplicate once the query is dropped
        "http://cloud.mogi.vn/images/b.jpg",  # not https
        "https://cloud.mogi.vn/content/logo.png",  # wrong path
        "https://user@cloud.mogi.vn/images/c.jpg",  # credentials in the URL
        "https://other.example/images/d.jpg",  # wrong host
        42,
        None,
    ]
    assert clean_image_urls(urls, ALLOWED) == ["https://cloud.mogi.vn/images/a.jpg"]
    many = [f"https://cloud.mogi.vn/images/{i}.jpg" for i in range(20)]
    assert len(clean_image_urls(many, ALLOWED)) == MAX_IMAGES


def test_stored_image_urls_is_defensive() -> None:
    assert stored_image_urls({"html": "x"}) == []
    assert stored_image_urls("text") == []
    assert stored_image_urls({"image_urls": "nope"}) == []
    got = stored_image_urls({"image_urls": ["https://a/x.jpg", "https://a/x.jpg", 3, "ftp://a/y"]})
    assert got == ["https://a/x.jpg"]


def test_mogi_keeps_gallery_photos_but_not_the_seller_avatar() -> None:
    _, payload = MogiSource().extract_payload(MOGI_PAGE)
    expected = [MOGI.split("?")[0], MOGI_2]
    assert payload["image_urls"] == expected
    text = json.dumps(payload, ensure_ascii=False)
    assert "avatars" not in text and "seller.jpg" not in text and "logo" not in text
    assert "Dung Tran" not in text


def test_mogi_without_gallery_gives_empty_list() -> None:
    page = MOGI_PAGE.replace('id="top-media"', 'id="other"')
    assert MogiSource().extract_payload(page)[1]["image_urls"] == []


def test_mogi_roundtrip_and_parser_emit_image_urls() -> None:
    _, once = MogiSource().extract_payload(MOGI_PAGE)
    _, twice = MogiSource().extract_payload(render_fixture(once))
    assert twice == once
    record: Any = {
        "source": "mogi", "listing_key": "1", "url": "https://mogi.vn/a-id1",
        "fetched_at": "2026-11-30T00:00:00+00:00", "payload": once,
    }  # fmt: skip
    assert parse_mogi(record).image_urls == once["image_urls"]
    once["image_urls"] = []
    assert parse_mogi(record).image_urls == []
    del once["image_urls"]  # records stored before this change
    assert parse_mogi(record).image_urls == []


def _muaban_page(listing: dict[str, Any]) -> str:
    data = {"props": {"pageProps": {"classified": listing}}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


def test_muaban_keeps_listing_photos_and_never_avatars() -> None:
    listing = {
        "id": 1,
        "price": 5,
        "address": "Đà Nẵng",
        "images": [
            {"id": 1, "url": MUABAN, "thumb_url": "x", "source_path": "2026/a.jpg"},
            {"id": 2, "url": MUABAN},
            {"id": 3, "url": "https://cloud.muaban.net/avatars/seller.jpg"},
            {"id": 4, "url": "https://cloud.muaban.net/images/thumb-md/2026/b.jpg"},
        ],
        "avatar": "https://cloud.muaban.net/images/avatar/me.jpg",
        "avatar_url": "https://cloud.muaban.net/images/avatar/me2.jpg",
        "user": {"avatar": "https://cloud.muaban.net/images/avatar/me3.jpg", "name": "A"},
        "contact_name": "Nguyen Van A",
        "phone_enc": "abc",
    }
    _, payload = MuabanSource().extract_payload(_muaban_page(listing))
    assert payload["image_urls"] == [MUABAN, "https://cloud.muaban.net/images/thumb-md/2026/b.jpg"]
    assert "images" not in payload["listing"]
    text = json.dumps(payload)
    assert "me.jpg" not in text and "me2.jpg" not in text and "seller.jpg" not in text
    assert "Nguyen Van A" not in text and "phone_enc" not in text


def test_muaban_falls_back_to_covers_and_parser_emits_urls() -> None:
    listing = {"id": 1, "price": 5, "address": "Đà Nẵng", "covers": [MUABAN]}
    _, payload = MuabanSource().extract_payload(_muaban_page(listing))
    assert payload["image_urls"] == [MUABAN]
    record: Any = {
        "source": "muaban", "listing_key": "1", "url": "https://muaban.net/x-id1",
        "fetched_at": "2026-11-30T00:00:00+00:00", "payload": payload,
    }  # fmt: skip
    assert parse_muaban(record).image_urls == [MUABAN]
    _, none = MuabanSource().extract_payload(_muaban_page({"id": 1, "price": 5, "address": "x"}))
    assert none["image_urls"] == []


def _obs(day: str, urls: list[str]) -> dict[str, Any]:
    return {
        "listing_id": "a:1", "observed_at": f"{day}T03:00:00+00:00", "price_vnd": 1e9,
        "area_m2": 50.0, "title": "t", "description": "d", "image_urls": urls,
    }  # fmt: skip


def test_image_url_change_is_not_a_new_version_and_current_carries_urls(tmp_path: Path) -> None:
    for day, urls in (("2026-11-29", [MOGI]), ("2026-11-30", [MOGI, MOGI_2])):
        write_jsonl_gz(
            tmp_path / "listing_observations" / f"dt={day}" / "part.jsonl.gz", [_obs(day, urls)]
        )
    report = build_versions(tmp_path)
    versions = read_versions(tmp_path)
    assert (report.versions, versions[0]["observations"]) == (1, 2)
    assert "image_urls" not in versions[0]
    current = list(read_jsonl_gz(build_current(tmp_path)))
    assert current[0]["image_urls"] == [MOGI, MOGI_2]  # the latest observation wins
