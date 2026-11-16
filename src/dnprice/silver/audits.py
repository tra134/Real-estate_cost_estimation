"""Write-audit-publish audits for Silver (plan section 5.4), stdlib only.

Each audit returns an `AuditResult` that is stored in the manifest under the source's
`audits` list. Status is one of `ok`, `halt` (the source is not published), `warn` (recorded
only) or `skipped` (not enough history, or nothing to compare). History comes from earlier
`_manifests/dt=*.json` files, so the audits stay deterministic for a given day: only manifests
with a `ds` before the day being built are read.

The thresholds below are starting points. Recalibrate them after 30 days of real data.
Audits that need geocoding (scope polygon) and the PII scan are not here yet.
"""

import json
import math
import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dnprice.parse.common import PROPERTY_TYPES

# Starting points from plan 5.4; recalibrate after 30 days of data.
MIN_VOLUME_RATIO = 0.5  # records today / trailing median of records
VOLUME_WINDOW = 7
MAX_NULL_RISE = 0.10  # absolute rise in null rate (10 points) over the trailing mean
NULL_WINDOW = 7
MAX_PRICE_SHIFT = 0.25  # relative shift of median price/m2 vs trailing median
PRICE_WINDOW = 28
MIN_HISTORY = 3  # fewer prior data points than this -> audit skipped
REQUIRED_FIELDS = ("price_vnd", "area_m2", "property_type", "ward")

OK, HALT, WARN, SKIPPED = "ok", "halt", "warn", "skipped"


@dataclass
class AuditResult:
    name: str
    status: str
    value: float | None
    threshold: float | None
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "status": self.status,
            "value": self.value,
            "threshold": self.threshold,
        }
        if self.detail:
            out["detail"] = self.detail
        return out


def load_history(silver_root: Path, ds: str) -> list[dict[str, Any]]:
    """Manifests dated before `ds`, oldest first."""
    out: list[dict[str, Any]] = []
    for path in sorted((silver_root / "_manifests").glob("dt=*.json")):
        manifest: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if str(manifest.get("ds", "")) < ds:
            out.append(manifest)
    return out


def _entries(history: Sequence[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    return [m["sources"][source] for m in history if source in m.get("sources", {})]


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def row_problem(row: dict[str, Any]) -> str | None:
    """Hard validity rules for one row (stand-in for Pandera). None means valid."""
    if row.get("property_type") not in PROPERTY_TYPES:
        return f"property_type {row.get('property_type')!r} not allowed"
    for name in ("price_vnd", "area_m2"):
        value = row.get(name)
        if value is None:
            continue  # null is allowed here; the null-rate audit watches it
        if not _is_number(value):
            return f"{name} is not numeric: {value!r}"
        if value <= 0:
            return f"{name} must be positive: {value!r}"
    return None


def split_valid(
    rows: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (valid rows, quarantine rows)."""
    good: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []
    for row in rows:
        problem = row_problem(row)
        if problem is None:
            good.append(row)
        else:
            bad.append(
                {
                    "listing_id": row.get("listing_id"),
                    "source": row.get("source"),
                    "error": f"InvalidRow: {problem}",
                }
            )
    return good, bad


def null_rates(rows: Sequence[dict[str, Any]]) -> dict[str, float]:
    if not rows:
        return {}
    n = len(rows)
    rates: dict[str, float] = {}
    for name in REQUIRED_FIELDS:
        if name == "ward":
            nulls = sum(1 for r in rows if not r.get("ward_new") and not r.get("ward_old"))
        else:
            nulls = sum(1 for r in rows if r.get(name) is None)
        rates[name] = round(nulls / n, 6)
    return rates


def median_ppm2_by_type(rows: Iterable[dict[str, Any]]) -> dict[str, float]:
    values: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        price, area = r.get("price_vnd"), r.get("area_m2")
        if isinstance(price, int | float) and isinstance(area, int | float) and area > 0:
            values[str(r["property_type"])].append(price / area)
    return {t: round(statistics.median(v), 2) for t, v in sorted(values.items())}


def audit_volume(records: int, history: Sequence[dict[str, Any]], source: str) -> AuditResult:
    name = "volume_vs_median"
    prior = [e["records"] for e in _entries(history, source) if e.get("records", 0) > 0]
    prior = prior[-VOLUME_WINDOW:]
    if len(prior) < MIN_HISTORY:
        return AuditResult(name, SKIPPED, None, MIN_VOLUME_RATIO, "insufficient_history")
    ratio = records / statistics.median(prior)
    status = OK if ratio >= MIN_VOLUME_RATIO else HALT
    return AuditResult(name, status, round(ratio, 4), MIN_VOLUME_RATIO)


def audit_null_rates(
    rates: dict[str, float], history: Sequence[dict[str, Any]], source: str
) -> list[AuditResult]:
    prior = [
        e["null_rates"]
        for e in _entries(history, source)
        if e.get("status") == "published" and e.get("null_rates")
    ][-NULL_WINDOW:]
    results: list[AuditResult] = []
    for name in REQUIRED_FIELDS:
        label = f"null_rate:{name}"
        if len(prior) < MIN_HISTORY:
            results.append(AuditResult(label, SKIPPED, None, MAX_NULL_RISE, "insufficient_history"))
        elif name not in rates:
            results.append(AuditResult(label, SKIPPED, None, MAX_NULL_RISE, "no_rows"))
        else:
            mean = statistics.fmean(p.get(name, 0.0) for p in prior)
            rise = rates[name] - mean
            status = OK if rise <= MAX_NULL_RISE + 1e-9 else HALT
            results.append(AuditResult(label, status, round(rise, 4), MAX_NULL_RISE))
    return results


def audit_price_shift(
    medians: dict[str, float], history: Sequence[dict[str, Any]], source: str
) -> list[AuditResult]:
    prior_days = [
        e["median_ppm2"]
        for e in _entries(history, source)
        if e.get("status") == "published" and e.get("median_ppm2")
    ][-PRICE_WINDOW:]
    results: list[AuditResult] = []
    for ptype, today in medians.items():
        label = f"median_ppm2_shift:{ptype}"
        prior = [d[ptype] for d in prior_days if ptype in d]
        if len(prior) < MIN_HISTORY:
            results.append(
                AuditResult(label, SKIPPED, None, MAX_PRICE_SHIFT, "insufficient_history")
            )
            continue
        shift = today / statistics.median(prior) - 1
        status = OK if abs(shift) <= MAX_PRICE_SHIFT else WARN
        results.append(AuditResult(label, status, round(shift, 4), MAX_PRICE_SHIFT))
    return results
