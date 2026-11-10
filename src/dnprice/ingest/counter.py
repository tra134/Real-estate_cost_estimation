"""Daily count of new listings, used to measure each source's volume.

Only listing IDs and counts are stored. Pages are parsed in memory and discarded.
"""

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from dnprice.ingest.client import BlockedError, FetchError, RobotsDisallowedError
from dnprice.ingest.sources import ParseError, Source

_SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_listings (
    source TEXT NOT NULL,
    listing_key TEXT NOT NULL,
    first_seen_ds TEXT NOT NULL,
    PRIMARY KEY (source, listing_key)
);
CREATE TABLE IF NOT EXISTS daily_counts (
    ds TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    pages INTEGER NOT NULL,
    ids_seen INTEGER NOT NULL,
    new_ids INTEGER NOT NULL,
    is_baseline INTEGER NOT NULL,
    is_truncated INTEGER NOT NULL,
    error TEXT,
    PRIMARY KEY (ds, source)
);
"""

# A successful count is never replaced by a later failure on the same day.
_SAVE_RESULT = """
INSERT INTO daily_counts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (ds, source) DO UPDATE SET
    status = excluded.status, pages = excluded.pages, ids_seen = excluded.ids_seen,
    new_ids = excluded.new_ids, is_baseline = excluded.is_baseline,
    is_truncated = excluded.is_truncated, error = excluded.error
WHERE daily_counts.status != 'ok' OR excluded.status = 'ok'
"""


class Fetcher(Protocol):
    def get(self, url: str) -> str: ...


@dataclass(frozen=True)
class CountResult:
    ds: str
    source: str
    status: str
    pages: int = 0
    ids_seen: int = 0
    new_ids: int = 0
    is_baseline: bool = False
    is_truncated: bool = False
    error: str | None = None


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(_SCHEMA)
    return conn


def count_source(
    conn: sqlite3.Connection, client: Fetcher, source: Source, ds: str, max_pages: int
) -> CountResult:
    """Count one source for one day. Re-running the same day gives the same result."""
    try:
        result = _count(conn, client, source, ds, max_pages)
    except BlockedError as exc:
        result = CountResult(ds, source.name, "blocked", error=str(exc))
    except RobotsDisallowedError as exc:
        result = CountResult(ds, source.name, "disallowed", error=str(exc))
    except (FetchError, ParseError) as exc:
        result = CountResult(ds, source.name, "failed", error=f"{type(exc).__name__}: {exc}")
    conn.execute(
        _SAVE_RESULT,
        (
            result.ds,
            result.source,
            result.status,
            result.pages,
            result.ids_seen,
            result.new_ids,
            int(result.is_baseline),
            int(result.is_truncated),
            result.error,
        ),
    )
    conn.commit()
    return result


def _count(
    conn: sqlite3.Connection, client: Fetcher, source: Source, ds: str, max_pages: int
) -> CountResult:
    known = _known_before(conn, source.name, ds)
    is_baseline = not known
    all_ids: set[str] = set()
    pages = 0
    last_page_all_new = False
    for page in range(1, max_pages + 1):
        html = client.get(source.page_url(page))
        try:
            page_ids = source.parse_ids(html)
        except ParseError:
            if page == 1:
                raise
            break  # An empty page after the first means the results have ended.
        pages += 1
        all_ids |= page_ids
        last_page_all_new = not page_ids & known
        if page_ids <= known:
            break

    # Saved only after every page succeeded, so a failed run leaves no partial state.
    conn.executemany(
        "INSERT OR IGNORE INTO seen_listings VALUES (?, ?, ?)",
        [(source.name, key, ds) for key in all_ids],
    )
    new_ids = conn.execute(
        "SELECT COUNT(*) FROM seen_listings WHERE source = ? AND first_seen_ds = ?",
        (source.name, ds),
    ).fetchone()[0]
    is_truncated = not is_baseline and pages == max_pages and last_page_all_new
    return CountResult(
        ds, source.name, "ok", pages, len(all_ids), new_ids, is_baseline, is_truncated
    )


def _known_before(conn: sqlite3.Connection, source: str, ds: str) -> set[str]:
    rows = conn.execute(
        "SELECT listing_key FROM seen_listings WHERE source = ? AND first_seen_ds < ?",
        (source, ds),
    )
    return {row[0] for row in rows}
