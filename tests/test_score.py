import json
from pathlib import Path
from typing import Any

import pytest

from dnprice.cli import main
from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.lifecycle.backtest import (
    backtest_report,
    format_report,
    metrics_from_errors,
)
from dnprice.lifecycle.score import MODEL_ID, score_day

PPM = 50e6  # price per m2 of the normal pool
AREA = 100.0


def _row(lid: str, day: str, ppm: float = PPM, **kw: Any) -> dict[str, Any]:
    at = f"{day}T03:00:00+00:00"
    base: dict[str, Any] = {
        "listing_id": lid,
        "source": "mogi",
        "property_type": "house",
        "ward_new": "Hai Chau",
        "price_vnd": ppm * AREA,
        "area_m2": AREA,
        "first_seen_at": at,
        "observed_at": at,
    }
    return {**base, **kw}


def _silver(
    tmp_path: Path,
    rows: list[dict[str, Any]],
    clusters: dict[str, str] | None = None,
    versions: list[dict[str, Any]] | None = None,
    first_obs: str = "2026-05-01",
) -> Path:
    silver = tmp_path / "silver"
    write_jsonl_gz(silver / "listings_current" / "part.jsonl.gz", rows)
    # an (otherwise empty) observation partition marks the first crawl date
    write_jsonl_gz(silver / "listing_observations" / f"dt={first_obs}" / "part.jsonl.gz", [])
    if clusters is not None:
        write_jsonl_gz(
            silver / "property_clusters" / "part.jsonl.gz",
            [{"listing_id": k, "cluster_id": v} for k, v in sorted(clusters.items())],
        )
    if versions is not None:
        write_jsonl_gz(silver / "listing_versions" / "part.jsonl.gz", versions)
    return silver


def _pool(n: int = 5, day: str = "2026-05-01", ppm: float = PPM, prefix: str = "p") -> list[Any]:
    return [_row(f"{prefix}{i}", day, ppm) for i in range(n)]


def _scores(out: Path, ds: str) -> list[dict[str, Any]]:
    return list(read_jsonl_gz(out / f"dt={ds}" / "part.jsonl.gz"))


def test_prediction_and_score_fields(tmp_path: Path) -> None:
    rows = [*_pool(), _row("t", "2026-05-03", ppm=60e6)]
    silver = _silver(tmp_path, rows)
    report = score_day(silver, tmp_path / "scores", "2026-05-03")
    (r,) = _scores(tmp_path / "scores", "2026-05-03")
    assert report.scored == 1 and report.pool_size == 5
    assert r["model_id"] == MODEL_ID and r["model_version"]
    assert r["pred_price_vnd"] == PPM * AREA
    assert r["ask_price_vnd"] == 60e6 * AREA
    assert r["abs_pct_error"] == pytest.approx(1 / 6)
    assert r["deal_score"] == pytest.approx((PPM - 60e6) / PPM)
    assert r["comparable_level"] == "ward_type" and r["comparable_count"] == 5
    assert r["is_backlog"] is False


def test_no_leakage_of_cluster_own_price_or_future(tmp_path: Path) -> None:
    twins = [_row(f"twin{i}", "2026-05-01", ppm=500e6) for i in range(6)]
    future = [_row(f"f{i}", "2026-05-04", ppm=900e6) for i in range(10)]
    target = _row("t", "2026-05-03", ppm=70e6)
    clusters = {**{f"twin{i}": "C" for i in range(6)}, "t": "C"}

    def run(ask_ppm: float, name: str) -> dict[str, Any]:
        rows = [*_pool(), *twins, *future, {**target, "price_vnd": ask_ppm * AREA}]
        silver = _silver(tmp_path / name, rows, clusters)
        score_day(silver, tmp_path / name / "scores", "2026-05-03")
        (r,) = _scores(tmp_path / name / "scores", "2026-05-03")
        return r

    a, b = run(70e6, "a"), run(300e6, "b")
    # cluster twins (500M/m2) and future listings (900M/m2) are not in the fit; 5 clean rows are
    assert a["pred_price_vnd"] == PPM * AREA == b["pred_price_vnd"]
    assert a["comparable_count"] == 5
    assert a["ask_price_vnd"] != b["ask_price_vnd"]  # the ask only changes the error


