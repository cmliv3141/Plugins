"""SQLite persistence: chart position history and last-good scrape cache.

* ``chart_snapshots`` lets the store scraper find tracks that jumped 20+
  positions in the last 48 hours (Beatport doesn't publish that directly).
* ``source_cache`` stores the last successful result of every scraper so a
  blocked or broken source falls back to recent data instead of vanishing.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .models import TrackSignal, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS chart_snapshots (
    chart TEXT NOT NULL,
    track_key TEXT NOT NULL,
    position INTEGER NOT NULL,
    captured_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chart_time ON chart_snapshots(chart, captured_at);
CREATE TABLE IF NOT EXISTS source_cache (
    source TEXT PRIMARY KEY,
    captured_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
"""


class Storage:
    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "bassradar.sqlite3"
        self.conn = sqlite3.connect(self.path)
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # ----------------------------------------------------------- chart history
    def record_chart(self, chart: str, positions: dict[str, int], at: datetime | None = None) -> None:
        stamp = (at or utcnow()).isoformat()
        self.conn.executemany(
            "INSERT INTO chart_snapshots(chart, track_key, position, captured_at) VALUES (?,?,?,?)",
            [(chart, key, pos, stamp) for key, pos in positions.items()],
        )
        # Keep 60 days of history.
        cutoff = (utcnow() - timedelta(days=60)).isoformat()
        self.conn.execute("DELETE FROM chart_snapshots WHERE captured_at < ?", (cutoff,))
        self.conn.commit()

    def previous_positions(self, chart: str, window_hours: float) -> dict[str, int]:
        """Positions from the oldest snapshot inside ``window_hours``.

        If no snapshot is that recent, falls back to the newest older snapshot
        so the first runs after a gap still produce movement data.
        """
        since = (utcnow() - timedelta(hours=window_hours)).isoformat()
        row = self.conn.execute(
            "SELECT MIN(captured_at) FROM chart_snapshots WHERE chart=? AND captured_at>=?",
            (chart, since),
        ).fetchone()
        stamp = row[0] if row else None
        # Ignore a snapshot from the last hour (that's probably this same run).
        recent_cutoff = (utcnow() - timedelta(hours=1)).isoformat()
        if not stamp or stamp > recent_cutoff:
            row = self.conn.execute(
                "SELECT MAX(captured_at) FROM chart_snapshots WHERE chart=? AND captured_at<?",
                (chart, recent_cutoff),
            ).fetchone()
            stamp = row[0] if row else None
        if not stamp:
            return {}
        rows = self.conn.execute(
            "SELECT track_key, position FROM chart_snapshots WHERE chart=? AND captured_at=?",
            (chart, stamp),
        ).fetchall()
        return {k: p for k, p in rows}

    # ------------------------------------------------------------ source cache
    def save_source(self, source: str, signals: list[TrackSignal]) -> None:
        payload = json.dumps([s.to_dict() for s in signals])
        self.conn.execute(
            "INSERT OR REPLACE INTO source_cache(source, captured_at, payload) VALUES (?,?,?)",
            (source, utcnow().isoformat(), payload),
        )
        self.conn.commit()

    def load_source(self, source: str, max_age_days: float = 7) -> list[TrackSignal]:
        row = self.conn.execute(
            "SELECT captured_at, payload FROM source_cache WHERE source=?", (source,)
        ).fetchone()
        if not row:
            return []
        captured = datetime.fromisoformat(row[0])
        if utcnow() - captured > timedelta(days=max_age_days):
            return []
        return [TrackSignal.from_dict(d) for d in json.loads(row[1])]
