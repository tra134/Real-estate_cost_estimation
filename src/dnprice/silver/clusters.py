"""`property_clusters`: give every listing a stable `cluster_id`, so one property posted twice
(on two sites, or reposted on one) lands on the same side of a train/test split.

Plan section 5.3. Layout: `property_clusters/part.jsonl.gz` under the Silver root, one row per
listing, sorted by listing_id.

**Incremental, never reclustered.** A listing keeps the cluster it got when it was first
assigned. Only listings missing from the table are assigned, in order of `first_seen_at`, and
each one either joins the cluster of its best match among already-assigned listings or starts
a new cluster named after itself. Reclustering from scratch would rename clusters and silently
change which rows past splits put together. The cost: if a new listing matches two existing
clusters, they are not merged; it joins the better match.

**Matching.** Neither source gives coordinates, so there is no geo distance yet. A pair is a
candidate only with the same property type, area within 2% and price within 5%. A candidate
matches when either

- `text`: the title + description share at least half of their 3-word shingles (Jaccard), or
- `structured`: same known ward, same street, area within 1% and price within 2%. This catches
  a broker rewriting the ad. It is not used for apartments, because many units in one
  building share a street, area and price.

Over-grouping only makes an evaluation slightly pessimistic; under-grouping leaks prices into
the test fold. So the thresholds lean towards grouping, and they were checked by hand against
the first real crawl (2026-11-10).
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dnprice.jsonl import read_jsonl_gz, write_jsonl_gz
from dnprice.parse.common import fold
from dnprice.silver.wards import resolve_ward

AREA_TOL = 0.02
PRICE_TOL = 0.05
TEXT_MIN_JACCARD = 0.5
MIN_SHINGLES = 5  # below this a text is too short to compare
STRUCT_AREA_TOL = 0.01
STRUCT_PRICE_TOL = 0.02
NO_STRUCTURED_MATCH = frozenset({"apartment"})

_NON_WORD = re.compile(r"[^a-z0-9 ]+")
_STREET_PREFIX = re.compile(r"^(?:duong|pho|d\.)\s*")


@dataclass
class ClusterReport:
    listings: int = 0
    kept: int = 0  # already in the table
    new: int = 0
    joined: Counter[str] = field(default_factory=Counter)  # new listings that matched, by rule
    clusters: int = 0
    multi_member: int = 0
    cross_source: int = 0

    def format(self) -> str:
        rules = ", ".join(f"{k}={v}" for k, v in sorted(self.joined.items())) or "none"
        return (
            f"property_clusters: listings={self.listings} kept={self.kept} new={self.new} "
            f"joined: {rules}\n"
            f"  clusters={self.clusters} with_2+_listings={self.multi_member} "
            f"cross_source={self.cross_source}"
        )


@dataclass(frozen=True)
class _Item:
    listing_id: str
    cluster_id: str
    property_type: str
    price: float
    area: float
    ward: str | None
    street: str | None
    shingles: frozenset[str]


def clusters_path(silver_root: Path) -> Path:
    return silver_root / "property_clusters" / "part.jsonl.gz"


def read_clusters(silver_root: Path) -> dict[str, str]:
    """listing_id -> cluster_id, or an empty map when the table does not exist yet."""
    path = clusters_path(silver_root)
    if not path.exists():
        return {}
    return {str(r["listing_id"]): str(r["cluster_id"]) for r in read_jsonl_gz(path)}


def build_clusters(silver_root: Path) -> ClusterReport:
    """Assign clusters to listings in `listings_current` that are not in the table yet."""
    report = ClusterReport()
    current = {
        str(r["listing_id"]): r
        for r in read_jsonl_gz(silver_root / "listings_current" / "part.jsonl.gz")
    }
    out_path = clusters_path(silver_root)
    table: dict[str, dict[str, Any]] = {}
    if out_path.exists():
        table = {str(r["listing_id"]): r for r in read_jsonl_gz(out_path)}

    pool: dict[str, list[_Item]] = defaultdict(list)
    for lid, old in table.items():
        if lid in current:
            item = _item(current[lid], str(old["cluster_id"]))
            if item is not None:
                pool[item.property_type].append(item)

    new_ids = sorted(
        (lid for lid in current if lid not in table),
        key=lambda lid: (str(current[lid].get("first_seen_at") or ""), lid),
    )
    for lid in new_ids:
        row = current[lid]
        entry: dict[str, Any] = {
            "listing_id": lid,
            "cluster_id": lid,
            "assigned_at": row.get("first_seen_at"),
            "matched_to": None,
            "rule": None,
            "score": None,
        }
        item = _item(row, lid)
        if item is not None:
            best = _best_match(item, pool[item.property_type])
            if best is not None:
                other, rule, score = best
                entry.update(
                    cluster_id=other.cluster_id,
                    matched_to=other.listing_id,
                    rule=rule,
                    score=round(score, 4),
                )
                report.joined[rule] += 1
                item = _item(row, other.cluster_id)
            if item is not None:
                pool[item.property_type].append(item)
        table[lid] = entry

    report.listings = len(current)
    report.new = len(new_ids)
    report.kept = len(table) - len(new_ids)
    write_jsonl_gz(out_path, [table[lid] for lid in sorted(table)])

    members: dict[str, list[str]] = defaultdict(list)
    for lid, entry in table.items():
        members[str(entry["cluster_id"])].append(lid)
    report.clusters = len(members)
    report.multi_member = sum(1 for m in members.values() if len(m) > 1)
    report.cross_source = sum(1 for m in members.values() if len({_source(x) for x in m}) > 1)
    return report


def _source(listing_id: str) -> str:
    return listing_id.partition(":")[0]


def _item(row: dict[str, Any], cluster_id: str) -> _Item | None:
    price, area = row.get("price_vnd"), row.get("area_m2")
    if not price or not area or price <= 0 or area <= 0:
        return None  # nothing to compare on; the listing stays in its own cluster
    text = f"{row.get('title') or ''} {row.get('description') or ''}"
    return _Item(
        listing_id=str(row["listing_id"]),
        cluster_id=cluster_id,
        property_type=str(row.get("property_type") or "other"),
        price=float(price),
        area=float(area),
        ward=resolve_ward(row)[0],
        street=_street_key(row.get("street")),
        shingles=shingles(text),
    )


def shingles(text: str, k: int = 3) -> frozenset[str]:
    words = _NON_WORD.sub(" ", fold(text)).split()
    return frozenset(" ".join(words[i : i + k]) for i in range(len(words) - k + 1))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if len(a) < MIN_SHINGLES or len(b) < MIN_SHINGLES:
        return 0.0
    return len(a & b) / len(a | b)


def _street_key(street: Any) -> str | None:
    if not street:
        return None
    key = _STREET_PREFIX.sub("", _NON_WORD.sub(" ", fold(str(street))).strip())
    return " ".join(key.split()) or None


def _rel_diff(a: float, b: float) -> float:
    return abs(a - b) / max(a, b)


def _best_match(item: _Item, pool: list[_Item]) -> tuple[_Item, str, float] | None:
    best: tuple[_Item, str, float] | None = None
    for other in pool:
        area_diff, price_diff = _rel_diff(item.area, other.area), _rel_diff(item.price, other.price)
        if area_diff > AREA_TOL or price_diff > PRICE_TOL:
            continue
        score = jaccard(item.shingles, other.shingles)
        rule = "text" if score >= TEXT_MIN_JACCARD else None
        if rule is None and _structured_match(item, other, area_diff, price_diff):
            rule = "structured"
        if rule is None:
            continue
        # highest similarity wins; ties go to the oldest-named cluster, for determinism
        if best is None or (score, best[0].cluster_id) > (best[2], other.cluster_id):
            best = (other, rule, score)
    return best


def _structured_match(a: _Item, b: _Item, area_diff: float, price_diff: float) -> bool:
    return (
        a.property_type not in NO_STRUCTURED_MATCH
        and a.ward is not None
        and a.ward == b.ward
        and a.street is not None
        and a.street == b.street
        and area_diff <= STRUCT_AREA_TOL
        and price_diff <= STRUCT_PRICE_TOL
    )
