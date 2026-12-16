"""Polite async HTTP client: per-host rate limiting, UA rotation, retries."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from .netconfig import resolve_proxy, ssl_verify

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
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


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
        # "auto": try the system default, switch a host to IPv4 after a connect failure.
        # "4": always IPv4. "any": never switch.
        self.ip_mode = str(http_cfg.get("ip_version", "auto")).lower()
        self.dead_after = int(http_cfg.get("host_failure_limit", 3))
        self._client: httpx.AsyncClient | None = None
        self._client_v4: httpx.AsyncClient | None = None
        self._ipv4_hosts: set[str] = set()
        self._host_failures: dict[str, int] = {}
        self.proxy: str | None = None

    def _make_client(self, ipv4: bool) -> httpx.AsyncClient:
        total = float(self.cfg.get("timeout_seconds", 20))
        connect = float(self.cfg.get("connect_timeout_seconds", min(10.0, total)))
        verify = ssl_verify(self.cfg)
        kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(total, connect=connect),
            "follow_redirects": True,
            "headers": {"Accept-Language": "en-US,en;q=0.9"},
            "verify": verify,
            "trust_env": False,  # proxy is resolved explicitly in netconfig
        }
        if self.proxy:
            kwargs["proxy"] = self.proxy
        if ipv4:
            # Binding to 0.0.0.0 makes the OS connect over IPv4 only.
            kwargs["transport"] = httpx.AsyncHTTPTransport(local_address="0.0.0.0", verify=verify)
        return httpx.AsyncClient(**kwargs)

    async def __aenter__(self) -> "PoliteClient":
        self.proxy, source = resolve_proxy(self.cfg)
        if self.proxy:
            log.info("using proxy %s (from %s)", self.proxy, source)
            self.ip_mode = "any"  # the proxy makes the outbound connections
        else:
            log.debug("no proxy (%s); connecting directly", source)
        self._client = self._make_client(ipv4=self.ip_mode == "4")
        return self

    async def __aexit__(self, *exc: Any) -> None:
        for client in (self._client, self._client_v4):
            if client:
                await client.aclose()

    def _client_for(self, host: str) -> httpx.AsyncClient:
        assert self._client is not None, "use 'async with PoliteClient(...)'"
        if host in self._ipv4_hosts:
            if self._client_v4 is None:
                self._client_v4 = self._make_client(ipv4=True)
            return self._client_v4
        return self._client

    @staticmethod
    def describe(exc: BaseException) -> str:
        """httpx timeouts often have an empty message; always include the type."""
        text = str(exc).strip()
        return f"{type(exc).__name__}: {text}" if text else type(exc).__name__

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        host = urlparse(url).hostname or ""
        if self._host_failures.get(host, 0) >= self.dead_after:
            raise FetchError(f"{method} {url} skipped: {host} unreachable earlier in this run")
        headers = dict(kwargs.pop("headers", {}) or {})
        fixed_ua = "User-Agent" in headers  # caller wants a specific UA (e.g. Reddit's API rules)
        last_exc: Exception | None = None

        attempt = 0
        while attempt <= self.max_retries:
            headers.setdefault("Accept", "text/html,application/json;q=0.9,*/*;q=0.8")
            if not fixed_ua:
                headers["User-Agent"] = random.choice(self.user_agents)
            await self.limiter.wait(host)
            client = self._client_for(host)
            try:
                async with self.semaphore:
                    resp = await client.request(method, url, headers=headers, **kwargs)
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                is_connect = isinstance(exc, (httpx.ConnectTimeout, httpx.ConnectError))
                if is_connect and self.ip_mode == "auto" and host not in self._ipv4_hosts:
                    # Classic cause of "everything times out": a broken IPv6 route.
                    # Browsers fall back to IPv4 automatically; httpx doesn't.
                    log.warning("%s: %s; retrying over IPv4", host, self.describe(exc))
                    self._ipv4_hosts.add(host)
                    continue  # immediate retry, doesn't count as an attempt
                if is_connect:
                    self._host_failures[host] = self._host_failures.get(host, 0) + 1
                    if self._host_failures[host] >= self.dead_after:
                        log.error("%s: %d connection failures, skipping it for the rest of this run "
                                  "(run 'py bassradar.py doctor' / 'python bassradar.py doctor' to diagnose)", host, self._host_failures[host])
                        break
                delay = self.backoff * (2**attempt)
                attempt += 1
                if attempt > self.max_retries:
                    break
                log.warning("%s %s failed (%s); retry in %.1fs", method, url, self.describe(exc), delay)
                await asyncio.sleep(delay)
                continue

            self._host_failures[host] = 0
            if resp.status_code in RETRY_STATUSES and attempt < self.max_retries:
                delay = self._retry_after(resp) or self.backoff * (2**attempt)
                log.warning("%s %s -> %s; retry in %.1fs", method, url, resp.status_code, delay)
                attempt += 1
                await asyncio.sleep(delay)
                continue
            if resp.status_code >= 400:
                raise FetchError(f"{method} {url} -> HTTP {resp.status_code}{self.block_hint(resp)}",
                                 status=resp.status_code)
            return resp

        detail = self.describe(last_exc) if last_exc else "no response"
        raise FetchError(f"{method} {url} failed: {detail}")

    @staticmethod
    def block_hint(resp: httpx.Response) -> str:
        """Say who refused a 403: the site's bot protection or a network proxy."""
        if resp.status_code not in (401, 403, 407, 451):
            return ""
        h = {k.lower(): v.lower() for k, v in resp.headers.items()}
        body = resp.text[:3000].lower() if resp.content else ""
        if "cf-ray" in h or "cloudflare" in h.get("server", "") or "cf-mitigated" in h:
            return " (site's Cloudflare bot protection)"
        if "datadome" in h.get("server", "") or "x-datadome" in h or "captcha-delivery" in body:
            return " (site's DataDome bot protection)"
        if "akamai" in h.get("server", "") or "akamaighost" in h.get("server", ""):
            return " (site's Akamai bot protection)"
        if resp.status_code == 407 or any(w in body for w in ("blocked by", "web filter", "policy", "zscaler",
                                                             "mcafee", "bluecoat", "forcepoint")):
            return " (probably your network's proxy/web filter)"
        return ""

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