def test_pool_uses_price_as_of_ds_from_versions(tmp_path: Path) -> None:
    pool = _pool()
    # p0 is re-priced to 10x on the 4th: on the 3rd it must still count at its old price
    versions = [
        {"listing_id": "p0", "version": 1, "valid_from": "2026-05-01T03:00:00+00:00",
         "price_vnd": PPM * AREA, "area_m2": AREA},
        {"listing_id": "p0", "version": 2, "valid_from": "2026-05-04T03:00:00+00:00",
         "price_vnd": 10 * PPM * AREA, "area_m2": AREA},
    ]  # fmt: skip
    current = [{**pool[0], "price_vnd": 10 * PPM * AREA}, *pool[1:], _row("t", "2026-05-03")]
    silver = _silver(tmp_path, current, versions=versions)
    score_day(silver, tmp_path / "scores", "2026-05-03")
    (r,) = _scores(tmp_path / "scores", "2026-05-03")
    assert r["pred_price_vnd"] == PPM * AREA


def test_idempotent_bytes(tmp_path: Path) -> None:
    rows = [*_pool(), _row("t1", "2026-05-03", 40e6), _row("t2", "2026-05-03", 80e6)]
    silver = _silver(tmp_path, rows, {"t1": "t1"})
    out = tmp_path / "scores"
    part = out / "dt=2026-05-03" / "part.jsonl.gz"
    score_day(silver, out, "2026-05-03")
    first = part.read_bytes()
    manifest = json.loads((out / "_manifests" / "dt=2026-05-03.json").read_text())
    score_day(silver, out, "2026-05-03")
    assert part.read_bytes() == first
    assert manifest["rows"]["scored"] == 2 and manifest["rows"]["pool"] == 5
    assert manifest["inputs"]["listings_current"]
    assert manifest["output_sha256"]
    assert list(out.glob("dt=*")) == [out / "dt=2026-05-03"]


def test_backlog_flagged_not_live(tmp_path: Path) -> None:
    rows = [_row(f"b{i}", "2026-05-01") for i in range(6)] + [_row("n", "2026-05-02", 60e6)]
    silver = _silver(tmp_path, rows)
    out = tmp_path / "scores"
    first = score_day(silver, out, "2026-05-01")
    assert first.backlog == first.scored == 0  # nothing earlier to learn from: skipped
    assert first.skipped == {"no_training_data": 6}
    live = score_day(silver, out, "2026-05-02")
    assert live.live == 1 and live.backlog == 0
    # a first-crawl day that does have a pool (older listings) is flagged, not scored as live
    older = [_row(f"o{i}", "2026-04-20") for i in range(5)]
    silver2 = _silver(tmp_path / "two", [*older, *rows], first_obs="2026-05-01")
    rep = score_day(silver2, tmp_path / "two" / "scores", "2026-05-01")
    assert rep.backlog == 6 and rep.live == 0
    assert all(r["is_backlog"] for r in _scores(tmp_path / "two" / "scores", "2026-05-01"))
    assert all(r.daily is None for r in backtest_report(tmp_path / "two" / "scores", 3))


def test_invalid_targets_are_counted_not_scored(tmp_path: Path) -> None:
    rows = [*_pool(), _row("t", "2026-05-03", price_vnd=None)]
    silver = _silver(tmp_path, rows)
    report = score_day(silver, tmp_path / "scores", "2026-05-03")
    assert report.candidates == 1 and report.scored == 0 and report.skipped == {"no_price": 1}


def test_metrics_hand_computed() -> None:
    m = metrics_from_errors([0.10, 0.20, 0.0, 0.50])
    assert m is not None
    assert (m.n, m.ppe10, m.ppe20) == (4, 0.5, 0.75)
    assert m.mdape == pytest.approx(0.15)
    assert metrics_from_errors([]) is None


def test_metrics_match_numpy_versions() -> None:
    np = pytest.importorskip("numpy")
    from dnprice.ml import metrics

    y = np.array([100.0, 200.0, 400.0, 1000.0])
    p = np.array([110.0, 160.0, 400.0, 1500.0])
    m = metrics_from_errors(list(abs(p - y) / y))
    assert m is not None
    assert m.mdape == pytest.approx(metrics.mdape(y, p))
    assert m.ppe10 == pytest.approx(metrics.ppe10(y, p))
    assert m.ppe20 == pytest.approx(metrics.ppe20(y, p))


def _partition(root: Path, ds: str, errors: list[float], backlog: bool = False) -> None:
    rows = [{"abs_pct_error": e, "is_backlog": backlog} for e in errors]
    write_jsonl_gz(root / f"dt={ds}" / "part.jsonl.gz", rows)


