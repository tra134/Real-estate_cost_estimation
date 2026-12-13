"""Leave-one-out backtest of the /predict estimator against the ward x type median.

Each listing in Silver (one per property cluster, so a listing posted on both sites is never
its own comparable) is priced from all the others, and its asking price is the truth. This
is a cross-sectional check only: walk-forward (plan.md §6.3) needs ~8 weeks of history.

Run: `uv run python -m dnprice.ml.loo_eval --silver data/silver`
"""

import argparse
import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dnprice.api import market
from dnprice.api.predict import MIN_COMPARABLES, predict
from dnprice.rag.search import Retriever
from dnprice.rag.store import ListingDoc, build_documents

TYPES = {"house", "apartment", "land", "villa", "shophouse"}


def _baseline(q: ListingDoc, others: list[ListingDoc]) -> float:
    """The old estimator: median price per m2 of the first back-off level with enough rows."""
    levels = [
        [d for d in others if d.property_type == q.property_type and d.ward == q.ward],
        [d for d in others if d.property_type == q.property_type],
        others,
    ]
    pool = next((lv for lv in levels if len(lv) >= MIN_COMPARABLES), levels[-1])
    return statistics.median(d.price_per_m2_vnd for d in pool) * q.area_m2


def _summary(errors: list[float]) -> dict[str, Any]:
    n = len(errors)
    return {
        "n": n,
        "mdape": round(statistics.median(errors), 3),
        "ppe10": round(sum(e <= 0.1 for e in errors) / n, 3),
        "ppe20": round(sum(e <= 0.2 for e in errors) / n, 3),
    }


def evaluate(docs: list[ListingDoc]) -> dict[str, dict[str, Any]]:
    docs = [d for d in docs if d.property_type in TYPES and d.ward and market.is_real_ward(d.ward)]
    errs: dict[str, list[float]] = {}
    for i, q in enumerate(docs):
        others = docs[:i] + docs[i + 1 :]
        # The fields a user fills in on the form, as far as the listing has them.
        req: dict[str, Any] = {
            "property_type": q.property_type,
            "ward_new": q.ward,
            "area_m2": q.area_m2,
        }
        for key in ("street", "bedrooms", "floors", "road_width_m", "legal_status"):
            if getattr(q, key) is not None:
                req[key] = getattr(q, key)
        try:
            shipped = float(predict(req, Retriever(others), [])["price_vnd"])
        except ValueError:
            continue  # the ward only exists through this one listing
        for name, est in (("ward_type_median", _baseline(q, others)), ("comparables", shipped)):
            e = abs(est - q.price_vnd) / q.price_vnd
            errs.setdefault(f"all/{name}", []).append(e)
            errs.setdefault(f"{q.property_type}/{name}", []).append(e)
    return {k: _summary(v) for k, v in sorted(errs.items())}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--silver", type=Path, default=Path("data/silver"))
    args = parser.parse_args(argv)
    for key, s in evaluate(build_documents(args.silver)).items():
        print(
            f"{key:30s} n={s['n']:4d} MdAPE={s['mdape']:.3f} "
            f"PPE10={s['ppe10']:.3f} PPE20={s['ppe20']:.3f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
