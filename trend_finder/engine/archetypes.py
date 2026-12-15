"""Format archetypes and a keyword classifier.

The LLM does the real deconstruction; this classifier gives it a first guess and
keeps the offline report useful when no API key is set.
"""
from __future__ import annotations

from models import TrendVideo

ARCHETYPES: dict[str, dict] = {
    "before_after": {
        "name": 'The "Before vs After"',
        "summary": "Show a bland sound, then the processed/resampled version. The payoff is the contrast.",
        "why": "Instant, visible transformation in under 10 seconds; viewers rewatch to hear the difference and share it.",
        "keywords": ("before", "after", "vs", "resampl", "transform", "turned", "glow up", "from this to", "→", "->"),
        "moods": ("aggressive", "metallic", "heavy", "tearout", "chaotic"),
    },
    "secret_trick": {
        "name": 'The "One Secret Trick"',
        "summary": "One plugin hack or setting, framed as something most producers get wrong.",
        "why": "Saves and shares from producers who want to remember the tip; strong comment bait ('wait, what setting?').",
        "keywords": ("trick", "hack", "secret", "tip", "stop ", "nobody", "don't", "dont", "you need", "this setting", "ott", "serum", "vital", "how to"),
        "moods": ("bouncy", "wonky", "riddim", "playful", "clean"),
    },
    "ragebait_debate": {
        "name": 'The "Ragebait / Debate"',
        "summary": "A spicy opinion ('Is riddim real music?') that splits the comments.",
        "why": "Comments are the strongest ranking signal; disagreement drives replies, stitches and duets.",
        "keywords": ("real music", "unpopular", "opinion", "hot take", "debate", "overrated", "underrated", "fight me", "is riddim", "vs ", "worst", "dead"),
        "moods": ("wonky", "riddim", "bouncy", "aggressive"),
    },
    "crowd_drop": {
        "name": 'The "Crowd Reaction / Drop"',
        "summary": "Festival or club footage built around the moment the drop hits.",
        "why": "Pure energy and FOMO; easy to share to friends you go to shows with; strong audio-first loop.",
        "keywords": ("crowd", "festival", "drop", "rail", "headbang", "mosh", "live", "set", "lost lands", "edc", "reaction", "pit", "djlife"),
        "moods": ("aggressive", "heavy", "chaotic", "tearout", "euphoric"),
    },
    "sound_design_challenge": {
        "name": 'The "Sound Design Challenge"',
        "summary": "Turn an everyday sound (microwave beep, door creak, cat) into a bass growl.",
        "why": "Absurd premise hooks non-producers too; the reveal is satisfying and begs for 'do X next' comments.",
        "keywords": ("challenge", "made a", "turned", "into a", "from a", "microwave", "sample", "recorded", "found sound", "everyday", "only using", "bass out of"),
        "moods": ("metallic", "wonky", "playful", "chaotic"),
    },
}

DEFAULT_ARCHETYPE = "secret_trick"


def classify(v: TrendVideo) -> str:
    text = f"{v.caption} {' '.join(v.top_comments)}".lower()
    scores = {k: sum(1 for w in a["keywords"] if w in text) for k, a in ARCHETYPES.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else DEFAULT_ARCHETYPE


def classify_all(videos: list[TrendVideo]) -> list[TrendVideo]:
    for v in videos:
        v.archetype = classify(v)
    return videos
