"""Engagement maths: engagement ratio, share rate, virality flags, ranking."""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass

from models import TrendVideo

MIN_VIEWS = 1_000          # below this, ratios are noise
TOP_PERCENTILE = 0.90      # top 10% of a batch is flagged as high virality


def engagement_ratio(v: TrendVideo) -> float:
    """(Comments + Shares) / Views. Platforms without share counts use comments only."""
    if v.views <= 0:
        return 0.0
    return (v.comments + (v.shares or 0)) / v.views


def share_rate(v: TrendVideo) -> float:
    return (v.shares or 0) / v.views if v.views > 0 else 0.0


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return math.inf
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil(q * len(s)) - 1))
    return s[idx]


def score_videos(videos: list[TrendVideo], *, er_floor: float = 0.02, share_floor: float = 0.01) -> list[TrendVideo]:
    """Fill in engagement_ratio, share_rate, viral_score and high_virality in place.

    A video is flagged high-virality when it has enough views to be meaningful, clears
    the engagement (and, where shares exist, share-rate) floors, and either has a share
    rate of at least twice the floor or lands in the top 10% of its platform's batch
    for share rate (TikTok) or engagement ratio (platforms with no share counts).
    """
    by_platform: dict[str, list[TrendVideo]] = defaultdict(list)
    for v in videos:
        v.engagement_ratio = engagement_ratio(v)
        v.share_rate = share_rate(v)
        # Reward engagement but weight by reach so 40-view videos with 2 comments don't win.
        v.viral_score = v.engagement_ratio * math.log10(max(v.views, 1) + 10) * 100
        by_platform[v.platform].append(v)

    for plat_videos in by_platform.values():
        eligible = [v for v in plat_videos if v.views >= MIN_VIEWS]
        has_shares = any(v.shares is not None for v in eligible)
        metric = (lambda v: v.share_rate) if has_shares else (lambda v: v.engagement_ratio)
        cutoff = _quantile([metric(v) for v in eligible], TOP_PERCENTILE)
        for v in plat_videos:
            if v.views < MIN_VIEWS:
                v.high_virality = False
                continue
            clears_floors = v.engagement_ratio >= er_floor and (v.shares is None or v.share_rate >= share_floor)
            v.high_virality = clears_floors and (
                # with shares: a big share rate alone is the virality tell
                (v.shares is not None and v.share_rate >= 2 * share_floor)
                or (len(eligible) >= 5 and metric(v) >= cutoff)
                or len(eligible) < 5
            )
            if v.high_virality:
                v.viral_score *= 1.25
    return videos


def top_formats(videos: list[TrendVideo], n: int = 10, per_uploader: int = 2) -> list[TrendVideo]:
    """Highest viral_score first, capped per creator so one account can't fill the list."""
    counts: dict[str, int] = defaultdict(int)
    out = []
    for v in sorted(videos, key=lambda v: v.viral_score, reverse=True):
        if v.views < MIN_VIEWS:
            continue
        who = v.uploader or v.video_id
        if counts[who] >= per_uploader:
            continue
        counts[who] += 1
        out.append(v)
        if len(out) >= n:
            break
    return out


_GENERIC_AUDIO = re.compile(r"^(original (sound|audio)|son original|sonido original|audio original)\b", re.I)


@dataclass
class TrendingSound:
    title: str
    artist: str
    uses: int
    total_views: int
    avg_engagement: float
    platforms: list[str]
    example_url: str


def trending_sounds(videos: list[TrendVideo], n: int = 10) -> list[TrendingSound]:
    """Group videos by the sound they use. 'Original sound' is skipped: it's a
    creator's own audio, not a reusable trend."""
    groups: dict[str, list[TrendVideo]] = defaultdict(list)
    for v in videos:
        if v.audio_title and not _GENERIC_AUDIO.match(v.audio_title):
            groups[v.audio_title.strip().lower()].append(v)
    sounds = []
    for vs in groups.values():
        best = max(vs, key=lambda v: v.views)
        sounds.append(
            TrendingSound(
                title=best.audio_title,
                artist=best.audio_artist,
                uses=len(vs),
                total_views=sum(v.views for v in vs),
                avg_engagement=sum(v.engagement_ratio for v in vs) / len(vs),
                platforms=sorted({v.platform for v in vs}),
                example_url=best.url,
            )
        )
    sounds.sort(key=lambda s: (s.uses, s.total_views), reverse=True)
    return sounds[:n]