def test_backtest_report_daily_and_rolling(tmp_path: Path) -> None:
    root = tmp_path / "scores"
    _partition(root, "2026-05-01", [0.1, 0.3, 0.5])
    _partition(root, "2026-05-02", [9.9], backlog=True)  # excluded
    _partition(root, "2026-05-03", [0.05])
    rows = backtest_report(root, 3)
    assert [r.ds for r in rows] == ["2026-05-01", "2026-05-02", "2026-05-03"]
    assert rows[0].daily is not None and rows[0].daily.mdape == 0.3
    assert rows[1].daily is None and rows[1].rolling is not None and rows[1].rolling.n == 3
    last = rows[2].rolling
    assert last is not None and last.n == 4 and last.mdape == pytest.approx(0.2)
    assert last.ppe10 == 0.5 and last.ppe20 == 0.5
    # a shorter window drops the oldest day from the rolling pool
    short = backtest_report(root, 2)
    assert short[-1].rolling is not None and short[-1].rolling.n == 1
    assert "2026-05-03" in format_report(rows, 3)
    assert backtest_report(tmp_path / "none", 3) == []


def test_cli_score_and_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    silver = _silver(tmp_path, [*_pool(), _row("t", "2026-05-03", 60e6)])
    out = tmp_path / "scores"
    assert main(["score", "--ds", "2026-05-03", "--silver", str(silver), "--out", str(out)]) == 0
    assert main(["backtest-report", "--days", "2", "--scores", str(out)]) == 0
    text = capsys.readouterr().out
    assert "scored=1" in text and "2026-05-03" in text
    assert main(["score", "--ds", "2026-05-03", "--silver", str(tmp_path / "x")]) == 1


def test_served_estimate_and_interval_fields(tmp_path: Path) -> None:
    rows = [*_pool(60), _row("t", "2026-05-03", ppm=60e6)]
    silver = _silver(tmp_path, rows)
    score_day(silver, tmp_path / "scores", "2026-05-03", models=tmp_path / "nomodels")
    (r,) = _scores(tmp_path / "scores", "2026-05-03")
    assert r["pred_price_vnd"] == PPM * AREA  # baseline field unchanged
    assert r["served_model_version"] == "comparables-knn-v1"
    assert r["interval_level"] == 0.8
    assert r["interval_low_vnd"] <= r["served_pred_price_vnd"] <= r["interval_high_vnd"]
    assert "challenger_pred_price_vnd" not in r


class _FakeModel:
    def __init__(self, version: str, price: float) -> None:
        self.version, self.level, self.price = version, 0.9, price

    def predict(self, req: dict[str, Any]) -> tuple[float, float, float]:
        return self.price, self.price * 0.8, self.price * 1.2


def test_champion_and_shadow_challenger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dnprice.lifecycle import score as score_mod

    models = tmp_path / "models"
    models.mkdir()
    (models / "registry.json").write_text(
        json.dumps({"champion": "v1", "shadow": {"version": "v2", "started": "2026-05-01"}})
    )
    fakes = {"v1": _FakeModel("v1", 5e9), "v2": _FakeModel("v2", 6e9)}
    monkeypatch.setattr(score_mod, "load_champion", lambda root: fakes["v1"])
    monkeypatch.setattr(score_mod, "load_version", lambda root, v: fakes[v])
    silver = _silver(tmp_path, [*_pool(60), _row("t", "2026-05-03")])
    score_day(silver, tmp_path / "scores", "2026-05-03", models=models)
    (r,) = _scores(tmp_path / "scores", "2026-05-03")
    assert r["served_model_version"] == "v1" and r["served_pred_price_vnd"] == 5e9
    assert r["interval_level"] == 0.9 and r["interval_low_vnd"] == 4e9
    assert r["challenger_pred_price_vnd"] == 6e9 and r["challenger_version"] == "v2"


def test_missing_champion_package_falls_back(tmp_path: Path) -> None:
    models = tmp_path / "models"
    models.mkdir()
    (models / "registry.json").write_text(json.dumps({"champion": "v1"}))  # no files: not loadable
    silver = _silver(tmp_path, [*_pool(60), _row("t", "2026-05-03")])
    score_day(silver, tmp_path / "scores", "2026-05-03", models=models)
    (r,) = _scores(tmp_path / "scores", "2026-05-03")
    assert r["served_model_version"] == "comparables-knn-v1"
