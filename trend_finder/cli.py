#!/usr/bin/env python3
"""TrendHook terminal report.

  python cli.py                 # full run: scrape → analyse → generate
  python cli.py --offline       # no network: cached/sample trends, template concepts unless creds work
  python cli.py --no-llm        # scrape, but use template concepts (no API cost)
  python cli.py --last          # re-show the most recent saved report
  python cli.py --json out.json # also write the report as JSON
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from config import load_config
from engine.pipeline import run
from scrapers.cache import Cache

console = Console()

STATUS_STYLE = {"live": "green", "cache": "yellow", "sample": "magenta", "failed": "red"}


def _n(x) -> str:
    if x is None:
        return "–"
    x = int(x)
    for unit, div in (("M", 1_000_000), ("K", 1_000)):
        if x >= div:
            return f"{x / div:.1f}{unit}"
    return str(x)


def render(report: dict) -> None:
    head = f"[bold]{report.get('producer') or 'Producer'}[/] · {report.get('subgenre', '')} · {report['generated_at']}"
    if report.get("scan_seconds") is not None:
        m, s = divmod(int(report["scan_seconds"]), 60)
        slow = sorted((x for x in report["sources"] if x.get("seconds")), key=lambda x: -x["seconds"])[:3]
        slow_txt = ", ".join(f"{x['source']} {x['seconds']:.0f}s" for x in slow)
        head += f"\n[dim]Scan took {m}m {s:02d}s" + (f" · slowest: {slow_txt}" if slow_txt else "")
        head += f" · network: {report.get('network', '?')}[/]"
    head += f"\n{report['videos_scanned']} videos scanned · {report['viral_count']} flagged high-virality · concepts by {report['model']}"
    console.print(Panel(head, title="TrendHook daily report", border_style="cyan"))

    if report.get("used_fallback_data") or report.get("llm_error"):
        lines = []
        bad = [s for s in report["sources"] if s["status"] != "live"]
        if bad:
            t = Table(box=box.SIMPLE, show_header=True, header_style="bold")
            for c in ("Source", "Using", "As of", "Why"):
                t.add_column(c)
            # Collapse identical rows (e.g. 20 sources all on bundled sample data)
            groups: dict[tuple, list[str]] = {}
            for s in bad:
                groups.setdefault((s["status"], s["fetched_at"], s["error"][:80]), []).append(s["source"])
            for (status, stamp, err), names in groups.items():
                label = names[0] if len(names) == 1 else f"{len(names)} sources ({', '.join(names[:3])}…)"
                t.add_row(label, f"[{STATUS_STYLE[status]}]{status}[/]", stamp, err)
            console.print(Panel(t, title="Fallback data in use", border_style="yellow"))
        if report.get("llm_error"):
            lines.append(f"Concept generator: {report['llm_error']} Showing template concepts.")
        for line in lines:
            console.print(f"[yellow]! {line}[/]")

    # Today's viral formats
    t = Table(title="Today's viral formats", box=box.ROUNDED, show_lines=True, expand=True)
    t.add_column("#", width=2)
    t.add_column("Platform / tag", width=14)
    t.add_column("Format", ratio=3)
    t.add_column("Views", justify="right", width=7)
    t.add_column("Eng.", justify="right", width=6)
    t.add_column("Share", justify="right", width=6)
    t.add_column("Why it's working", ratio=4)
    for i, f in enumerate(report["formats"]):
        flag = " [bold red]🔥[/]" if f["high_virality"] else ""
        sound = f"\n[dim]♪ {f['audio_title']}[/]" if f.get("audio_title") else ""
        t.add_row(
            str(i), f"{f['platform']}\n#{f['hashtag']}",
            f"[bold]{f['archetype_name']}[/]{flag}\n{f['caption'][:140]}{sound}",
            _n(f["views"]), f"{f['engagement_ratio']:.1%}",
            f"{f['share_rate']:.1%}" if f.get("shares") is not None else "–",
            f["why_it_works"] + (f"\n[dim]{f['audio_note']}[/]" if f.get("audio_note") else ""),
        )
    console.print(t)

    if report["sounds"]:
        s = Table(title="Trending sounds", box=box.SIMPLE_HEAD)
        for c in ("Sound", "Artist", "Uses", "Views", "Avg eng.", "Platforms"):
            s.add_column(c)
        for snd in report["sounds"]:
            s.add_row(snd["title"], snd["artist"], str(snd["uses"]), _n(snd["total_views"]),
                      f"{snd['avg_engagement']:.1%}", ", ".join(snd["platforms"]))
        console.print(s)

    if report["pain_points"]:
        p = Table(title="What producers are asking", box=box.SIMPLE_HEAD)
        p.add_column("Topic", style="cyan")
        p.add_column("Question")
        p.add_column("Score", justify="right")
        p.add_column("Source", style="dim")
        for pp in report["pain_points"][:10]:
            p.add_row(pp["topic"], pp["title"][:110], str(pp["score"]), pp["source"])
        console.print(p)

    console.rule("[bold]Your video concepts")
    for i, c in enumerate(report["concepts"], 1):
        h = c["hooks"]
        guide = "\n".join(f"  {j}. {s['step']} [dim]({s['seconds']}s)[/]" for j, s in enumerate(c["shooting_guide"], 1))
        over = " [red](over 30s budget)[/]" if c.get("over_time_budget") else ""
        audio = c["audio"]
        own = "" if audio.get("is_own_track", True) else " [red](not in your track list)[/]"
        body = (
            f"[bold magenta]Visual hook:[/] {h['visual']}\n"
            f"[bold magenta]Verbal hook (0-2s):[/] “{h['verbal']}”\n"
            f"[bold magenta]CTA:[/] {h['cta']}\n\n"
            + (f"[bold]Answers:[/] {c['pain_point']}\n" if c.get("pain_point") else "")
            + f"[bold]Script:[/] {c['script']}\n\n"
            f"[bold]Shooting guide[/] — {c.get('total_seconds', '?')}s total{over}\n{guide}\n\n"
            f"[bold]Audio:[/] {audio['track_title']}{own} · {audio['segment']}\n  [dim]{audio['why']}[/]\n"
            f"[bold]Caption:[/] {c['caption']}  [dim]{' '.join(c['hashtags'])}[/]\n"
            f"[bold]Tip:[/] {c['posting_tip']}"
        )
        console.print(Panel(body, title=f"{i}. {c['title']}", subtitle=c.get("archetype_name", ""), border_style="magenta"))


def _https_status(url: str, px) -> str:
    """One real HTTPS request (through the proxy if there is one)."""
    import requests

    session = requests.Session()
    if px.url:
        session.proxies.update(px.requests_proxies())
    elif px.forced_direct:
        session.trust_env = False
    try:
        r = session.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0 TrendHook-check"}, allow_redirects=False)
    except requests.exceptions.ProxyError as e:
        return "[red]proxy refused[/]" + (" (407: proxy needs a username/password)" if "407" in str(e) else f" ({type(e.__cause__ or e).__name__})")
    except requests.exceptions.SSLError:
        return "[red]certificate error[/] (install truststore: pip install truststore)"
    except requests.exceptions.ConnectTimeout:
        return "[red]timed out[/]"
    except requests.exceptions.RequestException as e:
        return f"[red]{type(e).__name__}[/]"
    # Any HTTP reply means the connection (and proxy) works. The home pages we probe
    # can answer 404 or 401 (api.anthropic.com/ has no page), which is fine.
    if r.status_code in (403, 429):
        return f"[yellow]reachable, but the site answered {r.status_code} (blocking or rate-limiting)[/]"
    return f"[green]reachable[/] [dim](HTTP {r.status_code})[/]"


def _anthropic_auth(px, model: str) -> str:
    """List models with the user's real credentials, through the same client the generator uses."""
    try:
        from engine.generator import GeneratorError, _client
        anthropic, client = _client(px)
    except Exception as e:  # GeneratorError or anything odd
        return f"[red]{e}[/]"
    try:
        client.models.retrieve(model)
        return f"[green]credentials work, {model} is available[/]"
    except anthropic.NotFoundError:
        return (f"[yellow]credentials work, but {model} isn't available to this account[/]. "
                "Change [generator].model in your profile.")
    except anthropic.AuthenticationError:
        return "[red]rejected the credentials[/] (run `ant auth login` or check ANTHROPIC_API_KEY)"
    except anthropic.APIConnectionError as e:
        cause = e.__cause__ or e
        return f"[red]couldn't connect[/] ({type(cause).__name__}: {str(cause)[:120]})"
    except anthropic.APIStatusError as e:
        return f"[yellow]HTTP {e.status_code}[/] {e.message[:120]}"
    except TypeError as e:
        if "authentication" in str(e).lower():
            return ("[red]no credentials found[/] in this window. Set ANTHROPIC_API_KEY "
                    "(e.g. setx ANTHROPIC_API_KEY \"sk-ant-...\", then open a new window) or run `ant auth login`.")
        return f"[red]TypeError: {str(e)[:150]}[/]"
    except Exception as e:
        return f"[red]{type(e).__name__}: {str(e)[:150]}[/]"


