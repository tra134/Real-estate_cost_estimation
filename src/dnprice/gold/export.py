"""Gold: the training table, one row per listing, in exactly the `ml.schema.COLUMNS` columns.

Written as gzip JSON Lines with the standard library, so the laptop needs no pandas;
`dnprice.ml.train` reads it in Colab or CI.

Two things are placeholders until later phases:
- `cluster_id` equals `listing_id`. Dedup (plan section 5.3) is not built, so reposts of one
  property count as separate clusters and a train/test split can leak near-duplicates.
- `geo_precision` is only "street", "ward" or "unknown", because there is no geocoding yet.

Only hard validity rules run here (plan section 5.4, Outliers). Each dropped row is counted
under its reason; nothing is dropped silently.
"""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.silver.wards import map_ward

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

    def format(self) -> str:
        drops = ", ".join(f"{k}={v}" for k, v in sorted(self.dropped.items())) or "none"
        w = self.ward_paths
        wards = (
            f"source={w['source']} mapped={w['mapped']} fallback={w['fallback']} none={w['none']}"
        )
        return (
            f"gold export: in={self.rows_in} out={self.rows_out} dropped: {drops}\n"
            f"  ward_new from: {wards}"
        )


def export_training(silver_root: Path, out_path: Path) -> ExportReport:
    report = ExportReport()
    rows: list[dict[str, Any]] = []
    current = silver_root / "listings_current" / "part.jsonl.gz"
    for row in read_jsonl_gz(current):
        report.rows_in += 1
        reason = _invalid_reason(row)
        if reason:
            report.dropped[reason] += 1
        else:
            training, path = _to_training_row(row)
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


def _ward_old_key(row: dict[str, Any]) -> str | None:
    if not row.get("ward_old"):
        return None
    district = row.get("district_old")
    # district-qualified: the same old ward name exists in several districts
    return f"old:{district}/{row['ward_old']}" if district else f"old:{row['ward_old']}"


def _resolve_ward(row: dict[str, Any]) -> tuple[str | None, str]:
    """Pick the ward and say how: the source's value, the old-to-new map, or the `old:` key."""
    if row.get("ward_new"):
        return str(row["ward_new"]), "source"
    mapped = map_ward(row.get("district_old"), row.get("ward_old"))
    if mapped:
        return mapped, "mapped"
    old = _ward_old_key(row)
    return (old, "fallback") if old else (None, "none")


def _to_training_row(row: dict[str, Any]) -> tuple[dict[str, Any], str]:
    ward, path = _resolve_ward(row)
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
