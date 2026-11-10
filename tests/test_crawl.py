import gzip
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest

from dnprice.ingest.bronze import iter_records
from dnprice.ingest.client import BlockedError, FetchError, RobotsDisallowedError
from dnprice.ingest.crawl import run_crawl
from dnprice.ingest.frontier import Frontier
from dnprice.ingest.sources import ParseError

NOW = datetime(2026, 11, 10, 3, 0, tzinfo=UTC)


class FakeSource:
    """Listing pages list keys separated by spaces; a detail page is just its own text."""

    name = "fake"

    def listing_page_url(self, page: int) -> str:
        return f"list{page}"

    def parse_listing_page(self, html: str) -> dict[str, str]:
        keys = html.split()
        if not keys:
            raise ParseError("empty")
        return {key: f"detail/{key}" for key in keys}

    def extract_payload(self, html: str) -> tuple[Literal["json", "html"], Any]:
        if html == "BROKEN":
            raise ParseError("structure missing")
        if html == "PHONE":
            return "json", {"text": "call 0905 123 456"}
        return "json", {"text": html}


class FakeFetcher:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.requested: list[str] = []

    def get(self, url: str) -> str:
        self.requested.append(url)
        result = self.pages[url]
        if result == "BLOCK":
            raise BlockedError("HTTP 403")
        if result == "ROBOTS":
            raise RobotsDisallowedError("no")
        if result == "FAIL":
            raise FetchError("HTTP 500")
        return result


@pytest.fixture
def frontier(tmp_path: Path) -> Frontier:
    return Frontier.open(tmp_path / "state" / "frontier.db")


def crawl(
    frontier: Frontier,
    fetcher: FakeFetcher,
    tmp_path: Path,
    now: datetime = NOW,
    max_pages: int = 3,
    max_fetch: int | None = None,
) -> Any:
    return run_crawl(
        FakeSource(), fetcher, frontier, tmp_path / "bronze", now, max_pages, max_fetch
    )


def test_happy_path_writes_bronze_for_every_listing(frontier: Frontier, tmp_path: Path) -> None:
    fetcher = FakeFetcher(
        {"list1": "a b", "list2": "c", "detail/a": "A", "detail/b": "B"}
        | {"detail/c": "C", "list3": ""}
    )
    report = crawl(frontier, fetcher, tmp_path)
    assert (report.pages, report.discovered, report.new) == (2, 3, 3)
    assert (report.fetched, report.changed, report.failed, report.dead) == (3, 3, 0, 0)
    assert report.ok and report.error is None
    records = list(iter_records(tmp_path / "bronze", "fake"))
    assert [r["listing_key"] for r in records] == ["a", "b", "c"]
    assert records[0]["payload"] == {"text": "A"}
    assert records[0]["status_code"] == 200
    assert records[0]["fetched_at"] == NOW.isoformat()


def test_stops_at_an_empty_page_after_the_first(frontier: Frontier, tmp_path: Path) -> None:
    fetcher = FakeFetcher({"list1": "a", "list2": "", "detail/a": "A"})
    report = crawl(frontier, fetcher, tmp_path, max_pages=5)
    assert report.pages == 1
    assert fetcher.requested == ["list1", "list2", "detail/a"]


def test_empty_first_page_is_a_failure(frontier: Frontier, tmp_path: Path) -> None:
    report = crawl(frontier, FakeFetcher({"list1": ""}), tmp_path)
    assert report.pages == 0 and not report.ok
    assert report.error is not None and "ParseError" in report.error


def test_max_fetch_limits_detail_requests(frontier: Frontier, tmp_path: Path) -> None:
    fetcher = FakeFetcher({"list1": "a b c", "list2": "", "detail/a": "A", "detail/b": "B"})
    report = crawl(frontier, fetcher, tmp_path, max_fetch=2)
    assert report.fetched == 2
    assert "detail/c" not in fetcher.requested


def test_failures_are_marked_for_retry(frontier: Frontier, tmp_path: Path) -> None:
    fetcher = FakeFetcher(
        {"list1": "a b c d", "list2": "", "detail/a": "FAIL", "detail/b": "BROKEN",
         "detail/c": "PHONE", "detail/d": "D"}
    )  # fmt: skip
    report = crawl(frontier, fetcher, tmp_path)
    assert (report.fetched, report.failed) == (1, 3)
    assert frontier.summary("fake") == {"pending": 0, "fetched": 1, "failed": 3, "dead": 0}
    assert [r["listing_key"] for r in iter_records(tmp_path / "bronze")] == ["d"]
    assert frontier.due("fake", NOW + timedelta(minutes=30), 10) == []
    assert len(frontier.due("fake", NOW + timedelta(hours=2), 10)) == 3


