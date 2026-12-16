"""IPv6 / IPv4 network check.

On some networks IPv6 addresses resolve but don't route. Browsers quietly fall
back to IPv4, but Python libraries (yt-dlp, requests, the Anthropic SDK's httpx)
wait for each IPv6 connection to time out first, which turns a 5-minute scan
into hours. `apply()` detects that and makes the whole process use IPv4.
"""
from __future__ import annotations

import logging
import os
import socket
from dataclasses import dataclass

log = logging.getLogger(__name__)

PROBE_HOSTS = ("www.youtube.com", "www.tiktok.com", "api.anthropic.com")
PROBE_TIMEOUT = 3.0
_PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
_real_getaddrinfo = socket.getaddrinfo
_forced = False


@dataclass
class ProbeResult:
    host: str
    ipv4: str          # "ok", "fail: <reason>", "no address"
    ipv6: str


def _tcp(host: str, family: int) -> str:
    try:
        infos = _real_getaddrinfo(host, 443, family, socket.SOCK_STREAM)
    except socket.gaierror:
        return "no address"
    if not infos:
        return "no address"
    addr = infos[0][4]
    try:
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.settimeout(PROBE_TIMEOUT)
            s.connect(addr)
        return "ok"
    except OSError as e:
        return f"fail: {type(e).__name__}"


def probe(hosts: tuple[str, ...] = PROBE_HOSTS) -> list[ProbeResult]:
    return [ProbeResult(h, _tcp(h, socket.AF_INET), _tcp(h, socket.AF_INET6)) for h in hosts]


def proxy_in_use() -> bool:
    return any(os.environ.get(v) for v in _PROXY_VARS)


def force_ipv4() -> None:
    """Make every library in this process resolve hostnames to IPv4 only."""
    global _forced
    if _forced:
        return

    def ipv4_only(host, port, family=0, type=0, proto=0, flags=0):
        if family in (0, socket.AF_UNSPEC):
            family = socket.AF_INET
        return _real_getaddrinfo(host, port, family, type, proto, flags)

    socket.getaddrinfo = ipv4_only
    _forced = True


def apply(setting: str = "auto", proxy_url: str | None = None) -> str:
    """Apply the [network].ip_version setting. Returns a one-line description."""
    setting = str(setting).lower()
    if setting == "4":
        force_ipv4()
        return "IPv4 forced by config"
    if setting in ("6", "any", "off"):
        return "IPv4/IPv6 left to the system"
    if proxy_url or proxy_in_use():
        return "IP version left to the proxy"
    results = probe(PROBE_HOSTS[:1])
    r = results[0]
    if r.ipv4 == "ok" and r.ipv6.startswith("fail"):
        force_ipv4()
        return "IPv6 is broken on this network; switched to IPv4"
    return "IPv4/IPv6 both fine" if r.ipv6 == "ok" else "IPv6 unavailable; system uses IPv4"
