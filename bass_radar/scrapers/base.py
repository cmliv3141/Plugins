"""Base class for all scrapers: shared config, logging and fallback handling."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

from core.http import PoliteClient
from core.models import TrackSignal
from core.storage import Storage


class BaseScraper(ABC):
    #: name used in config.yaml ``sources`` and in the cache table
    name: str = "base"

    def __init__(self, client: PoliteClient, config: dict[str, Any], storage: Storage | None = None):
        self.client = client
        self.config = config
        self.source_cfg: dict[str, Any] = config.get("sources", {}).get(self.name, {})
        self.storage = storage
        self.log = logging.getLogger(f"bassradar.{self.name}")

    @property
    def enabled(self) -> bool:
        return bool(self.source_cfg.get("enabled", True))

    @property
    def genres(self) -> list[str]:
        return list(self.config.get("genres", []))

    @abstractmethod
    async def scrape(self) -> list[TrackSignal]:
        """Fetch and parse; may raise. ``run`` adds the fallback."""

    async def run(self) -> list[TrackSignal]:
        """Scrape with fallback to the last good cached result."""
        if not self.enabled:
            self.log.info("disabled in config; skipping")
            return []
        try:
            signals = await self.scrape()
        except Exception as exc:  # noqa: BLE001 - one source must never kill the run
            self.log.error("scrape failed: %s", exc, exc_info=self.log.isEnabledFor(logging.DEBUG))
            signals = []
        if signals:
            self.log.info("collected %d signals", len(signals))
            if self.storage:
                self.storage.save_source(self.name, signals)
            return signals
        if self.storage:
            cached = self.storage.load_source(self.name)
            if cached:
                self.log.warning("no fresh data; using %d cached signals from last good run", len(cached))
                for s in cached:
                    s.extra["from_cache"] = True
                return cached
        self.log.warning("no data collected")
        return []

    def keyword_ok(self, text: str) -> bool:
        lowered = (text or "").lower()
        return not any(bad.lower() in lowered for bad in self.config.get("exclude_keywords", []))