def check_network(cfg) -> int:
    import netcheck
    import proxy

    px = proxy.resolve(cfg.network.get("proxy", "auto"))
    certs = cfg.network.get("os_certificates", True) and proxy.use_os_certificates()
    console.print(f"[bold]Proxy:[/] {px.masked}  [dim]({px.source})[/]")
    console.print(f"[bold]Certificates:[/] {'operating system store' if certs else 'Python bundle (certifi)'}")
    if sys.platform == "win32":
        dn_url, dn_src = proxy.windows_dotnet_proxy()
        console.print(f"[bold]Proxy PowerShell/browsers use:[/] {proxy.mask(dn_url) if dn_url else 'none (direct)'}  [dim]({dn_src})[/]")
    win = proxy.windows_proxy_settings()
    if win:
        shown = {k: (proxy.mask(str(v)) if isinstance(v, str) else v) for k, v in win.items()}
        console.print(f"[bold]Windows proxy settings:[/] {shown}")

    hosts = ("www.tiktok.com", "www.instagram.com", "www.youtube.com", "www.reddit.com", "api.anthropic.com")
    t = Table(title="Network check", box=box.SIMPLE_HEAD)
    t.add_column("Host")
    t.add_column("HTTPS via " + ("proxy" if px.url else "direct"))
    if not px.url:
        t.add_column("TCP IPv4")
        t.add_column("TCP IPv6")
    color = lambda x: "green" if x == "ok" else ("dim" if x == "no address" else "red")  # noqa: E731
    https = {h: _https_status(f"https://{h}/", px) for h in hosts}
    probes = {r.host: r for r in netcheck.probe(hosts)} if not px.url else {}
    for h in hosts:
        row = [h, https[h]]
        if h in probes:
            r = probes[h]
            row += [f"[{color(r.ipv4)}]{r.ipv4}[/]", f"[{color(r.ipv6)}]{r.ipv6}[/]"]
        t.add_row(*row)
    console.print(t)
    console.print(f"[bold]Anthropic API:[/] {_anthropic_auth(px, cfg.generator["model"])}")

    if px.url and any("407" in v for v in https.values()):
        console.print("[yellow]The proxy wants a login.[/] Put it in the URL: "
                      "TRENDHOOK_PROXY=http://user:password@host:port")
    elif px.url and all("proxy refused" in v or "timed out" in v for v in https.values()):
        console.print("[red]Nothing gets through the proxy.[/] Check the host and port, and that it's an HTTP(S) "
                      "proxy (for SOCKS use socks5://host:port and pip install pysocks socksio).")
    if probes and any(r.ipv4 == "ok" and r.ipv6.startswith("fail") for r in probes.values()):
        console.print("[yellow]IPv6 is broken here.[/] TrendHook switches to IPv4 automatically "
                      "([network] ip_version = \"auto\").")
    if not px.url and probes and all(r.ipv4 != "ok" and r.ipv6 != "ok" for r in probes.values()):
        console.print("[red]No direct connections get out.[/] This network probably requires a proxy. "
                      "Set [network] proxy in your profile or TRENDHOOK_PROXY (see README > Proxy).")
    return 0


