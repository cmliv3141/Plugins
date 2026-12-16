# TrendHook: social trend analyzer & content strategy generator

TrendHook watches what's working on **TikTok, Instagram Reels and YouTube Shorts** in the
dubstep / EDM / music-production niche, finds the questions producers keep asking on
**Reddit and Discord**, and has **Claude** turn the best formats into daily video concepts
written for *your* brand: three hooks each, a shooting guide under 30 seconds, and which of
*your own* tracks to put under it.

```
scrapers/   ── yt-dlp (TikTok / IG / Shorts) + Reddit / Discord ──► JSON cache
engine/     ── engagement maths ► archetypes ► Claude concepts ► report
cli.py      ── Rich terminal report
app.py      ── Streamlit local web UI
```

## Quick start

```bash
cd trend_finder
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp producer_profile.example.toml producer_profile.toml # then edit it (see below)

# Anthropic credentials (pick one)
ant auth login                       # browser sign-in, no key to paste
export ANTHROPIC_API_KEY=sk-ant-...  # or an API key from console.anthropic.com

python cli.py                        # terminal report
streamlit run app.py                 # web UI at http://localhost:8501
```

**On Windows (PowerShell)** the same steps are:

```powershell
cd trend_finder
py -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item producer_profile.example.toml producer_profile.toml
$env:ANTHROPIC_API_KEY = "sk-ant-..."   # or: ant auth login
python cli.py --offline --no-llm
```

TrendHook reads and writes all its files as UTF-8 and switches the terminal output to UTF-8,
so emoji and symbols in captions work on Windows. In `producer_profile.toml`, write Windows
paths in single quotes (`'C:\Users\you\cookies.txt'`) or with forward slashes, because a
backslash inside double quotes is an escape character in TOML.

Try it with no network and no API key first. It uses the bundled sample data and template concepts:

```bash
python cli.py --offline --no-llm
```

### CLI options

| Flag | What it does |
|---|---|
| *(none)* | Full run: scrape → score → classify → Claude → report |
| `--offline` | Don't scrape. Use the newest cached trends (or the bundled sample) |
| `--no-llm` | Don't call Claude. Use the built-in template concepts (free) |
| `--last` | Re-show the most recent saved report instantly |
| `--json out.json` | Also save the report as JSON |
| `--profile path.toml` | Use a different producer profile |
| `--check-network` | Test IPv4/IPv6 reachability of each platform and Anthropic, then exit |
| `-v` | Verbose logging (shows why a scrape failed) |

## API keys and credentials

All secrets come from **environment variables**. Never put them in the profile file.
You can keep them in a `.env` file and `source` it (the file is git-ignored).

| Variable | Needed for | How to get it |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude concepts | Run `ant auth login` instead, or create a key at console.anthropic.com → API keys |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` | Reliable Reddit access (optional) | reddit.com/prefs/apps → *create another app* → type **script**. Without these TrendHook uses Reddit's public JSON, which gets throttled quickly |
| `DISCORD_BOT_TOKEN` | Discord pain points (optional) | discord.com/developers → New Application → Bot → Reset Token. Enable **Message Content Intent**, invite the bot to servers you run or have permission for, and add channel IDs to `[pain_points].discord_channel_ids` |
| `TRENDHOOK_PROXY` | Proxy for all traffic (optional, overrides the profile) | e.g. `http://user:password@proxy.example.com:8080`. See [Proxy](#proxy) |
| `TRENDHOOK_MODEL` | Override the model (optional) | e.g. `claude-sonnet-5-5` for lower cost |
| `TRENDHOOK_PROFILE` | Profile path (optional) | |
| `TRENDHOOK_CACHE_DIR` | Cache location (optional, default `./.cache`) | |

### What works on each platform (December 2026)

