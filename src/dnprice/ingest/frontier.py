"""Crawl frontier: which listings to fetch, retry or give up on (plan.md section 5.6).

Phases 0-1 keep this in a SQLite file so the laptop needs no database server. The columns
match the Postgres table planned for phase 2, so the move is mechanical.

Single process only: `due` does not claim rows, so two workers would fetch the same ones.
Postgres adds `SELECT ... FOR UPDATE SKIP LOCKED` for that.

Every method takes `now` (timezone-aware) so tests need no clock. Times are stored as UTC
ISO strings, which sort the same as the instants they describe.

Each crawl day should record one observation per listing still online. `discover` therefore
sends a `fetched` row back to `pending` when it was last fetched on an earlier UTC day.
Failed and dead rows are left alone: retries follow the backoff, dead rows need a human.
"""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Self

PENDING, FETCHED, FAILED, DEAD = "pending", "fetched", "failed", "dead"
STATUSES = (PENDING, FETCHED, FAILED, DEAD)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS crawl_frontier (
    source TEXT NOT NULL,
    listing_key TEXT NOT NULL,
    url TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT,
    status TEXT NOT NULL CHECK (status IN ('pending', 'fetched', 'failed', 'dead')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT,
    last_error TEXT,
    last_fetched_at TEXT,
    PRIMARY KEY (source, listing_key)
)
"""
_COLUMNS = (
    "source, listing_key, url, first_seen_at, last_seen_at, content_hash, status, attempts, "
    "next_retry_at, last_error, last_fetched_at"
)


@dataclass(frozen=True)
class FrontierRow:
    source: str
    listing_key: str
    url: str
    first_seen_at: str
    last_seen_at: str
    content_hash: str | None
    status: str
    attempts: int
    next_retry_at: str | None
    last_error: str | None
    last_fetched_at: str | None


def _ts(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return moment.astimezone(UTC).isoformat()


class Frontier:
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        max_attempts: int = 5,
        backoff_base: timedelta = timedelta(hours=1),
    ) -> None:
        self._conn = conn
        self.max_attempts = max_attempts
        self.backoff_base = backoff_base

    @classmethod
    def open(
        cls,
        path: Path,
        *,
        max_attempts: int = 5,
        backoff_base: timedelta = timedelta(hours=1),
    ) -> Self:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.execute(_SCHEMA)
        conn.commit()
        return cls(conn, max_attempts=max_attempts, backoff_base=backoff_base)

    def close(self) -> None:
        self._conn.close()

    def discover(self, source: str, items: Iterable[tuple[str, str]], now: datetime) -> int:
        """Upsert (listing_key, url) pairs; return how many keys were new."""
        stamp = _ts(now)
        day = stamp[:10]
        new = 0
        with self._conn:
            for key, url in items:
                cur = self._conn.execute(
                    "UPDATE crawl_frontier SET url = ?, last_seen_at = ?, "
                    "status = CASE WHEN status = 'fetched' AND substr(last_fetched_at, 1, 10) < ? "
                    "THEN 'pending' ELSE status END "
                    "WHERE source = ? AND listing_key = ?",
                    (url, stamp, day, source, key),
                )
                if cur.rowcount == 0:
                    self._conn.execute(
                        "INSERT INTO crawl_frontier (source, listing_key, url, first_seen_at, "
                        "last_seen_at, status) VALUES (?, ?, ?, ?, ?, 'pending')",
                        (source, key, url, stamp, stamp),
                    )
                    new += 1
        return new

    def due(self, source: str, now: datetime, limit: int) -> list[FrontierRow]:
        """Pending rows, plus failed rows whose backoff has passed.

        Never-fetched listings come first, then the oldest. With a daily fetch cap smaller
        than the number of listings online, oldest-first alone would spend the whole cap on
        re-observing known listings and never fetch a new one.
        """
        cur = self._conn.execute(
            f"SELECT {_COLUMNS} FROM crawl_frontier WHERE source = ? AND "
            "(status = 'pending' OR (status = 'failed' AND next_retry_at <= ?)) "
            "ORDER BY last_fetched_at IS NOT NULL, first_seen_at, listing_key LIMIT ?",
            (source, _ts(now), limit),
        )
        return [FrontierRow(*row) for row in cur]

    def mark_fetched(self, source: str, key: str, content_hash: str, now: datetime) -> bool:
        """Record a successful fetch; True if the content is new or changed (write Bronze)."""
        row = self._conn.execute(
            "SELECT content_hash FROM crawl_frontier WHERE source = ? AND listing_key = ?",
            (source, key),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown listing {source}/{key}")
        with self._conn:
            self._conn.execute(
                "UPDATE crawl_frontier SET content_hash = ?, status = 'fetched', attempts = 0, "
                "next_retry_at = NULL, last_error = NULL, last_fetched_at = ? "
                "WHERE source = ? AND listing_key = ?",
                (content_hash, _ts(now), source, key),
            )
        return bool(row[0] != content_hash)

    def mark_failed(self, source: str, key: str, error: str, now: datetime) -> None:
        """Count a failure; retry after base * 2^(attempts-1), or go dead at max_attempts."""
        row = self._conn.execute(
            "SELECT attempts FROM crawl_frontier WHERE source = ? AND listing_key = ?",
            (source, key),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown listing {source}/{key}")
        attempts = int(row[0]) + 1
        if attempts >= self.max_attempts:
            status, retry_at = DEAD, None
        else:
            status = FAILED
            retry_at = _ts(now + self.backoff_base * 2 ** (attempts - 1))
        with self._conn:
            self._conn.execute(
                "UPDATE crawl_frontier SET status = ?, attempts = ?, next_retry_at = ?, "
                "last_error = ? WHERE source = ? AND listing_key = ?",
                (status, attempts, retry_at, error, source, key),
            )

    def summary(self, source: str) -> dict[str, int]:
        """Row count per status; every status is present, even at zero."""
        counts = dict.fromkeys(STATUSES, 0)
        for status, n in self._conn.execute(
            "SELECT status, COUNT(*) FROM crawl_frontier WHERE source = ? GROUP BY status",
            (source,),
        ):
            counts[status] = n
        return counts

    def dead_letters(self, source: str) -> list[FrontierRow]:
        cur = self._conn.execute(
            f"SELECT {_COLUMNS} FROM crawl_frontier WHERE source = ? AND status = 'dead' "
            "ORDER BY listing_key",
            (source,),
        )
        return [FrontierRow(*row) for row in cur]
