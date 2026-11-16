"""`listing_versions`: one row per listing each time its price, area or text changes.

Plan section 5.3. Layout: `listing_versions/part.jsonl.gz` under the Silver root, sorted by
(listing_id, version). A pure function of `listing_observations`, rebuilt on every run.

Observations are read from every published partition and ordered by `observed_at` (UTC), not
by partition name, so out-of-order partitions still give the right history. Consecutive
observations with the same price, area and text hash collapse into one version. A flip-flop
A -> B -> A is three versions, because each one was true for a different stretch of time.
`valid_to` is the start of the next version, or None for the current one.
"""

import hashlib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.silver.build import _utc_iso

VERSIONS_PATH = Path("listing_versions") / "part.jsonl.gz"


@dataclass
class VersionsReport:
    listings: int = 0
    versions: int = 0
    listings_with_price_change: int = 0
    path: Path | None = None

    def format(self) -> str:
        return (
            f"listing_versions: listings={self.listings} versions={self.versions} "
            f"with_price_change={self.listings_with_price_change}"
        )


def text_sha256(row: dict[str, Any]) -> str:
    text = f"{row.get('title') or ''}\n{row.get('description') or ''}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_versions(silver_root: Path) -> VersionsReport:
    by_listing: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    parts = sorted((silver_root / "listing_observations").glob("dt=*/part.jsonl.gz"))
    for part in parts:
        for row in read_jsonl_gz(part):
            by_listing[str(row["listing_id"])].append((_utc_iso(str(row["observed_at"])), row))

    report = VersionsReport()
    out: list[dict[str, Any]] = []
    for lid in sorted(by_listing):
        obs = sorted(by_listing[lid], key=lambda o: o[0])
        versions: list[dict[str, Any]] = []
        for at, row in obs:
            price, area, sha = row.get("price_vnd"), row.get("area_m2"), text_sha256(row)
            prev = versions[-1] if versions else None
            if prev is None:
                change = ["new"]
            else:
                change = []
                if price != prev["price_vnd"]:
                    change.append("price")
                if area != prev["area_m2"]:
                    change.append("area")
                if sha != prev["text_sha256"]:
                    change.append("text")
                if not change:
                    prev["observations"] += 1
                    continue
                prev["valid_to"] = at
            versions.append(
                {
                    "listing_id": lid,
                    "version": len(versions) + 1,
                    "valid_from": at,
                    "valid_to": None,
                    "price_vnd": price,
                    "area_m2": area,
                    "text_sha256": sha,
                    "change": change,
                    "observations": 1,
                }
            )
        out.extend(versions)
        report.listings += 1
        report.versions += len(versions)
        if any("price" in v["change"] for v in versions):
            report.listings_with_price_change += 1

    path = silver_root / VERSIONS_PATH
    write_jsonl_gz(path, out)
    report.path = path
    return report


def read_versions(silver_root: Path) -> list[dict[str, Any]]:
    path = silver_root / VERSIONS_PATH
    return list(read_jsonl_gz(path)) if path.exists() else []
