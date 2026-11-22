from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from dnprice.api.app import create_app  # noqa: E402
from dnprice.jsonl import write_jsonl_gz  # noqa: E402


def _row(lid: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "listing_id": lid,
        "source": "mogi",
        "source_url": f"https://example.test/{lid}",
        "title": "Nha pho",
        "description": "synthetic",
        "property_type": "house",
        "price_vnd": 5e9,
        "area_m2": 100.0,
        "ward_new": "Hải Châu",
        "first_seen_at": "2026-05-04T00:00:00+00:00",
        "last_seen_at": "2026-05-05T00:00:00+00:00",
    }
    return {**base, **kw}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    rows = [
        _row("a", price_vnd=4e9),
        _row("b", price_vnd=6e9),
        _row("c", price_vnd=8e9, first_seen_at="2026-05-12T00:00:00+00:00"),
        _row("d", property_type="land", ward_new="Sơn Trà", price_vnd=3e9),
        _row("e", ward_new=None, ward_old="Hòa Khánh", district_old="Liên Chiểu"),
        _row("dup", price_vnd=6e9),  # same cluster as b
    ]
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", rows)
    clusters = {r["listing_id"]: r["listing_id"] for r in rows}
    clusters["dup"] = "b"
    write_jsonl_gz(
        silver / "property_clusters" / "part.jsonl.gz",
        [{"listing_id": k, "cluster_id": v} for k, v in clusters.items()],
    )
    return TestClient(create_app(silver))


def test_healthz(client: TestClient) -> None:
    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["listings"] == 5  # six rows, one duplicate pair
    assert body["silver"].endswith("silver")
    assert body["loaded_at"]


def test_wards_are_sorted_new_names(client: TestClient) -> None:
    wards = client.get("/wards").json()
    assert wards == sorted(wards)
    assert "Hải Châu" in wards and "Sơn Trà" in wards
    assert not any(w.startswith("old:") for w in wards)


def test_market_wards_shape_and_numbers(client: TestClient) -> None:
    rows = {(r["ward_new"], r["property_type"]): r for r in client.get("/market/wards").json()}
    hc = rows[("Hải Châu", "house")]
    assert set(hc) == {
        "ward_new",
        "property_type",
        "listings",
        "median_price_per_m2_vnd",
        "change_28d",
    }
    assert hc["listings"] == 3
    assert hc["median_price_per_m2_vnd"] == 6e9 / 100
    assert hc["change_28d"] is None
    assert rows[("Sơn Trà", "land")]["listings"] == 1


def test_market_trends_weekly(client: TestClient) -> None:
    points = client.get("/market/trends").json()
    house = [p for p in points if p["property_type"] == "house"]
    assert [(p["date"], p["listings"]) for p in house] == [("2026-05-04", 2), ("2026-05-11", 1)]


def test_cors_allows_vite_dev_origin(client: TestClient) -> None:
    origin = "http://localhost:5173"
    resp = client.get("/healthz", headers={"Origin": origin})
    assert resp.headers["access-control-allow-origin"] == origin
    other = client.get("/healthz", headers={"Origin": "http://evil.test"})
    assert "access-control-allow-origin" not in other.headers


def test_cors_extra_origin_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_CORS_ORIGINS", "https://app.example.test, https://b.test")
    app_client = TestClient(create_app(tmp_path / "empty"))
    resp = app_client.get("/healthz", headers={"Origin": "https://app.example.test"})
    assert resp.headers["access-control-allow-origin"] == "https://app.example.test"
    assert resp.json()["listings"] == 0


def test_predict_validation_returns_422(client: TestClient) -> None:
    resp = client.post("/predict", json={"property_type": "castle", "ward_new": "x", "area_m2": 5})
    assert resp.status_code == 422


def test_chat_validation_returns_422(client: TestClient) -> None:
    assert client.post("/chat", json={"messages": []}).status_code == 422
    long = {"role": "user", "content": "x" * 2001}
    assert client.post("/chat", json={"messages": [long]}).status_code == 422
