import threading
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from dnprice.api.app import create_app, predict_cache_key, reload_silver  # noqa: E402
from dnprice.api.limits import LRUCache, TokenBucketLimiter, env_int  # noqa: E402
from dnprice.jsonl import write_jsonl_gz  # noqa: E402


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _write_silver(silver: Path, price: float = 5e9) -> None:
    row = {
        "listing_id": "a",
        "source": "mogi",
        "source_url": "https://example.test/a",
        "title": "Nha pho",
        "description": "synthetic",
        "property_type": "house",
        "price_vnd": price,
        "area_m2": 100.0,
        "ward_new": "Hải Châu",
        "first_seen_at": "2026-05-04T00:00:00+00:00",
        "last_seen_at": "2026-05-05T00:00:00+00:00",
    }
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", [row])
    write_jsonl_gz(
        silver / "property_clusters" / "part.jsonl.gz", [{"listing_id": "a", "cluster_id": "a"}]
    )


@pytest.fixture
def silver(tmp_path: Path) -> Path:
    path = tmp_path / "silver"
    _write_silver(path)
    return path


PREDICT = {"property_type": "house", "ward_new": "Hải Châu", "area_m2": 80}


# --- token bucket ---------------------------------------------------------------------------


def test_bucket_allows_burst_then_blocks_then_refills() -> None:
    clock = FakeClock()
    lim = TokenBucketLimiter(6, clock=clock)  # 1 token per 10 s
    assert [lim.acquire("ip") for _ in range(6)] == [0.0] * 6
    wait = lim.acquire("ip")
    assert wait == pytest.approx(10.0)
    clock.now += 10
    assert lim.acquire("ip") == 0.0
    assert lim.acquire("ip") > 0


def test_bucket_is_per_client_and_zero_disables() -> None:
    lim = TokenBucketLimiter(1, clock=FakeClock())
    assert lim.acquire("a") == 0.0
    assert lim.acquire("a") > 0
    assert lim.acquire("b") == 0.0
    off = TokenBucketLimiter(0)
    assert not off.enabled
    assert all(off.acquire("a") == 0.0 for _ in range(100))
    assert len(off) == 0


def test_idle_buckets_are_evicted() -> None:
    clock = FakeClock()
    lim = TokenBucketLimiter(60, sweep_every_s=30, clock=clock)  # full again after 60 s
    for i in range(50):
        lim.acquire(f"ip{i}")
    assert len(lim) == 50
    clock.now += 120
    lim.acquire("fresh")
    assert len(lim) == 1


def test_client_count_is_bounded() -> None:
    lim = TokenBucketLimiter(60, max_clients=5, clock=FakeClock())
    for i in range(100):
        lim.acquire(f"ip{i}")
    assert len(lim) == 5


def test_bucket_is_thread_safe() -> None:
    lim = TokenBucketLimiter(100, clock=FakeClock())  # clock frozen: no refill
    allowed: list[int] = []

    def worker() -> None:
        allowed.append(sum(lim.acquire("ip") == 0.0 for _ in range(50)))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(allowed) == 100


