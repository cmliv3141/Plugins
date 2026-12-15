"""TikTok, Instagram Reels and YouTube Shorts ingestion through yt-dlp.

yt-dlp is used in metadata-only mode (nothing is downloaded). For each hashtag we
list the newest/top videos on the hashtag page, then pull full metadata for each
one: views, likes, comments, shares (TikTok only), the sound used, the caption
and optionally the top comments.

Only public metadata is read. Respect each platform's terms of service and keep
the request volume low; the defaults sleep between requests for that reason.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable

from models import TrendVideo

from .errors import RateLimited, ScrapeError, looks_rate_limited

log = logging.getLogger(__name__)

PLATFORM_URLS: dict[str, Callable[[str], str]] = {
    "tiktok": lambda tag: f"https://www.tiktok.com/tag/{tag}",
    "instagram": lambda tag: f"https://www.instagram.com/explore/tags/{tag}/",
    "youtube": lambda tag: f"https://www.youtube.com/hashtag/{tag}/shorts",
}
# Used when the YouTube hashtag tab can't be read.
YOUTUBE_SEARCH_FALLBACK = "ytsearch{n}:#{tag} #shorts"

# Short-form only: anything longer is not a Short/Reel/TikTok-style format.
MAX_SHORT_SECONDS = 180


class _YdlLogger:
    """Route yt-dlp's console output into logging so the CLI stays clean."""

    def debug(self, msg: str) -> None:
        log.debug(msg)

    def info(self, msg: str) -> None:
        log.debug(msg)

    def warning(self, msg: str) -> None:
        log.debug(msg)

    def error(self, msg: str) -> None:
        log.debug(msg)


def _ydl_opts(scan: dict[str, Any], *, flat: bool, with_comments: bool, platform: str) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "logger": _YdlLogger(),
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": False,
        "socket_timeout": 20,
        "retries": 2,
        "extractor_retries": 1,
        "sleep_interval_requests": 1.0,
    }
    if flat:
        opts["extract_flat"] = "in_playlist"
        opts["playlistend"] = int(scan.get("videos_per_hashtag", 15))
    if with_comments:
        opts["getcomments"] = True
        opts["extractor_args"] = {
            "youtube": {"max_comments": [str(scan.get("max_comments", 5)), "all", "0", "0"], "comment_sort": ["top"]}
        }
    if scan.get("cookies_file"):
        opts["cookiefile"] = scan["cookies_file"]
    return opts


def _extract(url: str, opts: dict[str, Any]) -> dict[str, Any]:
    import yt_dlp  # imported lazily so the UI loads even if yt-dlp is missing

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:  # yt-dlp wraps almost everything in this
        msg = str(e).removeprefix("ERROR: ")
        if looks_rate_limited(msg):
            raise RateLimited(msg) from e
        raise ScrapeError(msg) from e
    except Exception as e:  # extractor bugs after a platform changes its site
        raise ScrapeError(f"{type(e).__name__}: {e}") from e
    if not info:
        raise ScrapeError(f"No data returned for {url}")
    return info


def _entry_url(entry: dict[str, Any], platform: str) -> str | None:
    url = entry.get("url") or entry.get("webpage_url")
    if url and url.startswith("http"):
        return url
    vid = entry.get("id")
    if not vid:
        return None
    if platform == "youtube":
        return f"https://www.youtube.com/shorts/{vid}"
    if platform == "tiktok":
        return f"https://www.tiktok.com/@_/video/{vid}"
    if platform == "instagram":
        return f"https://www.instagram.com/reel/{vid}/"
    return None


def _top_comments(info: dict[str, Any], n: int) -> list[str]:
    comments = info.get("comments") or []
    comments = sorted(comments, key=lambda c: c.get("like_count") or 0, reverse=True)
    out = []
    for c in comments:
        text = (c.get("text") or "").strip()
        if text:
            out.append(text[:280])
        if len(out) >= n:
            break
    return out