def test_repeated_failures_end_up_dead(tmp_path: Path) -> None:
    frontier = Frontier.open(tmp_path / "f.db", max_attempts=2)
    fetcher = FakeFetcher({"list1": "a", "list2": "", "detail/a": "FAIL"})
    crawl(frontier, fetcher, tmp_path)
    report = crawl(frontier, fetcher, tmp_path, now=NOW + timedelta(hours=2))
    assert (report.failed, report.dead) == (1, 1)


@pytest.mark.parametrize("bad", ["BLOCK", "ROBOTS"])
def test_block_on_a_detail_page_aborts_the_source(
    frontier: Frontier, tmp_path: Path, bad: str
) -> None:
    fetcher = FakeFetcher({"list1": "a b", "list2": "", "detail/a": bad, "detail/b": "B"})
    report = crawl(frontier, fetcher, tmp_path)
    assert report.blocked and not report.ok and report.error is not None
    assert report.fetched == 0 and report.failed == 0
    assert fetcher.requested == ["list1", "list2", "detail/a"]  # nothing after the block
    assert frontier.summary("fake")["pending"] == 2  # not blamed on the listing


def test_block_on_a_listing_page_aborts_the_source(frontier: Frontier, tmp_path: Path) -> None:
    fetcher = FakeFetcher({"list1": "BLOCK"})
    report = crawl(frontier, fetcher, tmp_path)
    assert report.blocked and fetcher.requested == ["list1"]


def test_rerun_on_the_same_day_changes_nothing(frontier: Frontier, tmp_path: Path) -> None:
    pages = {"list1": "a b", "list2": "", "detail/a": "A", "detail/b": "B"}
    crawl(frontier, FakeFetcher(pages), tmp_path)
    files = sorted((tmp_path / "bronze").rglob("*.json.gz"))
    before = [f.read_bytes() for f in files]

    again = FakeFetcher(pages)
    report = crawl(frontier, again, tmp_path)
    assert (report.new, report.fetched) == (0, 0)
    assert again.requested == ["list1", "list2"]

    # Even a lost frontier rewrites identical bytes, so a re-run can never duplicate rows.
    fresh = Frontier.open(tmp_path / "fresh.db")
    crawl(fresh, FakeFetcher(pages), tmp_path)
    assert sorted((tmp_path / "bronze").rglob("*.json.gz")) == files
    assert [f.read_bytes() for f in files] == before
    assert len(list(iter_records(tmp_path / "bronze"))) == 2


def test_next_day_fetches_again_and_keeps_both_days(frontier: Frontier, tmp_path: Path) -> None:
    pages = {"list1": "a", "list2": "", "detail/a": "A"}
    crawl(frontier, FakeFetcher(pages), tmp_path)
    tomorrow = NOW + timedelta(days=1)
    report = crawl(frontier, FakeFetcher(pages), tmp_path, now=tomorrow)
    assert (report.new, report.fetched, report.changed) == (0, 1, 0)
    days = sorted(p.parent.name for p in (tmp_path / "bronze").rglob("a.json.gz"))
    assert days == ["dt=2026-11-10", "dt=2026-11-11"]


def test_changed_counts_only_new_content(frontier: Frontier, tmp_path: Path) -> None:
    crawl(frontier, FakeFetcher({"list1": "a", "list2": "", "detail/a": "A"}), tmp_path)
    report = crawl(
        frontier,
        FakeFetcher({"list1": "a", "list2": "", "detail/a": "A2"}),
        tmp_path,
        now=NOW + timedelta(days=1),
    )
    assert report.changed == 1


def test_gzip_files_are_valid(frontier: Frontier, tmp_path: Path) -> None:
    crawl(frontier, FakeFetcher({"list1": "a", "list2": "", "detail/a": "A"}), tmp_path)
    (path,) = (tmp_path / "bronze").rglob("a.json.gz")
    assert gzip.decompress(path.read_bytes()).startswith(b"{")
