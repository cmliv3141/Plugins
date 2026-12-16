"""``python bassradar.py doctor``: find out why requests fail or time out.

Prints how this machine is set up to reach the internet (proxy settings from
config, environment, Windows/macOS and any PAC script), then for each site
BassRadar uses: DNS, a raw TCP connect over IPv4/IPv6, and a real HTTPS
request both directly and through the detected proxy. Ends with a summary.
"""

from __future__ import annotations

import asyncio
import os
import socket
import sys
import time
from typing import Any

import httpx

from .http import DEFAULT_USER_AGENTS
from .netconfig import pac_proxy, resolve_proxy, ssl_verify, system_proxy, windows_proxy_settings

HOSTS = {
    "soundcloud.com": "https://soundcloud.com/",
    "www.1001tracklists.com": "https://www.1001tracklists.com/",
    "www.beatport.com": "https://www.beatport.com/",
    "bandcamp.com": "https://bandcamp.com/",
    "www.reddit.com": "https://www.reddit.com/r/realdubstep/top.json?t=week&limit=1",
}
PROXY_VARS = ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"]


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


async def _https(url: str, proxy: str | None, http_cfg: dict[str, Any], timeout: float) -> str:
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(proxy=proxy, verify=ssl_verify(http_cfg), trust_env=False,
                                     timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": DEFAULT_USER_AGENTS[0]})
        return f"HTTP {resp.status_code} in {1000 * (time.monotonic() - start):.0f}ms"
    except Exception as exc:  # noqa: BLE001
        text = str(exc).strip()
        return f"{type(exc).__name__}{': ' + text[:140] if text else ''}"


async def run_doctor(config: dict[str, Any], timeout: float = 10.0) -> None:
    http_cfg = config.get("http", {})
    print(f"Python {sys.version.split()[0]} on {sys.platform}\n")
    print("Proxy settings")
    print(f"  config http.proxy: {http_cfg.get('proxy')!r}")
    for k in PROXY_VARS:
        if os.environ.get(k):
            print(f"  env {k}={os.environ[k]}")
    win = windows_proxy_settings()
    for k, v in win.items():
        print(f"  Windows {k}: {v}")
    sp, sp_src = system_proxy()
    print(f"  fixed system/env proxy: {sp or 'none'}" + (f" ({sp_src})" if sp else ""))
    if win.get("AutoConfigURL") or win.get("AutoDetect") or sys.platform == "darwin":
        pp, pp_src = pac_proxy()
        print(f"  PAC script proxy: {pp or 'none'} ({pp_src})")
    proxy, source = resolve_proxy(http_cfg)
    print(f"  => BassRadar will use: {proxy or 'DIRECT (no proxy)'}  [{source}]\n")

    direct_ok = proxy_ok = tcp_any_ok = False
    proxy_errors: list[str] = []
    for host, url in HOSTS.items():
        print(host)
        addrs = _resolve(host)
        if addrs.get("error"):
            print(f"  DNS: {addrs['error'][0]}")
        for fam in ("ipv4", "ipv6"):
            if addrs.get(fam):
                result = await _tcp(addrs[fam][0], timeout)
                tcp_any_ok = tcp_any_ok or result.startswith("ok")
                print(f"  TCP {fam} {addrs[fam][0]:<40} {result}")
        direct = await _https(url, None, http_cfg, timeout)
        direct_ok = direct_ok or direct.startswith("HTTP ")
        print(f"  HTTPS direct:      {direct}")
        if proxy:
            via = await _https(url, proxy, http_cfg, timeout)
            proxy_ok = proxy_ok or via.startswith("HTTP ")
            if not via.startswith("HTTP "):
                proxy_errors.append(via)
            print(f"  HTTPS via proxy:   {via}")
        print()

    print("Summary")
    if proxy and proxy_ok:
        print(f"  The proxy {proxy} works. BassRadar uses it automatically, so runs should succeed now.")
    elif proxy:
        print(f"  The proxy {proxy} was found but requests through it failed:")
        print(f"    {proxy_errors[0] if proxy_errors else ''}")
        if any("407" in e for e in proxy_errors):
            print("  407 means the proxy wants a login (common on work Windows machines). Put credentials in")
            print("  the URL (http://user:pass@host:port) in http.proxy, or run a local helper like 'px'.")
        elif any("SSL" in e or "CERTIFICATE" in e.upper() for e in proxy_errors):
            print("  Certificate error: run  py -m pip install truststore  so the Windows certificate store is used.")
    elif direct_ok:
        print("  Direct connections work. If runs still fail, look for HTTP 403/429 above (the site is")
        print("  blocking or rate limiting you) or raise http.timeout_seconds.")
    elif not tcp_any_ok:
        print("  Nothing reaches these sites directly and no proxy was found. The network blocks direct")
        print("  connections (normal on work/school machines) and your browser most likely uses a proxy")
        print("  Python can't see yet.")
        if win.get("AutoConfigURL"):
            print("  - Windows uses a proxy auto-config script: run  py -m pip install pypac  and try again.")
        print("  - Or find the proxy (README > Troubleshooting) and set it in config.yaml:")
        print('      http:\n        proxy: "http://proxy.yourcompany.com:8080"')
        print("  If the sites don't open in your browser either, the network blocks them outright.")
    else:
        print("  TCP connects but HTTPS fails; check the errors above (often a certificate problem:")
        print("  run  py -m pip install truststore).")
