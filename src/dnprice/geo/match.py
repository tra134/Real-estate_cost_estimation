"""Attach geo fields to Silver rows, and report how many streets match the table."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from dnprice.geo.geocode import GeoQuery, in_scope
from dnprice.geo.h3util import h3_available, h3_r9
from dnprice.geo.streets import OfflineStreetGeocoder, StreetTable
from dnprice.jsonl import read_jsonl_gz
from dnprice.silver.wards import resolve_ward

GEO_FIELDS = ("lat", "lon", "geo_precision", "h3_r9")


def load_geocoder(table_path: Path | None) -> OfflineStreetGeocoder | None:
    """None when no table file exists, which leaves Silver exactly as it was."""
    if table_path is None or not table_path.is_file():
        return None
    return OfflineStreetGeocoder(StreetTable.load(table_path))


def geo_fields(geocoder: OfflineStreetGeocoder, row: Mapping[str, Any]) -> dict[str, Any]:
    ward, how = resolve_ward(row)
    query = GeoQuery(street=row.get("street"), ward=None if how in ("fallback", "none") else ward)
    result = geocoder.geocode(query)
    if result is None or not in_scope(result.lat, result.lon):
        return dict.fromkeys(GEO_FIELDS)
    return {
        "lat": result.lat,
        "lon": result.lon,
        "geo_precision": result.precision,
        "h3_r9": h3_r9(result.lat, result.lon),
    }


def _pct(a: int, b: int) -> str:
    return f"{a / b:.1%}" if b else "n/a"


def match_report(rows: Iterable[Mapping[str, Any]], table: StreetTable, top: int = 15) -> str:
    total = with_street = matched = ward_matched = 0
    by_ward: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    misses: Counter[str] = Counter()
    for row in rows:
        total += 1
        if not row.get("street"):
            continue
        with_street += 1
        ward, how = resolve_ward(row)
        ward_key = "(unknown)" if how == "none" else str(ward)
        by_ward[ward_key][0] += 1
        hit = table.lookup(row["street"], None if how in ("fallback", "none") else ward)
        if hit is None:
            misses[str(row["street"])] += 1
            continue
        matched += 1
        by_ward[ward_key][1] += 1
        ward_matched += hit[2]
    lines = [
        f"street table: {len(table)} rows; h3 {'available' if h3_available() else 'not installed'}",
        f"rows={total} with_street={with_street} ({_pct(with_street, total)})",
        f"street match: {matched}/{with_street} ({_pct(matched, with_street)}); "
        f"ward-specific match: {ward_matched}",
        "by ward (matched/with street):",
    ]
    for ward, (n, m) in sorted(by_ward.items()):
        lines.append(f"  {ward}: {m}/{n} ({_pct(m, n)})")
    if misses:
        lines.append("most common unmatched streets:")
        lines.extend(f"  {n:>3}  {s}" for s, n in misses.most_common(top))
    return "\n".join(lines)


def report_from_silver(silver: Path, table_path: Path) -> str:
    current = silver / "listings_current" / "part.jsonl.gz"
    if not current.exists():
        return f"no listings_current under {silver}; run `dn silver` first"
    if not table_path.is_file():
        return f"no street table at {table_path}; run `dn build-street-table` first"
    return match_report(read_jsonl_gz(current), StreetTable.load(table_path))
