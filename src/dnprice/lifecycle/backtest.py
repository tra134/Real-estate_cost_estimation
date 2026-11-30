"""Backtest report (plan 7.2): daily and rolling MdAPE, PPE10 and PPE20 from score partitions.

Standard library only (the numpy metrics in `ml/metrics.py` are Colab-side). Backlog rows (the
left-censored first crawl) are excluded. "Rolling" pools every live row in the trailing window
rather than averaging daily numbers, so a day with 3 listings does not weigh as much as one
with 300.
"""

import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from dnprice.jsonl import read_jsonl_gz


@dataclass(frozen=True)
class Metrics:
    n: int
    mdape: float
    ppe10: float
    ppe20: float


@dataclass(frozen=True)
class DayReport:
    ds: str
    daily: Metrics | None  # None: no live rows that day
    rolling: Metrics | None


def metrics_from_errors(errors: list[float]) -> Metrics | None:
    """Metrics from absolute percentage errors (fractions). None for an empty list."""
    if not errors:
        return None
    n = len(errors)
    return Metrics(
        n=n,
        mdape=statistics.median(errors),
        ppe10=sum(e <= 0.10 + 1e-12 for e in errors) / n,
        ppe20=sum(e <= 0.20 + 1e-12 for e in errors) / n,
    )


def load_live_errors(scores_root: Path) -> dict[str, list[float]]:
    """ds -> abs pct errors of the live (non-backlog) rows, for every score partition."""
    out: dict[str, list[float]] = {}
    for part in sorted(scores_root.glob("dt=*/part.jsonl.gz")):
        ds = part.parent.name.removeprefix("dt=")
        out[ds] = [float(r["abs_pct_error"]) for r in read_jsonl_gz(part) if not r["is_backlog"]]
    return out


def backtest_report(scores_root: Path, days: int, end: str | None = None) -> list[DayReport]:
    """One row per calendar day in the `days` days ending at `end` (default: latest partition).
    Days without a partition are reported with no metrics."""
    errors = load_live_errors(scores_root)
    if not errors:
        return []
    last = date.fromisoformat(end or max(errors))
    out: list[DayReport] = []
    for offset in range(days - 1, -1, -1):
        day = last - timedelta(days=offset)
        window: list[float] = []
        for back in range(days):
            window.extend(errors.get((day - timedelta(days=back)).isoformat(), []))
        out.append(
            DayReport(
                day.isoformat(),
                metrics_from_errors(errors.get(day.isoformat(), [])),
                metrics_from_errors(window),
            )
        )
    return out


def format_report(rows: list[DayReport], days: int) -> str:
    def cells(m: Metrics | None) -> str:
        if m is None:
            return f"{'-':>5} {'-':>7} {'-':>7} {'-':>7}"
        return f"{m.n:5d} {m.mdape:7.1%} {m.ppe10:7.1%} {m.ppe20:7.1%}"

    lines = [
        f"live backtest, live rows only (backlog excluded); rolling = trailing {days} days",
        f"{'ds':10}  {'n':>5} {'MdAPE':>7} {'PPE10':>7} {'PPE20':>7}   "
        f"| {'n':>5} {'MdAPE':>7} {'PPE10':>7} {'PPE20':>7}  (rolling)",
    ]
    for r in rows:
        lines.append(f"{r.ds:10}  {cells(r.daily)}   | {cells(r.rolling)}")
    return "\n".join(lines)
