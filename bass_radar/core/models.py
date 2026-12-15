"""Shared data models for BassRadar.

Every scraper emits ``TrackSignal`` objects (one observation of a track on one
platform). The aggregator merges signals for the same song into a single
``Track`` which the velocity engine then scores.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class TrackSignal:
    """A single observation of a track from one source."""

    source: str  # soundcloud | 1001tracklists | beatport | bandcamp | reddit | youtube
    title: str
    artist: str
    url: str | None = None
    uploaded_at: datetime | None = None

    # Engagement (SoundCloud / YouTube)
    plays: int | None = None
    likes: int | None = None
    reposts: int | None = None
    comments: int | None = None

    # DJ support (1001Tracklists)
    dj_support_count: int | None = None
    supporting_djs: list[str] = field(default_factory=list)
    festival_plays: list[str] = field(default_factory=list)

    # Charts (Beatport / Bandcamp)
    chart_name: str | None = None
    chart_position: int | None = None
    chart_previous_position: int | None = None

    # Community (Reddit)
    community_score: int | None = None
    community_comments: int | None = None
    community_url: str | None = None

    # Metadata
    genre: str | None = None
    tags: list[str] = field(default_factory=list)
    bpm: float | None = None
    key: str | None = None
    preview_url: str | None = None  # direct audio sample (Beatport) if any
    artwork_url: str | None = None
    is_unreleased_id: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.uploaded_at:
            data["uploaded_at"] = self.uploaded_at.isoformat()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TrackSignal":
        data = dict(data)
        if data.get("uploaded_at"):
            data["uploaded_at"] = parse_datetime(data["uploaded_at"])
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Track:
    """A song merged across all the platforms it was seen on."""

    key: str
    title: str
    artist: str
    signals: list[TrackSignal] = field(default_factory=list)

    # Populated by the velocity engine
    velocity: float = 0.0
    tier: int = 3
    components: dict[str, float] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)

    # ------------------------------------------------------------------ helpers
    def _first(self, attr: str) -> Any:
        for s in self.signals:
            value = getattr(s, attr)
            if value not in (None, "", []):
                return value
        return None

    def _max(self, attr: str) -> int | None:
        values = [getattr(s, attr) for s in self.signals if getattr(s, attr) is not None]
        return max(values) if values else None

    @property
    def sources(self) -> list[str]:
        return sorted({s.source for s in self.signals})

    @property
    def plays(self) -> int | None:
        return self._max("plays")

    @property
    def likes(self) -> int | None:
        return self._max("likes")

    @property
    def reposts(self) -> int | None:
        return self._max("reposts")

    @property
    def comments(self) -> int | None:
        return self._max("comments")

    @property
    def dj_support_count(self) -> int:
        return self._max("dj_support_count") or 0

    @property
    def supporting_djs(self) -> list[str]:
        djs: dict[str, None] = {}
        for s in self.signals:
            for dj in s.supporting_djs:
                djs.setdefault(dj, None)
        return list(djs)

    @property
    def festival_plays(self) -> list[str]:
        plays: dict[str, None] = {}
        for s in self.signals:
            for p in s.festival_plays:
                plays.setdefault(p, None)
        return list(plays)

    @property
    def uploaded_at(self) -> datetime | None:
        dates = [s.uploaded_at for s in self.signals if s.uploaded_at]
        return min(dates) if dates else None

    @property
    def age_days(self) -> float | None:
        if not self.uploaded_at:
            return None
        return max((utcnow() - self.uploaded_at).total_seconds() / 86400, 0.0)

    @property
    def bpm(self) -> float | None:
        return self._first("bpm")

    @property
    def musical_key(self) -> str | None:
        return self._first("key")

    @property
    def genre(self) -> str | None:
        return self._first("genre")

    @property
    def artwork_url(self) -> str | None:
        return self._first("artwork_url")

    @property
    def is_unreleased_id(self) -> bool:
        return any(s.is_unreleased_id for s in self.signals)

    def url_for(self, source: str) -> str | None:
        for s in self.signals:
            if s.source == source and s.url:
                return s.url
        return None

    @property
    def soundcloud_url(self) -> str | None:
        url = self.url_for("soundcloud")
        if url:
            return url
        for s in self.signals:
            if s.url and "soundcloud.com" in s.url:
                return s.url
        return None

    @property
    def spotify_url(self) -> str | None:
        for s in self.signals:
            if s.url and "open.spotify.com" in s.url:
                return s.url
        return None

    @property
    def youtube_url(self) -> str | None:
        for s in self.signals:
            if s.url and ("youtube.com" in s.url or "youtu.be" in s.url):
                return s.url
        return None

    @property
    def beatport_url(self) -> str | None:
        return self.url_for("beatport")

    @property
    def preview_url(self) -> str | None:
        return self._first("preview_url")

    @property
    def best_chart_jump(self) -> int:
        best = 0
        for s in self.signals:
            if s.chart_position and s.chart_previous_position:
                best = max(best, s.chart_previous_position - s.chart_position)
        return best

    @property
    def best_chart_position(self) -> int | None:
        positions = [s.chart_position for s in self.signals if s.chart_position]
        return min(positions) if positions else None

    @property
    def community_score(self) -> int:
        return sum(s.community_score or 0 for s in self.signals if s.source == "reddit")

    @property
    def community_comments(self) -> int:
        return sum(s.community_comments or 0 for s in self.signals if s.source == "reddit")

    @property
    def community_urls(self) -> list[str]:
        return [s.community_url for s in self.signals if s.community_url]

    def to_row(self) -> dict[str, Any]:
        """Flat representation used by the dashboard, CSV and JSON exports."""
        return {
            "key": self.key,
            "title": self.title,
            "artist": self.artist,
            "velocity": round(self.velocity, 1),
            "tier": self.tier,
            "flags": self.flags,
            "sources": self.sources,
            "genre": self.genre,
            "plays": self.plays,
            "likes": self.likes,
            "reposts": self.reposts,
            "comments": self.comments,
            "dj_support_count": self.dj_support_count,
            "supporting_djs": self.supporting_djs,
            "festival_plays": self.festival_plays,
            "chart_position": self.best_chart_position,
            "chart_jump": self.best_chart_jump,
            "community_score": self.community_score,
            "community_comments": self.community_comments,
            "community_urls": self.community_urls,
            "uploaded_at": self.uploaded_at.isoformat() if self.uploaded_at else None,
            "age_days": round(self.age_days, 1) if self.age_days is not None else None,
            "bpm": self.bpm,
            "key_signature": self.musical_key,
            "soundcloud_url": self.soundcloud_url,
            "beatport_url": self.beatport_url,
            "spotify_url": self.spotify_url,
            "youtube_url": self.youtube_url,
            "preview_url": self.preview_url,
            "artwork_url": self.artwork_url,
            "components": {k: round(v, 1) for k, v in self.components.items()},
        }


def parse_datetime(value: Any) -> datetime | None:
    """Parse ISO-8601 strings, SoundCloud style dates and unix timestamps."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(value, tz=timezone.utc)
    else:
        text = str(value).strip()
        dt = None
        for candidate in (text.replace("Z", "+00:00"), text):
            try:
                dt = datetime.fromisoformat(candidate)
                break
            except ValueError:
                pass
        if dt is None:
            for fmt in ("%Y/%m/%d %H:%M:%S %z", "%Y-%m-%d", "%d %b %Y", "%b %d, %Y"):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
        if dt is None:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt
