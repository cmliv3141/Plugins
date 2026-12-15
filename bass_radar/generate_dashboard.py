"""Render ``trend_report.html``: a single self-contained dark-mode dashboard.

Usually called by ``bassradar.py`` at the end of a run, but it can also
re-render from a saved ``tracks.json`` without scraping again::

    python generate_dashboard.py --input output/tracks.json --output output/trend_report.html
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from core.config import BASE_DIR, load_config, resolve_path
from core.models import utcnow

TEMPLATE_DIR = BASE_DIR / "templates"


def _safe_json(data: Any) -> Markup:
    """JSON that can't break out of a <script> block."""
    text = json.dumps(data, ensure_ascii=False, default=str)
    text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return Markup(text)


def render_dashboard(
    rows: list[dict[str, Any]],
    config: dict[str, Any],
    output_path: str | Path,
    source_status: list[dict[str, Any]] | None = None,
    generated_at: datetime | None = None,
) -> Path:
    env = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=select_autoescape(["html", "j2"]))
    template = env.get_template("trend_report.html.j2")
    generated_at = generated_at or utcnow()
    counts = {
        "tier1": sum(1 for r in rows if r["tier"] == 1),
        "tier2": sum(1 for r in rows if r["tier"] == 2),
        "tier3": sum(1 for r in rows if r["tier"] == 3),
        "ids": sum(1 for r in rows if "unreleased_id" in r["flags"]),
        "movers": sum(1 for r in rows if "fastest_mover" in r["flags"]),
    }
    html = template.render(
        tracks_json=_safe_json(rows),
        counts=counts,
        genres=config.get("genres", []),
        source_status=source_status or [],
        min_velocity=config["scoring"]["thresholds"].get("min_velocity", 0),
        max_plays=int(config["scoring"].get("max_lifetime_plays", 2_000_000)),
        generated_at_iso=generated_at.isoformat(),
        generated_at_display=generated_at.astimezone().strftime("%a %d %b %Y, %H:%M %Z"),
    )
    out = resolve_path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--input", help="tracks.json from a previous run (default: output.json_path)")
    parser.add_argument("--output", help="HTML path (default: output.dashboard_path)")
    args = parser.parse_args()
    cfg = load_config(args.config)
    src = resolve_path(args.input or cfg["output"]["json_path"])
    payload = json.loads(src.read_text(encoding="utf-8"))
    out = render_dashboard(
        payload["tracks"],
        cfg,
        args.output or cfg["output"]["dashboard_path"],
        payload.get("source_status"),
        datetime.fromisoformat(payload["generated_at"]) if payload.get("generated_at") else None,
    )
    print(f"Dashboard written to {out}")


if __name__ == "__main__":
    main()
