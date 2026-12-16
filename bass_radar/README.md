# BassRadar

Underground electronic music trend and momentum scraper. BassRadar collects
track signals from SoundCloud, 1001Tracklists, Beatport, Bandcamp, Reddit and
(optionally) YouTube, merges them per song, and scores each one on **relative
momentum** so that breakout tracks and unreleased IDs in dubstep, riddim,
tearout, color bass and drum & bass surface ahead of tracks that are only
loud because the artist is already big.

The output is a self-contained dark-mode dashboard (`output/trend_report.html`)
plus CSV and JSON files, and an optional Spotify playlist.

## Quick start

```bash
cd bass_radar
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# work/school network with a proxy auto-config? also: pip install pypac

python bassradar.py --demo --open   # preview with synthetic data, no network
python bassradar.py --open          # real run, all enabled sources
```

Other commands:

```bash
python bassradar.py --sources soundcloud,reddit     # only some sources
python bassradar.py -v                               # debug logging
python generate_dashboard.py                         # re-render HTML from output/tracks.json
python bassradar.py export-spotify --tier 2          # playlist from the last run (see below)
python bassradar.py doctor                           # diagnose timeouts / connection problems
python -m pytest                                     # tests (offline, ~1s)
```

A full run takes a few minutes because every host is rate limited (see
`http.min_interval_seconds` in `config.yaml`).

## Project layout

```
bass_radar/
├── bassradar.py              # single-command entry point: scrape -> score -> outputs
├── generate_dashboard.py     # Jinja2 renderer for trend_report.html
├── config.yaml               # genres, keywords, sources, thresholds, tier-1 DJs
├── scrapers/
│   ├── soundcloud_scraper.py # tag feeds + keyword search (api-v2)
│   ├── tracklist_scraper.py  # 1001Tracklists trending + DJ support from recent sets
│   ├── store_scraper.py      # Beatport Top 100 + Bandcamp, fastest movers
│   ├── reddit_scraper.py     # weekly top posts with high comment/upvote ratio
│   └── youtube_scraper.py    # optional, YouTube Data API v3
├── analytics/velocity.py     # Velocity Score engine
├── exporters/                # CSV + Spotify playlist
├── core/                     # models, async HTTP client, matching, SQLite storage
├── templates/trend_report.html.j2
├── scripts/weekly_run.sh     # cron wrapper
└── tests/
```

## How it works

**Collection.** Each scraper returns `TrackSignal`s (one observation on one
platform). All scrapers run concurrently on one `httpx.AsyncClient` with:

- a per-host minimum interval with jitter, and a global concurrency cap
- a rotating User-Agent on every request
- retries with exponential backoff on 429/5xx and network errors, honouring `Retry-After`
- **fallback**: if a source fails or returns nothing, the last good result
  (up to 7 days old) is loaded from `data/bassradar.sqlite3`, and those tracks
  get a "Cached data" badge. One broken source never stops the run.

**Matching.** Artist and title are normalised (accents, "feat.", "Original
Mix", "[FREE DL]" and similar noise are removed; the first-billed artist is
used) so the same song lines up across platforms. Titles such as `ID`,
`ID - ID`, `(unreleased)` or `dubplate` are flagged as unreleased IDs.

**Velocity Score (0 to 100).** See the docstring in `analytics/velocity.py`.
In short, five component scores are computed when the data exists:

| Component  | Based on | Why |
|------------|----------|-----|
| engagement | reposts, likes and comments **per play** (repost ratio weighs most) | high reposts on low plays = underground buzz |
| pace       | plays per day since upload (log scale) | speed, not size |
| dj_support | distinct DJs on 1001Tracklists, tier-1 DJs count 3x, festival plays add a bonus | what DJs are actually dropping |
| chart      | Beatport/Bandcamp position + positions gained | store momentum |
| community  | Reddit comments and upvotes | people talking about it |

The weighted average uses only the components that have data, then adds a
cross-platform bonus (+4 per extra platform), multiplies by `dj_multiplier`
when `tier1_dj_threshold` (3) or more tier-1 DJs played it, and applies
recency decay (full weight under 14 days, then halving every 10 days).
Tracks over 2M lifetime plays are dropped.

