from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from dnprice.api.app import create_app  # noqa: E402
from dnprice.jsonl import write_jsonl_gz  # noqa: E402
from dnprice.ops.monitor import build_report, write_report  # noqa: E402


def _score(root: Path, ds: str, n: int, err: float) -> None:
    rows = [
        {"listing_id": f"{ds}-{i}", "abs_pct_error": err, "ask_price_vnd": 1.0, "is_backlog": False}
        for i in range(n)
    ]
    write_jsonl_gz(root / f"dt={ds}" / "part.jsonl.gz", rows)


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    silver = tmp_path / "silver"
    write_jsonl_gz(
        silver / "listings_current" / "part.jsonl.gz",
        [{"listing_id": "a", "property_type": "house", "price_vnd": 5e9, "area_m2": 50.0}],
    )
    (silver / "_manifests").mkdir()
    (silver / "_manifests" / "dt=2026-12-09.json").write_text("{}")
    for name in ("SCORES", "MONITOR", "LOGS", "BRONZE"):
        monkeypatch.setenv(f"DNPRICE_{name}", str(tmp_path / name.lower()))
    monkeypatch.setenv("DNPRICE_MODELS_DIR", str(tmp_path / "models"))
    return TestClient(create_app(silver))


def test_empty_dirs_give_a_valid_summary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = _client(tmp_path, monkeypatch).get("/ops/summary").json()
    assert body["live_error"] == []
    assert body["monitor"] is None and body["champion"] is None
    assert len(body["crawl"]["days"]) == 7
    assert body["silver"]["rows"] == {
        "listings_current": 1,
        "listing_versions": None,
        "property_clusters": None,
    }
    assert body["silver"]["last_build_ds"] == "2026-12-09"


def test_summary_with_scores_monitor_and_champion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _score(tmp_path / "scores", "2026-12-09", 25, 0.4)
    _score(tmp_path / "scores", "2026-12-10", 25, 0.2)
    models = tmp_path / "models"
    (models / "v7").mkdir(parents=True)
    (models / "registry.json").write_text('{"champion": "v7"}')
    (models / "v7" / "meta.json").write_text('{"mdape": 0.18, "coverage90": 0.9}')
    report = build_report(
        "2026-12-10", tmp_path / "scores", models, tmp_path / "logs", tmp_path / "bronze"
    )
    write_report(report, tmp_path / "monitor")
    body: dict[str, Any] = _client(tmp_path, monkeypatch).get("/ops/summary").json()
    assert body["champion"] == {"version": "v7", "mdape": 0.18, "ppe20": None, "coverage90": 0.9}
    last = body["live_error"][-1]
    assert last["ds"] == "2026-12-10"
    assert last["daily"]["mdape"] == pytest.approx(0.2)
    assert last["rolling"]["n"] == 50
    assert body["monitor"]["ds"] == "2026-12-10"
    assert body["monitor"]["retrain_requested"] is True  # 0.30 rolling > 0.18 * 1.15


def test_public_build_has_no_ops_summary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DNPRICE_PUBLIC", "1")
    assert _client(tmp_path, monkeypatch).get("/ops/summary").status_code == 404
