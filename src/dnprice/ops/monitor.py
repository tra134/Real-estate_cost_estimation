"""Live monitoring (plan 7.3): rolling error and interval coverage from the live backtest,
checked against the champion model's gate values, plus crawl health.

Standard library only. Reads what `dn score` writes (`data/scores/dt=<ds>/part.jsonl.gz`) and,
optionally, the model registry (`data/models/registry.json` -> `champion` -> `<version>/meta.json`
keys `mdape`, `ppe20`, `coverage90`). Without a registry the MdAPE alert limit is the
`max_mdape` setting.

Score rows may carry interval bounds (`pred_low_vnd` / `pred_high_vnd`, or `interval_low_vnd` /
`interval_high_vnd`; `dn score` writes the latter for the served estimator, with the row's
`interval_level`). Coverage is judged per row against its own level: the target band is the
level +/- 3 points (a row without `interval_level` counts as 0.9). Rows with no bounds are
ignored; with none at all coverage is reported as unavailable.
"""

import json
import os
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz
from dnprice.lifecycle.backtest import Metrics, load_live_errors, metrics_from_errors
from dnprice.ops.health import HealthReport, check_health

DEFAULT_MONITOR = Path("data/monitor")
DEFAULT_MODELS = Path("data/models")
RETRAIN_FLAG = "retrain_requested"

ROLLING_DAYS = 7
COVERAGE_DAYS = 28
WORSE_THAN_GATE = 0.15  # plan 7.3: live error worse than the gate value by more than 15%
COVERAGE_TOLERANCE = 0.03
DEFAULT_LEVEL = 0.9
_BOUND_KEYS = (("pred_low_vnd", "pred_high_vnd"), ("interval_low_vnd", "interval_high_vnd"))


@dataclass(frozen=True)
class Gate:
    source: str  # "registry" or "fallback"
    mdape_limit: float  # alert when the 7-day MdAPE is above this
    champion: str | None = None
    mdape: float | None = None
    ppe20: float | None = None
    coverage90: float | None = None


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def champion_info(models_root: Path) -> dict[str, Any] | None:
    """The registry's champion: {"version", "meta"} or None when there is no usable registry."""
    registry = _read_json(models_root / "registry.json")
    if registry is None:
        return None
    champ = registry.get("champion")
    version = champ.get("version") if isinstance(champ, dict) else champ
    if not isinstance(version, str) or not version:
        return None
    meta = _read_json(models_root / version / "meta.json") or {}
    return {"version": version, "meta": meta}


def resolve_gate(models_root: Path, max_mdape: float) -> Gate:
    info = champion_info(models_root)
    if info is not None:
        meta = info["meta"]
        gate_mdape = _num(meta.get("mdape"))
        if gate_mdape is not None:
            return Gate(
                "registry",
                gate_mdape * (1 + WORSE_THAN_GATE),
                champion=info["version"],
                mdape=gate_mdape,
                ppe20=_num(meta.get("ppe20")),
                coverage90=_num(meta.get("coverage90")),
            )
    return Gate("fallback", max_mdape, champion=info["version"] if info else None)


def _window_days(end: date, days: int) -> set[str]:
    return {(end - timedelta(days=i)).isoformat() for i in range(days)}


def daily_series(scores_root: Path, days: int, end: str | None = None) -> list[dict[str, Any]]:
    """One row per calendar day: that day's live metrics and the trailing 7-day pooled metrics.
    `end` defaults to the latest score partition. Empty when there are no partitions."""
    errors = load_live_errors(scores_root)
    if not errors:
        return []
    last = date.fromisoformat(end or max(errors))
    out: list[dict[str, Any]] = []
    for offset in range(days - 1, -1, -1):
        day = last - timedelta(days=offset)
        window: list[float] = []
        for ds in _window_days(day, ROLLING_DAYS):
            window.extend(errors.get(ds, []))
        out.append(
            {
                "ds": day.isoformat(),
                "daily": _metrics_dict(metrics_from_errors(errors.get(day.isoformat(), []))),
                "rolling": _metrics_dict(metrics_from_errors(window)),
            }
        )
    return out


