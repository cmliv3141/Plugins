"""TikTok, Instagram Reels and YouTube Shorts ingestion through yt-dlp.

yt-dlp is used in metadata-only mode (nothing is downloaded). For each hashtag we
list the videos on the hashtag page. TikTok's listing already carries full stats
(views, comments, shares, sound), so those need no extra requests. YouTube's
listing lacks comment counts and the sound, so those videos get one metadata
request each, run in parallel. Top comments are fetched later, only for the few
videos that make the final report (see fetch_top_comments).

Only public metadata is read. Respect each platform's terms of service and keep
the request volume low.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
# Listing entries with these fields are complete; no per-video request needed.
_STAT_FIELDS = ("view_count", "comment_count")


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


def _ydl_opts(scan: dict[str, Any], *, flat: bool, with_comments: bool = False) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "logger": _YdlLogger(),
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": False,
        "ignore_no_formats_error": True,   # we only want metadata
        "check_formats": False,
        "socket_timeout": int(scan.get("socket_timeout", 10)),
        "retries": 1,
        "extractor_retries": 0,
        "extractor_args": {
            # Skip downloading and solving YouTube's player JavaScript. It's only
            # needed for video formats, and it's the slowest part of each request.
            "youtube": {"player_skip": ["js"]},
        },
    }
    if flat:
        opts["extract_flat"] = "in_playlist"
        opts["playlistend"] = int(scan.get("videos_per_hashtag", 15))
    if with_comments:
        opts["getcomments"] = True
        opts["extractor_args"]["youtube"].update(
            {"max_comments": [str(scan.get("max_comments", 5)), "all", "0", "0"], "comment_sort": ["top"]}
        )
    if scan.get("cookies_file"):
        opts["cookiefile"] = scan["cookies_file"]
    px = scan.get("_proxy")
    if px is not None and px.ytdlp_value() is not None:
        opts["proxy"] = px.ytdlp_value()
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
    url = entry.get("webpage_url") or entry.get("url")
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
        url=info.get("webpage_url") or info.get("original_url") or _entry_url(info, platform) or "",
        caption=caption.strip(),
        hashtag=hashtag,
        uploader=info.get("uploader") or info.get("channel") or "",
        upload_date=info.get("upload_date") or _date_from_ts(info.get("timestamp")),
        duration=info.get("duration"),
        views=int(info.get("view_count") or 0),
        likes=int(info.get("like_count") or 0),
        comments=int(info.get("comment_count") or 0),
        shares=int(info["repost_count"]) if info.get("repost_count") is not None else None,
        audio_title=info.get("track") or "",
        audio_artist=", ".join(a for a in artists if a),
        top_comments=_top_comments(info, n_comments),
    )


def _date_from_ts(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y%m%d")
    except (TypeError, ValueError, OSError):
        return ""


def _too_old(upload_date: str, max_age_days: int) -> bool:
    if not max_age_days or not upload_date:
        return False
    try:
        d = datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return d < datetime.now(timezone.utc) - timedelta(days=max_age_days)


def _is_complete(entry: dict[str, Any]) -> bool:
    return entry.get("_type", "video") != "url" and all(entry.get(f) is not None for f in _STAT_FIELDS)


class VideoCache:
    """Per-video metadata reused across hashtags and across runs (stats don't need
    refreshing more than a few times a day). Thread-safe."""

    def __init__(self, cache=None, max_age_hours: float = 12):
        self._mem: dict[tuple[str, str], dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._disk = cache
        self._max_age = max_age_hours

    def get(self, platform: str, vid: str) -> dict[str, Any] | None:
        with self._lock:
            if (platform, vid) in self._mem:
                return self._mem[(platform, vid)]
        if self._disk and self._max_age > 0:
            hit = self._disk.load_latest("video", f"{platform}_{vid}")
            if hit and hit[0]:
                fetched = datetime.strptime(hit[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - fetched < timedelta(hours=self._max_age):
                    with self._lock:
                        self._mem[(platform, vid)] = hit[0][0]
                    return hit[0][0]
        return None

    def put(self, platform: str, vid: str, info: dict[str, Any]) -> None:
        with self._lock:
            self._mem[(platform, vid)] = info
        if self._disk and self._max_age > 0:
            self._disk.save("video", f"{platform}_{vid}", [info], keep=1)


_META_KEYS = ("id", "timestamp", "webpage_url", "description", "title", "uploader", "channel", "upload_date", "duration",
              "view_count", "like_count", "comment_count", "repost_count", "track", "artist", "artists")


# Known breakages, translated into something actionable.
_KNOWN_ERRORS = (
    ("no working app info", "TikTok hashtag pages no longer work in yt-dlp (TikTok locked the app API). "
                            "Add accounts to watch in [scan].tiktok_creators instead."),
    ("instagram", "Instagram hashtag pages no longer work in yt-dlp, even with cookies. "
                  "Remove \"instagram\" from [scan].platforms."),
    ("confirm you", "YouTube wants a sign-in from this network (bot check). Export cookies.txt from a "
                    "browser where you're signed in to YouTube and set [scan].cookies_file."),
    ("sign in to", "YouTube wants a sign-in from this network (bot check). Export cookies.txt from a "
                   "browser where you're signed in to YouTube and set [scan].cookies_file."),
)


def explain(platform: str, message: str) -> str:
    m = message.lower()
    for needle, hint in _KNOWN_ERRORS:
        if needle in m and (needle != "instagram" or (platform == "instagram" and "unable to extract" in m)):
            return f"{hint} [{message[:80]}]"
    return message


def _resolve(platform: str, entries: list[dict[str, Any]], scan: dict[str, Any],
             videos: VideoCache, errors: list[str]) -> list[dict[str, Any]]:
    """Turn listing entries into metadata dicts, fetching only what's missing."""
    infos: list[dict[str, Any]] = []
    todo: list[tuple[str, str]] = []           # (video id, url) needing a metadata request
    for e in entries:
        vid = str(e.get("id") or "")
        cached = videos.get(platform, vid) if vid else None
        if cached:
            infos.append(cached)
        elif _is_complete(e):
            info = {k: e.get(k) for k in _META_KEYS}
            videos.put(platform, vid, info)
            infos.append(info)
        else:
            url = _entry_url(e, platform)
            if url:
                todo.append((vid, url))
    if not todo:
        return infos

    opts = _ydl_opts(scan, flat=False)
    limited = threading.Event()

    def fetch(item: tuple[str, str]) -> dict[str, Any] | None:
        vid, url = item
        if limited.is_set():
            return None
        try:
            info = _extract(url, opts)
        except RateLimited as e:
            limited.set()
            errors.append(str(e))
            return None
        except ScrapeError as e:
            log.debug("skip %s: %s", url, e)
            errors.append(str(e))
            return None
        info = {k: info.get(k) for k in _META_KEYS}
        videos.put(platform, str(info.get("id") or vid), info)
        return info

    with ThreadPoolExecutor(max_workers=max(1, int(scan.get("video_workers", 4)))) as pool:
        infos += [i for i in pool.map(fetch, todo) if i]
    if limited.is_set() and not infos:
        raise RateLimited(f"{platform}: rate limited while reading videos")
    return infos