| Platform | Status | What to do |
|---|---|---|
| **YouTube Shorts** | Hashtag pages work. Newest uploads fill in when the hashtag's top Shorts are older than `max_age_days` | If you see "bot check" or "sign in", export `cookies.txt` (below) |
| **TikTok** | Hashtag pages **don't work** in yt-dlp any more (TikTok locked the API it used). Creator pages work, with views, comments, shares and sound | List accounts to watch in `[scan].tiktok_creators` |
| **Instagram** | Hashtag pages **don't work** in yt-dlp, even with cookies | Leave `instagram` out of `[scan].platforms` |
| **Reddit** | The JSON API often answers 403 on company or cloud networks; TrendHook then reads the RSS feed instead (no scores, Reddit's own top order) | For scores, add `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` |

**cookies.txt:** in a browser where you're signed in, use a "Get cookies.txt LOCALLY"
extension to export cookies for youtube.com (and tiktok.com if needed), save the file, and set
`cookies_file = 'C:\Users\you\cookies.txt'`. Use a secondary account.

When a platform fails, the report's "Fallback data" table says why and what to change. Once
any real data exists, the bundled sample videos are no longer mixed into the report.

## Customising your producer profile

Everything about *you* lives in `producer_profile.toml`:

```toml
[producer]
artist_name = "WUBLORD"
subgenre = "riddim"                       # riddim, tearout, melodic dubstep, brostep, deathstep, color bass…
secondary_styles = ["tearout", "trap"]
brand_voice = "deadpan, sarcastic, secretly very helpful"
daw = "FL Studio 2025"
signature_tools = ["Serum 2", "OTT", "Kilohearts Disperser"]
avoid = ["dancing", "showing my face"]
cta_assets = ["free riddim Serum bank (link in bio)", "comment WUB for the stems"]

[[tracks]]                                 # one block per track
title = "Spaceship Riddim"
bpm = 150
key = "F minor"
mood = ["wonky", "bouncy", "riddim"]       # free-form; drives audio matching
energy = 9                                 # 1-10
drop_at = "0:48"
```

* **Subgenre and style:** `subgenre`, `secondary_styles` and `brand_voice` shape every hook Claude writes.
  `avoid` keeps it from suggesting formats you won't film.
* **Tracks:** list your recent releases and WIPs. Each concept recommends one by exact title and
  section; titles Claude makes up get flagged *not in your track list*.
* **What to scan:** in `[scan]`, set `hashtags`, `platforms`, `videos_per_hashtag`, `max_age_days`.
  For a riddim-only feed, try `hashtags = ["riddim", "riddimdubstep", "wonky", "dubstep"]`.
* **Virality thresholds:** `viral_engagement_ratio` and `viral_share_rate` (see below).
* **Communities:** in `[pain_points]`, set `subreddits` and `time_window` (`day` / `week` / `month`).
* **Generator:** in `[generator]`, set `model` (default `claude-opus-5-5`), `effort`
  (`low`…`max`, default `medium`), `top_formats` (default 10) and `concepts_per_day` (default 5).

## How it works

### 1. Trend ingestion (`scrapers/`)

* `shortform.py` uses yt-dlp in metadata-only mode on each YouTube hashtag page
  (`youtube.com/hashtag/…/shorts`, topped up with the newest `#tag #shorts` uploads) and on
  the TikTok accounts in `tiktok_creators` (see the table above for TikTok and Instagram hashtags). For each video it reads views, likes, comments,
  **shares** (TikTok only; the other platforms don't expose them), the **sound used**, the
  caption, and top comments (YouTube only, see below). Videos over 3 minutes or older than
  `max_age_days` are dropped. A TikTok creator page already includes every stat, so it
  costs one request per creator. YouTube videos need one extra request each, run in parallel
  and reused across hashtags and for `video_cache_hours`.
* `pain_points.py` pulls top posts from your subreddits (and Discord channels), keeps the
  questions and complaints ("how do I…", "…sounds empty", "help"), tags each with a topic
  (sub bass, tearout flow, OTT, mixing…) and ranks them by score plus comments.
* **Top comments:** yt-dlp can cap YouTube comments, but on TikTok and Instagram it
  downloads every comment, which is slow and gets you rate-limited. So top comments are
  only pulled for YouTube, and only for the videos that make the final top 10.

### 2. Scoring (`engine/metrics.py`)

* **Engagement ratio** = `(comments + shares) / views`
* **Share rate** = `shares / views`
* A video is flagged 🔥 **high virality** when it has ≥1,000 views, clears
  `viral_engagement_ratio` (and `viral_share_rate` where shares exist), and either shares at
  2× the floor or sits in the top 10% of its platform's batch. Shares weigh this much because
  they're the strongest sign a format spreads beyond the creator's own followers.
* Formats are ranked by `engagement_ratio × log10(views)`, capped at 2 per creator.
* **Trending sounds** groups videos by audio title, skipping "original sound".

### 3. Content intelligence (`engine/generator.py`)

The top 10 formats, the top community questions and your profile go to Claude in **one
request** with a strict JSON schema (structured outputs). Claude:

1. Assigns each format an archetype (Before vs After, One Secret Trick, Ragebait / Debate,
   Crowd Reaction / Drop, Sound Design Challenge) and says why it's working.
2. Writes `concepts_per_day` concepts, each with a **visual hook**, **verbal hook** (first 2 s),
   **CTA** (from your `cta_assets`), a script, a step-by-step **shooting guide under 30 s**,
   caption and hashtags, and an **audio pick from your tracks**.

The code then checks what the schema can't: shooting time over 30 s and track titles that aren't
in your list get flagged in the UI. The request uses server-side refusal fallback
(`fallbacks: "default"`), so if a request is declined it's retried on another model automatically.
One daily run is roughly 4-8K input tokens and 4-8K output tokens, a few cents at Opus 5.5 prices.

### 4. Graceful fallback

Every source (each platform × hashtag, each subreddit, each Discord channel) is fetched
separately:

1. **Live.** On success, the result is saved to `.cache/` (last 14 snapshots kept).
2. **Rate-limited, blocked or offline?** That source uses its **newest cached snapshot**.
3. **No cache yet?** It uses the **bundled sample data** (`data/sample_trends.json`, invented placeholder posts).

The report shows which sources are on fallback data and why. If Claude fails (no credentials,
rate limit, network), you get template concepts instead of a crash.

## Proxy

TrendHook can send all its traffic (TikTok, Instagram, YouTube, Reddit, Discord and Claude)
through a proxy. Set it in `producer_profile.toml`:

```toml
[network]
proxy = "auto"      # default: use the same proxy as your browser
# proxy = "http://proxy.example.com:8080"
# proxy = "socks5://127.0.0.1:1080"     # needs: pip install pysocks socksio
# proxy = "none"    # always connect directly
```

`auto` looks for the `HTTPS_PROXY` environment variable, then (on Windows) asks Windows which
proxy it uses, the same lookup PowerShell, Edge and Chrome do, including auto-config scripts.
After that it checks the macOS proxy setting and PAC scripts (via `pypac`).

**If PowerShell or your browser can reach a site but TrendHook can't,** your network sends
traffic through a proxy that Python isn't using. Run `python cli.py --check-network`. The line
"Proxy PowerShell/browsers use" shows what Windows uses. If it says direct but nothing connects,
your proxy is one you set up yourself (a VPN app, a proxy service), so give TrendHook its
address with `TRENDHOOK_PROXY` as shown below.

Before scraping, TrendHook makes one quick request per platform. A platform it can't reach
uses cached data straight away instead of timing out request by request.

If the proxy needs a **username and password**, keep them out of the profile and set an
environment variable instead. It overrides the profile setting:

```powershell
# PowerShell, current window only
$env:TRENDHOOK_PROXY = "http://user:password@proxy.example.com:8080"
# or save it for your Windows account (open a new window afterwards)
setx TRENDHOOK_PROXY "http://user:password@proxy.example.com:8080"
```

Passwords with special characters (`@ : / #`) must be URL-encoded, e.g. `p@ss` → `p%40ss`.
Reports and `--check-network` show the proxy with the password hidden.

Company proxies that inspect HTTPS use their own certificate. TrendHook trusts your operating
system's certificates (via `truststore`, `[network].os_certificates = true`), so that works
without extra setup.

Run `python cli.py --check-network` to see which proxy TrendHook picked, where it came from,
and whether each site loads through it. A `407` means the proxy wants a login; "proxy refused"
on every site usually means a wrong host or port.

Residential or rotating proxies can also help when TikTok or Instagram rate-limit your home IP.

## Speed

A full scan should take a few minutes. The report header shows how long it took and the
slowest sources. If runs are slow:

1. Run `python cli.py --check-network`. If no direct connections work, your network needs a
   proxy: see [Proxy](#proxy). If it shows IPv6 failing while IPv4 works, that's the
   usual cause of hours-long runs: each request waits for IPv6 to time out before trying IPv4.
   `[network] ip_version = "auto"` (the default) detects this and switches to IPv4; set it to
   `"4"` to force it.
2. Platforms that are down, blocking you or asking for a login are cut off after
   `breaker_after` failures and use cached data for the rest of the run.
3. `max_scan_minutes` (default 10) is a hard budget: anything not started by then uses cache.
4. Lower `videos_per_hashtag`, drop hashtags or platforms you don't need (Instagram without
   cookies usually fails), or raise `video_workers` / `platform_concurrency` carefully.
   More parallel requests means a higher chance of being rate-limited.

## Daily automation

```bash
# macOS / Linux crontab: 8:00 every morning, saves the report for `--last` / the web UI
0 8 * * * cd /path/to/trend_finder && .venv/bin/python cli.py --json reports/$(date +\%F).json > /dev/null 2>&1
```

```powershell
# Windows Task Scheduler: 8:00 every morning
$dir = "C:\path\to\trend_finder"
$action = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\python.exe" -Argument "cli.py" -WorkingDirectory $dir
Register-ScheduledTask -TaskName "TrendHook" -Action $action -Trigger (New-ScheduledTaskTrigger -Daily -At 8am)
```

## Tests

```bash
python -m unittest discover -s tests
```

The tests run fully offline. Scrapers and the Claude client are mocked.

## Notes and limits

* Read the platforms' terms of service. TrendHook reads public metadata only and downloads no
  media. Keep volumes low: the defaults make about 150 requests on a first run (mostly YouTube video pages) and fewer on
  later runs, thanks to the per-video cache.
* TikTok and Instagram change their sites often. When a scrape breaks, `pip install -U yt-dlp`
  usually fixes it. Until then, the cache keeps your reports going.
* Instagram and YouTube don't publish share counts, so engagement ratio there is comments ÷ views.
  Compare platforms against themselves, not each other.
