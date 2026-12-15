"""Create a real Spotify playlist from the latest BassRadar results.

One-time setup:

1. Create an app at https://developer.spotify.com/dashboard
2. Add the redirect URI ``http://127.0.0.1:8888/callback`` (Spotify requires
   the loopback IP, not ``localhost``)
3. Put the app's Client ID in ``config.yaml`` (``spotify.client_id``) or the
   ``BASSRADAR_SPOTIFY_CLIENT_ID`` env var

Then ``python bassradar.py export-spotify [--tier 2] [--min-velocity 50]``.
The first run opens a browser to log in (Authorization Code + PKCE, no client
secret needed); the refresh token is cached in ``data/spotify_token.json``.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

log = logging.getLogger("bassradar.spotify")

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = "playlist-modify-private playlist-modify-public"
_TRACK_ID = re.compile(r"open\.spotify\.com/(?:intl-\w+/)?track/(\w+)")


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _wait_for_code(redirect_uri: str, state: str, timeout: float = 180) -> str:
    parsed = urlparse(redirect_uri)
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            qs = parse_qs(urlparse(self.path).query)
            if qs.get("state", [""])[0] == state and "code" in qs:
                result["code"] = qs["code"][0]
                body = b"<h2>BassRadar is connected to Spotify. You can close this tab.</h2>"
            else:
                result["error"] = qs.get("error", ["invalid response"])[0]
                body = b"<h2>Spotify authorization failed. Check the terminal.</h2>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = HTTPServer((parsed.hostname or "127.0.0.1", parsed.port or 8888), Handler)
    server.timeout = 1
    thread = threading.Thread(target=lambda: [server.handle_request() for _ in range(int(timeout))], daemon=True)
    thread.start()
    deadline = time.time() + timeout
    while time.time() < deadline and not result:
        time.sleep(0.25)
    server.server_close()
    if "code" not in result:
        raise RuntimeError(f"Spotify authorization failed: {result.get('error', 'timed out')}")
    return result["code"]


class SpotifyExporter:
    def __init__(self, config: dict[str, Any], data_dir: Path):
        self.cfg = config.get("spotify", {})
        self.client_id = self.cfg.get("client_id")
        self.redirect_uri = self.cfg.get("redirect_uri", "http://127.0.0.1:8888/callback")
        self.token_path = data_dir / "spotify_token.json"
        if not self.client_id:
            raise SystemExit("Set spotify.client_id in config.yaml or BASSRADAR_SPOTIFY_CLIENT_ID (see README).")

    # ------------------------------------------------------------- auth
    def _save(self, token: dict[str, Any]) -> dict[str, Any]:
        token["expires_at"] = time.time() + int(token.get("expires_in", 3600)) - 60
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(json.dumps(token))
        try:
            self.token_path.chmod(0o600)
        except OSError:
            pass
        return token

    async def _access_token(self, http: httpx.AsyncClient) -> str:
        token: dict[str, Any] = {}
        if self.token_path.exists():
            token = json.loads(self.token_path.read_text())
            if token.get("expires_at", 0) > time.time():
                return token["access_token"]
            if token.get("refresh_token"):
                resp = await http.post(TOKEN_URL, data={
                    "grant_type": "refresh_token", "refresh_token": token["refresh_token"], "client_id": self.client_id})
                if resp.status_code == 200:
                    new = resp.json()
                    new.setdefault("refresh_token", token["refresh_token"])
                    return self._save(new)["access_token"]

        verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(16)
        url = AUTH_URL + "?" + urlencode({
            "client_id": self.client_id, "response_type": "code", "redirect_uri": self.redirect_uri,
            "code_challenge_method": "S256", "code_challenge": challenge, "scope": SCOPES, "state": state})
        print(f"Opening Spotify login. If no browser opens, visit:\n{url}\n")
        webbrowser.open(url)
        code = _wait_for_code(self.redirect_uri, state)
        resp = await http.post(TOKEN_URL, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri,
            "client_id": self.client_id, "code_verifier": verifier})
        resp.raise_for_status()
        return self._save(resp.json())["access_token"]

    # ----------------------------------------------------------- export
    async def _find(self, http: httpx.AsyncClient, row: dict[str, Any]) -> str | None:
        if row.get("spotify_url"):
            m = _TRACK_ID.search(row["spotify_url"])
            if m:
                return f"spotify:track:{m.group(1)}"
        title = re.sub(r"\s*[\(\[].*?[\)\]]", "", row["title"]).strip()
        for q in (f'track:"{title}" artist:"{row["artist"]}"', f'{row["artist"]} {row["title"]}'):
            resp = await http.get(f"{API}/search", params={"q": q, "type": "track", "limit": 1})
            if resp.status_code == 429:
                await _sleep_retry(resp)
                resp = await http.get(f"{API}/search", params={"q": q, "type": "track", "limit": 1})
            items = resp.json().get("tracks", {}).get("items", []) if resp.status_code == 200 else []
            if items:
                return items[0]["uri"]
        return None

    async def export(self, rows: list[dict[str, Any]]) -> str:
        async with httpx.AsyncClient(timeout=20) as http:
            token = await self._access_token(http)
            http.headers["Authorization"] = f"Bearer {token}"
            uris, missing = [], []
            for row in rows:
                uri = await self._find(http, row)
                (uris.append(uri) if uri else missing.append(f'{row["artist"]} - {row["title"]}'))
            uris = list(dict.fromkeys(uris))
            if not uris:
                raise SystemExit("None of the tracks were found on Spotify (unreleased IDs often aren't).")

            body = {"name": f'{self.cfg.get("playlist_name", "BassRadar")} · {time.strftime("%Y-%m-%d")}',
                    "description": "Breakout tracks detected by BassRadar", "public": bool(self.cfg.get("public"))}
            resp = await http.post(f"{API}/me/playlists", json=body)
            if resp.status_code == 404:  # older API surface
                me = (await http.get(f"{API}/me")).json()
                resp = await http.post(f'{API}/users/{me["id"]}/playlists', json=body)
            resp.raise_for_status()
            playlist = resp.json()

            for i in range(0, len(uris), 100):
                chunk = {"uris": uris[i : i + 100]}
                r = await http.post(f'{API}/playlists/{playlist["id"]}/items', json=chunk)
                if r.status_code == 404:
                    r = await http.post(f'{API}/playlists/{playlist["id"]}/tracks', json=chunk)
                r.raise_for_status()

        url = playlist.get("external_urls", {}).get("spotify", playlist["id"])
        print(f"Added {len(uris)} tracks to {url}")
        if missing:
            print(f"Not found on Spotify ({len(missing)}): " + "; ".join(missing[:15]) + (" ..." if len(missing) > 15 else ""))
        return url


async def _sleep_retry(resp: httpx.Response) -> None:
    await asyncio.sleep(min(float(resp.headers.get("Retry-After", "2")), 30))
