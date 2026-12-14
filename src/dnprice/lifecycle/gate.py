"""Promotion gate (plan 7.1), standard library only.

Input is one row per gate-window listing, written by `python -m dnprice.ml.fit` in
`gate_predictions.jsonl.gz`:

    listing_id, property_type, y_true, challenger_pred, low, high,
    champion_pred (null when no champion existed), baseline_pred (ward x type median)

The reference is the champion's prediction, or the ward x type median baseline when there is
no champion yet ("a model that cannot beat the baseline does not ship", 6.5).

Checks, with the plan's starting values:
  1. offline: challenger MdAPE at least 1% (relative) better than the reference;
  2. offline: paired bootstrap 95% CI of mean(ref abs-pct-error - challenger abs-pct-error)
     lies entirely above 0 (the challenger is better, and not by luck);
  3. guardrail: no property type with >= 30 rows has its MdAPE worsen by more than 5%;
  4. guardrail: share of y_true inside [low, high] is within 87-93%.
"""

import random
import statistics
from dataclasses import dataclass
from typing import Any

MIN_REL_IMPROVEMENT = 0.01
MAX_SLICE_WORSENING = 0.05
SLICE_MIN_ROWS = 30
COVERAGE_RANGE = (0.87, 0.93)
BOOTSTRAP_ROUNDS = 2000


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


def ape(y: float, p: float) -> float:
    return abs(p - y) / y


def reference_of(row: dict[str, Any]) -> tuple[float, str]:
    if row.get("champion_pred") is not None:
        return float(row["champion_pred"]), "champion"
    return float(row["baseline_pred"]), "baseline"


def paired_bootstrap_ci(
    diffs: list[float], rounds: int = BOOTSTRAP_ROUNDS, seed: int = 0
) -> tuple[float, float]:
    """95% percentile CI of the mean of `diffs`, resampling rows with replacement."""
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(rounds))
    return means[int(0.025 * rounds)], means[int(0.975 * rounds) - 1]


def evaluate(rows: list[dict[str, Any]], seed: int = 0) -> dict[str, Any]:
    """Run every check. Returns {"passed", "reference", "n", "checks", "evidence"}."""
    if not rows:
        raise ValueError("gate predictions are empty")
    sources = {reference_of(r)[1] for r in rows}
    if len(sources) != 1:
        raise ValueError("gate rows mix champion and baseline references")
    reference = sources.pop()
    y = [float(r["y_true"]) for r in rows]
    ape_ref = [ape(t, reference_of(r)[0]) for t, r in zip(y, rows, strict=True)]
    ape_new = [ape(t, float(r["challenger_pred"])) for t, r in zip(y, rows, strict=True)]
    m_ref, m_new = statistics.median(ape_ref), statistics.median(ape_new)
    rel = (m_ref - m_new) / m_ref if m_ref > 0 else 0.0
    diffs = [a - b for a, b in zip(ape_ref, ape_new, strict=True)]
    ci_low, ci_high = paired_bootstrap_ci(diffs, seed=seed)
    inside = [float(r["low"]) <= t <= float(r["high"]) for t, r in zip(y, rows, strict=True)]
    coverage = sum(inside) / len(inside)

    by_type: dict[str, dict[str, float]] = {}
    worse: list[str] = []
    for t in sorted({str(r["property_type"]) for r in rows}):
        idx = [i for i, r in enumerate(rows) if str(r["property_type"]) == t]
        if len(idx) < SLICE_MIN_ROWS:
            continue
        ref_m = statistics.median(ape_ref[i] for i in idx)
        new_m = statistics.median(ape_new[i] for i in idx)
        change = (new_m - ref_m) / ref_m if ref_m > 0 else 0.0
        by_type[t] = {"n": len(idx), "reference_mdape": ref_m, "challenger_mdape": new_m}
        by_type[t]["relative_change"] = change
        if change > MAX_SLICE_WORSENING:
            worse.append(f"{t} {change:+.1%}")

    lo, hi = COVERAGE_RANGE
    checks = [
        Check(
            "mdape_improvement",
            rel >= MIN_REL_IMPROVEMENT,
            f"MdAPE {m_new:.4f} vs {reference} {m_ref:.4f} ({rel:+.1%}, need >= "
            f"{MIN_REL_IMPROVEMENT:.0%})",
        ),
        Check(
            "bootstrap_ci",
            ci_low > 0,
            f"95% CI of mean abs-pct-error gain [{ci_low:+.4f}, {ci_high:+.4f}] must exclude 0",
        ),
        Check(
            "slice_guardrail",
            not worse,
            "no slice worse by more than 5%" if not worse else "worse: " + ", ".join(worse),
        ),
        Check(
            "coverage",
            lo <= coverage <= hi,
            f"90% interval coverage {coverage:.1%}, need {lo:.0%}-{hi:.0%}",
        ),
    ]
    return {
        "passed": all(c.passed for c in checks),
        "reference": reference,
        "n": len(rows),
        "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks],
        "evidence": {
            "reference_mdape": m_ref,
            "challenger_mdape": m_new,
            "relative_improvement": rel,
            "bootstrap_ci_95": [ci_low, ci_high],
            "coverage90": coverage,
            "by_property_type": by_type,
        },
    }


def format_decision(version: str, decision: dict[str, Any]) -> str:
    lines = [
        f"gate for {version} vs {decision['reference']} on {decision['n']} rows: "
        + ("PASS" if decision["passed"] else "FAIL")
    ]
    lines += [
        f"  [{'ok' if c['passed'] else 'FAIL'}] {c['name']}: {c['detail']}"
        for c in decision["checks"]
    ]
    return "\n".join(lines)