def _metrics_dict(m: Metrics | None) -> dict[str, Any] | None:
    if m is None:
        return None
    return {"n": m.n, "mdape": m.mdape, "ppe10": m.ppe10, "ppe20": m.ppe20}


def interval_coverage(scores_root: Path, end: date, days: int = COVERAGE_DAYS) -> dict[str, Any]:
    """Share of live rows whose asking price fell inside the predicted interval, over the
    trailing `days`. `{"n": 0, "coverage": None}` when no row carries bounds."""
    wanted = _window_days(end, days)
    inside = total = 0
    levels: list[float] = []
    for part in sorted(scores_root.glob("dt=*/part.jsonl.gz")):
        if part.parent.name.removeprefix("dt=") not in wanted:
            continue
        for row in read_jsonl_gz(part):
            if row.get("is_backlog"):
                continue
            for lo_key, hi_key in _BOUND_KEYS:
                lo, hi, ask = (
                    _num(row.get(lo_key)),
                    _num(row.get(hi_key)),
                    _num(row["ask_price_vnd"]),
                )
                if lo is not None and hi is not None and ask is not None:
                    total += 1
                    inside += lo <= ask <= hi
                    levels.append(_num(row.get("interval_level")) or DEFAULT_LEVEL)
                    break
    level = sum(levels) / len(levels) if levels else None
    return {"n": total, "coverage": inside / total if total else None, "level": level}


def health_to_dict(report: HealthReport) -> dict[str, Any]:
    return {
        "new_last_7": report.new_last_7,
        "warnings": report.warnings,
        "latest_problem": bool(report.latest and report.latest.problem),
        "days": [
            {
                "ds": d.ds,
                "state": d.state,
                "status": d.status,
                "new": d.new_total,
                "bronze_missing": d.bronze_missing,
                "sources": {
                    name: {"discovered": c.discovered, "new": c.new, "fetched": c.fetched}
                    for name, c in sorted(d.sources.items())
                },
            }
            for d in report.days
        ],
    }


def evaluate(
    rolling: dict[str, Any] | None,
    coverage: dict[str, Any],
    gate: Gate,
    min_n: int,
) -> list[dict[str, str]]:
    """Alert rules of plan 7.3. Each alert: {"rule", "severity", "message"}."""
    alerts: list[dict[str, str]] = []
    if rolling is None or rolling["n"] < min_n:
        n = 0 if rolling is None else rolling["n"]
        alerts.append(
            {
                "rule": "insufficient_data",
                "severity": "info",
                "message": f"Chỉ có {n} tin chấm điểm trong {ROLLING_DAYS} ngày (cần ít nhất "
                f"{min_n}); chưa đánh giá sai số.",
            }
        )
    else:
        if rolling["mdape"] > gate.mdape_limit:
            alerts.append(
                {
                    "rule": "mdape_over_gate",
                    "severity": "retrain",
                    "message": f"MdAPE {ROLLING_DAYS} ngày {rolling['mdape']:.1%} vượt ngưỡng "
                    f"{gate.mdape_limit:.1%}: cần huấn luyện lại.",
                }
            )
        if gate.ppe20 is not None and rolling["ppe20"] < gate.ppe20 * (1 - WORSE_THAN_GATE):
            alerts.append(
                {
                    "rule": "ppe20_under_gate",
                    "severity": "retrain",
                    "message": f"PPE20 {ROLLING_DAYS} ngày {rolling['ppe20']:.1%} thấp hơn "
                    f"ngưỡng {gate.ppe20 * (1 - WORSE_THAN_GATE):.1%}: cần huấn luyện lại.",
                }
            )
    cov = coverage["coverage"]
    level = coverage.get("level") or DEFAULT_LEVEL
    low, high = level - COVERAGE_TOLERANCE, level + COVERAGE_TOLERANCE
    if cov is not None and coverage["n"] >= min_n and not low <= cov <= high:
        alerts.append(
            {
                "rule": "coverage_out_of_range",
                "severity": "warning",
                "message": f"Độ phủ khoảng tin cậy {COVERAGE_DAYS} ngày {cov:.1%} nằm ngoài "
                f"{low:.0%}-{high:.0%}: cần hiệu chỉnh lại.",
            }
        )
    return alerts


