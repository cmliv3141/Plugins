"""Reddit community scraper.

Pulls the top posts of the week from each subreddit and keeps music links
(SoundCloud / Spotify / YouTube / Bandcamp / Beatport) from posts whose
comment-to-upvote ratio is high: lots of discussion relative to votes is a
good sign a track is getting talked about before it blows up.

Works anonymously via the public ``.json`` listings. Reddit throttles
anonymous traffic hard, so for reliable runs create a "script" app at
https://www.reddit.com/prefs/apps and set ``BASSRADAR_REDDIT_CLIENT_ID`` and
``BASSRADAR_REDDIT_CLIENT_SECRET``; the scraper then uses OAuth.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from core.http import FetchError
from core.matching import looks_like_id, split_artist_title
from core.models import TrackSignal, parse_datetime

from .base import BaseScraper

LINK_RE = re.compile(
    r"https?://(?:www\.|m\.|on\.)?(?:soundcloud\.com/[\w\-./]+|open\.spotify\.com/(?:intl-\w+/)?track/\w+|"
    r"(?:youtube\.com/watch\?v=|youtu\.be/|music\.youtube\.com/watch\?v=)[\w\-]+|"
    r"[\w\-]+\.bandcamp\.com/track/[\w\-]+|beatport\.com/track/[\w\-]+/\d+)",
    re.I,
)
# Reddit's API rules ask for a descriptive, stable User-Agent rather than a browser one.
USER_AGENT = "python:bassradar:v1.1 (personal music trend research)"
_BRACKETS = re.compile(r"\s*[\[\(][^\]\)]*[\]\)]\s*$")


class RedditScraper(BaseScraper):
    name = "reddit"

    async def _token(self) -> str | None:
        cid, secret = self.source_cfg.get("client_id"), self.source_cfg.get("client_secret")
        if not (cid and secret):
            return None
        resp = await self.client.request(
            "POST",
            "https://www.reddit.com/api/v1/access_token",
            data={"grant_type": "client_credentials"},
            auth=httpx.BasicAuth(cid, secret),
            headers={"User-Agent": USER_AGENT},
        )
        return resp.json().get("access_token")

    async def scrape(self) -> list[TrackSignal]:
        token = await self._token()
        t = self.source_cfg.get("time_filter", "week")
        limit = int(self.source_cfg.get("limit", 100))
        out: list[TrackSignal] = []
        for sub in self.source_cfg.get("subreddits", []):
            headers = {"User-Agent": USER_AGENT}
            if token:
                url = f"https://oauth.reddit.com/r/{sub}/top?t={t}&limit={limit}&raw_json=1"
                headers["Authorization"] = f"Bearer {token}"
            else:
                url = f"https://www.reddit.com/r/{sub}/top.json?t={t}&limit={limit}&raw_json=1"
            try:
                data = await self.client.get_json(url, headers=headers)
            except FetchError as exc:
                self.log.warning("r/%s failed: %s", sub, exc)
                if exc.status == 403 and not token:
                    self.log.error(
                        "Reddit blocks anonymous requests from this network. Create a free 'script' app at "
                        "https://www.reddit.com/prefs/apps and set BASSRADAR_REDDIT_CLIENT_ID and "
                        "BASSRADAR_REDDIT_CLIENT_SECRET (see README 'Credentials'); skipping Reddit for now.")
                    break
                continue
            except ValueError as exc:  # not JSON (e.g. an HTML error page)
                self.log.warning("r/%s returned unreadable data: %s", sub, exc)
                continue
            out += self.parse_listing(data, sub)
        return out

    def parse_listing(self, data: dict[str, Any], subreddit: str) -> list[TrackSignal]:
        min_ratio = float(self.source_cfg.get("min_comment_ratio", 0.25))
        min_score = int(self.source_cfg.get("min_score", 3))
        out: list[TrackSignal] = []
        for child in (data.get("data") or {}).get("children", []):
            post = child.get("data") or {}
            score = int(post.get("score") or 0)
            n_comments = int(post.get("num_comments") or 0)
            if score < min_score:
                continue
            ratio = n_comments / max(score, 1)
            if ratio < min_ratio:
                continue
            text = " ".join(str(post.get(k) or "") for k in ("url", "url_overridden_by_dest", "selftext"))
            links = list(dict.fromkeys(m.group(0).rstrip(").,") for m in LINK_RE.finditer(text)))
            if not links:
                continue
            raw_title = _BRACKETS.sub("", post.get("title") or "").strip()
            if not self.keyword_ok(raw_title):
                continue
            artist, title = split_artist_title(raw_title)
            permalink = "https://www.reddit.com" + post.get("permalink", "")
            for link in links:
                out.append(
                    TrackSignal(
                        source="reddit",
                        title=title,
                        artist=artist,
                        url=link,
                        uploaded_at=parse_datetime(post.get("created_utc")),
                        community_score=score,
                        community_comments=n_comments,
                        community_url=permalink,
                        genre=post.get("link_flair_text") or None,
                        is_unreleased_id=looks_like_id(artist, title),
                        extra={"subreddit": subreddit, "comment_ratio": round(ratio, 3)},
                    )
                )
        return out
