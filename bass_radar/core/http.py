"""Polite async HTTP client: per-host rate limiting, UA rotation, retries."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any
from urllib.parse import urlparse

import httpx

log = logging.getLogger("bassradar.http")

DEFAULT_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
]

RETRY_STATUSES = {408, 425, 429, 500, 502, 503, 504, 520, 522, 524}


class FetchError(RuntimeError):
    pass


class HostRateLimiter:
    """Enforces a minimum interval between requests to the same host."""

    def __init__(self, intervals: dict[str, float]):
        self.intervals = intervals
        self._locks: dict[str, asyncio.Lock] = {}
        self._last: dict[str, float] = {}

    def _interval_for(self, host: str) -> float:
        for pattern, seconds in self.intervals.items():
            if pattern != "default" and host.endswith(pattern):
                return float(seconds)
        return float(self.intervals.get("default", 1.0))

    async def wait(self, host: str) -> None:
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            interval = self._interval_for(host)
            elapsed = time.monotonic() - self._last.get(host, 0.0)
            if elapsed < interval:
                # A little jitter so we don't look like a metronome.
                await asyncio.sleep(interval - elapsed + random.uniform(0, interval * 0.25))
            self._last[host] = time.monotonic()


class PoliteClient:
    """Thin wrapper around ``httpx.AsyncClient``.

    * rotates User-Agent per request
    * waits per host (``min_interval_seconds`` in config)
    * caps total concurrency
    * retries 429/5xx/network errors with exponential backoff + ``Retry-After``
    """

    def __init__(self, http_cfg: dict[str, Any]):
        self.cfg = http_cfg
        self.user_agents = http_cfg.get("user_agents") or DEFAULT_USER_AGENTS
        self.max_retries = int(http_cfg.get("max_retries", 3))
        self.backoff = float(http_cfg.get("backoff_base_seconds", 2.0))
        self.limiter = HostRateLimiter(http_cfg.get("min_interval_seconds") or {"default": 1.5})
        self.semaphore = asyncio.Semaphore(int(http_cfg.get("max_concurrency", 4)))
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "PoliteClient":
        kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(float(self.cfg.get("timeout_seconds", 20))),
            "follow_redirects": True,
            "headers": {"Accept-Language": "en-US,en;q=0.9"},
        }
        if self.cfg.get("proxy"):
            kwargs["proxy"] = self.cfg["proxy"]
        self._client = httpx.AsyncClient(**kwargs)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._client:
            await self._client.aclose()

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        assert self._client is not None, "use 'async with PoliteClient(...)'"
        host = urlparse(url).hostname or ""
        headers = dict(kwargs.pop("headers", {}) or {})
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            headers.setdefault("Accept", "text/html,application/json;q=0.9,*/*;q=0.8")
            headers["User-Agent"] = random.choice(self.user_agents)
            await self.limiter.wait(host)
            try:
                async with self.semaphore:
                    resp = await self._client.request(method, url, headers=headers, **kwargs)
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                delay = self.backoff * (2**attempt)
                log.warning("%s %s failed (%s); retry in %.1fs", method, url, exc, delay)
                await asyncio.sleep(delay)
                continue

            if resp.status_code in RETRY_STATUSES and attempt < self.max_retries:
                delay = self._retry_after(resp) or self.backoff * (2**attempt)
                log.warning("%s %s -> %s; retry in %.1fs", method, url, resp.status_code, delay)
                await asyncio.sleep(delay)
                continue
            if resp.status_code >= 400:
                raise FetchError(f"{method} {url} -> HTTP {resp.status_code}")
            return resp

        raise FetchError(f"{method} {url} failed after {self.max_retries + 1} attempts: {last_exc}")

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float | None:
        value = resp.headers.get("Retry-After")
        if not value:
            return None
        try:
            return min(float(value), 120.0)
        except ValueError:
            return None

    async def get_text(self, url: str, **kwargs: Any) -> str:
        return (await self.request("GET", url, **kwargs)).text

    async def get_json(self, url: str, **kwargs: Any) -> Any:
        headers = {"Accept": "application/json", **(kwargs.pop("headers", {}) or {})}
        return (await self.request("GET", url, headers=headers, **kwargs)).json()

    async def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
        headers = {"Accept": "application/json", **(kwargs.pop("headers", {}) or {})}
        return (await self.request("POST", url, json=payload, headers=headers, **kwargs)).json()
