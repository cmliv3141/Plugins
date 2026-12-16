"""Reddit and Discord pain-point monitor.

Finds the questions producers keep asking ("how do I mix sub bass", "tearout
flow sounds empty") so video concepts can answer real problems.

Reddit: works without credentials through the public JSON endpoints, but Reddit
throttles anonymous clients hard. Set REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET
(a free "script" app at https://www.reddit.com/prefs/apps) for reliable access.

Discord: reads recent messages from channels your own bot has been added to.
Set DISCORD_BOT_TOKEN and list channel IDs in the profile. Only use it on servers
where you have permission to run a bot.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any

import requests

from models import PainPoint

from .errors import RateLimited, ScrapeError

log = logging.getLogger(__name__)

USER_AGENT = "TrendHook/1.0 (local content-research tool)"
TIMEOUT = 20

QUESTION_START = re.compile(
    r"^\s*(how|why|what|which|is|are|can|does|do|should|any(one)?|help|need help|struggling|tips?|question)\b",
    re.I,
)
COMPLAINT_WORDS = re.compile(
    r"\b(muddy|thin|weak|empty|harsh|clipping|phasing|can't|cant|struggl\w*|stuck|help|sounds? (bad|off|cheap)|not hitting)\b",
    re.I,
)

# Topic tags map a question to a sound-design / mixing theme.
TOPICS: dict[str, tuple[str, ...]] = {
    "sub bass / low end": ("sub", "low end", "low-end", "808", "bass mono", "kick and bass", "sidechain"),
    "mid-bass growls & resampling": ("growl", "resampl", "mid bass", "midbass", "wobble", "wub", "yoi", "neuro"),
    "tearout / riddim flow": ("tearout", "riddim", "flow", "drop sounds empty", "groove", "switch up", "switchup"),
    "OTT & multiband compression": ("ott", "multiband", "compress", "squash"),
    "mixing & loudness": ("mix", "master", "loud", "lufs", "limiter", "clipping", "clipper", "headroom", "muddy"),
    "synthesis (Serum/Vital)": ("serum", "vital", "wavetable", "fm ", "phaseplant", "phase plant", "synth"),
    "drums & transients": ("snare", "drum", "kick", "transient", "punch", "hats"),
    "arrangement & finishing tracks": ("arrange", "finish", "build up", "buildup", "intro", "structure", "writer's block", "loop"),
    "career & promotion": ("release", "label", "promot", "spotify", "tiktok", "followers", "gig", "booking", "algorithm"),
    "DJing & performance": ("dj", "transition", "set", "rekordbox", "serato", "cdj", "crowd"),
}


def tag_topic(text: str) -> str:
    t = text.lower()
    best, hits = "general production", 0
    for topic, words in TOPICS.items():
        n = sum(1 for w in words if w in t)
        if n > hits:
            best, hits = topic, n
    return best


def is_pain_point(title: str, body: str = "") -> bool:
    return "?" in title or bool(QUESTION_START.match(title)) or bool(COMPLAINT_WORDS.search(f"{title} {body[:300]}"))


def _check(resp: requests.Response, what: str) -> None:
    if resp.status_code == 429:
        raise RateLimited(f"{what}: HTTP 429 (retry after {resp.headers.get('retry-after', '?')}s)")
    if resp.status_code in (401, 403):
        raise ScrapeError(f"{what}: HTTP {resp.status_code} (blocked or credentials missing)")
    if resp.status_code >= 400:
        raise ScrapeError(f"{what}: HTTP {resp.status_code}")


class RedditClient:
    def __init__(self, client_id: str | None = None, client_secret: str | None = None, proxy=None):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        _use_proxy(self.session, proxy)
        self.base = "https://www.reddit.com"
        self._client_id, self._client_secret = client_id, client_secret
        self._authed = False
        self._auth_lock = threading.Lock()

    def _auth(self) -> None:
        with self._auth_lock:
            self._auth_locked()

    def _auth_locked(self) -> None:
        if self._authed or not (self._client_id and self._client_secret):
            return
        try:
            r = self.session.post(
                "https://www.reddit.com/api/v1/access_token",
                auth=(self._client_id, self._client_secret),
                data={"grant_type": "client_credentials"},
                timeout=TIMEOUT,
            )
        except requests.RequestException as e:
            raise ScrapeError(f"Reddit auth failed: {e}") from e
        _check(r, "Reddit auth")
        token = r.json().get("access_token")
        if not token:
            raise ScrapeError("Reddit auth returned no token; check REDDIT_CLIENT_ID / SECRET")
        self.session.headers["Authorization"] = f"bearer {token}"
        self.base = "https://oauth.reddit.com"
        self._authed = True

    def top_posts(self, subreddit: str, window: str = "week", limit: int = 50) -> list[dict[str, Any]]:
        self._auth()
        url = f"{self.base}/r/{subreddit}/top" + ("" if self._authed else ".json")
        try:
            r = self.session.get(url, params={"t": window, "limit": min(limit, 100), "raw_json": 1}, timeout=TIMEOUT)
        except requests.RequestException as e:
            raise ScrapeError(f"r/{subreddit}: {e}") from e
        _check(r, f"r/{subreddit}")
        try:
            children = r.json()["data"]["children"]
        except (ValueError, KeyError) as e:
            raise ScrapeError(f"r/{subreddit}: unexpected response (HTML login wall?)") from e
        return [c["data"] for c in children if c.get("kind") == "t3"]


_ATOM = "{http://www.w3.org/2005/Atom}"


def _rss_posts(session: requests.Session, subreddit: str, window: str, limit: int) -> list[dict[str, Any]]:
    """Reddit's RSS feed often works when the JSON API answers 403 (it blocks
    anonymous JSON from many company and cloud networks). It has no scores, so
    posts keep Reddit's own top order instead."""
    import html
    import xml.etree.ElementTree as ET

    url = f"https://www.reddit.com/r/{subreddit}/top/.rss"
    try:
        r = session.get(url, params={"t": window, "limit": min(limit, 100)}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise ScrapeError(f"r/{subreddit} RSS: {e}") from e
    _check(r, f"r/{subreddit} RSS")
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError as e:
        raise ScrapeError(f"r/{subreddit} RSS: not a feed (login wall?)") from e
    entries = root.findall(f"{_ATOM}entry")
    posts = []
    for rank, e in enumerate(entries):
        content = e.findtext(f"{_ATOM}content") or ""
        text = re.sub(r"<[^>]+>", " ", html.unescape(content))
        text = re.sub(r"\s+", " ", text).replace("submitted by", "").strip()
        link = e.find(f"{_ATOM}link")
        posts.append({
            "title": e.findtext(f"{_ATOM}title") or "",
            "selftext": text[:600],
            "permalink": (link.get("href") if link is not None else "").replace("https://www.reddit.com", ""),
            "score": len(entries) - rank,      # RSS has no score; keep the feed's top order
            "num_comments": 0,
        })
    return posts


def scrape_subreddit(client: RedditClient, subreddit: str, window: str, limit: int) -> list[PainPoint]:
    out = []
    try:
        posts = client.top_posts(subreddit, window, limit)
    except ScrapeError as e:
        if "HTTP 403" not in str(e) or client._authed:
            raise
        posts = _rss_posts(client.session, subreddit, window, limit)
    for p in posts:
        title, body = p.get("title", ""), p.get("selftext", "")
        if p.get("stickied") or not is_pain_point(title, body):
            continue
        out.append(
            PainPoint(
                source=f"reddit:r/{subreddit}",
                title=title.strip(),
                body=body.strip()[:600],
                url="https://www.reddit.com" + p.get("permalink", ""),
                score=int(p.get("score") or 0),
                num_comments=int(p.get("num_comments") or 0),
                topic=tag_topic(f"{title} {body}"),
            )
        )
    return out


def _use_proxy(session: requests.Session, proxy) -> None:
    """Apply a proxy.ProxySetting: an explicit proxy, forced direct, or env defaults."""
    if proxy is None:
        return
    if proxy.url:
        session.proxies.update(proxy.requests_proxies())
    elif proxy.forced_direct:
        session.trust_env = False


def scrape_discord_channel(token: str, channel_id: str, limit: int = 100, proxy=None) -> list[PainPoint]:
    url = f"https://discord.com/api/v10/channels/{channel_id}/messages"
    session = requests.Session()
    _use_proxy(session, proxy)
    try:
        r = session.get(
            url,
            headers={"Authorization": f"Bot {token}", "User-Agent": USER_AGENT},
            params={"limit": min(limit, 100)},
            timeout=TIMEOUT,
        )
    except requests.RequestException as e:
        raise ScrapeError(f"Discord {channel_id}: {e}") from e
    _check(r, f"Discord channel {channel_id}")
    out = []
    for m in r.json():
        text = (m.get("content") or "").strip()
        if len(text) < 15 or not is_pain_point(text):
            continue
        reactions = sum(x.get("count", 0) for x in m.get("reactions", []) or [])
        out.append(
            PainPoint(
                source=f"discord:{channel_id}",
                title=text[:200],
                body=text[200:800],
                url=f"https://discord.com/channels/{m.get('guild_id', '@me')}/{channel_id}/{m.get('id')}",
                score=reactions,
                num_comments=int((m.get("thread") or {}).get("message_count") or 0),
                topic=tag_topic(text),
            )
        )
    return out


def rank_pain_points(points: list[PainPoint], top_n: int = 15) -> list[PainPoint]:
    """Most-discussed first, de-duplicated by normalised title."""
    seen, ranked = set(), []
    for p in sorted(points, key=lambda p: p.score + 2 * p.num_comments, reverse=True):
        key = re.sub(r"\W+", " ", p.title.lower()).strip()[:80]
        if key in seen:
            continue
        seen.add(key)
        ranked.append(p)
    return ranked[:top_n]


def polite_pause(seconds: float = 1.5) -> None:
    time.sleep(seconds)
