import httpx
import pytest

from core.http import FetchError, PoliteClient
from core.storage import Storage
from scrapers.reddit_scraper import RedditScraper
from scrapers.soundcloud_scraper import SoundCloudScraper
from scrapers.store_scraper import StoreScraper
from scrapers.tracklist_scraper import TracklistScraper


def make(cls, cfg, storage=None):
    return cls(client=None, config=cfg, storage=storage)


def test_soundcloud_parse_track():
    item = {
        "kind": "track", "id": 1, "title": "Grimwire - Steel Lung [FREE DL]", "user": {"username": "grimwire"},
        "created_at": "2026-12-10T12:00:00Z", "playback_count": 9200, "likes_count": 700, "reposts_count": 280,
        "comment_count": 40, "permalink_url": "https://soundcloud.com/grimwire/steel-lung", "genre": "Tearout",
        "tag_list": 'riddim "heavy bass"',
    }
    sig = SoundCloudScraper.parse_track(item)
    assert (sig.artist, sig.title) == ("Grimwire", "Steel Lung [FREE DL]")
    assert sig.plays == 9200 and sig.reposts == 280 and sig.comments == 40
    assert sig.tags == ["riddim", "heavy bass"]
    assert sig.uploaded_at.day == 10


def test_soundcloud_falls_back_to_uploader():
    sig = SoundCloudScraper.parse_track({"title": "Steel Lung", "user": {"username": "Grimwire"}})
    assert sig.artist == "Grimwire"


def test_beatport_next_data(cfg, fixtures):
    sigs = make(StoreScraper, cfg).parse_beatport_chart((fixtures / "beatport_top100.html").read_text(), "Dubstep")
    assert len(sigs) == 25  # picks the full chart, not the 3-item list
    assert sigs[0].chart_position == 1 and sigs[0].key == "Eb Minor" and sigs[0].bpm == 140
    assert sigs[1].artist == "Artist 2, Guest"
    assert sigs[2].title == "Track 3 (VIP Mix)"
    assert sigs[0].url == "https://www.beatport.com/track/track-1/31240001"
    assert sigs[0].preview_url.endswith(".mp3")


def test_beatport_missing_next_data(cfg):
    with pytest.raises(FetchError):
        make(StoreScraper, cfg).parse_beatport_chart("<html></html>", "x")


def test_chart_movement(cfg, tmp_path, fixtures):
    from datetime import timedelta

    from core.matching import track_key
    from core.models import utcnow

    storage = Storage(tmp_path)
    scraper = make(StoreScraper, cfg, storage)
    sigs = scraper.parse_beatport_chart((fixtures / "beatport_top100.html").read_text(), "Dubstep")
    # Pretend Track 1 was #40 a day ago.
    storage.record_chart("bp", {track_key(sigs[0].artist, sigs[0].title): 40}, at=utcnow() - timedelta(hours=24))
    scraper.apply_movement("bp", sigs)
    assert sigs[0].chart_previous_position == 40 and sigs[0].extra.get("fastest_mover")
    assert sigs[5].chart_previous_position == 101  # new entry
    storage.close()


def test_bandcamp_parse():
    data = {"results": [{"title": "Fog EP", "band_name": "Saltmarsh", "item_url": "https://saltmarsh.bandcamp.com/album/fog"}]}
    sigs = StoreScraper.parse_bandcamp(data, "dubstep")
    assert sigs[0].artist == "Saltmarsh" and sigs[0].chart_position == 1


def test_tracklist_set_parse(cfg, fixtures):
    s = make(TracklistScraper, cfg)
    parsed = s.parse_tracklist((fixtures / "tracklist_set.html").read_text(), "https://x/tl")
    assert parsed["dj"] == "Hollow Pyre & Kessla"
    assert parsed["is_festival"]
    assert ("Grimwire", "Steel Lung") in parsed["tracks"]
    assert ("Nyxa", "Fractal Bloom (Thorne Remix)") in parsed["tracks"]

    other = dict(parsed, dj="Okami Bass", url="https://x/tl2", event="Club Static", is_festival=False)
    sigs = {(x.artist, x.title): x for x in s.aggregate_sets([parsed, other])}
    assert sigs[("Grimwire", "Steel Lung")].dj_support_count == 2
    assert ("ID", "ID") not in sigs
    assert sigs[("Moth Engine", "ID")].is_unreleased_id


def test_tracklist_interstitial_is_reported(cfg, fixtures):
    with pytest.raises(FetchError, match="bot-check"):
        make(TracklistScraper, cfg).parse_tracklist((fixtures / "tracklist_interstitial.html").read_text(), "u")


def test_tracklist_index_and_trending(cfg, fixtures):
    s = make(TracklistScraper, cfg)
    urls = s.parse_tracklist_index((fixtures / "tracklist_index.html").read_text())
    assert urls == ["https://www.1001tracklists.com/tracklist/abc1/set-one.html",
                    "https://www.1001tracklists.com/tracklist/abc2/set-two.html"]
    trending = s.parse_trending((fixtures / "trending.html").read_text())
    assert trending[0].dj_support_count == 14 and trending[1].dj_support_count is None


