import json
import sqlite3
from pathlib import Path

import pytest

from dnprice.ingest.client import BlockedError, FetchError
from dnprice.ingest.counter import connect, count_source
from dnprice.ingest.sources import (
    ParseError,
    Source,
    parse_mogi_ids,
    parse_muaban_ids,
)


def page_url(page: int) -> str:
    return f"p{page}"


def parse(html: str) -> set[str]:
    return set(html.split())


SOURCE = Source("site", page_url, parse)


class FakeFetcher:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.requested: list[str] = []

    def get(self, url: str) -> str:
        self.requested.append(url)
        result = self.pages[url]
        if result == "BLOCK":
            raise BlockedError("HTTP 403")
        if result == "FAIL":
            raise FetchError("HTTP 500")
        return result


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    return connect(tmp_path / "state" / "counts.db")


def test_first_run_is_a_baseline(conn: sqlite3.Connection) -> None:
    fetcher = FakeFetcher({"p1": "a b", "p2": "c d"})
    result = count_source(conn, fetcher, SOURCE, "2026-11-09", max_pages=2)
    assert (result.status, result.new_ids, result.is_baseline) == ("ok", 4, True)


def test_next_day_counts_only_new_listings_and_stops_early(conn: sqlite3.Connection) -> None:
    count_source(conn, FakeFetcher({"p1": "a b", "p2": "c d"}), SOURCE, "2026-11-09", 2)
    fetcher = FakeFetcher({"p1": "x a", "p2": "b c", "p3": "d e"})
    result = count_source(conn, fetcher, SOURCE, "2026-11-10", max_pages=3)
    assert (result.new_ids, result.pages, result.is_baseline) == (1, 2, False)
    assert fetcher.requested == ["p1", "p2"]


def test_rerunning_a_day_gives_the_same_result(conn: sqlite3.Connection) -> None:
    count_source(conn, FakeFetcher({"p1": "a b"}), SOURCE, "2026-11-09", 1)
    pages = {"p1": "x a", "p2": "b"}
    first = count_source(conn, FakeFetcher(pages), SOURCE, "2026-11-10", 2)
    second = count_source(conn, FakeFetcher(pages), SOURCE, "2026-11-10", 2)
    assert first == second


def test_flags_truncation_when_new_listings_may_continue(conn: sqlite3.Connection) -> None:
    count_source(conn, FakeFetcher({"p1": "a b"}), SOURCE, "2026-11-09", 1)
    result = count_source(conn, FakeFetcher({"p1": "x y"}), SOURCE, "2026-11-10", 1)
    assert result.is_truncated


def test_blocked_source_is_recorded_without_state(conn: sqlite3.Connection) -> None:
    result = count_source(conn, FakeFetcher({"p1": "a", "p2": "BLOCK"}), SOURCE, "2026-11-09", 2)
    assert result.status == "blocked"
    assert conn.execute("SELECT COUNT(*) FROM seen_listings").fetchone()[0] == 0


def test_later_failure_does_not_replace_a_success(conn: sqlite3.Connection) -> None:
    count_source(conn, FakeFetcher({"p1": "a"}), SOURCE, "2026-11-09", 1)
    count_source(conn, FakeFetcher({"p1": "FAIL"}), SOURCE, "2026-11-09", 1)
    row = conn.execute("SELECT status FROM daily_counts WHERE ds = '2026-11-09'").fetchone()
    assert row[0] == "ok"


def test_failure_can_be_replaced_by_a_later_success(conn: sqlite3.Connection) -> None:
    count_source(conn, FakeFetcher({"p1": "FAIL"}), SOURCE, "2026-11-09", 1)
    count_source(conn, FakeFetcher({"p1": "a"}), SOURCE, "2026-11-09", 1)
    row = conn.execute("SELECT status FROM daily_counts WHERE ds = '2026-11-09'").fetchone()
    assert row[0] == "ok"


def test_layout_change_is_recorded_as_failure(conn: sqlite3.Connection) -> None:
    empty = Source("site", page_url, parse_mogi_ids)
    result = count_source(conn, FakeFetcher({"p1": "<html></html>"}), empty, "2026-11-09", 1)
    assert result.status == "failed"
    assert "ParseError" in (result.error or "")


def test_running_out_of_pages_ends_the_count_normally(conn: sqlite3.Connection) -> None:
    source = Source("site", page_url, parse_mogi_ids)
    listing = '<a href="https://mogi.vn/x/nha-id1">x</a>'
    fetcher = FakeFetcher({"p1": listing, "p2": "<html></html>"})
    result = count_source(conn, fetcher, source, "2026-11-09", max_pages=5)
    assert (result.status, result.pages, result.new_ids) == ("ok", 1, 1)


def test_parse_mogi_ids() -> None:
    html = (
        '<a href="https://mogi.vn/quan-hai-chau/mua-nha/nha-dep-id111">x</a>'
        '<a href="https://mogi.vn/quan-son-tra/mua-nha/nha-moi-id222">y</a>'
        '<a href="https://mogi.vn/quan-hai-chau/mua-nha/nha-dep-id111">again</a>'
    )
    assert parse_mogi_ids(html) == {"111", "222"}


def test_parse_muaban_ids() -> None:
    data = {
        "props": {
            "pageProps": {
                "menu": [{"id": 9, "title": "Nhà"}],
                "listings": [
                    {"id": 1, "price": 5, "url": "/a"},
                    {"id": 2, "price": 6, "url": "/b"},
                ],
            }
        }
    }
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
    assert parse_muaban_ids(html) == {"1", "2"}


@pytest.mark.parametrize("html", ["<html></html>", '<script id="__NEXT_DATA__">{}</script>'])
def test_parse_muaban_rejects_changed_layout(html: str) -> None:
    with pytest.raises(ParseError):
        parse_muaban_ids(html)
