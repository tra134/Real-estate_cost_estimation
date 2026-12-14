"""Out-of-time backtest of the /predict estimator, and the calibration of its price range.

Each listing (one per property cluster) is priced only from listings first seen on an earlier
day, which is what /predict faces after a deploy: the listing is new, the pool is older. This
is stricter than `loo_eval`, which lets later listings be comparables.

Targets are skipped when the pool is cold for their type: fewer than COLD_START_MIN earlier
listings of the same type. That happens once, when a category is first crawled (2026-11-30
for Muaban apartments and land), and says nothing about how the estimator does afterwards.

The same predictions calibrate the range: for each property type, the 10th and 90th
percentiles of ask / predicted price give an 80% range around a new estimate (empirical
quantiles of out-of-time ratios, so the range is as wide as the real errors). Types with
fewer than MIN_TYPE_ROWS rows use the pooled ratios.

Run:
  uv run python -m dnprice.ml.oot_eval --silver data/silver
  uv run python -m dnprice.ml.oot_eval --check-split 2026-12-05   # calibrate before, test after
  uv run python -m dnprice.ml.oot_eval --write src/dnprice/reference/comparables_intervals.json
"""

import argparse
import json
import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dnprice.api import market
from dnprice.api.predict import INTERVAL_LEVEL, MODEL_VERSION, predict
from dnprice.ml.loo_eval import TYPES, _baseline
from dnprice.rag.search import Retriever
from dnprice.rag.store import ListingDoc, build_documents

COLD_START_MIN = 50
MIN_TYPE_ROWS = 30


@dataclass(frozen=True)
class Row:
    day: str
    property_type: str
    ask: float
    pred: float
    baseline: float


def _quantile(values: list[float], q: float) -> float:
    s = sorted(values)
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def backtest(docs: list[ListingDoc]) -> list[Row]:
    """Price every listing from the listings first seen strictly before its day."""
    docs = [
        d
        for d in docs
        if d.property_type in TYPES and d.ward and market.is_real_ward(d.ward) and d.first_seen_at
    ]
    docs.sort(key=lambda d: (str(d.first_seen_at), d.listing_id))
    rows: list[Row] = []
    for q in docs:
        day = str(q.first_seen_at)[:10]
        pool = [d for d in docs if str(d.first_seen_at)[:10] < day]
        if sum(d.property_type == q.property_type for d in pool) < COLD_START_MIN:
            continue
        req: dict[str, Any] = {
            "property_type": q.property_type,
            "ward_new": q.ward,
            "area_m2": q.area_m2,
        }
        for key in ("street", "bedrooms", "floors", "road_width_m", "legal_status"):
            if getattr(q, key) is not None:
                req[key] = getattr(q, key)
        try:
            pred = float(predict(req, Retriever(pool), [])["price_vnd"])
        except ValueError:
            continue  # the ward has no earlier listing
        if pred <= 0:
            continue
        rows.append(Row(day, q.property_type, q.price_vnd, pred, _baseline(q, pool)))
    return rows


def fit_calibration(rows: Sequence[Row], level: float = INTERVAL_LEVEL) -> dict[str, Any]:
    """Per-type ask/pred quantiles for a central `level` range, with a pooled `_all` entry."""
    tail = (1.0 - level) / 2.0

    def entry(rs: Sequence[Row]) -> dict[str, Any]:
        ratios = [r.ask / r.pred for r in rs]
        return {
            "low": round(_quantile(ratios, tail), 4),
            "high": round(_quantile(ratios, 1.0 - tail), 4),
            "n": len(ratios),
        }

    types = {
        t: entry([r for r in rows if r.property_type == t])
        for t, n in Counter(r.property_type for r in rows).items()
        if n >= MIN_TYPE_ROWS
    }
    return {
        "level": level,
        "model_version": MODEL_VERSION,
        "method": "empirical ask/pred quantiles from the out-of-time backtest (ml/oot_eval.py)",
        "built_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "days": [min(r.day for r in rows), max(r.day for r in rows)] if rows else [],
        "types": dict(sorted(types.items())),
        "_all": entry(rows) if rows else None,
    }


def _band(cal: dict[str, Any], ptype: str) -> dict[str, Any] | None:
    band: dict[str, Any] | None = cal["types"].get(ptype) or cal.get("_all")
    return band


def summarize(rows: Sequence[Row], cal: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """MdAPE, PPE10, PPE20 per type for both estimators, and range coverage when `cal` is given."""
    out: dict[str, dict[str, Any]] = {}
    for group in ["all", *sorted({r.property_type for r in rows})]:
        rs = [r for r in rows if group in ("all", r.property_type)]
        s: dict[str, Any] = {"n": len(rs)}
        for name, attr in (("comparables", "pred"), ("ward_type_median", "baseline")):
            errs = [abs(getattr(r, attr) - r.ask) / r.ask for r in rs]
            s[name] = {
                "mdape": round(statistics.median(errs), 3),
                "ppe10": round(sum(e <= 0.1 for e in errs) / len(errs), 3),
                "ppe20": round(sum(e <= 0.2 for e in errs) / len(errs), 3),
            }
        if cal is not None:
            hits = []
            for r in rs:
                band = _band(cal, r.property_type)
                if band is not None:
                    hits.append(r.pred * band["low"] <= r.ask <= r.pred * band["high"])
            s["coverage"] = round(sum(hits) / len(hits), 3) if hits else None
        out[group] = s
    return out


def _print(summary: dict[str, dict[str, Any]]) -> None:
    for group, s in summary.items():
        for name in ("comparables", "ward_type_median"):
            m = s[name]
            cov = f"  coverage={s['coverage']}" if name == "comparables" and "coverage" in s else ""
            print(
                f"{group:10s} {name:17s} n={s['n']:4d} MdAPE={m['mdape']:.3f} "
                f"PPE10={m['ppe10']:.3f} PPE20={m['ppe20']:.3f}{cov}"
            )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--silver", type=Path, default=Path("data/silver"))
    parser.add_argument("--write", type=Path, help="write the range calibration JSON here")
    parser.add_argument(
        "--check-split",
        metavar="YYYY-MM-DD",
        help="calibrate on days before this date and report coverage on the rest",
    )
    args = parser.parse_args(argv)
    rows = backtest(build_documents(args.silver))
    if not rows:
        print("no targets (pool too small)")
        return 1
    print(f"out-of-time targets: {len(rows)} ({rows[0].day} to {rows[-1].day})")
    if args.check_split:
        before = [r for r in rows if r.day < args.check_split]
        after = [r for r in rows if r.day >= args.check_split]
        if not before or not after:
            print("split leaves one side empty")
            return 1
        print(f"calibrated on {len(before)} rows before {args.check_split}, tested on {len(after)}")
        _print(summarize(after, fit_calibration(before)))
        return 0
    cal = fit_calibration(rows)
    _print(summarize(rows, cal))
    if args.write:
        args.write.write_text(json.dumps(cal, ensure_ascii=False, indent=2) + "\n")
        print(f"wrote {args.write}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
