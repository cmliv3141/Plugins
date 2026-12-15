"""Trend ingestion with graceful fallback.

Every source (platform x hashtag, subreddit, Discord channel) is fetched on its
own. If a live fetch fails for any reason, that one source falls back to its
newest cached snapshot, then to the bundled sample data, so one throttled
platform never kills the whole report.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Callable

from config import SAMPLE_DATA, Config
from models import PainPoint, TrendVideo

from .cache import Cache
from .errors import RateLimited, ScrapeError
from .pain_points import RedditClient, polite_pause, rank_pain_points, scrape_discord_channel, scrape_subreddit
from .shortform import scrape_hashtag

log = logging.getLogger(__name__)


@dataclass
class SourceStatus:
    source: str
    status: str            # "live" | "cache" | "sample" | "failed"
    count: int = 0
    fetched_at: str = ""
    error: str = ""


@dataclass
class IngestResult:
    videos: list[TrendVideo] = field(default_factory=list)
    pain_points: list[PainPoint] = field(default_factory=list)
    sources: list[SourceStatus] = field(default_factory=list)

    @property
    def any_live(self) -> bool:
        return any(s.status == "live" for s in self.sources)


def _sample() -> dict:
    try:
        return json.loads(SAMPLE_DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"videos": [], "pain_points": []}


def _with_fallback(
    *,
    cache: Cache,
    kind: str,
    key: str,
    live: Callable[[], list[dict]] | None,
    sample: Callable[[], list[dict]],
    result: IngestResult,
) -> list[dict]:
    err = ""
    if live is not None:
        try:
            items = live()
            cache.save(kind, key, items)
            result.sources.append(SourceStatus(key, "live", len(items), "now"))
            return items
        except RateLimited as e:
            err = f"rate limited: {e}"
        except ScrapeError as e:
            err = str(e)
        except Exception as e:  # never let one source crash the run
            log.exception("unexpected error in %s", key)
            err = f"{type(e).__name__}: {e}"
        err = err.splitlines()[0][:200] if err else ""
    hit = cache.load_latest(kind, key)
    if hit:
        items, stamp = hit
        result.sources.append(SourceStatus(key, "cache", len(items), stamp, err))
        return items
    items = sample()
    if items:
        result.sources.append(SourceStatus(key, "sample", len(items), "bundled sample", err))
        return items
    result.sources.append(SourceStatus(key, "failed", 0, "", err or "no data"))
    return []


def collect_trends(cfg: Config, *, offline: bool = False, progress: Callable[[str], None] | None = None) -> IngestResult:
    """Fetch short-form trend metadata and community pain points.

    offline=True skips the network and uses cache/sample data only.
    """
    cache = Cache(cfg.cache_dir)
    result = IngestResult()
    sample = _sample()
    scan, pp = cfg.scan, cfg.pain_points

    seen: set[tuple[str, str]] = set()
    for platform in scan["platforms"]:
        for tag in scan["hashtags"]:
            key = f"{platform}_{tag}"
            if progress:
                progress(f"{platform} #{tag}")
            live = None if offline else (lambda p=platform, t=tag: [v.to_dict() for v in scrape_hashtag(p, t, scan)])
            items = _with_fallback(
                cache=cache, kind="videos", key=key, live=live, result=result,
                sample=lambda p=platform, t=tag: [v for v in sample["videos"] if v["platform"] == p and v["hashtag"] == t],
            )
            for d in items:
                v = TrendVideo.from_dict(d)
                if (v.platform, v.video_id) not in seen:  # the same video often shows up under several tags
                    seen.add((v.platform, v.video_id))
                    result.videos.append(v)

    reddit = RedditClient(cfg.reddit_client_id, cfg.reddit_client_secret)
    points: list[PainPoint] = []
    for sub in pp["subreddits"]:
        if progress:
            progress(f"r/{sub}")
        live = None if offline else (
            lambda s=sub: [p.to_dict() for p in scrape_subreddit(reddit, s, pp["time_window"], int(pp["posts_per_subreddit"]))]
        )
        items = _with_fallback(
            cache=cache, kind="pain_points", key=f"reddit_{sub}", live=live, result=result,
            sample=lambda s=sub: [p for p in sample["pain_points"] if p["source"] == f"reddit:r/{s}"],
        )
        points += [PainPoint.from_dict(d) for d in items]
        if not offline:
            polite_pause()

    token = cfg.discord_bot_token
    for ch in pp.get("discord_channel_ids") or []:
        if progress:
            progress(f"discord {ch}")
        live = None if (offline or not token) else (lambda c=str(ch): [p.to_dict() for p in scrape_discord_channel(token, c)])
        items = _with_fallback(
            cache=cache, kind="pain_points", key=f"discord_{ch}", live=live, result=result, sample=lambda: [],
        )
        points += [PainPoint.from_dict(d) for d in items]

    result.pain_points = rank_pain_points(points)
    return result