def _usable(infos: list[dict[str, Any]], platform: str, label: str, scan: dict[str, Any],
            counts: dict[str, int]) -> list[TrendVideo]:
    out = []
    max_age = int(scan.get("max_age_days", 0))
    for info in infos:
        if info.get("duration") and info["duration"] > MAX_SHORT_SECONDS:
            counts["too_long"] += 1
            continue
        v = to_trend_video(info, platform, label, 0)
        if _too_old(v.upload_date, max_age):
            counts["too_old"] += 1
            continue
        out.append(v)
    return out


def _no_usable(platform: str, label: str, listed: int, errors: list[str], counts: dict[str, int],
               scan: dict[str, Any]) -> ScrapeError:
    parts = []
    if errors:
        parts.append(f"{len(errors)} failed to load ({explain(platform, errors[0])[:200]})")
    if counts["too_old"]:
        parts.append(f"{counts['too_old']} older than max_age_days={scan.get('max_age_days')}")
    if counts["too_long"]:
        parts.append(f"{counts['too_long']} longer than 3 min")
    return ScrapeError(f"{platform} {label}: no usable videos out of {listed}: " + ("; ".join(parts) or "none listed"))


def scrape_listing(platform: str, url: str, label: str, scan: dict[str, Any],
                   videos: VideoCache | None = None, extra_urls: tuple[str, ...] = ()) -> list[TrendVideo]:
    """Scrape one listing page (hashtag, creator, search). `extra_urls` are read
    only if the first page leaves fewer than half the wanted videos."""
    videos = videos or VideoCache()
    want = int(scan.get("videos_per_hashtag", 15))
    opts = _ydl_opts(scan, flat=True)
    try:
        entries = _listing_entries(_extract(url, opts), want)
    except ScrapeError as e:
        if not extra_urls:
            raise type(e)(explain(platform, f"{label}: {e}")) from e
        entries = []
    errors: list[str] = []
    counts = {"too_old": 0, "too_long": 0}
    out = _usable(_resolve(platform, entries, scan, videos, errors), platform, label, scan, counts)
    listed = len(entries)
    seen = {v.video_id for v in out}
    for extra in extra_urls:
        if len(out) >= max(1, want // 2):
            break
        try:
            more = _listing_entries(_extract(extra, opts), want)
        except ScrapeError as e:
            errors.append(str(e))
            continue
        more = [e for e in more if str(e.get("id")) not in seen]
        listed += len(more)
        for v in _usable(_resolve(platform, more, scan, videos, errors), platform, label, scan, counts):
            if v.video_id not in seen:
                seen.add(v.video_id)
                out.append(v)
    if not out:
        if not listed:
            raise ScrapeError(f"{platform} {label}: page returned no videos (login wall or layout change?)")
        raise _no_usable(platform, label, listed, errors, counts, scan)
    return out


def _listing_entries(info: dict[str, Any], want: int) -> list[dict[str, Any]]:
    out = []
    for e in info.get("entries") or []:  # can be a lazy generator; playlistend already caps it
        if e:
            out.append(e)
        if len(out) >= want:
            break
    return out


def scrape_hashtag(platform: str, tag: str, scan: dict[str, Any], videos: VideoCache | None = None) -> list[TrendVideo]:
    """Scrape one hashtag on one platform. Raises RateLimited / ScrapeError when the
    hashtag page itself can't be read; individual broken videos are skipped."""
    if platform not in PLATFORM_URLS:
        raise ScrapeError(f"Unknown platform {platform!r}")
    extra: tuple[str, ...] = ()
    if platform == "youtube":
        n = int(scan.get("videos_per_hashtag", 15))
        # The hashtag tab favours older hits; newest uploads fill in when most are too old.
        extra = (YOUTUBE_SEARCH_FALLBACK.format(n=n, tag=tag), f"ytsearchdate{n}:#{tag} #shorts")
    return scrape_listing(platform, PLATFORM_URLS[platform](tag), f"#{tag}", scan, videos, extra)


def scrape_tiktok_creator(handle: str, scan: dict[str, Any], videos: VideoCache | None = None) -> list[TrendVideo]:
    """Latest videos from one TikTok account (TikTok's hashtag pages no longer work in yt-dlp)."""
    handle = handle.strip().lstrip("@")
    return scrape_listing("tiktok", f"https://www.tiktok.com/@{handle}", f"@{handle}", scan, videos)


def fetch_top_comments(videos: list[TrendVideo], scan: dict[str, Any], deadline: float | None = None) -> None:
    """Fill top_comments for the report's final videos, in parallel and in place.

    Only YouTube: yt-dlp can cap comments there, but on TikTok and Instagram it
    downloads every comment on the video."""
    if not scan.get("fetch_comments"):
        return
    todo = [v for v in videos if v.platform == "youtube" and not v.top_comments and v.url]
    if not todo:
        return
    opts = _ydl_opts(scan, flat=False, with_comments=True)
    n = int(scan.get("max_comments", 5))

    def fetch(v: TrendVideo) -> None:
        if deadline and time.monotonic() > deadline:
            return
        try:
            v.top_comments = _top_comments(_extract(v.url, opts), n)
        except ScrapeError as e:
            log.debug("comments %s: %s", v.url, e)

    with ThreadPoolExecutor(max_workers=max(1, int(scan.get("video_workers", 4)))) as pool:
        list(pool.map(fetch, todo))