def test_reddit_listing(cfg):
    listing = {"data": {"children": [
        {"data": {"title": "Grimwire - Steel Lung [Tearout]", "score": 40, "num_comments": 25,
                  "url": "https://soundcloud.com/grimwire/steel-lung", "permalink": "/r/realdubstep/comments/a/",
                  "created_utc": 1765000000}},
        {"data": {"title": "Big meme", "score": 900, "num_comments": 20, "url": "https://youtu.be/abc"}},
        {"data": {"title": "Discussion", "score": 30, "num_comments": 50, "selftext": "no links"}},
        {"data": {"title": "Nyxa - Fractal Bloom", "score": 10, "num_comments": 9,
                  "selftext": "spotify https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC and yt https://youtu.be/xyz)",
                  "permalink": "/r/dubstep/comments/b/"}},
    ]}}
    sigs = make(RedditScraper, cfg).parse_listing(listing, "realdubstep")
    assert [s.artist for s in sigs] == ["Grimwire", "Nyxa", "Nyxa"]
    assert sigs[0].title == "Steel Lung"
    assert sigs[2].url == "https://youtu.be/xyz"


class _Boom(TracklistScraper):
    async def scrape(self):
        raise FetchError("blocked")


async def test_fallback_to_cache(cfg, tmp_path):
    from core.models import TrackSignal

    storage = Storage(tmp_path)
    storage.save_source("tracklists", [TrackSignal(source="1001tracklists", title="T", artist="A", dj_support_count=3)])
    sigs = await _Boom(None, cfg, storage).run()
    assert len(sigs) == 1 and sigs[0].extra["from_cache"]
    storage.close()


async def test_client_retries_on_429(cfg):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        assert request.headers["User-Agent"]
        return httpx.Response(429, headers={"Retry-After": "0"}) if calls["n"] < 3 else httpx.Response(200, json={"ok": 1})

    http_cfg = dict(cfg["http"], min_interval_seconds={"default": 0}, backoff_base_seconds=0)
    async with PoliteClient(http_cfg) as client:
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        assert await client.get_json("https://example.test/x") == {"ok": 1}
    assert calls["n"] == 3


async def test_client_raises_on_404(cfg):
    http_cfg = dict(cfg["http"], min_interval_seconds={"default": 0})
    async with PoliteClient(http_cfg) as client:
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
        with pytest.raises(FetchError, match="404"):
            await client.get_text("https://example.test/x")


async def test_ipv4_fallback_after_connect_timeout(cfg, monkeypatch):
    import core.http

    monkeypatch.setattr(core.http, "resolve_proxy", lambda cfg: (None, "direct"))

    def broken_v6(request):
        raise httpx.ConnectTimeout("timed out")

    http_cfg = dict(cfg["http"], min_interval_seconds={"default": 0}, backoff_base_seconds=0, proxy=None)
    async with PoliteClient(http_cfg) as client:
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(broken_v6))
        client._client_v4 = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="ok")))
        assert await client.get_text("https://example.test/a") == "ok"
        assert "example.test" in client._ipv4_hosts


async def test_unreachable_host_is_skipped_and_error_names_timeout(cfg, monkeypatch):
    calls = {"n": 0}

    def dead(request):
        calls["n"] += 1
        raise httpx.ConnectTimeout("")

    http_cfg = dict(cfg["http"], min_interval_seconds={"default": 0}, backoff_base_seconds=0,
                    ip_version="any", host_failure_limit=2, max_retries=5)
    async with PoliteClient(http_cfg) as client:
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(dead))
        with pytest.raises(FetchError, match="ConnectTimeout"):
            await client.get_text("https://dead.test/a")
        with pytest.raises(FetchError, match="unreachable earlier"):
            await client.get_text("https://dead.test/b")
    assert calls["n"] == 2


def test_proxy_resolution_order(monkeypatch):
    import core.netconfig as nc

    nc._resolve_cached.cache_clear()
    monkeypatch.setenv("HTTPS_PROXY", "corp-proxy:8080")
    assert nc.resolve_proxy({"proxy": None}) == ("http://corp-proxy:8080", "env HTTPS_PROXY")
    assert nc.resolve_proxy({"proxy": "http://other:3128"})[0] == "http://other:3128"
    assert nc.resolve_proxy({"proxy": "none"})[0] is None
    nc._resolve_cached.cache_clear()
    for var in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(nc.urllib.request, "getproxies", lambda: {"https": "10.0.0.5:8080"})
    assert nc.resolve_proxy({"proxy": "auto"}) == ("http://10.0.0.5:8080", "system proxy setting")
    nc._resolve_cached.cache_clear()


async def test_client_sends_through_resolved_proxy(cfg, monkeypatch):
    import core.http

    monkeypatch.setattr(core.http, "resolve_proxy", lambda c: ("http://corp-proxy:8080", "test"))
    async with PoliteClient(cfg["http"]) as client:
        assert client.proxy == "http://corp-proxy:8080" and client.ip_mode == "any"


async def test_403_names_cloudflare_and_keeps_caller_user_agent(cfg):
    seen = {}

    def handler(request):
        seen["ua"] = request.headers["User-Agent"]
        return httpx.Response(403, headers={"Server": "cloudflare", "CF-RAY": "abc"}, text="blocked")

    http_cfg = dict(cfg["http"], min_interval_seconds={"default": 0})
    async with PoliteClient(http_cfg) as client:
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with pytest.raises(FetchError, match="Cloudflare") as info:
            await client.get_text("https://site.test/x", headers={"User-Agent": "bassradar-test"})
    assert info.value.status == 403 and seen["ua"] == "bassradar-test"


async def test_reddit_stops_after_anonymous_403(cfg):
    calls = []

    class FakeClient:
        async def get_json(self, url, headers=None):
            calls.append((url, headers["User-Agent"]))
            raise FetchError(f"GET {url} -> HTTP 403", status=403)

    cfg["sources"]["reddit"].update(client_id=None, client_secret=None)
    sigs = await RedditScraper(FakeClient(), cfg).scrape()
    assert sigs == [] and len(calls) == 1
    assert calls[0][1].startswith("python:bassradar")
