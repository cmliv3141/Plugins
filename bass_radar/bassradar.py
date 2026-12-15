#!/usr/bin/env python3
"""BassRadar: underground electronic music trend & momentum scraper.

Single command run (scrape -> score -> dashboard/CSV/JSON):

    python bassradar.py                 # all enabled sources
    python bassradar.py --demo --open   # synthetic data, no network
    python bassradar.py --sources soundcloud,reddit
    python bassradar.py export-spotify --tier 2   # playlist from the last run
    python bassradar.py doctor          # diagnose timeouts / connection problems
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import webbrowser
from pathlib import Path
from typing import Any

from analytics.velocity import VelocityEngine
from core.config import load_config, resolve_path
from core.http import PoliteClient
from core.matching import merge_signals
from core.models import TrackSignal, utcnow
from core.storage import Storage
from exporters.csv_export import write_csv
from generate_dashboard import render_dashboard
from scrapers.reddit_scraper import RedditScraper
from scrapers.soundcloud_scraper import SoundCloudScraper
from scrapers.store_scraper import StoreScraper
from scrapers.tracklist_scraper import TracklistScraper
from scrapers.youtube_scraper import YouTubeScraper

log = logging.getLogger("bassradar")

SCRAPERS = {
    "soundcloud": SoundCloudScraper,
    "tracklists": TracklistScraper,
    "beatport": StoreScraper,  # also covers bandcamp
    "reddit": RedditScraper,
    "youtube": YouTubeScraper,
}


async def collect(cfg: dict[str, Any], storage: Storage, only: set[str] | None) -> tuple[list[TrackSignal], list[dict]]:
    status: list[dict[str, Any]] = []
    async with PoliteClient(cfg["http"]) as client:
        scrapers = [cls(client, cfg, storage) for name, cls in SCRAPERS.items() if not only or name in only]
        results = await asyncio.gather(*(s.run() for s in scrapers), return_exceptions=True)
    signals: list[TrackSignal] = []
    for scraper, result in zip(scrapers, results):
        if isinstance(result, BaseException):
            log.error("%s crashed: %s", scraper.name, result)
            status.append({"name": scraper.name, "state": "failed", "count": 0, "detail": str(result)})
            continue
        cached = any(s.extra.get("from_cache") for s in result)
        state = "disabled" if not scraper.enabled else "cached" if cached else "ok" if result else "failed"
        status.append({"name": scraper.name, "state": state, "count": len(result),
                       "detail": "using last good cached data" if cached else ""})
        signals += result
    return signals, status


def run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    data_dir = resolve_path(cfg["output"]["data_dir"])
    storage = Storage(data_dir)
    try:
        if args.demo:
            from core.demo_data import DEMO_TIER1, demo_signals

            cfg["tier1_djs"] = list(cfg.get("tier1_djs", [])) + DEMO_TIER1
            signals = demo_signals()
            status = [{"name": "demo data", "state": "ok", "count": len(signals), "detail": "synthetic"}]
        else:
            only = set(args.sources.split(",")) if args.sources else None
            signals, status = asyncio.run(collect(cfg, storage, only))
    finally:
        storage.close()

    tracks = merge_signals(signals)
    engine = VelocityEngine(cfg)
    ranked = engine.rank(tracks, limit=int(cfg["output"].get("max_tracks", 300)))
    rows = [t.to_row() for t in ranked]
    generated_at = utcnow()

    json_path = resolve_path(cfg["output"]["json_path"])
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(
        {"generated_at": generated_at.isoformat(), "source_status": status, "tracks": rows}, indent=2, default=str))
    csv_path = write_csv(rows, resolve_path(cfg["output"]["csv_path"]))
    html_path = render_dashboard(rows, cfg, cfg["output"]["dashboard_path"], status, generated_at)

    tiers = {n: sum(1 for r in rows if r["tier"] == n) for n in (1, 2, 3)}
    print(f"{len(signals)} signals -> {len(tracks)} tracks -> {len(rows)} ranked "
          f"(T1 breakout {tiers[1]}, T2 rising {tiers[2]}, T3 watchlist {tiers[3]})")
    for r in rows[:10]:
        print(f"  [{r['velocity']:5.1f}] T{r['tier']} {r['artist']} - {r['title']}  {' '.join(r['flags'])}")
    print(f"Dashboard: {html_path}\nCSV:       {csv_path}\nJSON:      {json_path}")
    if args.open:
        webbrowser.open(html_path.as_uri())
    return 0


def export_spotify(args: argparse.Namespace) -> int:
    from exporters.spotify_export import SpotifyExporter

    cfg = load_config(args.config)
    payload = json.loads(resolve_path(cfg["output"]["json_path"]).read_text())
    rows = [r for r in payload["tracks"] if r["tier"] <= args.tier and r["velocity"] >= args.min_velocity]
    rows = rows[: args.limit]
    if not rows:
        print("No tracks match; lower --min-velocity or raise --tier.")
        return 1
    exporter = SpotifyExporter(cfg, resolve_path(cfg["output"]["data_dir"]))
    asyncio.run(exporter.export(rows))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.yaml", help="path to config.yaml")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command")

    for p in (parser, sub.add_parser("run", help="scrape, score and build the dashboard (default)")):
        p.add_argument("--demo", action="store_true", help="use synthetic data, no network")
        p.add_argument("--sources", help="comma list: " + ",".join(SCRAPERS))
        p.add_argument("--open", action="store_true", help="open the dashboard when done")

    dp = sub.add_parser("doctor", help="diagnose timeouts and connection problems")
    dp.add_argument("--timeout", type=float, default=10.0)

    sp = sub.add_parser("export-spotify", help="create a Spotify playlist from the last run")
    sp.add_argument("--tier", type=int, default=1, help="include tiers up to this (1 = breakouts only)")
    sp.add_argument("--min-velocity", type=float, default=0)
    sp.add_argument("--limit", type=int, default=100)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.command == "doctor":
        from core.doctor import run_doctor

        asyncio.run(run_doctor(load_config(args.config), args.timeout))
        return 0
    if args.command == "export-spotify":
        return export_spotify(args)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
