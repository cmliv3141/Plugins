"""Write the ranked tracks to CSV (same columns as the dashboard's export)."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

COLUMNS = [
    "velocity", "tier", "artist", "title", "genre", "bpm", "key_signature", "plays", "likes", "reposts",
    "comments", "dj_support_count", "chart_position", "chart_jump", "age_days", "flags", "supporting_djs",
    "soundcloud_url", "beatport_url", "spotify_url", "youtube_url",
]


def _cell(value: Any) -> Any:
    if isinstance(value, list):
        value = "; ".join(map(str, value))
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        value = "'" + value  # stop spreadsheet formula injection from scraped titles
    return value


def write_csv(rows: list[dict[str, Any]], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _cell(row.get(k)) for k in COLUMNS})
    return path