def test_env_int(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("X_TEST", "7")
    assert env_int("X_TEST", 3) == 7
    monkeypatch.setenv("X_TEST", "abc")
    assert env_int("X_TEST", 3) == 3
    monkeypatch.setenv("X_TEST", "-1")
    assert env_int("X_TEST", 3) == 3
    monkeypatch.setenv("X_TEST", "0")
    assert env_int("X_TEST", 3) == 0
    monkeypatch.delenv("X_TEST")
    assert env_int("X_TEST", 3) == 3


# --- middleware -----------------------------------------------------------------------------


def test_chat_limit_returns_429_with_retry_after(
    silver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_CHAT", "2")
    client = TestClient(create_app(silver))
    msg = {"messages": [{"role": "user", "content": "Giá nhà ở Hải Châu?"}]}
    assert client.post("/chat", json=msg).status_code == 200
    assert client.post("/chat", json=msg).status_code == 200
    resp = client.post("/chat", json=msg)
    assert resp.status_code == 429
    assert int(resp.headers["retry-after"]) >= 1
    assert "quá nhanh" in resp.json()["detail"]
    # The chat limit does not touch other endpoints.
    assert client.get("/wards").status_code == 200


def test_default_limit_and_healthz_exempt(silver: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_DEFAULT", "3")
    client = TestClient(create_app(silver))
    assert [client.get("/wards").status_code for _ in range(3)] == [200, 200, 200]
    assert client.get("/wards").status_code == 429
    assert client.get("/market/wards").status_code == 429
    for _ in range(20):
        assert client.get("/healthz").status_code == 200


def test_429_keeps_cors_headers(silver: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_DEFAULT", "1")
    client = TestClient(create_app(silver))
    origin = {"Origin": "http://localhost:5173"}
    client.get("/wards", headers=origin)
    resp = client.get("/wards", headers=origin)
    assert resp.status_code == 429
    assert resp.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_zero_disables_limits(silver: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_DEFAULT", "0")
    monkeypatch.setenv("DNPRICE_RATE_LIMIT_CHAT", "0")
    client = TestClient(create_app(silver))
    msg = {"messages": [{"role": "user", "content": "Giá nhà?"}]}
    assert all(client.get("/wards").status_code == 200 for _ in range(150))
    assert all(client.post("/chat", json=msg).status_code == 200 for _ in range(15))


# --- /predict cache -------------------------------------------------------------------------


def test_lru_cache_evicts_least_recently_used() -> None:
    cache = LRUCache(2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1  # a is now most recent
    cache.put("c", 3)
    assert cache.get("b") is None
    assert cache.get("a") == 1 and cache.get("c") == 3
    assert len(cache) == 2
    off = LRUCache(0)
    off.put("a", 1)
    assert off.get("a") is None


def test_predict_miss_then_hit_same_body(silver: Path) -> None:
    client = TestClient(create_app(silver))
    first = client.post("/predict", json=PREDICT)
    second = client.post("/predict", json=PREDICT)
    assert first.headers["x-cache"] == "miss"
    assert second.headers["x-cache"] == "hit"
    assert first.json() == second.json()


def test_predict_key_is_normalized(silver: Path) -> None:
    client = TestClient(create_app(silver))
    client.post("/predict", json=PREDICT)
    variant = {"area_m2": 80, "ward_new": "hai chau", "property_type": "house"}
    assert client.post("/predict", json=variant).headers["x-cache"] == "hit"
    other = {**PREDICT, "area_m2": 81}
    assert client.post("/predict", json=other).headers["x-cache"] == "miss"
    assert predict_cache_key({"a": 1, "b": 2}) == predict_cache_key({"b": 2, "a": 1})


def test_predict_cache_is_bounded(silver: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_PREDICT_CACHE_SIZE", "2")
    app = create_app(silver)
    client = TestClient(app)
    for area in (50, 60, 70):
        client.post("/predict", json={**PREDICT, "area_m2": area})
    assert len(app.state.dn.predict_cache) == 2
    assert client.post("/predict", json={**PREDICT, "area_m2": 50}).headers["x-cache"] == "miss"


def test_predict_cache_disabled_with_zero(silver: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_PREDICT_CACHE_SIZE", "0")
    client = TestClient(create_app(silver))
    client.post("/predict", json=PREDICT)
    assert client.post("/predict", json=PREDICT).headers["x-cache"] == "miss"


def test_cache_invalidated_when_silver_reloads(silver: Path) -> None:
    app = create_app(silver)
    client = TestClient(app)
    before = client.post("/predict", json=PREDICT).json()
    assert client.post("/predict", json=PREDICT).headers["x-cache"] == "hit"
    _write_silver(silver, price=9e9)
    reload_silver(app)
    resp = client.post("/predict", json=PREDICT)
    assert resp.headers["x-cache"] == "miss"
    assert resp.json()["price_vnd"] > before["price_vnd"]


# --- /predict errors ------------------------------------------------------------------------


def test_predict_unknown_ward_is_422_and_not_cached(silver: Path) -> None:
    app = create_app(silver)
    client = TestClient(app)
    bad = {**PREDICT, "ward_new": "Nowhere"}
    for _ in range(2):
        resp = client.post("/predict", json=bad)
        assert resp.status_code == 422
        assert "Không tìm thấy phường" in resp.json()["detail"]
        assert "x-cache" not in resp.headers
    assert len(app.state.dn.predict_cache) == 0


def test_predict_no_comparables_error_maps_to_404(
    silver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dnprice.api import predict as predict_mod

    def boom(*_a: object, **_k: object) -> dict[str, object]:
        raise predict_mod.NoComparablesError("none")

    monkeypatch.setattr(predict_mod, "predict", boom)
    app = create_app(silver)
    resp = TestClient(app).post("/predict", json=PREDICT)
    assert resp.status_code == 404
    assert "so sánh" in resp.json()["detail"]
    assert len(app.state.dn.predict_cache) == 0
