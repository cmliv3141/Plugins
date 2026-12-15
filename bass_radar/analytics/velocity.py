"""Velocity Scoring Engine: ranks tracks by *relative momentum*, not size.

Raw play counts reward artists who are already huge. Instead each track gets
five 0-100 component scores, from whatever data its platforms provide:

=============  ===============================================================
engagement     reposts / likes / comments **per play** (SoundCloud, YouTube).
               A repost ratio of 2% on 8k plays beats 0.2% on 800k plays.
pace           plays per day since upload, on a log scale.
dj_support     distinct DJs who played it on 1001Tracklists, tier-1 DJs count
               triple, festival plays add a bonus.
chart          Beatport/Bandcamp position plus positions gained in 48h.
community      Reddit discussion (comments weigh more than upvotes).
=============  ===============================================================

The weighted average is taken over the components that have data (so a
track that only exists on 1001Tracklists is not punished for having no play
count), then:

* **cross-platform bonus**: +4 per extra platform (max +12)
* **DJ multiplier**: x``dj_multiplier`` when ``tier1_dj_threshold``+ tier-1
  DJs played it
* **recency decay**: full weight for tracks under ``fresh_window_days``
  (14), then halves every ``decay_half_life_days``
* **soft ceiling**: ``100 * tanh(raw / 100)`` maps the result onto 0-100
* **legacy filter**: tracks over ``max_lifetime_plays`` (2M) are dropped
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from core.models import Track

_DJ_SPLIT = re.compile(r"\s*(?:,|&|\+|\bb2b\b|\bb3b\b|\bvs\.?\b|\bx\b|\band\b)\s*", re.I)

# Reference ratios: hitting the reference gives ~76% of that sub-score (tanh(1)).
REPOST_REF = 0.02    # 2 reposts per 100 plays is strong underground buzz
LIKE_REF = 0.08
COMMENT_REF = 0.01
PACE_CEILING = 50_000  # plays/day that maps to 100


def _sat(x: float) -> float:
    return math.tanh(max(x, 0.0))


@dataclass
class ScoringConfig:
    max_lifetime_plays: int = 2_000_000
    fresh_window_days: float = 14
    decay_half_life_days: float = 10
    tier1_dj_threshold: int = 3
    breakout_min_total_dj_support: int = 6
    dj_multiplier: float = 1.35
    weights: dict[str, float] | None = None
    min_velocity: float = 25
    breakout: float = 70
    rising: float = 45

    @classmethod
    def from_config(cls, cfg: dict[str, Any]) -> "ScoringConfig":
        s = cfg.get("scoring", {})
        th = s.get("thresholds", {})
        return cls(
            max_lifetime_plays=int(s.get("max_lifetime_plays", 2_000_000)),
            fresh_window_days=float(s.get("fresh_window_days", 14)),
            decay_half_life_days=float(s.get("decay_half_life_days", 10)),
            tier1_dj_threshold=int(s.get("tier1_dj_threshold", 3)),
            breakout_min_total_dj_support=int(s.get("breakout_min_total_dj_support", 6)),
            dj_multiplier=float(s.get("dj_multiplier", 1.35)),
            weights=s.get("weights")
            or {"engagement": 0.35, "pace": 0.20, "dj_support": 0.25, "chart": 0.10, "community": 0.10},
            min_velocity=float(th.get("min_velocity", 25)),
            breakout=float(th.get("breakout", 70)),
            rising=float(th.get("rising", 45)),
        )


class VelocityEngine:
    def __init__(self, cfg: dict[str, Any]):
        self.sc = ScoringConfig.from_config(cfg)
        self.tier1 = {d.strip().lower() for d in cfg.get("tier1_djs", []) if d}

    # -------------------------------------------------------------- helpers
    def tier1_supporters(self, track: Track) -> list[str]:
        hits = []
        for dj in track.supporting_djs:
            names = [n.lower() for n in _DJ_SPLIT.split(dj) if n]
            if dj.lower() in self.tier1 or any(n in self.tier1 for n in names):
                hits.append(dj)
        return hits

    # ----------------------------------------------------------- components
    @staticmethod
    def engagement(track: Track) -> float | None:
        best = None
        for s in track.signals:
            if not s.plays or s.plays <= 0:
                continue
            reposts = (s.reposts or 0) / s.plays
            likes = (s.likes or 0) / s.plays
            comments = (s.comments or 0) / s.plays
            if s.reposts is None:  # YouTube has no reposts: lean on likes/comments
                raw = 0.6 * _sat(likes / LIKE_REF) + 0.4 * _sat(comments / COMMENT_REF)
            else:
                raw = 0.6 * _sat(reposts / REPOST_REF) + 0.25 * _sat(likes / LIKE_REF) + 0.15 * _sat(
                    comments / COMMENT_REF
                )
            # Ratios on 40 plays are noise: full confidence from ~10,000 plays.
            confidence = min(1.0, math.log10(s.plays + 1) / 4.0)
            score = 100 * raw * confidence
            best = score if best is None else max(best, score)
        return best

    @staticmethod
    def pace(track: Track) -> float | None:
        plays, age = track.plays, track.age_days
        if not plays or age is None:
            return None
        per_day = plays / max(age, 0.5)
        return min(100.0, 100 * math.log10(per_day + 1) / math.log10(PACE_CEILING))

    def dj_support(self, track: Track) -> float | None:
        total = track.dj_support_count
        if not total and not track.supporting_djs:
            return None
        tier1 = len(self.tier1_supporters(track))
        others = max(total - tier1, 0)
        score = 100 * _sat((others + 3 * tier1) / 8)
        score += min(15.0, 5.0 * len(track.festival_plays))
        return min(100.0, score)

    @staticmethod
    def chart(track: Track) -> float | None:
        pos = track.best_chart_position
        if not pos:
            return None
        position_score = 30 * max(0, 101 - pos) / 100
        jump_score = 70 * _sat(track.best_chart_jump / 30)
        return min(100.0, position_score + jump_score)

    @staticmethod
    def community(track: Track) -> float | None:
        if not track.community_score and not track.community_comments:
            return None
        return 100 * _sat((track.community_comments + track.community_score / 4) / 40)

    def recency(self, track: Track) -> float:
        age = track.age_days
        if age is None:
            return 0.85  # 1001Tracklists IDs etc. have no release date
        if age <= self.sc.fresh_window_days:
            return 1.0
        return 0.5 ** ((age - self.sc.fresh_window_days) / self.sc.decay_half_life_days)

    # ---------------------------------------------------------------- score
    def score(self, track: Track) -> Track:
        weights = self.sc.weights or {}
        comps = {
            "engagement": self.engagement(track),
            "pace": self.pace(track),
            "dj_support": self.dj_support(track),
            "chart": self.chart(track),
            "community": self.community(track),
        }
        available = {k: v for k, v in comps.items() if v is not None and weights.get(k, 0) > 0}
        if available:
            wsum = sum(weights[k] for k in available)
            base = sum(weights[k] * v for k, v in available.items()) / wsum
        else:
            base = 0.0

        n_sources = len(track.sources)
        cross_bonus = min(12.0, 4.0 * (n_sources - 1))
        tier1 = self.tier1_supporters(track)
        multiplier = self.sc.dj_multiplier if len(tier1) >= self.sc.tier1_dj_threshold else 1.0
        decay = self.recency(track)

        raw = (base + cross_bonus) * multiplier * decay
        # Soft ceiling: keeps the top of the board spread out instead of a pile of 100s.
        track.velocity = 100 * math.tanh(max(raw, 0.0) / 100)
        track.components = {k: v for k, v in comps.items() if v is not None}
        track.components.update({"recency": decay * 100, "multiplier": multiplier})

        flags = []
        if len(tier1) >= self.sc.tier1_dj_threshold:
            flags.append("tier1_dj_support")
        if track.is_unreleased_id:
            flags.append("unreleased_id")
        if any(s.extra.get("fastest_mover") for s in track.signals):
            flags.append("fastest_mover")
        if track.age_days is not None and track.age_days <= self.sc.fresh_window_days:
            flags.append("fresh")
        if track.festival_plays:
            flags.append("festival_play")
        if (comps["community"] or 0) >= 50:
            flags.append("community_buzz")
        if n_sources >= 2:
            flags.append("cross_platform")
        if any(s.extra.get("from_cache") for s in track.signals):
            flags.append("stale_data")
        track.flags = flags

        strong_dj = (
            len(tier1) >= self.sc.tier1_dj_threshold
            or track.dj_support_count >= self.sc.breakout_min_total_dj_support
        )
        if track.velocity >= self.sc.breakout and strong_dj:
            track.tier = 1
        elif track.velocity >= self.sc.rising:
            track.tier = 2
        else:
            track.tier = 3
        return track

    def is_legacy(self, track: Track) -> bool:
        return (track.plays or 0) > self.sc.max_lifetime_plays

    def rank(self, tracks: list[Track], limit: int | None = None) -> list[Track]:
        scored = [self.score(t) for t in tracks if not self.is_legacy(t)]
        kept = [t for t in scored if t.velocity >= self.sc.min_velocity]
        kept.sort(key=lambda t: (t.tier, -t.velocity))
        return kept[:limit] if limit else kept
