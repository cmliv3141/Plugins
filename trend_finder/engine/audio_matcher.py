"""Match the producer's own tracks to a video format by mood and energy."""
from __future__ import annotations

from config import Track

from .archetypes import ARCHETYPES

ARCHETYPE_ENERGY = {
    "before_after": 9,
    "secret_trick": 7,
    "ragebait_debate": 7,
    "crowd_drop": 10,
    "sound_design_challenge": 8,
}


def match_track(tracks: list[Track], archetype: str) -> tuple[Track | None, str]:
    """Return the best-fitting track and a short reason."""
    if not tracks:
        return None, "Add your tracks to producer_profile.toml to get recommendations."
    wanted = set(ARCHETYPES.get(archetype, {}).get("moods", ()))
    target = ARCHETYPE_ENERGY.get(archetype, 8)

    def score(t: Track) -> float:
        overlap = len(wanted & {m.lower() for m in t.mood})
        return overlap * 2 - abs((t.energy or 5) - target) * 0.5

    best = max(tracks, key=score)
    shared = sorted(wanted & {m.lower() for m in best.mood})
    why = f"mood match: {', '.join(shared)}" if shared else "closest energy level"
    clip = f" Clip from the drop at {best.drop_at}." if best.drop_at else ""
    return best, f"{why}; energy {best.energy}/10 vs ~{target}/10 this format wants.{clip}"
