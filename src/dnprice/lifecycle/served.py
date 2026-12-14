"""The estimator /predict serves when no champion exists, replayed out of time for the gate.

`python -m dnprice.ml.fit` stays Colab-friendly and only knows the ward x type median, so the
laptop-side gate prices the matched gate listings from Silver here: each listing is priced
from listings first seen strictly before its day, as in `ml/oot_eval.backtest`.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from dnprice.api import market
from dnprice.api.predict import predict
from dnprice.ml.loo_eval import TYPES
from dnprice.rag.search import Retriever
from dnprice.rag.store import ListingDoc, build_documents


def comparables_predictions(
    rows: Iterable[dict[str, Any]], docs: list[ListingDoc]
) -> dict[str, float]:
    """listing_id -> comparables price for every gate row whose listing can be priced."""
    docs = [
        d
        for d in docs
        if d.property_type in TYPES and d.ward and market.is_real_ward(d.ward) and d.first_seen_at
    ]
    by_id = {d.listing_id: d for d in docs}
    targets: dict[str, list[ListingDoc]] = {}
    for r in rows:
        q = by_id.get(str(r["listing_id"]))
        if q is not None:
            targets.setdefault(str(q.first_seen_at)[:10], []).append(q)
    out: dict[str, float] = {}
    for day, qs in sorted(targets.items()):
        retriever = Retriever([d for d in docs if str(d.first_seen_at)[:10] < day])
        for q in qs:
            req: dict[str, Any] = {
                "property_type": q.property_type,
                "ward_new": q.ward,
                "area_m2": q.area_m2,
            }
            for key in ("street", "bedrooms", "floors", "road_width_m", "legal_status"):
                if getattr(q, key) is not None:
                    req[key] = getattr(q, key)
            try:
                pred = float(predict(req, retriever, [])["price_vnd"])
            except ValueError:
                continue
            if pred > 0:
                out[q.listing_id] = pred
    return out


def served_predictions(rows: list[dict[str, Any]], silver: Path) -> dict[str, float] | None:
    """Comparables predictions from the Silver at `silver`, or None when there is no Silver."""
    if not silver.exists():
        return None
    return comparables_predictions(rows, build_documents(silver))
