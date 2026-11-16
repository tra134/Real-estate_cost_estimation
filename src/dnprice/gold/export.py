"""Gold: the training table, one row per listing, in exactly the `ml.schema.COLUMNS` columns.

Written as gzip JSON Lines with the standard library, so the laptop needs no pandas;
`dnprice.ml.train` reads it in Colab or CI.

`cluster_id` comes from the `property_clusters` Silver table (dedup, plan section 5.3). A
listing missing from the table (or no table at all) falls back to its own listing_id and is
counted as `unclustered`.

One thing is a placeholder until a later phase:
- `geo_precision` is only "street", "ward" or "unknown", because there is no geocoding yet.

Only hard validity rules run here (plan section 5.4, Outliers). Each dropped row is counted
under its reason; nothing is dropped silently.
"""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.silver.clusters import read_clusters
from dnprice.silver.wards import resolve_ward

DEFAULT_OUT = Path("data/gold/train.jsonl.gz")

# Duplicated from dnprice.ml.schema.COLUMNS on purpose: that module imports pandas, which the
# laptop does not have. tests/ml/test_ml.py checks the two stay equal.
TRAIN_COLUMNS = (
    "listing_id", "cluster_id", "first_seen_at", "property_type", "ward_new", "area_m2",
    "price_vnd", "bedrooms", "floors", "frontage_m", "road_width_m", "legal_status",
    "geo_precision",
)  # fmt: skip

PRICE_RANGE = (1e8, 1e12)  # VND
AREA_RANGE = (5.0, 20000.0)  # m2
PRICE_PER_M2_RANGE = (1e6, 1e9)  # VND per m2


@dataclass
class ExportReport:
    rows_in: int = 0
    rows_out: int = 0
    dropped: Counter[str] = field(default_factory=Counter)
    # Where each exported row's ward came from: the source's own new ward, the old-to-new map,
    # the `old:` fallback (unmapped name), or nothing ("none"). A high `fallback` count means
    # the ward map is missing names.
    ward_paths: Counter[str] = field(default_factory=Counter)
    # Rows whose cluster_id fell back to the listing_id (not in property_clusters).
    unclustered: int = 0

    def format(self) -> str:
        drops = ", ".join(f"{k}={v}" for k, v in sorted(self.dropped.items())) or "none"
        w = self.ward_paths
        wards = (
            f"source={w['source']} mapped={w['mapped']} fallback={w['fallback']} none={w['none']}"
        )
        return (
            f"gold export: in={self.rows_in} out={self.rows_out} dropped: {drops}\n"
            f"  ward_new from: {wards}\n"
            f"  cluster_id from table={self.rows_out - self.unclustered} "
            f"fallback={self.unclustered}"
        )


def export_training(silver_root: Path, out_path: Path) -> ExportReport:
    report = ExportReport()
    rows: list[dict[str, Any]] = []
    clusters = read_clusters(silver_root)
    current = silver_root / "listings_current" / "part.jsonl.gz"
    for row in read_jsonl_gz(current):
        report.rows_in += 1
        reason = _invalid_reason(row)
        if reason:
            report.dropped[reason] += 1
        else:
            training, path = _to_training_row(row)
            cluster = clusters.get(str(row["listing_id"]))
            if cluster is None:
                report.unclustered += 1
            else:
                training["cluster_id"] = cluster
            rows.append(training)
            report.ward_paths[path] += 1
    rows.sort(key=lambda r: str(r["listing_id"]))
    report.rows_out = write_jsonl_gz(out_path, rows)
    return report


def _invalid_reason(row: dict[str, Any]) -> str | None:
    price, area = row.get("price_vnd"), row.get("area_m2")
    if price is None:
        return "no_price"
    if area is None:
        return "no_area"
    if not PRICE_RANGE[0] <= price <= PRICE_RANGE[1]:
        return "price_out_of_range"
    if not AREA_RANGE[0] <= area <= AREA_RANGE[1]:
        return "area_out_of_range"
    if not PRICE_PER_M2_RANGE[0] <= price / area <= PRICE_PER_M2_RANGE[1]:
        return "price_per_m2_out_of_range"
    return None


def _to_training_row(row: dict[str, Any]) -> tuple[dict[str, Any], str]:
    ward, path = resolve_ward(row)
    if row.get("street"):
        precision = "street"
    elif ward:
        precision = "ward"
    else:
        precision = "unknown"
    training = {
        "listing_id": row["listing_id"],
        "cluster_id": row["listing_id"],
        "first_seen_at": row["first_seen_at"],
        "property_type": row.get("property_type") or "other",
        "ward_new": ward or "unknown",
        "area_m2": row["area_m2"],
        "price_vnd": row["price_vnd"],
        "bedrooms": row.get("bedrooms"),
        "floors": row.get("floors"),
        "frontage_m": row.get("frontage_m"),
        "road_width_m": row.get("road_width_m"),
        "legal_status": row.get("legal_status") or "unknown",
        "geo_precision": precision,
    }
    return training, path
