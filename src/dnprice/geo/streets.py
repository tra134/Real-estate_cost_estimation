"""Street-centroid table from an OSM extract, and an offline geocoder that reads it.

Why: Mogi and Muaban give only street + ward, so a point on the street is the best location we
can honestly give (docs/geocoding.md). The table is built once from an OpenStreetMap extract
(c) OpenStreetMap contributors, ODbL.

Builder: stdlib only, one streaming pass over an uncompressed or gzip OSM XML file. Memory stays
small because only nodes inside the scope box are remembered, in two compact arrays (OSM files
list nodes sorted by id, which is checked), and each street keeps just one point per way.
Geofabrik ships `.pbf`; convert a Da Nang cut first, e.g.
`osmium extract -b 107.80,15.88,108.35,16.22 vietnam.osm.pbf -o danang.osm.pbf` then
`osmium cat danang.osm.pbf -o danang.osm.gz`. Do the conversion where the disk and RAM are
(Colab), not on the laptop.

Table columns: `street` (folded, no "Đường" prefix), `ward_new` (folded; empty = the whole
street), `lat`, `lon`, `n_ways`. OSM ways rarely carry a ward, so most streets only have the
ward-less row. That row is one point of the street, which can be kilometres from a listing on
a long street. It is `street` precision, not house precision.
"""

import csv
import gzip
import statistics
import xml.etree.ElementTree as ET
from array import array
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, cast

from dnprice.geo.geocode import (
    GeoQuery,
    GeoResult,
    in_scope,
    norm_street,
    norm_ward,
)

DEFAULT_TABLE = Path("data/reference/street_centroids.csv")
PROVIDER = "osm-street-centroid"
COLUMNS = ("street", "ward_new", "lat", "lon", "n_ways")
HIGHWAYS = frozenset(
    {
        "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
        "residential", "living_street", "road",
        "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
    }
)  # fmt: skip
_WARD_TAGS = ("addr:ward", "addr:subdistrict", "is_in:ward")


@dataclass
class BuildStats:
    nodes_in_scope: int = 0
    ways_used: int = 0
    ways_skipped_no_nodes: int = 0
    rows: int = 0

    def format(self) -> str:
        return (
            f"street table: rows={self.rows} ways_used={self.ways_used} "
            f"ways_without_nodes_in_scope={self.ways_skipped_no_nodes} "
            f"nodes_in_scope={self.nodes_in_scope}"
        )


def _open(path: Path) -> IO[bytes]:
    if path.suffix == ".pbf":
        raise ValueError(
            f"{path.name}: .pbf is not read directly; convert it first, "
            "e.g. `osmium cat in.osm.pbf -o out.osm.gz` (see geo/streets.py docstring)"
        )
    return cast(IO[bytes], gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb"))


def _iter_ways(
    path: Path, stats: BuildStats
) -> Iterator[tuple[str, str, list[tuple[float, float]]]]:
    """Yield (name, ward tag, in-scope points of the way) for each named road way."""
    ids = array("q")
    lats = array("d")
    lons = array("d")
    with closing(_open(path)) as fh:
        root: Any = None
        for event, elem in ET.iterparse(fh, events=("start", "end")):
            if event == "start":
                if root is None:
                    root = elem
                continue
            if elem.tag == "node":
                lat, lon = float(elem.get("lat", "nan")), float(elem.get("lon", "nan"))
                if in_scope(lat, lon):
                    nid = int(elem.get("id", "0"))
                    if ids and nid <= ids[-1]:
                        raise ValueError("OSM nodes must be sorted by id (use `osmium sort`)")
                    ids.append(nid)
                    lats.append(lat)
                    lons.append(lon)
                    stats.nodes_in_scope += 1
            elif elem.tag == "way":
                tags = {t.get("k"): t.get("v") for t in elem.iter("tag")}
                name = tags.get("name")
                if name and tags.get("highway") in HIGHWAYS:
                    points: list[tuple[float, float]] = []
                    for nd in elem.iter("nd"):
                        ref = int(nd.get("ref", "0"))
                        i = bisect_left(ids, ref)
                        if i < len(ids) and ids[i] == ref:
                            points.append((lats[i], lons[i]))
                    ward = next((tags[k] for k in _WARD_TAGS if tags.get(k)), None)
                    yield name, ward or "", points
            if elem.tag in ("node", "way", "relation"):
                elem.clear()
                if root is not None:
                    root.clear()


def _representative(points: list[tuple[float, float]]) -> tuple[float, float]:
    """The point of the list closest to its mean, so the result lies on a street."""
    mlat = statistics.fmean(p[0] for p in points)
    mlon = statistics.fmean(p[1] for p in points)
    return min(points, key=lambda p: (p[0] - mlat) ** 2 + (p[1] - mlon) ** 2)


def build_street_table(osm_path: Path, out_path: Path) -> BuildStats:
    """Stream `osm_path` (.osm or .osm.gz) and write the street-centroid CSV to `out_path`."""
    stats = BuildStats()
    by_key: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for name, ward, points in _iter_ways(osm_path, stats):
        street = norm_street(name)
        if not street:
            continue
        if not points:
            stats.ways_skipped_no_nodes += 1
            continue
        stats.ways_used += 1
        mid = points[len(points) // 2]  # one point per way, so long ways do not dominate
        by_key[(street, "")].append(mid)
        if ward:
            by_key[(street, norm_ward(ward))].append(mid)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        for (street, ward), pts in sorted(by_key.items()):
            lat, lon = _representative(pts)
            writer.writerow([street, ward, f"{lat:.6f}", f"{lon:.6f}", len(pts)])
            stats.rows += 1
    tmp.replace(out_path)
    return stats


class StreetTable:
    """In-memory view of the CSV: (folded street, folded ward or "") -> (lat, lon)."""

    def __init__(self, rows: dict[tuple[str, str], tuple[float, float]]) -> None:
        self.rows = rows

    @classmethod
    def load(cls, path: Path) -> "StreetTable":
        rows: dict[tuple[str, str], tuple[float, float]] = {}
        with path.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                rows[(r["street"], r["ward_new"])] = (float(r["lat"]), float(r["lon"]))
        return cls(rows)

    def __len__(self) -> int:
        return len(self.rows)

    def lookup(self, street: str | None, ward: str | None) -> tuple[float, float, bool] | None:
        """Return (lat, lon, ward_matched). Falls back to the street's ward-less row."""
        s = norm_street(street)
        if not s:
            return None
        w = norm_ward(ward)
        if w and (s, w) in self.rows:
            return (*self.rows[(s, w)], True)
        if (s, "") in self.rows:
            return (*self.rows[(s, "")], False)
        return None


class OfflineStreetGeocoder:
    """`Geocoder` provider backed by a `StreetTable`. No network, so no cache is needed."""

    def __init__(self, table: StreetTable) -> None:
        self.table = table

    def geocode(self, query: GeoQuery) -> GeoResult | None:
        hit = self.table.lookup(query.street, query.ward)
        if hit is None:
            return None
        lat, lon, ward_matched = hit
        label = f"{norm_street(query.street)}|{norm_ward(query.ward) if ward_matched else ''}"
        return GeoResult(lat, lon, "street", PROVIDER, label)
