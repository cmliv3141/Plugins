"""YouTube scraper (optional) using the official YouTube Data API v3.

Disabled by default. Enable with ``sources.youtube.enabled: true`` and an API
key in ``BASSRADAR_YOUTUBE_API_KEY`` (free from Google Cloud console; a run
costs roughly 100 quota units per genre).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

from core.matching import looks_like_id, split_artist_title
from core.models import TrackSignal, parse_datetime, utcnow

from .base import BaseScraper

API = "https://www.googleapis.com/youtube/v3"


class YouTubeScraper(BaseScraper):
    name = "youtube"

    async def scrape(self) -> list[TrackSignal]:
        key = self.source_cfg.get("api_key")
        if not key:
            self.log.warning("no API key (BASSRADAR_YOUTUBE_API_KEY); skipping")
            return []
        max_age = int(self.config["sources"]["soundcloud"].get("max_age_days", 30))
        after = (utcnow() - timedelta(days=max_age)).strftime("%Y-%m-%dT%H:%M:%SZ")
        ids: list[str] = []
        for genre in self.genres:
            params = {
                "part": "snippet", "q": genre, "type": "video", "videoCategoryId": "10",
                "order": "viewCount", "publishedAfter": after,
                "maxResults": int(self.source_cfg.get("max_results_per_query", 25)), "key": key,
            }
            data = await self.client.get_json(f"{API}/search?{urlencode(params)}")
            ids += [i["id"]["videoId"] for i in data.get("items", []) if i.get("id", {}).get("videoId")]
        ids = list(dict.fromkeys(ids))
        out: list[TrackSignal] = []
        for start in range(0, len(ids), 50):
            params = {"part": "snippet,statistics", "id": ",".join(ids[start : start + 50]), "key": key}
            data = await self.client.get_json(f"{API}/videos?{urlencode(params)}")
            out += [s for s in (self.parse_video(v) for v in data.get("items", [])) if s]
        return out

    def parse_video(self, item: dict[str, Any]) -> TrackSignal | None:
        sn, st = item.get("snippet") or {}, item.get("statistics") or {}
        raw = sn.get("title") or ""
        if not raw or not self.keyword_ok(raw):
            return None
        artist, title = split_artist_title(raw, fallback_artist=sn.get("channelTitle", ""))
        return TrackSignal(
            source="youtube",
            title=title,
            artist=artist,
            url=f"https://www.youtube.com/watch?v={item.get('id')}",
            uploaded_at=parse_datetime(sn.get("publishedAt")),
            plays=int(st["viewCount"]) if st.get("viewCount") else None,
            likes=int(st["likeCount"]) if st.get("likeCount") else None,
            comments=int(st["commentCount"]) if st.get("commentCount") else None,
            artwork_url=((sn.get("thumbnails") or {}).get("medium") or {}).get("url"),
            is_unreleased_id=looks_like_id(artist, title),
            extra={"channel": sn.get("channelTitle")},
        )