def build_report(
    ds: str,
    scores_root: Path,
    models_root: Path,
    logs: Path,
    bronze: Path,
    max_mdape: float = 0.30,
    min_n: int = 20,
) -> dict[str, Any]:
    end = date.fromisoformat(ds)
    gate = resolve_gate(models_root, max_mdape)
    series = daily_series(scores_root, ROLLING_DAYS, ds)
    rolling = series[-1]["rolling"] if series else None
    coverage = interval_coverage(scores_root, end)
    alerts = evaluate(rolling, coverage, gate, min_n)
    health = check_health(logs, bronze, ROLLING_DAYS, today=end)
    return {
        "ds": ds,
        "gate": {
            "source": gate.source,
            "champion": gate.champion,
            "mdape": gate.mdape,
            "ppe20": gate.ppe20,
            "coverage90": gate.coverage90,
            "mdape_limit": gate.mdape_limit,
        },
        "live": {"rolling_7d": rolling, "coverage_28d": coverage, "min_n": min_n},
        "alerts": alerts,
        "retrain_requested": any(a["severity"] == "retrain" for a in alerts),
        "crawl": health_to_dict(health),
    }


def write_report(report: dict[str, Any], out_root: Path) -> Path:
    """Write `dt=<ds>.json`, and the retrain flag when the retrain rule fired."""
    out_root.mkdir(parents=True, exist_ok=True)
    path = out_root / f"dt={report['ds']}.json"
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False), "utf-8")
    os.replace(tmp, path)
    if report["retrain_requested"]:
        (out_root / RETRAIN_FLAG).write_text(report["ds"] + "\n", encoding="utf-8")
    return path


def format_report(report: dict[str, Any]) -> str:
    gate, live = report["gate"], report["live"]
    roll, cov = live["rolling_7d"], live["coverage_28d"]
    champ = gate["champion"] or "none"
    lines = [
        f"monitor {report['ds']}: champion={champ} gate={gate['source']} "
        f"MdAPE limit={gate['mdape_limit']:.1%}"
    ]
    if roll:
        lines.append(
            f"7-day live: n={roll['n']} MdAPE={roll['mdape']:.1%} PPE20={roll['ppe20']:.1%}"
        )
    else:
        lines.append("7-day live: no live scored listings")
    if cov["coverage"] is None:
        lines.append("28-day interval coverage: n/a (scores carry no interval bounds)")
    else:
        level = cov.get("level") or DEFAULT_LEVEL
        lines.append(
            f"28-day interval coverage: {cov['coverage']:.1%} of a {level:.0%} "
            f"interval (n={cov['n']})"
        )
    crawl = report["crawl"]
    states = " ".join(f"{d['ds'][5:]}={d['state']}" for d in crawl["days"])
    lines.append(f"crawl: {states}; new in 7 days: {crawl['new_last_7']}")
    lines.extend(f"WARNING: {w}" for w in crawl["warnings"])
    for a in report["alerts"]:
        lines.append(f"ALERT [{a['severity']}] {a['rule']}: {a['message']}")
    if not report["alerts"]:
        lines.append("no alerts")
    if report["retrain_requested"]:
        lines.append(f"RETRAIN REQUESTED: wrote {RETRAIN_FLAG}")
    return "\n".join(lines)


def latest_report(monitor_root: Path) -> dict[str, Any] | None:
    files = sorted(monitor_root.glob("dt=*.json"))
    return _read_json(files[-1]) if files else None
