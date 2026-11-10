from collections.abc import Callable

import httpx
import pytest

from dnprice.ingest.client import (
    USER_AGENT,
    BlockedError,
    FetchError,
    PoliteClient,
    RobotsDisallowedError,
)

ALLOW_ALL = "User-agent: *\nAllow: /\n"
Handler = Callable[[httpx.Request], httpx.Response]


class Harness:
    def __init__(self, page: Handler, robots: str | int = ALLOW_ALL) -> None:
        self.page_requests: list[httpx.Request] = []
        self.sleeps: list[float] = []
        self.now = 0.0

        def handle(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/robots.txt":
                if isinstance(robots, int):
                    return httpx.Response(robots)
                return httpx.Response(200, text=robots)
            self.page_requests.append(request)
            return page(request)

        self.client = PoliteClient(
            min_delay=5.0,
            transport=httpx.MockTransport(handle),
            sleep=self._sleep,
            clock=lambda: self.now,
        )

    def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def ok(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="hello")


def test_identifies_itself_honestly() -> None:
    harness = Harness(ok)
    assert harness.client.get("https://site.test/a") == "hello"
    assert harness.page_requests[0].headers["user-agent"] == USER_AGENT


def test_robots_disallow_prevents_the_request() -> None:
    harness = Harness(ok, robots="User-agent: *\nDisallow: /private/\n")
    with pytest.raises(RobotsDisallowedError):
        harness.client.get("https://site.test/private/a")
    assert harness.page_requests == []


def test_robots_wildcard_rules_are_understood() -> None:
    harness = Harness(ok, robots="User-agent: *\nDisallow: /*gclid=\n")
    with pytest.raises(RobotsDisallowedError):
        harness.client.get("https://site.test/list?gclid=1")


def test_missing_robots_allows_crawling() -> None:
    assert Harness(ok, robots=404).client.get("https://site.test/a") == "hello"


def test_unreadable_robots_stops_crawling() -> None:
    harness = Harness(ok, robots=500)
    with pytest.raises(RobotsDisallowedError):
        harness.client.get("https://site.test/a")
    assert harness.page_requests == []


@pytest.mark.parametrize("status", [401, 403, 451])
def test_blocked_status_is_not_retried(status: int) -> None:
    harness = Harness(lambda _: httpx.Response(status))
    with pytest.raises(BlockedError):
        harness.client.get("https://site.test/a")
    assert len(harness.page_requests) == 1


def test_bot_challenge_with_http_200_counts_as_blocked() -> None:
    harness = Harness(lambda _: httpx.Response(200, text="<title>Just a moment...</title>"))
    with pytest.raises(BlockedError):
        harness.client.get("https://site.test/a")
    assert len(harness.page_requests) == 1


def test_server_errors_are_retried_with_backoff() -> None:
    responses = iter([httpx.Response(503), httpx.Response(200, text="done")])
    harness = Harness(lambda _: next(responses))
    assert harness.client.get("https://site.test/a") == "done"
    assert len(harness.page_requests) == 2
    assert 10.0 in harness.sleeps


def test_gives_up_after_max_retries() -> None:
    harness = Harness(lambda _: httpx.Response(500))
    with pytest.raises(FetchError):
        harness.client.get("https://site.test/a")
    assert len(harness.page_requests) == 4


def test_honours_retry_after() -> None:
    responses = iter([httpx.Response(429, headers={"retry-after": "42"}), httpx.Response(200)])
    harness = Harness(lambda _: next(responses))
    harness.client.get("https://site.test/a")
    assert 42.0 in harness.sleeps


def test_excessive_retry_after_stops() -> None:
    harness = Harness(lambda _: httpx.Response(429, headers={"retry-after": "9999"}))
    with pytest.raises(FetchError):
        harness.client.get("https://site.test/a")
    assert 9999.0 not in harness.sleeps


def test_requests_to_a_host_are_paced() -> None:
    harness = Harness(ok)
    harness.client.get("https://site.test/a")
    harness.client.get("https://site.test/b")
    assert harness.sleeps == [5.0, 5.0]


def test_longer_crawl_delay_is_respected() -> None:
    harness = Harness(ok, robots="User-agent: *\nCrawl-delay: 12\nAllow: /\n")
    harness.client.get("https://site.test/a")
    harness.client.get("https://site.test/b")
    assert harness.sleeps == [12.0, 12.0]


def test_redirect_target_is_checked_against_robots() -> None:
    harness = Harness(
        lambda _: httpx.Response(302, headers={"location": "/private/x"}),
        robots="User-agent: *\nDisallow: /private/\n",
    )
    with pytest.raises(RobotsDisallowedError):
        harness.client.get("https://site.test/a")
    assert len(harness.page_requests) == 1
