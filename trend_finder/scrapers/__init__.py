"""Trend ingestion with graceful fallback.

Every source (platform x hashtag, subreddit, Discord channel) is fetched on its
own, several at a time. If a live fetch fails, that one source falls back to its
newest cached snapshot, then to the bundled sample data, so one throttled
platform never kills the whole report.

Three guards keep a run short even on a bad day:
  * a per-platform circuit breaker: after `breaker_after` sources on a platform
    fail with a network / rate-limit / login error, the rest of that platform
    goes straight to cache instead of waiting on more timeouts;
  * a time budget (`max_scan_minutes`): sources not started by then use cache;
  * short socket timeouts and few retries (see shortform._ydl_opts).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

from config import SAMPLE_DATA, Config
from models import PainPoint, TrendVideo

from .cache import Cache
from .errors import RateLimited, ScrapeError
from .pain_points import RedditClient, rank_pain_points, scrape_discord_channel, scrape_subreddit
from .shortform import VideoCache, scrape_hashtag, scrape_tiktok_creator

log = logging.getLogger(__name__)


@dataclass
class SourceStatus:
    source: str
    status: str            # "live" | "cache" | "sample" | "failed"
    count: int = 0
    fetched_at: str = ""
    error: str = ""
    seconds: float = 0.0   # wall time spent on the live attempt


@dataclass
class IngestResult:
    videos: list[TrendVideo] = field(default_factory=list)
    pain_points: list[PainPoint] = field(default_factory=list)
    sources: list[SourceStatus] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def any_live(self) -> bool:
        return any(s.status == "live" for s in self.sources)


@dataclass
class _Job:
    group: str                                   # platform name / "reddit" / "discord"
    kind: str                                    # cache kind: "videos" | "pain_points"
    key: str
    live: Callable[[], list[dict]] | None
    sample: Callable[[], list[dict]]


def _sample() -> dict:
    try:
        return json.loads(SAMPLE_DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"videos": [], "pain_points": []}


# Errors that say "this whole platform is unreachable right now", not "this one tag is empty".
_PLATFORM_DOWN = ("timed out", "timeout", "connection", "unable to connect", "network is unreachable",
                  "name or service not known", "getaddrinfo", "login", "rate limited", "429", "403", "407", "proxy")


class _Breaker:
    def __init__(self, threshold: int):
        self.threshold = max(1, threshold)
        self._fails: dict[str, int] = {}
        self._reason: dict[str, str] = {}
        self._lock = threading.Lock()

    def tripped(self, group: str) -> str:
        with self._lock:
            return self._reason.get(group, "") if self._fails.get(group, 0) >= self.threshold else ""

    def trip(self, group: str, reason: str) -> None:
        with self._lock:
            self._fails[group] = self.threshold
            self._reason[group] = reason[:160]

    def record(self, group: str, ok: bool, err: str = "") -> None:
        with self._lock:
            if ok:
                self._fails[group] = 0
            elif any(m in err.lower() for m in _PLATFORM_DOWN):
                self._fails[group] = self._fails.get(group, 0) + 1
                self._reason[group] = err[:120]


PREFLIGHT_URLS = {
    "tiktok": "https://www.tiktok.com/",
    "instagram": "https://www.instagram.com/",
    "youtube": "https://www.youtube.com/",
    "reddit": "https://www.reddit.com/",
    "discord": "https://discord.com/api/v10/gateway",
}


def preflight(group: str, px, timeout: float = 8.0) -> str:
    """One quick HTTPS request per platform before scraping. Returns "" if the
    platform answered at all (any HTTP status), else a short reason. A platform
    that can't be reached fails here in seconds instead of after many timeouts."""
    import requests

    url = PREFLIGHT_URLS.get(group)
    if not url:
        return ""
    session = requests.Session()
    if px is not None and px.url:
        session.proxies.update(px.requests_proxies())
    elif px is not None and px.forced_direct:
        session.trust_env = False
    try:
        session.head(url, timeout=(timeout, timeout), allow_redirects=False,
                     headers={"User-Agent": "Mozilla/5.0 TrendHook"})
        return ""
    except requests.exceptions.ProxyError as e:
        return f"can't reach {url} through the proxy ({'407 login required' if '407' in str(e) else type(e.__cause__ or e).__name__})"
    except requests.exceptions.SSLError:
        return f"certificate error reaching {url}"
    except requests.exceptions.RequestException as e:
        return f"can't reach {url} ({type(e).__name__}); your network may need a proxy, see `python cli.py --check-network`"


def _run_job(job: _Job, cache: Cache, breaker: _Breaker, deadline: float,
             sems: dict[str, threading.Semaphore]) -> tuple[SourceStatus, list[dict]]:
    err, spent = "", 0.0
    if job.live is not None:
        with sems[job.group]:
            reason = breaker.tripped(job.group)
            if reason:
                err = f"skipped, {job.group} is failing: {reason}"
            elif time.monotonic() > deadline:
                err = "skipped, scan time budget used up (max_scan_minutes)"
            else:
                t0 = time.monotonic()
                try:
                    items = job.live()
                    spent = time.monotonic() - t0
                    cache.save(job.kind, job.key, items)
                    breaker.record(job.group, True)
                    return SourceStatus(job.key, "live", len(items), "now", "", round(spent, 1)), items
                except RateLimited as e:
                    err = f"rate limited: {e}"
                except ScrapeError as e:
                    err = str(e)
                except Exception as e:  # never let one source crash the run
                    log.exception("unexpected error in %s", job.key)
                    err = f"{type(e).__name__}: {e}"
                spent = time.monotonic() - t0
                err = (err.splitlines() or [""])[0][:200]
                breaker.record(job.group, False, err)
    hit = cache.load_latest(job.kind, job.key)
    if hit:
        items, stamp = hit
        return SourceStatus(job.key, "cache", len(items), stamp, err, round(spent, 1)), items
    items = job.sample()
    if items:
        return SourceStatus(job.key, "sample", len(items), "bundled sample", err, round(spent, 1)), items
    return SourceStatus(job.key, "failed", 0, "", err or "no data", round(spent, 1)), []


