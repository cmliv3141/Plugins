"""Template-based concepts used when no Anthropic credentials are set or the API fails.

Less tailored than the LLM output, but the report always has something to shoot.
"""
from __future__ import annotations

from typing import Any

from config import Config
from models import PainPoint, TrendVideo

from .archetypes import ARCHETYPES
from .audio_matcher import match_track

TEMPLATES: dict[str, dict[str, Any]] = {
    "before_after": {
        "title": "Boring synth → {subgenre} monster in 3 moves",
        "visual": "Split screen: left side a sad init saw in {synth}, right side a black screen that says 'AFTER'",
        "verbal": "This is the most boring sound in {synth}. Give me 20 seconds.",
        "guide": [("Record the dry init patch playing one note", 4), ("Record each of the 3 processing moves, 1 shot each", 12),
                  ("Record the final sound over the drop", 6), ("Face/hands reaction shot", 3)],
    },
    "secret_trick": {
        "title": "Stop doing this with {tool}",
        "visual": "Extreme close-up of your cursor hovering over the {tool} depth knob, red X drawn on screen",
        "verbal": "Stop putting {tool} on everything until you know this...",
        "guide": [("Screen-record the 'wrong' way, 1 bar", 5), ("Screen-record the fix with the setting visible", 10),
                  ("A/B the two versions back to back", 8), ("Point at camera for CTA", 3)],
    },
    "ragebait_debate": {
        "title": "Is {secondary} even real music?",
        "visual": "You at your desk, deadpan, text on screen: '{secondary} isn't music. Prove me wrong.'",
        "verbal": "I'm going to say it. {secondary_cap} is just noise. Okay, now listen to this.",
        "guide": [("Deadpan statement to camera", 4), ("Hit play on your hardest {secondary} drop, film your face", 10),
                  ("Cut to the DAW arrangement for 3 seconds", 3), ("End on 'so... is it music?' text", 3)],
    },
    "crowd_drop": {
        "title": "POV: the drop you made in your bedroom hits a crowd",
        "visual": "Bedroom DAW shot hard-cutting to crowd footage on the first sub hit",
        "verbal": "I made this drop in my bedroom at 3am...",
        "guide": [("Film the DAW playing the build-up, 1 take", 6), ("Cut on the downbeat to crowd/gig footage", 12),
                  ("Close on your reaction or a phone screen with the track", 4)],
    },
    "sound_design_challenge": {
        "title": "Turning my microwave beep into a {subgenre} growl",
        "visual": "Phone filming the microwave as it beeps, then a hard cut to the {daw} sampler",
        "verbal": "My microwave just became my favourite bass patch.",
        "guide": [("Record the everyday sound on your phone", 4), ("Drop it in a sampler, film the resample chain in 2 shots", 12),
                  ("Play the finished growl in the drop", 8), ("Ask viewers what to sample next", 3)],
    },
}


def offline_concepts(cfg: Config, formats: list[TrendVideo], pain_points: list[PainPoint]) -> dict[str, Any]:
    p = cfg.producer
    tools = p.get("signature_tools") or ["OTT"]
    secondary = (p.get("secondary_styles") or ["riddim"])[0]
    ctx = {
        "subgenre": p.get("subgenre", "dubstep"),
        "synth": tools[0],
        "tool": next((t for t in tools if "ott" in t.lower()), tools[-1]),
        "secondary": secondary,
        "secondary_cap": secondary.capitalize(),
        "daw": p.get("daw", "your DAW"),
    }
    ctas = p.get("cta_assets") or ["Follow for part 2"]

    # Rank archetypes by how many of today's top formats use them.
    counts: dict[str, int] = {}
    for v in formats:
        counts[v.archetype] = counts.get(v.archetype, 0) + 1
    ordered = sorted(ARCHETYPES, key=lambda k: counts.get(k, 0), reverse=True)

    n = int(cfg.generator["concepts_per_day"])
    concepts = []
    unused_pains = list(pain_points)
    for i in range(n):
        key = ordered[i % len(ordered)]
        t = TEMPLATES[key]
        track, why = match_track(cfg.tracks, key)
        # Only teaching formats can honestly "answer" a community question.
        pain = ""
        if key in ("secret_trick", "before_after", "sound_design_challenge") and unused_pains:
            pain = unused_pains.pop(0).title
        guide = [{"step": s.format(**ctx), "seconds": sec} for s, sec in t["guide"]]
        concepts.append({
            "title": t["title"].format(**ctx),
            "archetype": key,
            "inspired_by": [j for j, v in enumerate(formats) if v.archetype == key][:3],
            "pain_point": pain,
            "hooks": {"visual": t["visual"].format(**ctx), "verbal": t["verbal"].format(**ctx), "cta": ctas[i % len(ctas)]},
            "script": "Template concept (offline mode). Add Anthropic credentials for a full script.",
            "shooting_guide": guide,
            "caption": t["title"].format(**ctx),
            "hashtags": [f"#{h}" for h in cfg.scan["hashtags"][:5]],
            "audio": {
                "track_title": track.title if track else "",
                "segment": f"drop at {track.drop_at}" if track and track.drop_at else "",
                "why": why,
                "is_own_track": bool(track),
            },
            "posting_tip": "Post when your audience is most active; reply to the first 10 comments fast.",
            "total_seconds": sum(g["seconds"] for g in guide),
            "over_time_budget": False,
        })
    analysis = [{
        "video_index": i, "archetype": v.archetype,
        "why_it_works": ARCHETYPES[v.archetype]["why"], "audio_note": "",
    } for i, v in enumerate(formats)]
    return {"formats": analysis, "concepts": concepts, "model": "offline templates"}
