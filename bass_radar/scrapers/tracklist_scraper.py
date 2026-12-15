"""1001Tracklists scraper: trending tracks + DJ support from recent sets.

Two passes:

1. **Trending pages** (``sources.tracklists.trending_urls``) - collects the
   track links on the page and any "N supports / played by N DJs" counts.
2. **Recent tracklists** (``sources.tracklists.recent_tracklist_urls``) -
   these are genre index pages listing recent festival/club sets. Each set is
   opened and its tracks are tallied, so DJ support is computed directly:
   *how many different DJs dropped this track*, and at which events.

1001Tracklists changes its markup occasionally and sits behind bot
protection. Selectors below are deliberately loose (several fallbacks per
field). If the site blocks the run, the base class falls back to the last
cached result.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from core.http import FetchError
from core.matching import looks_like_id, split_artist_title, track_key
from core.models import TrackSignal, parse_datetime

from .base import BaseScraper

BASE = "https://www.1001tracklists.com"
_SUPPORT_RE = re.compile(r"(\d[\d,]*)\s*(?:x\s*)?(?:dj\s*)?(?:supports?|plays|played|djs)", re.I)
_PLAYED_BY_RE = re.compile(r"played by\s*(\d[\d,]*)", re.I)
_DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
FESTIVAL_HINTS = re.compile(
    r"festival|lost lands|edc|electric (daisy|forest)|ultra|tomorrowland|bass canyon|wobbleland|"
    r"rampage|let it roll|boomtown|hospitality|creamfields|forbidden kingdom|decadence|countdown|"
    r"red rocks|beyond wonderland|hard summer|global dance|imagine|shambhala|elements",
    re.I,
)


INTERSTITIAL = "you will be forwarded to the requested page"


def _int(text: str) -> int:
    return int(text.replace(",", ""))


class TracklistScraper(BaseScraper):
    name = "tracklists"

    async def scrape(self) -> list[TrackSignal]:
        signals: dict[str, TrackSignal] = {}

        for url in self.source_cfg.get("trending_urls", []):
            try:
                html = await self.client.get_text(url)
            except FetchError as exc:
                self.log.warning("trending page failed: %s", exc)
                continue
            for sig in self.parse_trending(html, source_url=url):
                signals.setdefault(track_key(sig.artist, sig.title), sig)

        set_urls: list[str] = []
        for url in self.source_cfg.get("recent_tracklist_urls", []):
            try:
                html = await self.client.get_text(url)
            except FetchError as exc:
                self.log.warning("tracklist index failed: %s", exc)
                continue
            set_urls += self.parse_tracklist_index(html)
        set_urls = list(dict.fromkeys(set_urls))[: int(self.source_cfg.get("max_tracklists", 15))]

        sets = []
        blocked = 0
        for url in set_urls:
            try:
                sets.append(self.parse_tracklist(await self.client.get_text(url), url))
            except FetchError as exc:
                blocked += "bot-check" in str(exc)
                self.log.warning("tracklist failed: %s", exc)
                if blocked >= 3:
                    self.log.error("1001Tracklists is blocking set pages; stopping early (cached data will be used)")
                    break

        for sig in self.aggregate_sets(sets):
            key = track_key(sig.artist, sig.title)
            existing = signals.get(key)
            if existing:
                existing.dj_support_count = max(existing.dj_support_count or 0, sig.dj_support_count or 0)
                existing.supporting_djs = list(dict.fromkeys(existing.supporting_djs + sig.supporting_djs))
                existing.festival_plays = list(dict.fromkeys(existing.festival_plays + sig.festival_plays))
            else:
                signals[key] = sig
        return list(signals.values())

    # ------------------------------------------------------------- parsers
    def parse_trending(self, html: str, source_url: str = BASE) -> list[TrackSignal]:
        soup = BeautifulSoup(html, "html.parser")
        out: list[TrackSignal] = []
        seen: set[str] = set()
        for link in soup.select('a[href*="/track/"]'):
            href = urljoin(BASE, link.get("href", ""))
            text = link.get_text(" ", strip=True)
            if not text or href in seen or " - " not in text:
                continue
            seen.add(href)
            artist, title = split_artist_title(text)
            container = link.find_parent(class_="bItm") or link.find_parent(["tr", "li"]) or link
            ctx = container.get_text(" ", strip=True)
            count = None
            for rx in (_PLAYED_BY_RE, _SUPPORT_RE):
                m = rx.search(ctx)
                if m:
                    count = _int(m.group(1))
                    break
            out.append(
                TrackSignal(
                    source="1001tracklists",
                    title=title,
                    artist=artist,
                    url=href,
                    dj_support_count=count,
                    is_unreleased_id=looks_like_id(artist, title),
                    extra={"trending_page": source_url},
                )
            )
        return out

    def parse_tracklist_index(self, html: str) -> list[str]:
        soup = BeautifulSoup(html, "html.parser")
        return [
            urljoin(BASE, a["href"])
            for a in soup.select('a[href*="/tracklist/"]')
            if a.get("href") and a.get_text(strip=True)
        ]

    def parse_tracklist(self, html: str, url: str) -> dict[str, Any]:
        soup = BeautifulSoup(html, "html.parser")
        if INTERSTITIAL in html and not soup.select('[itemprop="tracks"], .tlpItem'):
            # Bot-check page: we do not try to get around it.
            raise FetchError(f"1001Tracklists served its bot-check page for {url}")
        heading = soup.select_one("#pageTitle") or soup.find("title") or soup.find("h1")
        page_title = heading.get_text(" ", strip=True) if heading else ""
        dj, _, event = page_title.partition(" @ ")
        dj = re.sub(r"\s*-\s*1001Tracklists.*$", "", dj).strip()
        date_m = _DATE_RE.search(page_title)
        event = _DATE_RE.sub("", event).strip(" ,-")

        tracks: list[tuple[str, str]] = []
        rows: list[Tag] = soup.select('[itemprop="tracks"], .tlpItem, .tlpTog') or []
        for row in rows:
            meta = row.select_one('meta[itemprop="name"]')
            text = meta.get("content") if meta else None
            if not text:
                value = row.select_one(".trackValue, .trackFormat")
                text = value.get_text(" ", strip=True) if value else None
            if text and " - " in text:
                tracks.append(split_artist_title(text))
        return {
            "url": url,
            "dj": dj,
            "event": event,
            "date": parse_datetime(date_m.group(1)) if date_m else None,
            "is_festival": bool(FESTIVAL_HINTS.search(event)),
            "tracks": list(dict.fromkeys(tracks)),
        }

    def aggregate_sets(self, sets: list[dict[str, Any]]) -> list[TrackSignal]:
        djs: dict[str, dict[str, None]] = defaultdict(dict)
        festivals: dict[str, dict[str, None]] = defaultdict(dict)
        names: dict[str, tuple[str, str]] = {}
        for s in sets:
            for artist, title in s["tracks"]:
                key = track_key(artist, title)
                if title.strip().lower() == "id":
                    if artist.strip().lower() == "id":
                        continue  # "ID - ID" can't be matched across sets
                    key += f'#{s["url"]}'  # "Artist - ID": keep per set
                names.setdefault(key, (artist, title))
                if s["dj"]:
                    djs[key].setdefault(s["dj"], None)
                if s["is_festival"] and s["event"]:
                    festivals[key].setdefault(f'{s["dj"]} @ {s["event"]}', None)
        out = []
        for key, (artist, title) in names.items():
            out.append(
                TrackSignal(
                    source="1001tracklists",
                    title=title,
                    artist=artist,
                    dj_support_count=len(djs[key]),
                    supporting_djs=list(djs[key]),
                    festival_plays=list(festivals[key]),
                    is_unreleased_id=looks_like_id(artist, title),
                )
            )
        return out
