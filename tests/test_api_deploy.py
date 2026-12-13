"""Deploy settings: the web app on the same origin, public mode, hidden photos, proxy client IP."""

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from dnprice.api.app import create_app  # noqa: E402
from dnprice.jsonl import write_jsonl_gz  # noqa: E402


@pytest.fixture
def silver(tmp_path: Path) -> Path:
    row = {
        "listing_id": "a",
        "source": "mogi",
        "source_url": "https://example.test/a",
        "title": "Nha pho",
        "property_type": "house",
        "price_vnd": 5e9,
        "area_m2": 100.0,
        "ward_new": "Hải Châu",
        "image_urls": ["https://img.example.test/a.jpg"],
        "first_seen_at": "2026-05-04T00:00:00+00:00",
        "last_seen_at": "2026-05-05T00:00:00+00:00",
    }
    path = tmp_path / "silver"
    write_jsonl_gz(path / "listings_current" / "part.jsonl.gz", [row])
    write_jsonl_gz(
        path / "property_clusters" / "part.jsonl.gz", [{"listing_id": "a", "cluster_id": "a"}]
    )
    return path


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    return dist


def test_serves_web_dist_without_shadowing_api(
    silver: Path, web_dist: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DNPRICE_WEB_DIST", str(web_dist))
    client = TestClient(create_app(silver))
    index = client.get("/")
    assert index.status_code == 200
    assert "id=root" in index.text
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/wards").json() == ["Hải Châu"]
    assert client.get("/missing.js").status_code == 404


def test_no_web_dist_means_api_only(silver: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DNPRICE_WEB_DIST", raising=False)
    assert TestClient(create_app(silver)).get("/").status_code == 404


def test_public_mode_hides_api_docs(silver: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert TestClient(create_app(silver)).get("/openapi.json").status_code == 200
    monkeypatch.setenv("DNPRICE_PUBLIC", "1")
    client = TestClient(create_app(silver))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
    assert client.get("/wards").status_code == 200


def test_hide_images_strips_photo_urls(silver: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shown = TestClient(create_app(silver)).get("/listings").json()["items"][0]
    assert shown["image_urls"] == ["https://img.example.test/a.jpg"]
    monkeypatch.setenv("DNPRICE_HIDE_IMAGES", "1")
    client = TestClient(create_app(silver))
    card = client.get("/listings").json()["items"][0]
    detail = client.get("/listings/a").json()
    for row in (card, detail):
        assert row["image_url"] is None
        assert row["image_urls"] == []
    assert detail["source_url"] == "https://example.test/a"


def test_rate_limit_keys_on_proxy_client_ip_header(
    silver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_DEFAULT", "1")
    monkeypatch.setenv("DNPRICE_CLIENT_IP_HEADER", "Fly-Client-IP")
    client = TestClient(create_app(silver))
    one = {"Fly-Client-IP": "203.0.113.1"}
    assert client.get("/wards", headers=one).status_code == 200
    assert client.get("/wards", headers=one).status_code == 429
    # Another real client behind the same proxy has its own bucket.
    assert client.get("/wards", headers={"Fly-Client-IP": "203.0.113.2"}).status_code == 200
    # X-Forwarded-For is ignored, so it cannot be used to dodge the limit.
    forged = {**one, "X-Forwarded-For": "198.51.100.9"}
    assert client.get("/wards", headers=forged).status_code == 429


def test_without_header_setting_proxy_header_is_ignored(
    silver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_DEFAULT", "1")
    monkeypatch.delenv("DNPRICE_CLIENT_IP_HEADER", raising=False)
    client = TestClient(create_app(silver))
    assert client.get("/wards", headers={"Fly-Client-IP": "203.0.113.1"}).status_code == 200
    assert client.get("/wards", headers={"Fly-Client-IP": "203.0.113.2"}).status_code == 429
