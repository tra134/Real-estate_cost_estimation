"""Live backtest scoring (plan 7.2): predict each day's new listings with a model that could
not have seen them.

`dn score --ds D` takes the listings whose `first_seen_at` date (UTC) is D and predicts their
total price with the baseline ward x type median price per m2, fitted only on listings first
seen strictly before D. Two things keep it honest:

- **No leakage.** A target is never in the pool (its first_seen is D), and pool rows that share
  the target's `cluster_id` are dropped for that target, so a reposted twin cannot give its
  price away. Prices are taken as of the start of D from `listing_versions` when that table
  exists (a pool listing re-priced on D or later is seen at its older price), and the target's
  ask is its price when first seen, not its latest price.
- **Backlog is flagged.** The first crawl saw every listing already on the sites, so its
  `first_seen_at` is not when the ad appeared (left-censored). Targets first seen on the
  earliest observation date carry `is_backlog: true`; they are written but excluded from the
  backtest metrics.

The model is the same ward x type median as `api/predict.py`, with the same back-off ladder
(ward+type, type, all; each level needs MIN_COMPARABLES rows) but without that module's
hand-set adjustments, so the series measures the plain baseline. It is a plain function of its
inputs: rerunning a date replaces `dt=<ds>/part.jsonl.gz` byte for byte.

**Served estimator.** Each row also carries what `/predict` would have answered: the champion
model if one is registered in the models directory, else the nearest-comparables estimator,
priced from documents first seen strictly before D (documents of clusters that have a target
on D are dropped, so a twin cannot leak). Fields: `served_model_version`,
`served_pred_price_vnd`, `interval_low_vnd`, `interval_high_vnd`, `interval_level`. These feed
the monitor's interval coverage. While a challenger is in the shadow stage its answer is added
as `challenger_pred_price_vnd` + `challenger_version` for `dn promote`'s 7-day check. Loading a
model needs joblib/sklearn; where they are missing the warning is logged and comparables serve.
The baseline fields (`pred_price_vnd`, `model_version`, ...) are unchanged so `backtest-report`
stays comparable over time. Pool prices of the served estimator are the current ones (the
baseline uses as-of prices), so its numbers are a slightly optimistic proxy.

Layout under the output root: `dt=<ds>/part.jsonl.gz` and `_manifests/dt=<ds>.json`.
"""

import hashlib
import json
import logging
import os
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from dnprice.api.predict import MIN_COMPARABLES, MODEL_VERSION
from dnprice.api.predict import predict as comparables_predict
from dnprice.gold.export import _invalid_reason, _to_training_row
from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.lifecycle import registry
from dnprice.lifecycle.champion import Champion, load_champion, load_version
from dnprice.rag.search import Retriever
from dnprice.rag.store import build_documents
from dnprice.silver.build import _git_sha, _utc_iso
from dnprice.silver.clusters import read_clusters
from dnprice.silver.versions import VERSIONS_PATH, read_versions

DEFAULT_SCORES = Path("data/scores")
MODEL_ID = "ward-type-median"
SCHEMA_VERSION = 2
log = logging.getLogger(__name__)
_REQ_KEYS = (
    "property_type", "ward_new", "area_m2", "street", "bedrooms", "floors", "frontage_m",
    "road_width_m", "legal_status", "geo_precision",
)  # fmt: skip


class _Pool:
    """Price/m2 values grouped for the back-off ladder."""

    def __init__(self) -> None:
        self.ward_type: dict[tuple[str, str], list[float]] = defaultdict(list)
        self.type_: dict[str, list[float]] = defaultdict(list)
        self.all_: list[float] = []

    def add(self, ward: str, ptype: str, ppm2: float) -> None:
        self.ward_type[(ward, ptype)].append(ppm2)
        self.type_[ptype].append(ppm2)
        self.all_.append(ppm2)

    def predict_ppm2(self, ward: str, ptype: str) -> tuple[float, str, int] | None:
        """Median price/m2, the level that supplied it, and the comparable count."""
        for level, values in (
            ("ward_type", self.ward_type.get((ward, ptype), [])),
            ("city_type", self.type_.get(ptype, [])),
            ("city_all", self.all_),
        ):
            if len(values) >= MIN_COMPARABLES:
                return statistics.median(values), level, len(values)
        if self.all_:  # too little data everywhere: use what there is, as predict() does
            return statistics.median(self.all_), "city_all", len(self.all_)
        return None


