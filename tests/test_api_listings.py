from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from dnprice.api.app import create_app  # noqa: E402
from dnprice.jsonl import write_jsonl_gz  # noqa: E402

PRIVATE = {"description", "phone", "contact", "contact_name", "seller_phone", "listing_key"}


def _row(lid: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "listing_id": lid,
        "source": "mogi",
        "source_url": f"https://example.test/{lid}",
        "title": f"Tin {lid}",
        "description": "secret text, call 0900000000",
        "phone": "0900000000",
        "property_type": "house",
        "price_vnd": 5e9,
        "area_m2": 100.0,
        "street": "Hoàng Diệu",
        "ward_new": "Hải Châu",
        "bedrooms": 3.0,
        "floors": 2.0,
        "first_seen_at": "2026-05-04T00:00:00+00:00",
        "last_seen_at": "2026-05-05T00:00:00+00:00",
    }
    return {**base, **kw}


def _client(tmp_path: Path, rows: list[dict[str, Any]], dup: dict[str, str]) -> TestClient:
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", rows)
    clusters = {r["listing_id"]: dup.get(r["listing_id"], r["listing_id"]) for r in rows}
    write_jsonl_gz(
        silver / "property_clusters" / "part.jsonl.gz",
        [{"listing_id": k, "cluster_id": v} for k, v in clusters.items()],
    )
    return TestClient(create_app(silver))


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    rows = [
        _row("a", price_vnd=4e9, first_seen_at="2026-05-01T00:00:00+00:00"),
        _row("b", price_vnd=6e9, first_seen_at="2026-05-03T00:00:00+00:00"),
        _row("c", price_vnd=8e9, first_seen_at="2026-05-12T00:00:00+00:00"),
        _row("d", property_type="land", ward_new="Sơn Trà", price_vnd=3e9, street=None),
        _row("n", price_vnd=None, area_m2=None, bedrooms=None, floors=None, street=None),
        # Same cluster as b but seen later: it is the card shown.
        _row(
            "dup",
            price_vnd=6.5e9,
            first_seen_at="2026-05-06T00:00:00+00:00",
            last_seen_at="2026-05-09T00:00:00+00:00",
        ),  # fmt: skip
    ]
    return _client(tmp_path, rows, {"dup": "b"})


def _ids(body: dict[str, Any]) -> list[str]:
    return [i["listing_id"] for i in body["items"]]


def test_default_is_newest_first_with_total(client: TestClient) -> None:
    body = client.get("/listings").json()
    assert body["total"] == 5  # six rows, one duplicate pair
    assert _ids(body)[:2] == ["c", "dup"]
    dates = [i["first_seen_at"] for i in body["items"]]
    assert dates == sorted(dates, reverse=True)


def test_cluster_keeps_most_recently_seen_member(client: TestClient) -> None:
    ids = _ids(client.get("/listings").json())
    assert "dup" in ids and "b" not in ids


def test_filters(client: TestClient) -> None:
    land = client.get("/listings", params={"property_type": "land"}).json()
    assert _ids(land) == ["d"]
    st = client.get("/listings", params={"ward": "son tra"}).json()  # no accents, lowercase
    assert _ids(st) == ["d"] and st["items"][0]["ward_new"] == "Sơn Trà"
    rng = client.get("/listings", params={"min_price_vnd": 4e9, "max_price_vnd": 7e9}).json()
    assert sorted(_ids(rng)) == ["a", "dup"]  # unpriced card excluded by a price filter


def test_sorts_put_unpriced_last(client: TestClient) -> None:
    asc = _ids(client.get("/listings", params={"sort": "price_asc"}).json())
    assert asc == ["d", "a", "dup", "c", "n"]
    desc = _ids(client.get("/listings", params={"sort": "price_desc"}).json())
    assert desc == ["c", "dup", "a", "d", "n"]


def test_paging(client: TestClient) -> None:
    p1 = client.get("/listings", params={"sort": "price_asc", "limit": 2}).json()
    p2 = client.get("/listings", params={"sort": "price_asc", "limit": 2, "offset": 2}).json()
    assert p1["total"] == p2["total"] == 5
    assert _ids(p1) + _ids(p2) == ["d", "a", "dup", "c"]
    assert client.get("/listings", params={"offset": 99}).json() == {"total": 5, "items": []}


def test_limit_bounds(client: TestClient) -> None:
    assert client.get("/listings", params={"limit": 49}).status_code == 422
    assert client.get("/listings", params={"limit": 0}).status_code == 422
    assert client.get("/listings", params={"offset": -1}).status_code == 422
    assert client.get("/listings", params={"sort": "random"}).status_code == 422
    assert client.get("/listings", params={"property_type": "castle"}).status_code == 422


def test_unknown_ward_is_422_in_vietnamese(client: TestClient) -> None:
    r = client.get("/listings", params={"ward": "Atlantis"})
    assert r.status_code == 422
    assert r.json()["detail"] == "Không tìm thấy phường: Atlantis"


def test_card_fields_and_null_images(client: TestClient) -> None:
    items = {i["listing_id"]: i for i in client.get("/listings").json()["items"]}
    a = items["a"]
    assert a["address"] == "Hoàng Diệu, Hải Châu, Đà Nẵng"
    assert a["price_per_m2_vnd"] == pytest.approx(4e7)
    assert a["bedrooms"] == 3 and a["floors"] == 2
    assert a["image_url"] is None and a["image_urls"] == []
    assert items["d"]["address"] == "Sơn Trà, Đà Nẵng"  # no street
    n = items["n"]
    assert n["price_vnd"] is None and n["area_m2"] is None and n["price_per_m2_vnd"] is None
    assert n["bedrooms"] is None and n["floors"] is None


def test_images_come_from_silver_when_present(tmp_path: Path) -> None:
    urls = ["https://img.test/1.jpg", "https://img.test/2.jpg"]
    c = _client(tmp_path, [_row("x", image_urls=[*urls, "javascript:alert(1)", ""])], {})
    item = c.get("/listings").json()["items"][0]
    assert item["image_url"] == urls[0]
    assert item["image_urls"] == urls


def test_unmapped_ward_is_null_and_other_type(tmp_path: Path) -> None:
    rows = [_row("o", ward_new=None, ward_old="Hòa Khánh", district_old="Liên Chiểu",
                 property_type="weird")]  # fmt: skip
    item = _client(tmp_path, rows, {}).get("/listings").json()["items"][0]
    assert item["property_type"] == "other"
    assert item["ward_new"] is None or not item["ward_new"].startswith("old:")


def test_no_private_fields(client: TestClient) -> None:
    body = client.get("/listings").json()
    for item in body["items"]:
        assert not PRIVATE & set(item)
    assert "0900000000" not in client.get("/listings").text
    assert "secret text" not in client.get("/listings").text


def test_missing_silver_gives_empty_list(tmp_path: Path) -> None:
    c = TestClient(create_app(tmp_path / "nothing"))
    assert c.get("/listings").json() == {"total": 0, "items": []}


def test_default_rate_limit_applies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_DEFAULT", "2")
    c = _client(tmp_path, [_row("x")], {})
    assert [c.get("/listings").status_code for _ in range(3)] == [200, 200, 429]