def to_trend_video(info: dict[str, Any], platform: str, hashtag: str, n_comments: int = 5) -> TrendVideo:
    artists = info.get("artists") or ([info["artist"]] if info.get("artist") else [])
    caption = info.get("description") or info.get("title") or ""
    return TrendVideo(
        platform=platform,
        video_id=str(info.get("id", "")),
        url=info.get("webpage_url") or info.get("original_url") or "",
        caption=caption.strip(),
        hashtag=hashtag,
        uploader=info.get("uploader") or info.get("channel") or "",
        upload_date=info.get("upload_date") or "",
        duration=info.get("duration"),
        views=int(info.get("view_count") or 0),
        likes=int(info.get("like_count") or 0),
        comments=int(info.get("comment_count") or 0),
        shares=int(info["repost_count"]) if info.get("repost_count") is not None else None,
        audio_title=info.get("track") or "",
        audio_artist=", ".join(a for a in artists if a),
        top_comments=_top_comments(info, n_comments),
    )


def _too_old(upload_date: str, max_age_days: int) -> bool:
    if not max_age_days or not upload_date:
        return False
    try:
        d = datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return d < datetime.now(timezone.utc) - timedelta(days=max_age_days)


def list_hashtag(platform: str, tag: str, scan: dict[str, Any]) -> list[str]:
    """Return video URLs on a hashtag page."""
    url = PLATFORM_URLS[platform](tag)
    try:
        info = _extract(url, _ydl_opts(scan, flat=True, with_comments=False, platform=platform))
    except RateLimited:
        raise
    except ScrapeError:
        if platform != "youtube":
            raise
        n = int(scan.get("videos_per_hashtag", 15))
        info = _extract(YOUTUBE_SEARCH_FALLBACK.format(n=n, tag=tag),
                        _ydl_opts(scan, flat=True, with_comments=False, platform=platform))
    entries: Iterable[dict[str, Any]] = info.get("entries") or []
    urls = [u for u in (_entry_url(e, platform) for e in entries if e) if u]
    return urls[: int(scan.get("videos_per_hashtag", 15))]


def scrape_hashtag(platform: str, tag: str, scan: dict[str, Any]) -> list[TrendVideo]:
    """Scrape one hashtag on one platform. Raises RateLimited / ScrapeError when the
    hashtag page itself can't be read; individual broken videos are skipped."""
    if platform not in PLATFORM_URLS:
        raise ScrapeError(f"Unknown platform {platform!r}")
    urls = list_hashtag(platform, tag, scan)
    if not urls:
        raise ScrapeError(f"{platform} #{tag}: hashtag page returned no videos (login wall or layout change?)")

    # TikTok/Instagram comment extraction has no page cap in yt-dlp, so only
    # YouTube gets comments through yt-dlp. See README "Top comments".
    with_comments = bool(scan.get("fetch_comments")) and platform == "youtube"
    n_comments = int(scan.get("max_comments", 5))
    opts = _ydl_opts(scan, flat=False, with_comments=with_comments, platform=platform)

    videos: list[TrendVideo] = []
    consecutive_limits = 0
    for u in urls:
        try:
            info = _extract(u, opts)
            consecutive_limits = 0
        except RateLimited:
            consecutive_limits += 1
            if consecutive_limits >= 2 or not videos:
                raise  # the platform is throttling us; let the caller fall back to cache
            time.sleep(5)
            continue
        except ScrapeError as e:
            log.debug("skip %s: %s", u, e)
            continue
        if info.get("duration") and info["duration"] > MAX_SHORT_SECONDS:
            continue
        v = to_trend_video(info, platform, tag, n_comments)
        if _too_old(v.upload_date, int(scan.get("max_age_days", 0))):
            continue
        videos.append(v)
    if not videos:
        raise ScrapeError(f"{platform} #{tag}: every video failed to load")
    return videos