@dataclass
class _Item:
    listing_id: str
    cluster_id: str
    ward: str
    ptype: str
    price: float
    area: float
    row: dict[str, Any]
    req: dict[str, Any] = field(default_factory=dict)


class _Served:
    """What /predict would answer for a request: champion, else comparables; plus the
    shadowing challenger's price. Built once per day from the pre-D documents."""

    def __init__(
        self, silver_root: Path, models: Path | None, ds: str, target_clusters: set[str]
    ) -> None:
        root = registry.models_dir(models)
        self.champion: Champion | None = load_champion(root)
        self.challenger: Champion | None = None
        try:
            shadow = registry.load(root)["shadow"]
            if shadow and (self.champion is None or shadow["version"] != self.champion.version):
                self.challenger = load_version(root, shadow["version"])
        except (OSError, ValueError, KeyError) as exc:
            log.warning("shadow challenger not read (%s)", exc)
        clusters = read_clusters(silver_root)
        self.retriever = Retriever(
            [
                d
                for d in build_documents(silver_root)
                if d.first_seen_at
                and _utc_iso(str(d.first_seen_at))[:10] < ds
                and clusters.get(d.listing_id, d.listing_id) not in target_clusters
            ]
        )

    def serve(self, req: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.champion is not None:
            try:
                price, low, high = self.champion.predict(req)
                out = {
                    "served_model_version": self.champion.version,
                    "served_pred_price_vnd": round(price),
                    "interval_low_vnd": round(min(low, price)),
                    "interval_high_vnd": round(max(high, price)),
                    "interval_level": self.champion.level,
                }
            except (KeyError, ValueError, TypeError) as exc:
                log.warning(
                    "champion failed on %s (%s); using comparables", req.get("ward_new"), exc
                )
        if not out:
            try:
                r = comparables_predict(req, self.retriever, [])
                out = {
                    "served_model_version": r["model_version"],
                    "served_pred_price_vnd": r["price_vnd"],
                    "interval_low_vnd": r["interval_low_vnd"],
                    "interval_high_vnd": r["interval_high_vnd"],
                    "interval_level": r["interval_level"],
                }
            except ValueError:  # unknown ward or no comparables before this day
                return {}
        if self.challenger is not None:
            try:
                out["challenger_pred_price_vnd"] = round(self.challenger.predict(req)[0])
                out["challenger_version"] = self.challenger.version
            except (KeyError, ValueError, TypeError) as exc:
                log.warning("challenger failed (%s)", exc)
        return out


@dataclass
class ScoreReport:
    ds: str
    candidates: int = 0  # listings first seen on ds
    scored: int = 0
    live: int = 0
    backlog: int = 0
    pool_size: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    path: Path | None = None
    manifest_path: Path | None = None

    def format(self) -> str:
        skipped = ", ".join(f"{k}={v}" for k, v in sorted(self.skipped.items())) or "none"
        return (
            f"score {self.ds}: first_seen={self.candidates} scored={self.scored} "
            f"(live={self.live} backlog={self.backlog}) pool={self.pool_size} skipped: {skipped}"
        )


def score_day(
    silver_root: Path, out_root: Path, ds: str, models: Path | None = None
) -> ScoreReport:
    date.fromisoformat(ds)  # reject a malformed date early
    report = ScoreReport(ds)
    cutoff = f"{ds}T00:00:00+00:00"
    current_path = silver_root / "listings_current" / "part.jsonl.gz"
    current = list(read_jsonl_gz(current_path))
    clusters = read_clusters(silver_root)
    versions = _versions_by_listing(read_versions(silver_root))
    first_obs = _first_observation_date(silver_root, current)

    pool_items: list[_Item] = []
    targets: list[_Item] = []
    for row in current:
        seen = _utc_iso(str(row["first_seen_at"]))
        if seen[:10] > ds:
            continue
        lid = str(row["listing_id"])
        before = seen[:10] < ds
        price, area = _price_area(row, versions.get(lid), cutoff if before else None)
        if not before:
            report.candidates += 1
        reason = _invalid_reason({**row, "price_vnd": price, "area_m2": area})
        if reason:
            if not before:
                report.skipped[reason] = report.skipped.get(reason, 0) + 1
            continue
        training, _ = _to_training_row({**row, "price_vnd": price, "area_m2": area})
        item = _Item(
            lid, clusters.get(lid, lid), str(training["ward_new"]),
            str(training["property_type"]), float(price), float(area), row,
            {k: training.get(k) if k != "street" else row.get("street") for k in _REQ_KEYS},
        )  # fmt: skip
        (pool_items if before else targets).append(item)
    report.pool_size = len(pool_items)

    pool = _Pool()
    clustered: set[str] = set()
    for it in pool_items:
        pool.add(it.ward, it.ptype, it.price / it.area)
        clustered.add(it.cluster_id)

    served = _Served(silver_root, models, ds, {t.cluster_id for t in targets})
    out_rows: list[dict[str, Any]] = []
    for t in sorted(targets, key=lambda i: i.listing_id):
        use = pool
        if t.cluster_id in clustered:  # same property already in the pool: refit without it
            use = _Pool()
            for it in pool_items:
                if it.cluster_id != t.cluster_id:
                    use.add(it.ward, it.ptype, it.price / it.area)
        hit = use.predict_ppm2(t.ward, t.ptype)
        if hit is None:
            report.skipped["no_training_data"] = report.skipped.get("no_training_data", 0) + 1
            continue
        ppm2, level, count = hit
        pred = ppm2 * t.area
        out_rows.append(
            {
                "ds": ds,
                "listing_id": t.listing_id,
                "cluster_id": t.cluster_id,
                "source": t.row.get("source"),
                "property_type": t.ptype,
                "ward_new": t.ward,
                "area_m2": t.area,
                "model_id": MODEL_ID,
                "model_version": MODEL_VERSION,
                "comparable_level": level,
                "comparable_count": count,
                "pred_price_vnd": round(pred),
                "ask_price_vnd": t.price,
                "abs_pct_error": abs(pred - t.price) / t.price,
                "deal_score": (pred - t.price) / pred,
                "is_backlog": ds <= first_obs,
                **served.serve({k: v for k, v in t.req.items() if v is not None}),
            }
        )
    report.scored = len(out_rows)
    report.backlog = sum(1 for r in out_rows if r["is_backlog"])
    report.live = report.scored - report.backlog

    part = out_root / f"dt={ds}" / "part.jsonl.gz"
    write_jsonl_gz(part, out_rows)
    report.path = part
    manifest = {
        "ds": ds,
        "schema_version": SCHEMA_VERSION,
        "model_id": MODEL_ID,
        "model_version": MODEL_VERSION,
        "min_comparables": MIN_COMPARABLES,
        "first_observation_date": first_obs,
        "git_sha": _git_sha(),
        "inputs": {
            "listings_current": _sha256(current_path),
            "property_clusters": _sha256(silver_root / "property_clusters" / "part.jsonl.gz"),
            "listing_versions": _sha256(silver_root / VERSIONS_PATH),
        },
        "rows": {
            "first_seen": report.candidates,
            "scored": report.scored,
            "live": report.live,
            "backlog": report.backlog,
            "pool": report.pool_size,
            "skipped": dict(sorted(report.skipped.items())),
        },
        "output_sha256": _sha256(part),
    }
    manifest_path = out_root / "_manifests" / f"dt={ds}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_name(f".{manifest_path.name}.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, manifest_path)
    report.manifest_path = manifest_path
    return report


def _versions_by_listing(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        out[str(r["listing_id"])].append(r)
    for vs in out.values():
        vs.sort(key=lambda v: str(v["valid_from"]))
    return out


def _price_area(
    row: dict[str, Any], versions: list[dict[str, Any]] | None, cutoff: str | None
) -> tuple[Any, Any]:
    """Price and area as known at `cutoff` (the latest version starting before it), or, for
    a target (`cutoff` None), as first seen. With no version history, the current values."""
    if not versions:
        return row.get("price_vnd"), row.get("area_m2")
    chosen = versions[0]
    if cutoff is not None:
        for v in versions:
            if str(v["valid_from"]) < cutoff:
                chosen = v
    return chosen.get("price_vnd"), chosen.get("area_m2")


def _first_observation_date(silver_root: Path, current: list[dict[str, Any]]) -> str:
    dts = sorted(
        p.parent.name.removeprefix("dt=")
        for p in (silver_root / "listing_observations").glob("dt=*/part.jsonl.gz")
    )
    if dts:
        return dts[0]
    seen = [_utc_iso(str(r["first_seen_at"]))[:10] for r in current]
    return min(seen) if seen else "9999-12-31"


def _sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
