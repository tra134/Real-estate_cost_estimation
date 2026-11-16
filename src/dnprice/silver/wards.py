"""Map an old (pre-July-2025) district and ward to the new ward name.

Why: Mogi lists only old names, and Muaban often does too. Without this map the Gold export
puts one area into two groups (`old:...` and the new name), which hurts the price model.
The table is `src/dnprice/reference/ward_map_danang.csv`; see `reference/README.md`.

Matching uses `fold`, so accents, case and the old/new accent placement ("Hoà"/"Hòa")
do not matter, and "Phường"/"P."/"Xã"/"Quận"/"Huyện" prefixes are dropped. A ward split
between two new units maps to its `primary` unit.
"""

import csv
import io
import re
from collections.abc import Mapping
from functools import cache
from importlib import resources
from typing import Any

from dnprice.parse.common import fold

_PREFIX = re.compile(r"^(?:phuong|xa|quan|huyen|p|x|q|h)(?:\.\s*|\s+)")


def _clean(name: str) -> str:
    key = fold(name)
    stripped = _PREFIX.sub("", key, count=1)
    return stripped or key


@cache
def _table() -> tuple[dict[tuple[str, str], str], dict[str, set[str]]]:
    path = resources.files("dnprice") / "reference" / "ward_map_danang.csv"
    by_pair: dict[tuple[str, str], str] = {}
    by_ward: dict[str, set[str]] = {}
    for row in csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"), newline="")):
        if row["primary"] != "1":
            continue
        district, ward = _clean(row["district_old"]), _clean(row["ward_old"])
        by_pair[(district, ward)] = row["ward_new"]
        by_ward.setdefault(ward, set()).add(row["ward_new"])
    return by_pair, by_ward


def map_ward(district_old: str | None, ward_old: str | None) -> str | None:
    """Return the new ward for an old (district, ward), or None when unknown.

    Without a district the ward alone is used, but only if every district agrees on the answer.
    """
    if not ward_old or not ward_old.strip():
        return None
    by_pair, by_ward = _table()
    ward = _clean(ward_old)
    if district_old and district_old.strip():
        return by_pair.get((_clean(district_old), ward))
    candidates = by_ward.get(ward, set())
    return next(iter(candidates)) if len(candidates) == 1 else None


def _ward_old_key(row: Mapping[str, Any]) -> str | None:
    if not row.get("ward_old"):
        return None
    district = row.get("district_old")
    # district-qualified: the same old ward name exists in several districts
    return f"old:{district}/{row['ward_old']}" if district else f"old:{row['ward_old']}"


def resolve_ward(row: Mapping[str, Any]) -> tuple[str | None, str]:
    """Pick a Silver row's ward and say how: "source", "mapped", "fallback" or "none".

    The source's own new ward wins, then the old-to-new map, then an `old:` key that at least
    keeps unmapped old names apart.
    """
    if row.get("ward_new"):
        return str(row["ward_new"]), "source"
    mapped = map_ward(row.get("district_old"), row.get("ward_old"))
    if mapped:
        return mapped, "mapped"
    old = _ward_old_key(row)
    return (old, "fallback") if old else (None, "none")
