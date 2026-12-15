"""``python bassradar.py doctor``: find out why requests fail or time out.

For each site BassRadar uses it checks DNS (IPv4 and IPv6 addresses), a TCP
connect over each address family, and one real HTTPS request over the
default route and over IPv4 only. It also prints proxy settings from the
environment and config, which are the other common cause of timeouts.
"""

from __future__ import annotations

import asyncio
import os
import socket
import time
from typing import Any

import httpx

from .http import DEFAULT_USER_AGENTS

HOSTS = {
    "soundcloud.com": "https://soundcloud.com/",
    "api-v2.soundcloud.com": "https://api-v2.soundcloud.com/",
    "www.1001tracklists.com": "https://www.1001tracklists.com/",
    "www.beatport.com": "https://www.beatport.com/",
    "bandcamp.com": "https://bandcamp.com/",
    "www.reddit.com": "https://www.reddit.com/r/realdubstep/top.json?t=week&limit=1",
}
PROXY_VARS = ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy"]


def _resolve(host: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"ipv4": [], "ipv6": []}
    try:
        for family, _, _, _, addr in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
            key = "ipv4" if family == socket.AF_INET else "ipv6"
            if addr[0] not in out[key]:
                out[key].append(addr[0])
    except socket.gaierror as exc:
        out["error"] = [str(exc)]
    return out


async def _tcp(addr: str, timeout: float) -> str:
    start = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(addr, 443), timeout)
        writer.close()
        return f"ok {1000 * (time.monotonic() - start):.0f}ms"
    except asyncio.TimeoutError:
        return f"TIMEOUT after {timeout:.0f}s"
    except OSError as exc:
        return f"error: {exc.strerror or exc}"


async def _https(url: str, ipv4: bool, cfg: dict[str, Any], timeout: float) -> str:
    kwargs: dict[str, Any] = {"timeout": timeout, "follow_redirects": True}
    if cfg.get("proxy"):
        kwargs["proxy"] = cfg["proxy"]
    if ipv4:
        kwargs["transport"] = httpx.AsyncHTTPTransport(local_address="0.0.0.0", proxy=cfg.get("proxy"))
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(**kwargs) as client:
            resp = await client.get(url, headers={"User-Agent": DEFAULT_USER_AGENTS[0]})
        return f"HTTP {resp.status_code} in {1000 * (time.monotonic() - start):.0f}ms"
    except Exception as exc:  # noqa: BLE001
        text = str(exc).strip()
        return f"{type(exc).__name__}{': ' + text[:120] if text else ''}"


async def run_doctor(config: dict[str, Any], timeout: float = 10.0) -> None:
    http_cfg = config.get("http", {})
    print("Proxy settings")
    env = {k: os.environ[k] for k in PROXY_VARS if os.environ.get(k)}
    for k, v in env.items():
        print(f"  env {k}={v}")
    print(f"  config http.proxy={http_cfg.get('proxy')!r}")
    if not env and not http_cfg.get("proxy"):
        print("  none")
    print(f"  config http.ip_version={http_cfg.get('ip_version', 'auto')!r}\n")

    proxied = bool(env.get("HTTPS_PROXY") or env.get("https_proxy") or http_cfg.get("proxy"))
    v6_broken = v4_ok_somewhere = https_ok = False
    for host, url in HOSTS.items():
        print(host)
        addrs = _resolve(host)
        if addrs.get("error"):
            print(f"  DNS: {addrs['error'][0]}" + (" (normal if only the proxy resolves names)" if proxied else ""))
            addrs = {"ipv4": [], "ipv6": []}
        for fam in ("ipv4", "ipv6"):
            if addrs[fam]:
                result = await _tcp(addrs[fam][0], timeout)
                print(f"  {fam} {addrs[fam][0]:<40} TCP {result}")
                if fam == "ipv6" and not result.startswith("ok"):
                    v6_broken = True
                if fam == "ipv4" and result.startswith("ok"):
                    v4_ok_somewhere = True
        default = await _https(url, False, http_cfg, timeout)
        https_ok = https_ok or default.startswith("HTTP ")
        print(f"  HTTPS default route: {default}")
        if not proxied:
            print(f"  HTTPS IPv4 only:     {await _https(url, True, http_cfg, timeout)}")
        print()

    print("Summary")
    if v6_broken and v4_ok_somewhere:
        print("  IPv6 connections fail but IPv4 works. BassRadar now falls back to IPv4 automatically;")
        print("  to skip the first failed attempt, set  http: {ip_version: \"4\"}  in config.yaml.")
    elif proxied and not https_ok:
        print("  Requests go through the proxy shown above and none got an answer. Check that the proxy")
        print("  is running and allows these sites, or unset it (or set http.proxy) if it shouldn't be used.")
    elif not v4_ok_somewhere and not https_ok:
        print("  No site was reachable over IPv4 either. Check the proxy lines above, a firewall or VPN,")
        print("  or whether this machine is online. If you need a proxy, set http.proxy in config.yaml.")
    else:
        print("  Connections work. If runs still time out, raise http.timeout_seconds or check the")
        print("  per-site lines above for HTTP 403/429 (the site is blocking or rate limiting you).")