def collect_trends(cfg: Config, *, offline: bool = False, progress: Callable[[str], None] | None = None) -> IngestResult:
    """Fetch short-form trend metadata and community pain points.

    offline=True skips the network and uses cache/sample data only.
    `progress` is only ever called from the calling thread.
    """
    started = time.monotonic()
    cache = Cache(cfg.cache_dir)
    sample = _sample()
    scan, pp = cfg.scan, cfg.pain_points
    video_cache = VideoCache(cache, float(scan.get("video_cache_hours", 12)))

    jobs: list[_Job] = []
    creators = [c.strip().lstrip("@") for c in scan.get("tiktok_creators") or [] if c.strip()]
    for platform in scan["platforms"]:
        if platform == "tiktok" and creators:
            # TikTok hashtag pages don't work in yt-dlp any more; watch accounts instead.
            for handle in creators:
                jobs.append(_Job(
                    "tiktok", "videos", f"tiktok_@{handle}",
                    None if offline else (lambda h=handle: [v.to_dict() for v in scrape_tiktok_creator(h, scan, video_cache)]),
                    lambda: [v for v in sample["videos"] if v["platform"] == "tiktok"][:3],
                ))
            continue
        for tag in scan["hashtags"]:
            jobs.append(_Job(
                platform, "videos", f"{platform}_{tag}",
                None if offline else (lambda p=platform, t=tag: [v.to_dict() for v in scrape_hashtag(p, t, scan, video_cache)]),
                lambda p=platform, t=tag: [v for v in sample["videos"] if v["platform"] == p and v["hashtag"] == t],
            ))
    px = scan.get("_proxy")
    reddit = RedditClient(cfg.reddit_client_id, cfg.reddit_client_secret, px)
    for sub in pp["subreddits"]:
        jobs.append(_Job(
            "reddit", "pain_points", f"reddit_{sub}",
            None if offline else (lambda s=sub: [p.to_dict() for p in scrape_subreddit(reddit, s, pp["time_window"], int(pp["posts_per_subreddit"]))]),
            lambda s=sub: [p for p in sample["pain_points"] if p["source"] == f"reddit:r/{s}"],
        ))
    token = cfg.discord_bot_token
    for ch in pp.get("discord_channel_ids") or []:
        jobs.append(_Job(
            "discord", "pain_points", f"discord_{ch}",
            None if (offline or not token) else (lambda c=str(ch): [p.to_dict() for p in scrape_discord_channel(token, c, proxy=px)]),
            lambda: [],
        ))

    per_platform = max(1, int(scan.get("platform_concurrency", 2)))
    sems = {g: threading.Semaphore(per_platform) for g in {j.group for j in jobs}}
    breaker = _Breaker(int(scan.get("breaker_after", 2)))
    deadline = started + float(scan.get("max_scan_minutes", 10)) * 60
    workers = max(1, per_platform * len(sems))

    results: list[tuple[SourceStatus, list[dict]] | None] = [None] * len(jobs)
    live_groups = sorted({j.group for j in jobs if j.live is not None})
    if live_groups and scan.get("preflight", True):
        if progress:
            progress("checking which platforms are reachable")
        with ThreadPoolExecutor(max_workers=len(live_groups)) as pool:
            for group, reason in zip(live_groups, pool.map(lambda g: preflight(g, scan.get("_proxy")), live_groups)):
                if reason:
                    log.warning("%s unreachable: %s", group, reason)
                    breaker.trip(group, reason)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # Submit round-robin across platforms so no thread sits blocked behind
        # one platform's concurrency limit while another platform has work.
        rank: dict[str, int] = {}
        order = []
        for i, j in enumerate(jobs):
            rank[j.group] = rank.get(j.group, -1) + 1
            order.append((rank[j.group], i))
        futures = {pool.submit(_run_job, jobs[i], cache, breaker, deadline, sems): i for _, i in sorted(order)}
        for n, fut in enumerate(as_completed(futures), 1):
            i = futures[fut]
            results[i] = fut.result()
            if progress:
                progress(f"{n}/{len(jobs)} sources ({jobs[i].key})")

    out = IngestResult()
    seen: set[tuple[str, str]] = set()
    points: list[PainPoint] = []
    # Bundled sample data is invented. Once any real data exists for a kind of
    # source (videos or pain points), don't mix samples into it.
    real_kinds = {j.kind for j, (st, _) in zip(jobs, results) if st.status in ("live", "cache")}  # type: ignore[misc]
    for job, res in zip(jobs, results):
        status, items = res  # type: ignore[misc]
        if status.status == "sample" and job.kind in real_kinds:
            status.status, status.count, status.fetched_at, items = "failed", 0, "", []
        out.sources.append(status)
        if job.kind == "videos":
            for d in items:
                v = TrendVideo.from_dict(d)
                if (v.platform, v.video_id) not in seen:  # the same video often shows up under several tags
                    seen.add((v.platform, v.video_id))
                    out.videos.append(v)
        else:
            points += [PainPoint.from_dict(d) for d in items]
    out.pain_points = rank_pain_points(points)
    out.seconds = round(time.monotonic() - started, 1)
    return out
