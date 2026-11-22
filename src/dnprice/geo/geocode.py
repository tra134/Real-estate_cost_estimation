"""Provider-agnostic, cached geocoder (plan.md section 3.4).

Neither listing source gives coordinates, so location comes from the address text. This
module holds the parts that do not depend on which provider is used: the query and its cache
key, the result, a SQLite cache that also remembers failures, a street -> ward fallback and
a bounding-box guard. It makes no network calls. A real provider (see docs/geocoding.md) just
implements `Geocoder`.

`CachedGeocoder.geocode` takes `now` (timezone-aware), as the crawl frontier does, so tests
need no clock.
"""

import re
import sqlite3
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from dnprice.parse.common import fold

Precision = Literal["exact", "street", "ward"]

# Rough box around the v1 scope (former Da Nang urban area plus Hoa Vang), see plan.md 3.3.
# Deliberately a little loose: it only rejects points that are clearly in the wrong place.
BBOX_LAT = (15.88, 16.22)
BBOX_LON = (107.80, 108.35)  # western Hoa Vang reaches about 107.82

_STREET_PREFIX = re.compile(r"^(?:duong|pho|d|dg)(?:\.\s*|\s+)")
_WARD_PREFIX = re.compile(r"^(?:phuong|xa|p|x)(?:\.\s*|\s+)")
_DISTRICT_PREFIX = re.compile(r"^(?:quan|huyen|q|h)(?:\.\s*|\s+)")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS geocode_cache (
    cache_key TEXT PRIMARY KEY,
    found INTEGER NOT NULL CHECK (found IN (0, 1)),
    lat REAL,
    lon REAL,
    precision TEXT,
    provider TEXT,
    raw_label TEXT,
    cached_at TEXT NOT NULL
)
"""


def _norm(text: str | None, prefix: re.Pattern[str]) -> str:
    if not text:
        return ""
    key = fold(text)
    return prefix.sub("", key, count=1) or key


def norm_street(text: str | None) -> str:
    """Folded street name without 'Đường'/'Phố' prefix; the street half of `GeoQuery.key()`."""
    return _norm(text, _STREET_PREFIX)


def norm_ward(text: str | None) -> str:
    """Folded ward name without 'Phường'/'Xã' prefix; the ward half of `GeoQuery.key()`."""
    return _norm(text, _WARD_PREFIX)


@dataclass(frozen=True)
class GeoQuery:
    street: str | None = None
    ward: str | None = None
    district: str | None = None
    city: str = "Đà Nẵng"

    def key(self) -> str:
        """Same place, same key: ignores accents, case, spacing and 'Đường'/'Phường' prefixes."""
        parts = (
            _norm(self.street, _STREET_PREFIX),
            _norm(self.ward, _WARD_PREFIX),
            _norm(self.district, _DISTRICT_PREFIX),
            fold(self.city),
        )
        return "|".join(parts)

    def ward_only(self) -> "GeoQuery":
        return replace(self, street=None)


@dataclass(frozen=True)
class GeoResult:
    lat: float
    lon: float
    precision: Precision
    provider: str
    raw_label: str | None = None


class Geocoder(Protocol):
    def geocode(self, query: GeoQuery) -> GeoResult | None: ...


def in_scope(lat: float, lon: float) -> bool:
    return BBOX_LAT[0] <= lat <= BBOX_LAT[1] and BBOX_LON[0] <= lon <= BBOX_LON[1]


def _ts(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return moment.astimezone(UTC).isoformat()


class CachedGeocoder:
    """Wraps a provider with a SQLite cache, a street -> ward fallback and a scope check.

    Misses are cached too, so the same bad address does not hit the provider every day, and
    are tried again after `retry_misses_after` in case the provider's data improved.
    """

    def __init__(
        self,
        provider: Geocoder,
        conn: sqlite3.Connection,
        *,
        retry_misses_after: timedelta = timedelta(days=30),
    ) -> None:
        self._provider = provider
        self._conn = conn
        self.retry_misses_after = retry_misses_after
        conn.execute(_SCHEMA)

    def geocode(self, query: GeoQuery, *, now: datetime) -> GeoResult | None:
        result = self._lookup(query, now)
        if result is None and _norm(query.street, _STREET_PREFIX):
            found = self._lookup(query.ward_only(), now)
            if found is not None:
                result = replace(found, precision="ward")
        return result

    def _lookup(self, query: GeoQuery, now: datetime) -> GeoResult | None:
        key = query.key()
        row = self._conn.execute(
            "SELECT found, lat, lon, precision, provider, raw_label, cached_at "
            "FROM geocode_cache WHERE cache_key = ?",
            (key,),
        ).fetchone()
        if row is not None:
            found, lat, lon, precision, provider, label, cached_at = row
            if found:
                return GeoResult(lat, lon, precision, provider, label)
            if now < datetime.fromisoformat(cached_at) + self.retry_misses_after:
                return None
        result = self._provider.geocode(query)
        if result is not None and not in_scope(result.lat, result.lon):
            result = None
        self._store(key, result, now)
        return result

    def _store(self, key: str, result: GeoResult | None, now: datetime) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO geocode_cache VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                key,
                int(result is not None),
                result.lat if result else None,
                result.lon if result else None,
                result.precision if result else None,
                result.provider if result else None,
                result.raw_label if result else None,
                _ts(now),
            ),
        )
        self._conn.commit()