**Tiers.**
- **Tier 1, Breakout Alert**: velocity ≥ `thresholds.breakout` **and** strong DJ
  support (3+ tier-1 DJs, or `breakout_min_total_dj_support` DJs overall)
- **Tier 2, Rising**: velocity ≥ `thresholds.rising`
- **Tier 3, Watchlist**: velocity ≥ `thresholds.min_velocity`

**Fastest movers.** Beatport doesn't publish 48-hour movement, so every run
stores chart positions in SQLite and compares against the oldest snapshot in
the last 48 hours. A jump of 20+ places gets the "Fastest mover" badge. This
needs history: **run at least daily** for movement data (the first run has none).

## Dashboard

`output/trend_report.html` is a single file with no external assets except
artwork and players. It includes:

- Tier 1 Breakout Alert cards with DJ supporters and festival plays
- a sortable, filterable table (search, genre, tier, minimum velocity, IDs only, fastest movers)
- inline previews: the SoundCloud player or the Beatport audio sample, loaded on click
- links to SoundCloud, Beatport, Spotify (direct link, or a Spotify search), YouTube and the Reddit thread
- BPM and key chips (Beatport supplies these; SoundCloud rarely does)
- **Export CSV** of the current filtered view
- **Export to Spotify**: downloads the filtered list as `Artist - Title` lines
  and copies it to the clipboard, ready for import tools. For a real playlist
  use the command below (a static HTML file can't log in to Spotify).

## Spotify playlist export

1. Create an app at <https://developer.spotify.com/dashboard>.
2. Add the redirect URI `http://127.0.0.1:8888/callback`.
3. Put its Client ID in `config.yaml` under `spotify.client_id`, or in `BASSRADAR_SPOTIFY_CLIENT_ID`.
4. Run `python bassradar.py export-spotify --tier 1` (or `--tier 2 --min-velocity 50`).

The first run opens a browser to log in (PKCE, so no client secret). The token
is cached in `data/spotify_token.json`. Tracks not on Spotify (most unreleased
IDs) are listed at the end.

## Credentials (all optional)

| Env var | Used for |
|---------|----------|
| `BASSRADAR_SOUNDCLOUD_CLIENT_ID` | skips client_id discovery from SoundCloud's JS |
| `BASSRADAR_REDDIT_CLIENT_ID` / `BASSRADAR_REDDIT_CLIENT_SECRET` | OAuth for Reddit ("script" app at reddit.com/prefs/apps); far more reliable than anonymous access |
| `BASSRADAR_YOUTUBE_API_KEY` | YouTube source (also set `sources.youtube.enabled: true`) |
| `BASSRADAR_SPOTIFY_CLIENT_ID` | playlist export |

Put them in a `.env` file next to `bassradar.py` (`export NAME=value` lines,
ignored by git) and `scripts/weekly_run.sh` loads them.

## Scheduling a weekly run

**Linux / macOS cron** (`crontab -e`), every Monday at 08:00:

```cron
0 8 * * 1 /full/path/to/Plugins/bass_radar/scripts/weekly_run.sh
```

For fastest-mover data, run daily instead and still read the report weekly:

```cron
0 8 * * * /full/path/to/Plugins/bass_radar/scripts/weekly_run.sh
```

The log goes to `output/bassradar.log`. On macOS, cron needs Full Disk Access
if the repo is under Documents or Desktop; alternatively use a launchd agent
that calls the same script.

**Windows Task Scheduler**: create a task that runs
`C:\path\to\bass_radar\.venv\Scripts\python.exe bassradar.py` with
"Start in" set to the `bass_radar` folder.

## Configuration

Everything lives in `config.yaml`: genre tags, extra SoundCloud keywords,
excluded words, per-host rate limits, source URLs (Beatport charts,
1001Tracklists genre pages, subreddits, Bandcamp tags), scoring weights and
thresholds, the tier-1 DJ list, and output paths. Missing keys fall back to
the defaults in `core/config.py`.

## Troubleshooting: requests time out

Run the doctor (Windows: `py bassradar.py doctor`, elsewhere `python bassradar.py doctor`).
It prints the proxy settings it can find (config, environment, Windows
registry, PAC script), tests every site directly and through that proxy, and
ends with a summary that says what to do.

**Every site times out, even over IPv4.** Your network blocks direct
connections and the browser goes through a proxy. This is normal on work or
school machines. BassRadar uses the same proxy automatically
(`http.proxy: auto`) when it can find it:

- environment variables (`HTTPS_PROXY`, `ALL_PROXY`)
- the fixed proxy in Windows settings or macOS network settings
- a proxy auto-config (PAC) script, **only if `pypac` is installed**:
  `py -m pip install pypac`

To see what Windows uses, run these in PowerShell:

```powershell
Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' |
  Select-Object ProxyEnable, ProxyServer, AutoConfigURL, AutoDetect
netsh winhttp show proxy
Test-NetConnection www.beatport.com -Port 443   # TcpTestSucceeded False = direct connections blocked
```

If `ProxyServer` shows `host:port`, or you know the proxy, set it explicitly:

```yaml
http:
  proxy: "http://proxy.yourcompany.com:8080"
```

**HTTP 407 from the proxy**: it needs your login. Use
`http://user:password@host:port`, or run a local helper such as
[px](https://github.com/genotrance/px) that signs in with your Windows
account and point `http.proxy` at it (`http://127.0.0.1:3128`).

**Certificate errors through a proxy**: the company inspects HTTPS with its
own certificate. `truststore` (in requirements.txt) makes BassRadar trust the
Windows/macOS certificate store, which already has it.

**Broken IPv6** (browser works, Python times out, doctor shows IPv4 TCP ok):
`http.ip_version: auto` switches a site to IPv4 after a failed connection;
`ip_version: "4"` always uses IPv4.

If the sites don't open in your browser on that machine either, the network
blocks them and only another network will work.

A site that fails to connect `http.host_failure_limit` times (3) is skipped
for the rest of the run, so one dead site doesn't stall the whole run.

## Known limitations

- **1001Tracklists** puts individual tracklist pages behind a bot check
  ("Please wait, you will be forwarded…"). Genre index pages and charts load
  normally, but set pages often don't for scripts. BassRadar detects the bot
  check, logs it, stops after three blocked pages and falls back to cached
  data. It does not try to get around the check. If DJ support stays empty,
  that is why; the score then relies on the other components.
- **SoundCloud** has no official open API for new apps; BassRadar uses the
  same public web API the site uses, with an auto-discovered `client_id`.
  This is the technique yt-dlp uses and can break if SoundCloud changes it.
- **Reddit** blocks anonymous `.json` requests from many networks (HTTP 403,
  common on work networks). Create a free "script" app at
  <https://www.reddit.com/prefs/apps> (any name, redirect URI
  `http://localhost:8080`), then set `BASSRADAR_REDDIT_CLIENT_ID` (the string
  under the app name) and `BASSRADAR_REDDIT_CLIENT_SECRET`. On Windows:
  `setx BASSRADAR_REDDIT_CLIENT_ID "..."` and `setx BASSRADAR_REDDIT_CLIENT_SECRET "..."`,
  then open a new PowerShell window.
- **Beatport** can answer scripted requests with HTTP 403 from its bot
  protection; the log says whether it was the site (e.g. Cloudflare) or your
  network's proxy. BassRadar does not try to get around it, so on such
  networks the chart and BPM/key data are missing and Fastest Movers can't be
  computed. Bandcamp still supplies chart positions.
- **Bandcamp**'s discover endpoint is undocumented and may change; failures fall back to cache.
- Selectors were checked against the live Beatport Top 100 and the
  1001Tracklists genre/trending pages in December 2026. Sites change markup;
  the parsers are covered by tests with saved fixtures so a breakage is easy
  to spot and fix.
- Scraping is subject to each site's terms of use. Keep the rate limits
  conservative and use this for personal research.
