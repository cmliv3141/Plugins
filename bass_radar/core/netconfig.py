"""Work out how this machine reaches the internet: proxy and certificates.

Browsers on work/school networks usually reach the web through a proxy that
Windows (or macOS) hands them, often via an auto-config (PAC) script. Python
does not use those settings by itself, so it tries to connect directly, the
firewall drops the packets, and every request ends in ``ConnectTimeout``.

``resolve_proxy`` finds the proxy the same way the browser does:

1. ``http.proxy`` in config.yaml, if it is a URL (``"none"`` forces direct)
2. ``HTTPS_PROXY`` / ``ALL_PROXY`` environment variables
3. the system's fixed proxy (Windows registry "ProxyServer", macOS settings),
   via ``urllib.request.getproxies``
4. a PAC script (Windows "AutoConfigURL" or WPAD), when the optional
   ``pypac`` package is installed

``ssl_verify`` returns an SSL context that trusts the operating system's
certificate store (via ``truststore``), so proxies that inspect HTTPS with a
company certificate don't cause certificate errors.
"""

from __future__ import annotations

import logging
import os
import ssl
import sys
import urllib.request
from functools import lru_cache
from typing import Any

log = logging.getLogger("bassradar.net")

PROBE_URL = "https://www.beatport.com/"


def _normalise(proxy: str) -> str:
    proxy = proxy.strip()
    return proxy if "://" in proxy else f"http://{proxy}"


def windows_proxy_settings() -> dict[str, Any]:
    """Raw Internet Settings from the Windows registry (empty elsewhere)."""
    if sys.platform != "win32":
        return {}
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
    except OSError:
        return {}
    out: dict[str, Any] = {}
    for name in ("ProxyEnable", "ProxyServer", "ProxyOverride", "AutoConfigURL", "AutoDetect"):
        try:
            out[name] = winreg.QueryValueEx(key, name)[0]
        except OSError:
            pass
    return out


def system_proxy() -> tuple[str | None, str]:
    """Proxy from env vars or the OS's fixed proxy setting."""
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        if os.environ.get(name):
            return _normalise(os.environ[name]), f"env {name}"
    proxies = urllib.request.getproxies()  # includes the Windows registry / macOS settings
    for scheme in ("https", "all", "http"):
        if proxies.get(scheme):
            return _normalise(proxies[scheme]), "system proxy setting"
    return None, ""


def pac_proxy(url: str = PROBE_URL) -> tuple[str | None, str]:
    """Proxy chosen by the system's PAC script, if pypac is installed."""
    try:
        from pypac import get_pac
        from pypac.parser import proxy_url
    except ImportError:
        return None, "pypac not installed"
    try:
        pac = get_pac(timeout=5)
    except Exception as exc:  # noqa: BLE001
        return None, f"PAC lookup failed: {exc}"
    if pac is None:
        return None, "no PAC script found"
    from urllib.parse import urlparse

    for choice in pac.find_proxy_for_url(url, urlparse(url).hostname or "").split(";"):
        choice = choice.strip()
        if choice.upper().startswith(("PROXY", "HTTPS")):
            return proxy_url(choice), "PAC script"
        if choice.upper() == "DIRECT":
            return None, "PAC script says DIRECT"
    return None, "PAC script returned nothing usable"


@lru_cache(maxsize=None)
def _resolve_cached(configured: str | None) -> tuple[str | None, str]:
    if configured and configured.lower() not in ("auto", "system"):
        if configured.lower() in ("none", "direct", "off"):
            return None, "config http.proxy: none"
        return _normalise(configured), "config http.proxy"
    proxy, source = system_proxy()
    if proxy:
        return proxy, source
    win = windows_proxy_settings()
    if win.get("AutoConfigURL") or win.get("AutoDetect") or sys.platform == "darwin":
        proxy, source = pac_proxy()
        if proxy:
            return proxy, source
        if source == "pypac not installed" and win.get("AutoConfigURL"):
            log.warning("Windows uses a proxy auto-config script (%s) but pypac isn't installed, so "
                        "BassRadar can't read it. Run:  py -m pip install pypac", win["AutoConfigURL"])
    return None, "direct"


def resolve_proxy(http_cfg: dict[str, Any]) -> tuple[str | None, str]:
    """(proxy_url or None, human-readable source)."""
    return _resolve_cached(http_cfg.get("proxy") or None)


def ssl_verify(http_cfg: dict[str, Any]) -> ssl.SSLContext | bool:
    if not http_cfg.get("use_system_certificates", True):
        return True
    try:
        import truststore
    except ImportError:
        return True
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
