"""Source-agnostic daily crawl: discover listings, fetch details, write Bronze (plan.md 5.6).

A source only has to say where its listing pages are, which detail URLs a page links to and
how to cut a scrubbed payload out of a detail page. Everything else (politeness, retries,
Bronze, the frontier) is shared, so a new source is one small class.

Bronze is written on every successful fetch, not only when the content changed, because the
model needs one observation per listing per day. `changed` in the report is informational.

A block or a robots.txt refusal ends the whole source at once: the site said no, so we do not
try other pages, retry later in the same run, or work around it (plan.md 3.1).
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from dnprice.ingest.bronze import BronzeRecord, PiiError, content_hash, write_record
from dnprice.ingest.client import BlockedError, FetchError, RobotsDisallowedError
from dnprice.ingest.frontier import Frontier
from dnprice.ingest.sources import ParseError

_NO_LIMIT = 1_000_000


class Fetcher(Protocol):
    def get(self, url: str) -> str: ...


class DetailSource(Protocol):
    name: str

    @property
    def feeds(self) -> tuple[str, ...]:
        """Independent listing feeds (e.g. Muaban categories); each is paged on its own."""
        ...

    def listing_page_url(self, page: int, feed: int = 0) -> str:
        """URL of page `page` (1-based) of feed number `feed` (an index into `feeds`)."""
        ...

    def parse_listing_page(self, html: str) -> dict[str, str]:
        """Return listing_key -> absolute detail URL; raise ParseError if there are none."""
        ...

    def extract_payload(self, html: str) -> tuple[Literal["json", "html"], Any]:
        """Return the already scrubbed payload to store; raise ParseError if it is missing."""
        ...


@dataclass(frozen=True)
class CrawlReport:
    source: str
    pages: int = 0
    discovered: int = 0
    new: int = 0
    fetched: int = 0
    changed: int = 0
    failed: int = 0
    dead: int = 0
    blocked: bool = False
    error: str | None = None

    @property
    def ok(self) -> bool:
        """False when the site refused us or not even the first listing page could be read."""
        return not self.blocked and self.pages > 0

    def format(self) -> str:
        line = (
            f"{self.source}: pages={self.pages} discovered={self.discovered} new={self.new} "
            f"fetched={self.fetched} changed={self.changed} failed={self.failed} "
            f"dead={self.dead}"
        )
        if self.blocked:
            line += " BLOCKED"
        if self.error:
            line += f" error={self.error}"
        return line


def run_crawl(
    source: DetailSource,
    client: Fetcher,
    frontier: Frontier,
    bronze_root: Path,
    now: datetime,
    max_pages: int,
    max_fetch: int | None,
) -> CrawlReport:
    dead_before = frontier.summary(source.name)["dead"]
    pages = discovered = new = 0
    fetched = changed = failed = 0
    blocked = False
    error: str | None = None

    # `max_pages` applies to each feed, so a source with 3 feeds asks for up to 3 x max_pages
    # listing pages. A feed that fails is noted and the next one still runs.
    try:
        for feed, feed_name in enumerate(source.feeds):
            try:
                for page in range(1, max_pages + 1):
                    html = client.get(source.listing_page_url(page, feed))
                    try:
                        found = source.parse_listing_page(html)
                    except ParseError:
                        if page == 1:
                            raise
                        break  # An empty page after the first means the results have ended.
                    pages += 1
                    discovered += len(found)
                    new += frontier.discover(source.name, found.items(), now)
            except (FetchError, ParseError) as exc:
                if isinstance(exc, BlockedError | RobotsDisallowedError):
                    raise
                # Keep going: other feeds, and older rows that are still due.
                error = error or f"listing page ({feed_name}): {_describe(exc)}"
    except (BlockedError, RobotsDisallowedError) as exc:
        return CrawlReport(source.name, pages, discovered, new, blocked=True, error=_describe(exc))

    limit = _NO_LIMIT if max_fetch is None else max_fetch
    for row in frontier.due(source.name, now, limit):
        try:
            html = client.get(row.url)
            payload_type, payload = source.extract_payload(html)
            record = BronzeRecord(
                source=source.name,
                listing_key=row.listing_key,
                url=row.url,
                fetched_at=now.isoformat(),
                status_code=200,
                content_hash=content_hash(payload),
                payload_type=payload_type,
                payload=payload,
            )
            write_record(bronze_root, record)
        except (BlockedError, RobotsDisallowedError) as exc:
            blocked, error = True, _describe(exc)
            break
        except (FetchError, ParseError, PiiError) as exc:
            frontier.mark_failed(source.name, row.listing_key, _describe(exc), now)
            failed += 1
            continue
        fetched += 1
        if frontier.mark_fetched(source.name, row.listing_key, record["content_hash"], now):
            changed += 1

    dead = frontier.summary(source.name)["dead"] - dead_before
    return CrawlReport(
        source.name, pages, discovered, new, fetched, changed, failed, dead, blocked, error
    )


def _describe(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"
