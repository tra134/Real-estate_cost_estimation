import sqlite3
from datetime import UTC, datetime, timedelta

from dnprice.geo.geocode import CachedGeocoder, GeoQuery, GeoResult, Precision

T0 = datetime(2026, 11, 17, tzinfo=UTC)
DA_NANG = (16.06, 108.22)


class FakeGeocoder:
    """Test double: answers from a dict of cache keys and counts calls."""

    def __init__(self, answers: dict[str, GeoResult]) -> None:
        self.answers = answers
        self.calls: list[GeoQuery] = []

    def geocode(self, query: GeoQuery) -> GeoResult | None:
        self.calls.append(query)
        return self.answers.get(query.key())


def _res(
    precision: Precision = "street", lat: float = DA_NANG[0], lon: float = DA_NANG[1]
) -> GeoResult:
    return GeoResult(lat, lon, precision, "fake", "label")


def _cached(fake: FakeGeocoder, **kw: timedelta) -> CachedGeocoder:
    return CachedGeocoder(fake, sqlite3.connect(":memory:"), **kw)


def test_cache_hit_avoids_second_call() -> None:
    q = GeoQuery(street="Nguyễn Văn Linh", ward="Hải Châu 1")
    fake = FakeGeocoder({q.key(): _res()})
    geo = _cached(fake)
    assert geo.geocode(q, now=T0) == geo.geocode(q, now=T0 + timedelta(days=1))
    assert len(fake.calls) == 1


def test_key_normalisation() -> None:
    a = GeoQuery(street="Đường Nguyễn Văn Linh", ward="Phường Hải Châu 1")
    b = GeoQuery(street="  nguyen van LINH ", ward="hai chau 1")
    assert a.key() == b.key()
    assert a.key() != GeoQuery(street="Lê Duẩn", ward="Hải Châu 1").key()
    fake = FakeGeocoder({a.key(): _res()})
    geo = _cached(fake)
    geo.geocode(a, now=T0)
    geo.geocode(b, now=T0)
    assert len(fake.calls) == 1


def test_miss_cached_then_retried_after_expiry() -> None:
    q = GeoQuery(street="Phố Không Có", ward="Hải Châu 1")
    fake = FakeGeocoder({})
    geo = _cached(fake, retry_misses_after=timedelta(days=7))
    assert geo.geocode(q, now=T0) is None
    n = len(fake.calls)
    assert geo.geocode(q, now=T0 + timedelta(days=3)) is None
    assert len(fake.calls) == n
    fake.answers[q.key()] = _res()
    assert geo.geocode(q, now=T0 + timedelta(days=8)) is not None
    assert len(fake.calls) > n


def test_fallback_to_ward_precision() -> None:
    q = GeoQuery(street="Hẻm Lạ", ward="Hải Châu 1")
    fake = FakeGeocoder({q.ward_only().key(): _res("street")})
    result = _cached(fake).geocode(q, now=T0)
    assert result is not None
    assert result.precision == "ward"


def test_out_of_bbox_rejected_and_cached_as_miss() -> None:
    q = GeoQuery(street="Lê Duẩn", ward="Hải Châu 1")
    fake = FakeGeocoder({q.key(): _res(lat=21.03, lon=105.85)})  # Hanoi
    geo = _cached(fake)
    assert geo.geocode(q, now=T0) is None
    n = len(fake.calls)
    assert geo.geocode(q, now=T0) is None
    assert len(fake.calls) == n
