"""Beatport + Bandcamp chart scraper with "Fastest Movers" detection.

Beatport's Top 100 pages are Next.js apps: the full chart is embedded as JSON
in ``<script id="__NEXT_DATA__">``. We walk that JSON for track objects
instead of relying on CSS classes, which change far more often.

Neither store exposes "positions gained in the last 48 hours", so every run
saves a snapshot to SQLite and compares against the oldest snapshot inside the
configured window (``scoring.fastest_mover_window_hours``). Run the scraper at
least daily (see README) for this to work; the first run has no history.
"""

from __future__ import annotations

import json
from typing import Any, Iterator

from bs4 import BeautifulSoup

from core.http import FetchError
from core.matching import track_key
from core.models import TrackSignal, parse_datetime

from .base import BaseScraper

BANDCAMP_DISCOVER = "https://bandcamp.com/api/discover/1/discover_web"


def _walk(node: Any) -> Iterator[Any]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _is_beatport_track(obj: Any) -> bool:
    return (
        isinstance(obj, dict)
        and isinstance(obj.get("name"), str)
        and isinstance(obj.get("artists"), list)
        and ("bpm" in obj or "mix_name" in obj)
    )


class StoreScraper(BaseScraper):
    name = "beatport"  # config section for the Beatport half

    @property
    def bandcamp_cfg(self) -> dict[str, Any]:
        return self.config.get("sources", {}).get("bandcamp", {})

    @property
    def enabled(self) -> bool:
        return bool(self.source_cfg.get("enabled", True) or self.bandcamp_cfg.get("enabled", True))

    async def scrape(self) -> list[TrackSignal]:
        out: list[TrackSignal] = []
        charts = self.source_cfg.get("charts", []) if self.source_cfg.get("enabled", True) else []
        for chart in charts:
            try:
                html = await self.client.get_text(chart["url"])
            except FetchError as exc:
                self.log.warning("chart %s failed: %s", chart.get("name"), exc)
                if exc.status == 403:
                    self.log.error("Beatport refused the request (HTTP 403); skipping its other charts. "
                                   "BassRadar doesn't try to get around bot protection; see README "
                                   "'Known limitations'.")
                    break
                continue
            sigs = self.parse_beatport_chart(html, chart.get("name", chart["url"]))
            out += self.apply_movement(f'beatport:{chart.get("name")}', sigs)

        if self.bandcamp_cfg.get("enabled", True):
            for tag in self.bandcamp_cfg.get("tags", []):
                try:
                    sigs = await self.fetch_bandcamp(tag)
                except (FetchError, ValueError) as exc:
                    self.log.warning("bandcamp %s failed: %s", tag, exc)
                    continue
                out += self.apply_movement(f"bandcamp:{tag}", sigs)
        return out

    # ---------------------------------------------------------- movement
    def apply_movement(self, chart: str, signals: list[TrackSignal]) -> list[TrackSignal]:
        if not self.storage:
            return signals
        scoring = self.config.get("scoring", {})
        window = float(scoring.get("fastest_mover_window_hours", 48))
        min_jump = int(scoring.get("fastest_mover_min_jump", 20))
        previous = self.storage.previous_positions(chart, window)
        current: dict[str, int] = {}
        for sig in signals:
            key = track_key(sig.artist, sig.title)
            current[key] = sig.chart_position or 0
            if key in previous:
                sig.chart_previous_position = previous[key]
            elif previous:
                # New entry since last snapshot: treat as entering from 101.
                sig.chart_previous_position = 101
            jump = (sig.chart_previous_position or 0) - (sig.chart_position or 0)
            if sig.chart_previous_position and jump >= min_jump:
                sig.extra["fastest_mover"] = True
        self.storage.record_chart(chart, current)
        return signals

    # ----------------------------------------------------------- beatport
    def parse_beatport_chart(self, html: str, chart_name: str) -> list[TrackSignal]:
        soup = BeautifulSoup(html, "html.parser")
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            raise FetchError("Beatport page has no __NEXT_DATA__ (layout changed or blocked)")
        data = json.loads(script.string)

        # Prefer the longest list of track objects: that's the chart itself.
        best: list[dict[str, Any]] = []
        for node in _walk(data):
            for value in node.values() if isinstance(node, dict) else []:
                if isinstance(value, list) and value and all(_is_beatport_track(v) for v in value):
                    if len(value) > len(best):
                        best = value
        out = []
        for idx, t in enumerate(best, start=1):
            title = t["name"]
            mix = t.get("mix_name")
            if mix and mix.lower() != "original mix":
                title = f"{title} ({mix})"
            key = t.get("key")
            key_name = key.get("name") if isinstance(key, dict) else t.get("key_name") or key
            release = t.get("release") or {}
            image = (release.get("image") or {}).get("uri") if isinstance(release, dict) else None
            slug, tid = t.get("slug"), t.get("id")
            out.append(
                TrackSignal(
                    source="beatport",
                    title=title,
                    artist=", ".join(a.get("name", "") for a in t.get("artists", [])),
                    url=f"https://www.beatport.com/track/{slug}/{tid}" if slug and tid else None,
                    uploaded_at=parse_datetime(t.get("new_release_date") or t.get("publish_date")),
                    chart_name=chart_name,
                    chart_position=t.get("position") or idx,
                    genre=(t.get("genre") or {}).get("name") if isinstance(t.get("genre"), dict) else None,
                    bpm=t.get("bpm"),
                    key=key_name,
                    preview_url=t.get("sample_url"),
                    artwork_url=image,
                )
            )
        return out

    # ----------------------------------------------------------- bandcamp
    async def fetch_bandcamp(self, tag: str) -> list[TrackSignal]:
        payload = {
            "category_id": 0,
            "tag_norm_names": [tag.replace(" ", "-").lower()],
            "geoname_id": 0,
            "slice": "top",
            "time_facet_id": None,
            "cursor": "*",
            "size": 60,
            "include_result_types": ["a", "s"],
        }
        data = await self.client.post_json(BANDCAMP_DISCOVER, payload)
        return self.parse_bandcamp(data, tag)

    @staticmethod
    def parse_bandcamp(data: dict[str, Any], tag: str) -> list[TrackSignal]:
        results = data.get("results") or data.get("items") or []
        out = []
        for idx, r in enumerate(results, start=1):
            title = r.get("title") or r.get("primary_text")
            artist = r.get("band_name") or r.get("secondary_text") or r.get("artist")
            if not title or not artist:
                continue
            featured = r.get("featured_track") or {}
            out.append(
                TrackSignal(
                    source="bandcamp",
                    title=title,
                    artist=artist,
                    url=r.get("item_url") or r.get("item_url_root"),
                    uploaded_at=parse_datetime(r.get("release_date") or r.get("publish_date")),
                    chart_name=f"Bandcamp {tag}",
                    chart_position=idx,
                    genre=tag,
                    preview_url=featured.get("stream_url") if isinstance(featured, dict) else None,
                    artwork_url=r.get("item_image_url") or r.get("image_url"),
                )
            )
        return out
