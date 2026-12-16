"""Loads the producer profile and runtime settings.

Lookup order for the profile file:
  1. path given on the command line (--profile)
  2. $TRENDHOOK_PROFILE
  3. ./producer_profile.toml
  4. ./producer_profile.example.toml  (shipped defaults)
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_CACHE_DIR = Path(os.environ.get("TRENDHOOK_CACHE_DIR", ROOT / ".cache"))
SAMPLE_DATA = ROOT / "data" / "sample_trends.json"


@dataclass
class Track:
    title: str
    bpm: int | None = None
    key: str = ""
    mood: list[str] = field(default_factory=list)
    energy: int = 5
    drop_at: str = ""
    link: str = ""


@dataclass
class Config:
    producer: dict[str, Any]
    tracks: list[Track]
    scan: dict[str, Any]
    pain_points: dict[str, Any]
    generator: dict[str, Any]
    profile_path: Path
    network: dict[str, Any] = field(default_factory=lambda: dict(_NET_DEFAULTS))
    cache_dir: Path = DEFAULT_CACHE_DIR

    # Credentials come from the environment only, never the profile file.
    @property
    def reddit_client_id(self) -> str | None:
        return os.environ.get("REDDIT_CLIENT_ID")

    @property
    def reddit_client_secret(self) -> str | None:
        return os.environ.get("REDDIT_CLIENT_SECRET")

    @property
    def discord_bot_token(self) -> str | None:
        return os.environ.get("DISCORD_BOT_TOKEN")


_SCAN_DEFAULTS = {
    "hashtags": ["dubstep", "musicproducer", "edmproducer", "djlife", "sounddesign"],
    "platforms": ["tiktok", "instagram", "youtube"],
    "videos_per_hashtag": 15,
    "fetch_comments": True,
    "max_comments": 5,
    "max_age_days": 14,
    "viral_engagement_ratio": 0.02,
    "viral_share_rate": 0.01,
    "cookies_file": "",
    "tiktok_creators": [],
    # Speed controls
    "platform_concurrency": 2,   # hashtags fetched at once per platform
    "video_workers": 4,          # per-video metadata requests at once, per hashtag
    "max_scan_minutes": 10,      # sources not started by then use cache
    "breaker_after": 2,          # platform failures before the rest of it uses cache
    "socket_timeout": 10,
    "video_cache_hours": 12,     # reuse per-video stats fetched within this window
}
_NET_DEFAULTS = {"ip_version": "auto", "proxy": "auto", "os_certificates": True}
_PAIN_DEFAULTS = {
    "subreddits": ["edmproduction", "dubstep", "WeAreTheMusicMakers"],
    "time_window": "week",
    "posts_per_subreddit": 50,
    "discord_channel_ids": [],
}
_GEN_DEFAULTS = {
    "model": "claude-opus-5-5",
    "effort": "medium",
    "top_formats": 10,
    "concepts_per_day": 5,
}


def find_profile(explicit: str | os.PathLike | None = None) -> Path:
    candidates = [
        explicit,
        os.environ.get("TRENDHOOK_PROFILE"),
        ROOT / "producer_profile.toml",
        ROOT / "producer_profile.example.toml",
    ]
    for c in candidates:
        if c and Path(c).expanduser().is_file():
            return Path(c).expanduser()
    raise FileNotFoundError("No producer profile found. Copy producer_profile.example.toml to producer_profile.toml.")


def load_config(profile: str | os.PathLike | None = None) -> Config:
    path = find_profile(profile)
    with open(path, "rb") as fh:
        try:
            raw = tomllib.load(fh)
        except tomllib.TOMLDecodeError as e:
            raise ValueError(f"{path.name}: {e}. (Windows paths need 'single quotes' or forward slashes.)") from e
    tracks = [Track(**{k: v for k, v in t.items() if k in Track.__dataclass_fields__}) for t in raw.get("tracks", [])]
    cfg = Config(
        producer=raw.get("producer", {}),
        tracks=tracks,
        scan={**_SCAN_DEFAULTS, **raw.get("scan", {})},
        pain_points={**_PAIN_DEFAULTS, **raw.get("pain_points", {})},
        generator={**_GEN_DEFAULTS, **raw.get("generator", {})},
        profile_path=path,
        network={**_NET_DEFAULTS, **raw.get("network", {})},
    )
    if os.environ.get("TRENDHOOK_MODEL"):
        cfg.generator["model"] = os.environ["TRENDHOOK_MODEL"]
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)
    return cfg
