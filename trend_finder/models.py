"""Shared data models for TrendHook."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class TrendVideo:
    """One short-form video pulled from TikTok, Instagram Reels or YouTube Shorts."""

    platform: str                     # "tiktok" | "instagram" | "youtube"
    video_id: str
    url: str
    caption: str = ""
    hashtag: str = ""                 # the hashtag query that surfaced this video
    uploader: str = ""
    upload_date: str = ""             # YYYYMMDD as yt-dlp reports it
    duration: float | None = None
    views: int = 0
    likes: int = 0
    comments: int = 0
    shares: int | None = None         # None = platform does not expose shares
    audio_title: str = ""
    audio_artist: str = ""
    top_comments: list[str] = field(default_factory=list)

    # Filled in by engine.metrics
    engagement_ratio: float = 0.0
    share_rate: float = 0.0
    viral_score: float = 0.0
    high_virality: bool = False
    archetype: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "TrendVideo":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class PainPoint:
    """A question or complaint from a production community (Reddit / Discord)."""

    source: str                       # "reddit:r/edmproduction" | "discord:<channel>"
    title: str
    body: str = ""
    url: str = ""
    score: int = 0
    num_comments: int = 0
    topic: str = ""                   # filled in by scrapers.pain_points.tag_topic

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PainPoint":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})
