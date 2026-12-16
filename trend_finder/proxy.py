"""Proxy and certificate settings.

Python doesn't use the Windows or macOS proxy settings by itself, so on a network
that only allows web traffic through a proxy, every request hangs until it times
out. `resolve()` finds the proxy the same way a browser does:

1. $TRENDHOOK_PROXY, or `[network].proxy` in the profile if it's a URL
   ("none" forces direct connections)
2. HTTPS_PROXY / ALL_PROXY environment variables
3. on Windows, the proxy .NET picks for the URL. That's exactly what PowerShell,
   Edge and Chrome use, including PAC scripts and WPAD auto-detection
4. the system's fixed proxy (Windows "ProxyServer", macOS settings)
5. a PAC script (Windows "AutoConfigURL" / WPAD), via `pypac`

`use_os_certificates()` makes HTTPS trust the operating system's certificate
store (via `truststore`), so a company proxy that inspects HTTPS with its own
certificate doesn't cause certificate errors.

The resolved proxy is used by yt-dlp, the Reddit/Discord clients and the
Anthropic client. HTTP(S) and SOCKS5 proxies both work; SOCKS needs
`pip install pysocks socksio`.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger(__name__)

PAC_PROBE_URL = "https://www.tiktok.com/"
_DIRECT_WORDS = ("none", "direct", "off", "no")


@dataclass(frozen=True)
class ProxySetting:
    url: str | None      # proxy URL, or None for a direct connection
    source: str          # where it came from, for display
    forced_direct: bool = False

    @property
    def masked(self) -> str:
        return mask(self.url) if self.url else "direct"

    def requests_proxies(self) -> dict[str, str] | None:
        return {"http": self.url, "https": self.url} if self.url else None

    def ytdlp_value(self) -> str | None:
        """yt-dlp: a URL, "" for direct, None to let it read env vars."""
        if self.url:
            return self.url
        return "" if self.forced_direct else None


def normalise(proxy: str) -> str:
    proxy = proxy.strip()
    return proxy if "://" in proxy else f"http://{proxy}"


def mask(url: str) -> str:
    """Hide the password in user:pass@host URLs before printing."""
    return re.sub(r"(://[^:/@]+):[^@]*@", r"\1:***@", url)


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


_PS_GET_PROXY = (
    "$u=[Uri]'{url}'; $p=[System.Net.WebRequest]::GetSystemWebProxy(); "
    "if ($p.IsBypassed($u)) {{ 'DIRECT' }} else {{ $p.GetProxy($u).AbsoluteUri }}"
)


def windows_dotnet_proxy(url: str = PAC_PROBE_URL) -> tuple[str | None, str]:
    """Ask Windows (via PowerShell/.NET) which proxy it would use for `url`.

    This is the same lookup Invoke-RestMethod and the browsers do, so it covers
    fixed proxies, PAC scripts and WPAD auto-detection."""
    if sys.platform != "win32":
        return None, ""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_GET_PROXY.format(url=url)],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"Windows proxy lookup failed: {type(e).__name__}"
    if not out or out == "DIRECT":
        return None, "Windows says direct"
    host = urlparse(url).hostname or ""
    parsed = urlparse(out)
    if parsed.hostname and parsed.hostname.lower() == host.lower():
        return None, "Windows says direct"  # GetProxy returns the URL itself when there's no proxy
    return normalise(f"{parsed.scheme}://{parsed.netloc}"), "Windows system proxy (same as PowerShell/browser)"


def system_proxy() -> tuple[str | None, str]:
    """Proxy from env vars or the OS's fixed proxy setting."""
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        if os.environ.get(name):
            return normalise(os.environ[name]), f"environment variable {name}"
    proxies = urllib.request.getproxies()  # includes the Windows registry / macOS settings
    for scheme in ("https", "all", "http"):
        if proxies.get(scheme):
            return normalise(proxies[scheme]), "system proxy setting"
    return None, ""


def pac_proxy(url: str = PAC_PROBE_URL) -> tuple[str | None, str]:
    """Proxy chosen by the system's PAC script, if pypac is installed."""
    try:
        from pypac import get_pac
        from pypac.parser import proxy_url
    except ImportError:
        return None, "pypac not installed"
    try:
        pac = get_pac(timeout=5)
    except Exception as e:  # noqa: BLE001
        return None, f"PAC lookup failed: {e}"
    if pac is None:
        return None, "no PAC script found"
    for choice in pac.find_proxy_for_url(url, urlparse(url).hostname or "").split(";"):
        choice = choice.strip()
        if choice.upper().startswith(("PROXY", "HTTPS", "SOCKS")):
            return proxy_url(choice), "PAC script"
        if choice.upper() == "DIRECT":
            return None, "PAC script says DIRECT"
    return None, "PAC script returned nothing usable"


def resolve(configured: str | None = "auto") -> ProxySetting:
    env = os.environ.get("TRENDHOOK_PROXY", "").strip()
    if env:
        configured, origin = env, "TRENDHOOK_PROXY"
    else:
        origin = "profile [network].proxy"
    value = (configured or "auto").strip()
    if value.lower() in _DIRECT_WORDS:
        return ProxySetting(None, f"{origin} = none", forced_direct=True)
    if value.lower() not in ("auto", "system", ""):
        return ProxySetting(normalise(value), origin)

    url, source = system_proxy()
    if url and source.startswith("environment"):
        return ProxySetting(url, source)
    win_url, win_source = windows_dotnet_proxy()
    if win_url:
        return ProxySetting(win_url, win_source)
    if url:
        return ProxySetting(url, source)
    win = windows_proxy_settings()
    if win.get("AutoConfigURL") or win.get("AutoDetect") or sys.platform == "darwin":
        url, source = pac_proxy()
        if url:
            return ProxySetting(url, source)
        if source == "pypac not installed" and win.get("AutoConfigURL"):
            log.warning("Windows uses a proxy auto-config script (%s) but pypac isn't installed, so "
                        "TrendHook can't read it. Run:  py -m pip install pypac", win["AutoConfigURL"])
    return ProxySetting(None, "no proxy found, connecting directly")


_os_certs = False


def use_os_certificates() -> bool:
    """Trust the OS certificate store for every HTTPS connection in this process."""
    global _os_certs
    if _os_certs:
        return True
    try:
        import truststore
    except ImportError:
        log.info("truststore not installed; using Python's bundled certificates")
        return False
    truststore.inject_into_ssl()
    _os_certs = True
    return True