def _utf8_console() -> None:
    """Windows consoles and redirected output default to cp1252, which can't print
    emoji or arrows from scraped captions. Switch stdout/stderr to UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    ap = argparse.ArgumentParser(description="TrendHook: social trend analyzer & content strategy generator")
    ap.add_argument("--profile", help="path to producer_profile.toml")
    ap.add_argument("--offline", action="store_true", help="skip scraping, use cached/sample trends")
    ap.add_argument("--no-llm", action="store_true", help="skip the Claude call, use template concepts")
    ap.add_argument("--last", action="store_true", help="show the last saved report without running")
    ap.add_argument("--json", metavar="PATH", help="also write the report to a JSON file")
    ap.add_argument("--check-network", action="store_true", help="test IPv4/IPv6 reachability of each platform and exit")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    try:
        cfg = load_config(args.profile)
    except (FileNotFoundError, ValueError) as e:
        console.print(f"[red]Config error:[/] {e}")
        return 2
    if args.check_network:
        return check_network(cfg)
    if cfg.profile_path.name.endswith(".example.toml"):
        console.print("[yellow]Using the example profile. Copy producer_profile.example.toml to producer_profile.toml and make it yours.[/]")

    if args.last:
        hit = Cache(cfg.cache_dir).load_latest_report()
        if not hit:
            console.print("[red]No saved report yet. Run without --last first.[/]")
            return 1
        report = hit[0]
    else:
        with console.status("Scanning…") as status:
            report = run(cfg, offline=args.offline, no_llm=args.no_llm,
                         progress=lambda msg: status.update(f"Scanning {msg}…"))
    render(report)
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        console.print(f"[dim]Wrote {args.json}[/]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
