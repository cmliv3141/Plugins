"""Load ``config.yaml`` and merge it over sane defaults."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent

DEFAULTS: dict[str, Any] = {
    "genres": ["dubstep", "riddim", "tearout", "colorbass", "drum & bass"],
    "keywords": [],
    "exclude_keywords": ["type beat", "free beat"],
    "http": {
        "timeout_seconds": 20,
        "connect_timeout_seconds": 10,
        "ip_version": "auto",
        "host_failure_limit": 3,
        "max_retries": 3,
        "backoff_base_seconds": 2.0,
        "max_concurrency": 4,
        "min_interval_seconds": {"default": 1.5},
        "proxy": "auto",
        "use_system_certificates": True,
        "user_agents": [],
    },
    "sources": {
        "soundcloud": {"enabled": True, "client_id": None, "min_age_days": 0, "max_age_days": 30, "limit_per_tag": 100},
        "tracklists": {"enabled": True, "trending_urls": [], "recent_tracklist_urls": [], "max_tracklists": 15},
        "beatport": {"enabled": True, "charts": []},
        "bandcamp": {"enabled": True, "tags": ["dubstep"]},
        "reddit": {"enabled": True, "subreddits": ["realdubstep", "edmproduction", "electronicmusic"],
                   "time_filter": "week", "limit": 100, "min_comment_ratio": 0.25, "min_score": 3},
        "youtube": {"enabled": False, "api_key": None, "max_results_per_query": 25},
    },
    "scoring": {
        "max_lifetime_plays": 2_000_000,
        "fresh_window_days": 14,
        "decay_half_life_days": 10,
        "tier1_dj_threshold": 3,
        "dj_multiplier": 1.35,
        "fastest_mover_min_jump": 20,
        "fastest_mover_window_hours": 48,
        "weights": {"engagement": 0.35, "pace": 0.20, "dj_support": 0.25, "chart": 0.10, "community": 0.10},
        "thresholds": {"min_velocity": 25, "breakout": 70, "rising": 45},
    },
    "tier1_djs": [],
    "output": {
        "dashboard_path": "output/trend_report.html",
        "json_path": "output/tracks.json",
        "csv_path": "output/tracks.csv",
        "data_dir": "data",
        "max_tracks": 300,
    },
    "spotify": {"client_id": None, "redirect_uri": "http://127.0.0.1:8888/callback",
                "playlist_name": "BassRadar Breakouts", "public": False},
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _apply_env(cfg: dict[str, Any]) -> None:
    """Secrets may live in env vars instead of the YAML file."""
    env_map = {
        ("sources", "soundcloud", "client_id"): "BASSRADAR_SOUNDCLOUD_CLIENT_ID",
        ("sources", "youtube", "api_key"): "BASSRADAR_YOUTUBE_API_KEY",
        ("sources", "reddit", "client_id"): "BASSRADAR_REDDIT_CLIENT_ID",
        ("sources", "reddit", "client_secret"): "BASSRADAR_REDDIT_CLIENT_SECRET",
        ("spotify", "client_id"): "BASSRADAR_SPOTIFY_CLIENT_ID",
    }
    for path, env in env_map.items():
        value = os.environ.get(env)
        if value:
            node = cfg
            for part in path[:-1]:
                node = node.setdefault(part, {})
            node[path[-1]] = value


def resolve_path(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else BASE_DIR / p


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    cfg_path = resolve_path(path or "config.yaml")
    user_cfg: dict[str, Any] = {}
    if cfg_path.exists():
        with open(cfg_path, encoding="utf-8") as fh:
            user_cfg = yaml.safe_load(fh) or {}
    cfg = _deep_merge(DEFAULTS, user_cfg)
    _apply_env(cfg)
    cfg["tier1_djs_normalized"] = {d.strip().lower() for d in cfg.get("tier1_djs", []) if d}
    return cfg
