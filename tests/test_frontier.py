from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dnprice.ingest.frontier import Frontier

T0 = datetime(2026, 11, 10, 8, 0, tzinfo=UTC)


@pytest.fixture
def frontier(tmp_path: Path) -> Frontier:
    return Frontier.open(tmp_path / "state" / "frontier.db")


def test_discover_is_idempotent_and_counts_new(frontier: Frontier) -> None:
    assert frontier.discover("s", [("1", "u1"), ("2", "u2")], T0) == 2
    later = T0 + timedelta(hours=1)
    assert frontier.discover("s", [("2", "u2b"), ("3", "u3")], later) == 1
    rows = frontier.due("s", later, 10)
    assert [r.listing_key for r in rows] == ["1", "2", "3"]
    row2 = rows[1]
    assert row2.url == "u2b"
    assert row2.first_seen_at == T0.isoformat()
    assert row2.last_seen_at == later.isoformat()


def test_sources_are_separate(frontier: Frontier) -> None:
    frontier.discover("a", [("1", "u")], T0)
    assert frontier.discover("b", [("1", "u")], T0) == 1
    assert frontier.summary("a")["pending"] == 1


def test_due_respects_limit_and_order(frontier: Frontier) -> None:
    frontier.discover("s", [("b", "u"), ("a", "u")], T0)
    assert [r.listing_key for r in frontier.due("s", T0, 1)] == ["a"]


def test_due_puts_never_fetched_first(frontier: Frontier) -> None:
    # "old" was fetched yesterday and is re-queued today; "new" appears today. With a cap of
    # one fetch, the new listing must win, or a small cap would never reach new listings.
    frontier.discover("s", [("old", "u")], T0)
    frontier.mark_fetched("s", "old", "h", T0)
    day2 = T0 + timedelta(days=1)
    frontier.discover("s", [("old", "u"), ("new", "u")], day2)
    assert [r.listing_key for r in frontier.due("s", day2, 1)] == ["new"]
    assert [r.listing_key for r in frontier.due("s", day2, 10)] == ["new", "old"]


def test_content_hash_change_detection(frontier: Frontier) -> None:
    frontier.discover("s", [("1", "u")], T0)
    assert frontier.mark_fetched("s", "1", "h1", T0) is True
    assert frontier.mark_fetched("s", "1", "h1", T0) is False
    assert frontier.mark_fetched("s", "1", "h2", T0) is True
    assert frontier.due("s", T0, 10) == []


def test_unknown_key_raises(frontier: Frontier) -> None:
    with pytest.raises(KeyError):
        frontier.mark_fetched("s", "x", "h", T0)
    with pytest.raises(KeyError):
        frontier.mark_failed("s", "x", "e", T0)


def test_failure_backoff_then_dead(tmp_path: Path) -> None:
    f = Frontier.open(tmp_path / "f.db", max_attempts=3)
    f.discover("s", [("1", "u")], T0)
    f.mark_failed("s", "1", "boom", T0)
    assert f.due("s", T0 + timedelta(minutes=59), 10) == []
    assert len(f.due("s", T0 + timedelta(hours=1), 10)) == 1
    t1 = T0 + timedelta(hours=1)
    f.mark_failed("s", "1", "boom2", t1)  # second failure: 2h backoff
    assert f.due("s", t1 + timedelta(hours=1, minutes=59), 10) == []
    assert len(f.due("s", t1 + timedelta(hours=2), 10)) == 1
    t2 = t1 + timedelta(hours=2)
    f.mark_failed("s", "1", "boom3", t2)
    assert f.due("s", t2 + timedelta(days=30), 10) == []
    assert f.summary("s") == {"pending": 0, "fetched": 0, "failed": 0, "dead": 1}
    dead = f.dead_letters("s")
    assert [(r.listing_key, r.attempts, r.last_error) for r in dead] == [("1", 3, "boom3")]


def test_success_resets_attempts(frontier: Frontier) -> None:
    frontier.discover("s", [("1", "u")], T0)
    frontier.mark_failed("s", "1", "boom", T0)
    frontier.mark_fetched("s", "1", "h", T0 + timedelta(hours=1))
    (row,) = frontier._conn.execute("SELECT attempts, last_error FROM crawl_frontier")
    assert tuple(row) == (0, None)


def test_next_day_requeues_fetched_rows_only(frontier: Frontier) -> None:
    frontier.discover("s", [("1", "u"), ("2", "u"), ("3", "u")], T0)
    frontier.mark_fetched("s", "1", "h", T0)
    frontier.mark_fetched("s", "2", "h", T0)
    frontier.mark_failed("s", "3", "boom", T0)

    same_day = T0 + timedelta(hours=5)
    frontier.discover("s", [("1", "u"), ("2", "u"), ("3", "u")], same_day)
    assert frontier.summary("s") == {"pending": 0, "fetched": 2, "failed": 1, "dead": 0}

    next_day = T0 + timedelta(days=1)
    frontier.discover("s", [("1", "u"), ("3", "u")], next_day)  # "2" is gone from the site
    assert frontier.summary("s") == {"pending": 1, "fetched": 1, "failed": 1, "dead": 0}
    # "3" was never fetched, so it comes before the re-queued "1"
    assert [r.listing_key for r in frontier.due("s", next_day, 10)] == ["3", "1"]


def test_naive_datetime_rejected(frontier: Frontier) -> None:
    with pytest.raises(ValueError):
        frontier.discover("s", [("1", "u")], datetime(2026, 1, 1))


def test_state_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "f.db"
    f = Frontier.open(path)
    f.discover("s", [("1", "u")], T0)
    f.close()
    assert Frontier.open(path).summary("s")["pending"] == 1
