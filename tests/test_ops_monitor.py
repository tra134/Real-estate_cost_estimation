import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from dnprice.cli import main
from dnprice.jsonl import write_jsonl_gz
from dnprice.ops.monitor import (
    RETRAIN_FLAG,
    build_report,
    champion_info,
    daily_series,
    evaluate,
    interval_coverage,
    resolve_gate,
    write_report,
)


def _rows(n: int, err: float, ask: float = 100.0, bounds: tuple[float, float] | None = None):
    out: list[dict[str, Any]] = []
    for i in range(n):
        row: dict[str, Any] = {
            "listing_id": f"l{i}",
            "abs_pct_error": err,
            "ask_price_vnd": ask,
            "is_backlog": False,
        }
        if bounds:
            row["pred_low_vnd"], row["pred_high_vnd"] = bounds
        out.append(row)
    return out


def _score(root: Path, ds: str, rows: list[dict[str, Any]]) -> None:
    write_jsonl_gz(root / f"dt={ds}" / "part.jsonl.gz", rows)


def _registry(models: Path, version: str = "v1", **meta: float) -> None:
    (models / version).mkdir(parents=True)
    (models / "registry.json").write_text(json.dumps({"champion": version}))
    (models / version / "meta.json").write_text(json.dumps(meta))


def _report(tmp_path: Path, ds: str = "2026-12-10", **kw: Any) -> dict[str, Any]:
    return build_report(
        ds, tmp_path / "scores", tmp_path / "models", tmp_path / "logs", tmp_path / "bronze", **kw
    )


def test_fallback_gate_and_retrain_flag(tmp_path: Path) -> None:
    _score(tmp_path / "scores", "2026-12-10", _rows(30, 0.40))
    report = _report(tmp_path, max_mdape=0.30)
    assert report["gate"]["source"] == "fallback"
    assert report["retrain_requested"] is True
    assert report["live"]["rolling_7d"]["n"] == 30
    assert report["live"]["coverage_28d"]["coverage"] is None
    path = write_report(report, tmp_path / "monitor")
    assert path.name == "dt=2026-12-10.json"
    assert (tmp_path / "monitor" / RETRAIN_FLAG).is_file()


def test_registry_gate_is_15_percent_over_champion(tmp_path: Path) -> None:
    _registry(tmp_path / "models", mdape=0.20)
    gate = resolve_gate(tmp_path / "models", 0.99)
    assert gate.source == "registry" and gate.champion == "v1"
    assert gate.mdape_limit == pytest.approx(0.23)
    _score(tmp_path / "scores", "2026-12-10", _rows(30, 0.22))
    assert not _report(tmp_path)["retrain_requested"]
    _score(tmp_path / "scores", "2026-12-10", _rows(30, 0.25))
    assert _report(tmp_path)["retrain_requested"]


def test_too_few_rows_is_info_only(tmp_path: Path) -> None:
    _score(tmp_path / "scores", "2026-12-10", _rows(3, 0.90))
    report = _report(tmp_path)
    assert [a["rule"] for a in report["alerts"]] == ["insufficient_data"]
    assert not report["retrain_requested"]
    assert not (write_report(report, tmp_path / "m").parent / RETRAIN_FLAG).exists()


def test_coverage_alert_and_window(tmp_path: Path) -> None:
    scores = tmp_path / "scores"
    rows = _rows(15, 0.1, bounds=(90, 110)) + _rows(15, 0.1, bounds=(1, 2))
    _score(scores, "2026-12-10", rows)
    _score(scores, "2026-10-01", _rows(50, 0.1, bounds=(90, 110)))  # outside 28 days
    cov = interval_coverage(scores, __import__("datetime").date(2026, 12, 10))
    assert cov["n"] == 30 and cov["coverage"] == 0.5
    report = _report(tmp_path)
    assert "coverage_out_of_range" in [a["rule"] for a in report["alerts"]]
    assert not report["retrain_requested"]


def test_daily_series_rolls_over_seven_days(tmp_path: Path) -> None:
    scores = tmp_path / "scores"
    _score(scores, "2026-12-08", _rows(10, 0.10))
    _score(scores, "2026-12-10", _rows(10, 0.30))
    series = daily_series(scores, 3)
    assert [d["ds"] for d in series] == ["2026-12-08", "2026-12-09", "2026-12-10"]
    assert series[1]["daily"] is None
    assert series[2]["daily"]["mdape"] == pytest.approx(0.30)
    assert series[2]["rolling"]["n"] == 20
    assert series[2]["rolling"]["mdape"] == pytest.approx(0.20)


def test_champion_info_missing_or_broken(tmp_path: Path) -> None:
    assert champion_info(tmp_path) is None
    (tmp_path / "registry.json").write_text("not json")
    assert champion_info(tmp_path) is None


def test_cli_strict_exit_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _score(tmp_path / "scores", "2026-12-10", _rows(30, 0.40))
    args = [
        "monitor",
        "--ds=2026-12-10",
        f"--scores={tmp_path / 'scores'}",
        f"--models={tmp_path / 'models'}",
        f"--out={tmp_path / 'out'}",
        f"--logs={tmp_path / 'logs'}",
        f"--bronze={tmp_path / 'bronze'}",
    ]
    assert main(args) == 0
    assert "RETRAIN REQUESTED" in capsys.readouterr().out
    assert (tmp_path / "out" / "dt=2026-12-10.json").is_file()
    assert main([*args, "--strict"]) == 1


def test_coverage_uses_each_rows_level(tmp_path: Path) -> None:
    scores = tmp_path / "scores"
    rows = _rows(10, 0.1, bounds=(90.0, 110.0))  # old rows: no level, all inside
    for i, row in enumerate(rows):
        row["interval_level"] = 0.8
        if i < 2:
            row["ask_price_vnd"] = 500.0  # 8 of 10 inside = 80%
    _score(scores, "2026-12-10", rows)
    cov = interval_coverage(scores, date(2026, 12, 10))
    assert cov["coverage"] == 0.8 and cov["level"] == 0.8
    gate = resolve_gate(tmp_path / "m", 0.3)

    def rules(c: dict[str, Any]) -> list[str]:
        return [a["rule"] for a in evaluate(None, c, gate, 5)]

    assert "coverage_out_of_range" not in rules(cov)  # on target for 0.8
    assert "coverage_out_of_range" in rules({**cov, "level": 0.9})  # same 80% misses 90%


def test_coverage_old_rows_default_to_90(tmp_path: Path) -> None:
    _score(tmp_path / "scores", "2026-12-10", _rows(10, 0.1, bounds=(90.0, 110.0)))
    cov = interval_coverage(tmp_path / "scores", date(2026, 12, 10))
    assert cov["level"] == 0.9 and cov["coverage"] == 1.0
