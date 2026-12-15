"""SoundCloud tag/genre feed scraper.

Uses SoundCloud's public web API (``api-v2.soundcloud.com``), the same one the
website calls. It needs a ``client_id``; if none is configured, one is
discovered from the site's JavaScript bundles (the standard technique used by
youtube-dl/yt-dlp). Set ``sources.soundcloud.client_id`` or the
``BASSRADAR_SOUNDCLOUD_CLIENT_ID`` env var to skip discovery.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

from core.http import FetchError
from core.matching import looks_like_id, split_artist_title
from core.models import TrackSignal, parse_datetime, utcnow

from .base import BaseScraper

API = "https://api-v2.soundcloud.com"
_SCRIPT_RE = re.compile(r'<script[^>]+src="(https://a-v2\.sndcdn\.com/assets/[^"]+\.js)"')
_CLIENT_ID_RE = re.compile(r'client_id\s*[:=]\s*"?([a-zA-Z0-9]{32})"?')


class SoundCloudScraper(BaseScraper):
    name = "soundcloud"

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.client_id: str | None = self.source_cfg.get("client_id")

    # ------------------------------------------------------------ client_id
    async def discover_client_id(self) -> str:
        html = await self.client.get_text("https://soundcloud.com/")
        scripts = _SCRIPT_RE.findall(html)
        # The id usually lives in one of the last bundles.
        for src in reversed(scripts[-6:]):
            try:
                js = await self.client.get_text(src)
            except FetchError:
                continue
            match = _CLIENT_ID_RE.search(js)
            if match:
                self.log.info("discovered SoundCloud client_id")
                return match.group(1)
        raise FetchError("could not discover SoundCloud client_id; set sources.soundcloud.client_id")

    async def _api(self, url: str) -> dict[str, Any]:
        if not self.client_id:
            self.client_id = await self.discover_client_id()
        sep = "&" if "?" in url else "?"
        try:
            return await self.client.get_json(f"{url}{sep}client_id={self.client_id}")
        except FetchError as exc:
            if "HTTP 401" in str(exc) or "HTTP 403" in str(exc):
                # Stale id: rotate once.
                self.client_id = await self.discover_client_id()
                return await self.client.get_json(f"{url}{sep}client_id={self.client_id}")
            raise

    # --------------------------------------------------------------- scrape
    def _queries(self) -> list[dict[str, str]]:
        max_age = int(self.source_cfg.get("max_age_days", 30))
        created = "last_week" if max_age <= 7 else "last_month"
        queries = [
            {"q": "*", "filter.genre_or_tag": tag.lstrip("#"), "filter.created_at": created}
            for tag in self.genres
        ]
        queries += [{"q": kw, "filter.created_at": created} for kw in self.config.get("keywords", [])]
        return queries

    async def scrape(self) -> list[TrackSignal]:
        limit_per_query = int(self.source_cfg.get("limit_per_tag", 100))
        min_age = timedelta(days=float(self.source_cfg.get("min_age_days", 0)))
        max_age = timedelta(days=float(self.source_cfg.get("max_age_days", 30)))
        now = utcnow()
        seen: set[int] = set()
        out: list[TrackSignal] = []

        for params in self._queries():
            url: str | None = f"{API}/search/tracks?" + urlencode(
                {**params, "limit": min(50, limit_per_query), "offset": 0, "linked_partitioning": 1}
            )
            fetched = 0
            while url and fetched < limit_per_query:
                try:
                    page = await self._api(url)
                except FetchError as exc:
                    self.log.warning("query %s failed: %s", params, exc)
                    break
                items = page.get("collection", [])
                if not items:
                    break
                for item in items:
                    fetched += 1
                    if item.get("kind", "track") != "track" or item.get("id") in seen:
                        continue
                    seen.add(item.get("id"))
                    sig = self.parse_track(item, fallback_tag=params.get("filter.genre_or_tag"))
                    if sig is None or not self.keyword_ok(sig.title):
                        continue
                    if sig.uploaded_at:
                        age = now - sig.uploaded_at
                        if age < min_age or age > max_age:
                            continue
                    out.append(sig)
                url = page.get("next_href")
        return out

    @staticmethod
    def parse_track(item: dict[str, Any], fallback_tag: str | None = None) -> TrackSignal | None:
        raw_title = item.get("title") or ""
        if not raw_title:
            return None
        uploader = (item.get("user") or {}).get("username") or ""
        meta = item.get("publisher_metadata") or {}
        artist, title = split_artist_title(raw_title, fallback_artist=meta.get("artist") or uploader)
        tags = [t.strip('"') for t in re.findall(r'"[^"]+"|\S+', item.get("tag_list") or "")]
        return TrackSignal(
            source="soundcloud",
            title=title,
            artist=artist,
            url=item.get("permalink_url"),
            uploaded_at=parse_datetime(item.get("created_at") or item.get("display_date")),
            plays=item.get("playback_count"),
            likes=item.get("likes_count") if item.get("likes_count") is not None else item.get("favoritings_count"),
            reposts=item.get("reposts_count"),
            comments=item.get("comment_count"),
            genre=item.get("genre") or fallback_tag,
            tags=tags,
            bpm=item.get("bpm") or None,
            key=item.get("key_signature") or None,
            artwork_url=item.get("artwork_url"),
            is_unreleased_id=looks_like_id(artist, title),
            extra={"uploader": uploader, "soundcloud_id": item.get("id")},
        )
