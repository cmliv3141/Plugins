"""End-to-end daily run: ingest → score → classify → generate → report dict."""
from __future__ import annotations

import logging
import time
from dataclasses import asdict
from datetime import datetime
from typing import Any, Callable

import netcheck
import proxy
from config import Config
from scrapers import collect_trends
from scrapers.cache import Cache
from scrapers.shortform import fetch_top_comments

from .archetypes import ARCHETYPES, classify_all
from .generator import GeneratorError, generate
from .metrics import score_videos, top_formats, trending_sounds
from .offline import offline_concepts

log = logging.getLogger(__name__)


def run(
    cfg: Config,
    *,
    offline: bool = False,
    no_llm: bool = False,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    if offline and no_llm:
        network, px = "offline", proxy.ProxySetting(None, "offline")
    else:
        px = proxy.resolve(cfg.network.get("proxy", "auto"))
        if cfg.network.get("os_certificates", True):
            proxy.use_os_certificates()
        network = netcheck.apply(cfg.network.get("ip_version", "auto"), px.url)
        network = f"proxy {px.masked} ({px.source}); {network}" if px.url else f"{px.source}; {network}"
    cfg.scan["_proxy"] = px
    log.info("network: %s", network)
    ingest = collect_trends(cfg, offline=offline, progress=progress)
    videos = score_videos(
        ingest.videos,
        er_floor=float(cfg.scan["viral_engagement_ratio"]),
        share_floor=float(cfg.scan["viral_share_rate"]),
    )
    classify_all(videos)
    formats = top_formats(videos, int(cfg.generator["top_formats"]))
    sounds = trending_sounds(videos)
    if not offline:
        if progress:
            progress("top comments for the final formats")
        fetch_top_comments(formats, cfg.scan, deadline=time.monotonic() + 120)
        classify_all(formats)  # comments sharpen the archetype guess

    llm_error = ""
    if progress:
        progress("generating concepts")
    if no_llm:
        gen = offline_concepts(cfg, formats, ingest.pain_points)
        llm_error = "Claude step skipped by request."
    else:
        try:
            gen = generate(cfg, formats, ingest.pain_points)
        except GeneratorError as e:
            log.warning("LLM step failed: %s", e)
            llm_error = str(e)
            gen = offline_concepts(cfg, formats, ingest.pain_points)

    # Merge the model's per-format analysis back onto the videos.
    analysis = {a["video_index"]: a for a in gen.get("formats", []) if isinstance(a.get("video_index"), int)}
    format_rows = []
    for i, v in enumerate(formats):
        a = analysis.get(i, {})
        arche = a.get("archetype") or v.archetype
        format_rows.append({
            **v.to_dict(),
            "archetype": arche,
            "archetype_name": ARCHETYPES.get(arche, {}).get("name", arche),
            "why_it_works": a.get("why_it_works") or ARCHETYPES.get(arche, {}).get("why", ""),
            "audio_note": a.get("audio_note", ""),
        })
    for c in gen.get("concepts", []):
        c["archetype_name"] = ARCHETYPES.get(c.get("archetype"), {}).get("name", c.get("archetype", ""))

    report = {
        "generated_at": datetime.now().isoformat(timespec="minutes"),
        "producer": cfg.producer.get("artist_name", ""),
        "subgenre": cfg.producer.get("subgenre", ""),
        "model": gen.get("model", ""),
        "llm_error": llm_error,
        "sources": [asdict(s) for s in ingest.sources],
        "network": network,
        "scan_seconds": ingest.seconds,
        "used_fallback_data": any(s.status in ("cache", "sample") for s in ingest.sources),
        "videos_scanned": len(videos),
        "viral_count": sum(1 for v in videos if v.high_virality),
        "formats": format_rows,
        "sounds": [asdict(s) for s in sounds],
        "pain_points": [p.to_dict() for p in ingest.pain_points],
        "concepts": gen.get("concepts", []),
    }
    try:
        Cache(cfg.cache_dir).save_report(report)
    except OSError as e:  # never lose the report because the cache folder is unwritable
        log.warning("couldn't save report to cache: %s", e)
    return report
