"""Normalise artist/title pairs so the same song matches across platforms."""

from __future__ import annotations

import re
import unicodedata

from .models import Track, TrackSignal

_FEAT = re.compile(r"\s*[\(\[]?\s*\b(feat\.?|ft\.?|featuring|with)\b.*?([\)\]]|$)", re.I)
_NOISE = re.compile(
    r"[\(\[]\s*(free download|free dl|out now|premiere|official( audio| video)?|original mix|extended mix|"
    r"clip|preview|forthcoming|hq|\d{4})\s*[\)\]]",
    re.I,
)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_ID_PATTERNS = re.compile(
    r"(^\s*id\s*$|\bid\s*-\s*id\b|[\(\[]\s*id\s*[\)\]]|\bunreleased\b|\bdubplate\b|\bforthcoming\b)", re.I
)

# "Artist - Title" is the most common format in SoundCloud/Reddit/YouTube titles.
_DASH_SPLIT = re.compile(r"\s+[-–—]\s+")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return text.lower()


def clean_title(title: str) -> str:
    t = _NOISE.sub(" ", title or "")
    t = _FEAT.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def split_artist_title(raw: str, fallback_artist: str = "") -> tuple[str, str]:
    """Split 'Artist - Title' strings. Falls back to the uploader name."""
    parts = _DASH_SPLIT.split(raw or "", maxsplit=1)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        return parts[0].strip(), parts[1].strip()
    return fallback_artist.strip(), (raw or "").strip()


def primary_artist(artist: str) -> str:
    a = _fold(artist)
    a = re.split(r"\s*(?:,|&|\+| x | and | vs\.? | feat\.? | ft\.? | featuring )\s*", a)[0]
    return _NON_ALNUM.sub("", a)


def track_key(artist: str, title: str) -> str:
    t = _NON_ALNUM.sub("", _fold(clean_title(title)))
    # Remove remix/VIP decoration ordering differences but keep the info.
    return f"{primary_artist(artist)}::{t}"


def looks_like_id(artist: str, title: str) -> bool:
    return bool(_ID_PATTERNS.search(title or "") or _ID_PATTERNS.search(artist or ""))


def merge_signals(signals: list[TrackSignal]) -> list[Track]:
    tracks: dict[str, Track] = {}
    for sig in signals:
        if not sig.title:
            continue
        key = track_key(sig.artist, sig.title)
        artist_part, title_part = key.split("::", 1)
        if title_part in ("", "id") or artist_part in ("", "id"):
            # Pure "ID - ID" entries can't be matched to anything; keep separately.
            key = f"{key}#{sig.source}:{sig.url or id(sig)}"
        if sig.is_unreleased_id is False and looks_like_id(sig.artist, sig.title):
            sig.is_unreleased_id = True
        track = tracks.get(key)
        if track is None:
            track = tracks[key] = Track(key=key, title=clean_title(sig.title) or sig.title, artist=sig.artist)
        track.signals.append(sig)
    return list(tracks.values())
