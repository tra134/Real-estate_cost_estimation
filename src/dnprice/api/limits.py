"""Serving guards: a per-client token-bucket rate limiter and a small LRU cache.

Both are in-memory, thread-safe and stdlib only. They protect one process; if the service is
ever run with several workers each worker keeps its own buckets and cache.
"""

import math
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

RATE_CHAT_ENV = "DNPRICE_RATE_LIMIT_CHAT"
RATE_DEFAULT_ENV = "DNPRICE_RATE_LIMIT_DEFAULT"
CACHE_SIZE_ENV = "DNPRICE_PREDICT_CACHE_SIZE"
# Name of a header that a trusted reverse proxy sets to the real client IP (for example
# `Fly-Client-IP` on Fly.io). Set it only behind such a proxy: anyone can send the header.
CLIENT_IP_HEADER_ENV = "DNPRICE_CLIENT_IP_HEADER"
DEFAULT_RATE_CHAT = 10  # requests per minute per client
DEFAULT_RATE_DEFAULT = 120
DEFAULT_CACHE_SIZE = 1024
MAX_CLIENTS = 10_000  # hard bound on tracked clients
SWEEP_EVERY_S = 60.0
EXEMPT_PATHS = frozenset({"/healthz"})
LIMIT_MESSAGE = "Bạn gửi yêu cầu quá nhanh. Vui lòng thử lại sau {seconds} giây."


def env_int(name: str, default: int) -> int:
    """Read a non-negative integer env var; bad or negative values fall back to the default."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


class TokenBucketLimiter:
    """Token buckets keyed by client. `per_minute` tokens refill evenly; burst equals one minute."""

    def __init__(
        self,
        per_minute: int,
        *,
        max_clients: int = MAX_CLIENTS,
        sweep_every_s: float = SWEEP_EVERY_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.capacity = float(per_minute)
        self.rate = per_minute / 60.0  # tokens per second
        self.max_clients = max_clients
        self.sweep_every_s = sweep_every_s
        self._clock = clock
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()  # key -> (tokens, t)
        self._last_sweep = clock()
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.capacity > 0

    def __len__(self) -> int:
        return len(self._buckets)

    def acquire(self, key: str) -> float:
        """Take one token. Returns 0.0 if allowed, else the seconds until a token is free."""
        if not self.enabled:
            return 0.0
        with self._lock:
            now = self._clock()
            self._sweep(now)
            tokens, last = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.rate)
            if tokens >= 1.0:
                self._buckets[key] = (tokens - 1.0, now)
                wait = 0.0
            else:
                self._buckets[key] = (tokens, now)
                wait = (1.0 - tokens) / self.rate
            self._buckets.move_to_end(key)
            while len(self._buckets) > self.max_clients:
                self._buckets.popitem(last=False)  # least recently seen client
            return wait

    def _sweep(self, now: float) -> None:
        """Drop buckets idle long enough to have refilled: they equal a fresh bucket anyway."""
        if now - self._last_sweep < self.sweep_every_s:
            return
        self._last_sweep = now
        full_after = self.capacity / self.rate
        idle = [k for k, (_, t) in self._buckets.items() if now - t >= full_after]
        for k in idle:
            del self._buckets[k]


class RateLimitMiddleware:
    """Pure ASGI middleware: one limiter for /chat, one for everything else, /healthz exempt.

    By default the client is the socket peer. Behind a reverse proxy every request comes from the
    proxy, so `client_ip_header` names a header the proxy overwrites with the real client IP.
    X-Forwarded-For is never used: its left part comes from the client and can be forged.
    """

    def __init__(
        self,
        app: ASGIApp,
        chat: TokenBucketLimiter,
        default: TokenBucketLimiter,
        client_ip_header: str | None = None,
    ) -> None:
        self.app = app
        self.chat = chat
        self.default = default
        self.client_ip_header = client_ip_header.strip().lower() if client_ip_header else None

    def client_key(self, scope: Scope) -> str:
        request = Request(scope)
        if self.client_ip_header:
            value = request.headers.get(self.client_ip_header, "").strip()
            if value:
                return value
        client = request.client
        return client.host if client else "unknown"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        if path in EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return
        limiter = self.chat if path == "/chat" else self.default
        wait = limiter.acquire(self.client_key(scope))
        if wait > 0:
            seconds = max(1, math.ceil(wait))
            response = JSONResponse(
                {"detail": LIMIT_MESSAGE.format(seconds=seconds)},
                status_code=429,
                headers={"Retry-After": str(seconds)},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


class LRUCache:
    """Bounded least-recently-used cache. `maxsize` 0 disables it."""

    def __init__(self, maxsize: int) -> None:
        self.maxsize = maxsize
        self._data: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._data)

    def get(self, key: str) -> Any | None:
        with self._lock:
            if key not in self._data:
                return None
            self._data.move_to_end(key)
            return self._data[key]

    def put(self, key: str, value: Any) -> None:
        if self.maxsize <= 0:
            return
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
