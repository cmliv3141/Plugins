"""Tiny JSON file cache. Every successful live fetch is written here, and any
failed fetch (rate limit, login wall, network) falls back to the newest copy.

Layout:  <cache_dir>/<kind>/<key>/<UTC timestamp>.json
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

KEEP_SNAPSHOTS = 14


def _slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", s).strip("_") or "default"


class Cache:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _dir(self, kind: str, key: str) -> Path:
        return self.root / _slug(kind) / _slug(key)

    def save(self, kind: str, key: str, items: list[dict[str, Any]], keep: int = KEEP_SNAPSHOTS) -> Path:
        d = self._dir(kind, key)
        d.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = d / f"{stamp}.json"
        # unique temp name: several threads may save the same key at once
        tmp = path.with_name(f"{stamp}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"fetched_at": stamp, "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            tmp.replace(path)
            for old in sorted(d.glob("*.json"))[:-keep]:
                old.unlink(missing_ok=True)
        except OSError:  # Windows: file briefly locked by a reader in another thread
            tmp.unlink(missing_ok=True)
        return path

    def load_latest(self, kind: str, key: str) -> tuple[list[dict[str, Any]], str] | None:
        d = self._dir(kind, key)
        for path in sorted(d.glob("*.json"), reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return data["items"], data.get("fetched_at", path.stem)
            except (OSError, ValueError, KeyError):
                continue  # corrupt snapshot, try the previous one
        return None

    def save_report(self, report: dict[str, Any]) -> Path:
        return self.save("reports", "daily", [report])

    def load_latest_report(self) -> tuple[dict[str, Any], str] | None:
        hit = self.load_latest("reports", "daily")
        if hit and hit[0]:
            return hit[0][0], hit[1]
        return None
