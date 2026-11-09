"""HTTP client for polite crawling.

It identifies itself honestly, obeys robots.txt and paces requests per host. A block
(HTTP 401/403/451 or a bot challenge) stops immediately and is never retried or worked
around, per plan.md section 3.1.
"""

import time
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit

import httpx
from protego import Protego

AGENT_TOKEN = "DanangPriceResearch"
USER_AGENT = f"{AGENT_TOKEN}/0.1 (non-commercial student project)"

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
BLOCKED_STATUS = {401, 403, 451}
CHALLENGE_MARKERS = ("<title>just a moment", "<title>attention required", "cf-chl")
MAX_REDIRECTS = 5
MAX_RETRY_AFTER_SECONDS = 300.0


class FetchError(Exception):
    """A page could not be fetched."""


class RobotsDisallowedError(FetchError):
    """robots.txt does not allow this URL, or its rules could not be read."""


class BlockedError(FetchError):
    """The site refused automated access."""


class PoliteClient:
    def __init__(
        self,
        min_delay: float = 5.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "vi,en"},
            timeout=30.0,
            follow_redirects=False,
            transport=transport,
        )
        self._min_delay = min_delay
        self._max_retries = max_retries
        self._sleep = sleep
        self._clock = clock
        self._robots: dict[str, Protego | None] = {}
        self._last_request: dict[str, float] = {}

    def close(self) -> None:
        self._http.close()

    def get(self, url: str) -> str:
        """Return the body of `url`, following redirects and checking robots.txt at each hop."""
        for _ in range(MAX_REDIRECTS + 1):
            self._require_allowed(url)
            response = self._request(url)
            if response.is_redirect:
                url = urljoin(url, response.headers["location"])
                continue
            return response.text
        raise FetchError(f"Too many redirects: {url}")

    def _request(self, url: str) -> httpx.Response:
        last_error = "unknown error"
        for attempt in range(self._max_retries + 1):
            if attempt:
                self._sleep(self._backoff(attempt))
            self._pace(url)
            try:
                response = self._http.get(url)
            except httpx.TransportError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                continue
            if response.status_code in BLOCKED_STATUS or _is_challenge(response):
                raise BlockedError(f"HTTP {response.status_code} from {url}")
            if response.status_code in RETRYABLE_STATUS:
                last_error = f"HTTP {response.status_code}"
                wait = _retry_after(response)
                if wait is not None:
                    if wait > MAX_RETRY_AFTER_SECONDS:
                        raise FetchError(f"Retry-After of {wait:.0f}s from {url}")
                    self._sleep(wait)
                continue
            if response.is_redirect or response.is_success:
                return response
            raise FetchError(f"HTTP {response.status_code} from {url}")
        raise FetchError(f"Gave up on {url}: {last_error}")

    def _backoff(self, attempt: int) -> float:
        return float(self._min_delay * 2**attempt)

    def _pace(self, url: str) -> None:
        host = urlsplit(url).netloc
        last = self._last_request.get(host)
        if last is not None:
            remaining = last + self._delay_for(host) - self._clock()
            if remaining > 0:
                self._sleep(remaining)
        self._last_request[host] = self._clock()

    def _delay_for(self, host: str) -> float:
        rules = self._robots.get(host)
        crawl_delay = rules.crawl_delay(AGENT_TOKEN) if rules is not None else None
        return max(self._min_delay, float(crawl_delay or 0.0))

    def _require_allowed(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.netloc not in self._robots:
            self._robots[parts.netloc] = self._load_robots(f"{parts.scheme}://{parts.netloc}")
        rules = self._robots[parts.netloc]
        if rules is not None and not rules.can_fetch(url, AGENT_TOKEN):
            raise RobotsDisallowedError(f"robots.txt disallows {url}")

    def _load_robots(self, origin: str) -> Protego | None:
        """Return parsed rules, or None if the site publishes none (HTTP 404)."""
        url = f"{origin}/robots.txt"
        self._pace(url)
        try:
            response = self._http.get(url, follow_redirects=True)
        except httpx.TransportError as exc:
            raise RobotsDisallowedError(f"Could not read {url}: {exc}") from exc
        if response.status_code in BLOCKED_STATUS or _is_challenge(response):
            raise BlockedError(f"HTTP {response.status_code} from {url}")
        if response.status_code == 404:
            return None
        if not response.is_success:
            raise RobotsDisallowedError(f"HTTP {response.status_code} from {url}")
        return Protego.parse(response.text)


def _is_challenge(response: httpx.Response) -> bool:
    head = response.text[:5000].lower()
    return any(marker in head for marker in CHALLENGE_MARKERS)


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after", "")
    return float(value) if value.isdigit() else None
