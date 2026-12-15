"""Synthetic signals for ``--demo`` runs (no network).

All artists, tracks and DJs here are made up. They exist so you can preview
the dashboard and sanity-check scoring before pointing BassRadar at the web.
"""

from __future__ import annotations

import random
from datetime import timedelta

from .models import TrackSignal, utcnow

DEMO_TIER1 = ["Vortex Kid", "Mara Quell", "Subhaze", "Gritline", "Okami Bass"]
_OTHER_DJS = ["Lowkey Lyra", "Crate Theory", "Neon Ruin", "Dustbin Pilot", "Halcyon Rot", "Bitterhex", "Sora Drift",
              "Wubsmith", "Kilnfire", "Petal Bomb"]
_EVENTS = ["Echo Valley Festival 2026", "Underground Warehouse, Denver", "Bass Ravine Festival 2026", "Club Static, London"]
_KEYS = ["F Minor", "G Minor", "A Minor", "D# Minor", "C Minor", "F# Minor", "E Minor"]

_TRACKS = [
    # artist, title, genre, plays, reposts ratio, like ratio, age_days, n_tier1, n_other, chart_prev, chart_now
    ("Hollow Pyre", "Gnashing Teeth", "riddim", 38_000, 0.035, 0.11, 6, 4, 5, 64, 12),
    ("Kessla", "Low Orbit (VIP)", "tearout", 21_000, 0.028, 0.09, 9, 3, 3, None, None),
    ("Moth Engine", "ID", "dubstep", None, None, None, None, 3, 6, None, None),
    ("Rusk & Tamber", "Cinder Break", "colorbass", 64_000, 0.018, 0.07, 11, 1, 4, 88, 41),
    ("Nyxa", "Fractal Bloom", "colorbass", 12_500, 0.022, 0.10, 4, 0, 2, None, None),
    ("Grimwire", "Steel Lung", "tearout", 9_200, 0.031, 0.08, 3, 0, 1, None, None),
    ("Paperwolf", "Afterglow Theory", "drum & bass", 140_000, 0.009, 0.05, 13, 2, 3, 47, 19),
    ("Dread Coil", "Nail Gun", "riddim", 450_000, 0.006, 0.04, 20, 1, 2, 22, 18),
    ("Vellum", "Quiet Static", "dubstep", 4_100, 0.015, 0.06, 2, 0, 0, None, None),
    ("Oxbow Twins", "Sunken Choir", "drum & bass", 33_000, 0.012, 0.06, 17, 0, 3, 95, 70),
    ("Thorne", "Wobble Liturgy", "riddim", 18_000, 0.019, 0.07, 8, 0, 2, None, None),
    ("Legacy Giant", "Anthem 2014 (Remaster)", "dubstep", 5_400_000, 0.002, 0.02, 25, 3, 8, 3, 2),
    ("Saltmarsh", "Fog Engine", "dubstep", 2_600, 0.040, 0.12, 1, 0, 0, None, None),
    ("Kessla & Grimwire", "Blackout Protocol", "tearout", None, None, None, None, 2, 4, None, None),
    ("Lumen Drift", "Glass Canyon", "colorbass", 52_000, 0.010, 0.05, 28, 0, 1, None, None),
]


def demo_signals(seed: int = 7) -> list[TrackSignal]:
    rnd = random.Random(seed)
    now = utcnow()
    signals: list[TrackSignal] = []
    for artist, title, genre, plays, rr, lr, age, n_t1, n_other, prev, pos in _TRACKS:
        slug = f"{artist}-{title}".lower().replace(" ", "-").replace("&", "and").replace("(", "").replace(")", "")
        bpm = 140 if genre in ("riddim", "tearout", "dubstep") else 150 if genre == "colorbass" else 174
        key = rnd.choice(_KEYS)
        uploaded = now - timedelta(days=age) if age is not None else None
        if plays:
            signals.append(TrackSignal(
                source="soundcloud", title=title, artist=artist, url=f"https://soundcloud.com/demo-artist/{slug}",
                uploaded_at=uploaded, plays=plays, reposts=int(plays * rr), likes=int(plays * lr),
                comments=int(plays * rr * 0.4), genre=genre, extra={"demo": True}))
        if n_t1 or n_other:
            djs = rnd.sample(DEMO_TIER1, n_t1) + rnd.sample(_OTHER_DJS, n_other)
            signals.append(TrackSignal(
                source="1001tracklists", title=title, artist=artist, dj_support_count=len(djs), supporting_djs=djs,
                festival_plays=[f"{djs[0]} @ {rnd.choice(_EVENTS)}"] if n_t1 >= 2 else [], genre=genre,
                extra={"demo": True}))
        if pos:
            signals.append(TrackSignal(
                source="beatport", title=title, artist=artist, url=f"https://www.beatport.com/track/{slug}/0",
                uploaded_at=uploaded, chart_name="Dubstep Top 100", chart_position=pos, chart_previous_position=prev,
                bpm=bpm, key=key, genre=genre, extra={"demo": True, "fastest_mover": (prev - pos) >= 20}))
        if rnd.random() < 0.35 and plays:
            signals.append(TrackSignal(
                source="reddit", title=title, artist=artist, url=f"https://soundcloud.com/demo-artist/{slug}",
                uploaded_at=uploaded, community_score=rnd.randint(20, 200), community_comments=rnd.randint(15, 90),
                community_url="https://www.reddit.com/r/realdubstep/", genre=genre, extra={"demo": True}))
    return signals
