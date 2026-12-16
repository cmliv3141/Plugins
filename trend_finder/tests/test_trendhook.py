"""Offline tests: run with  python -m unittest discover -s tests  (from trend_finder/)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import load_config  # noqa: E402
from engine import generator, pipeline  # noqa: E402
from engine.archetypes import classify  # noqa: E402
from engine.metrics import engagement_ratio, score_videos, top_formats, trending_sounds  # noqa: E402
from models import TrendVideo  # noqa: E402
from scrapers import collect_trends  # noqa: E402
from scrapers import preflight as real_preflight  # noqa: E402
from scrapers.cache import Cache  # noqa: E402
from scrapers.errors import RateLimited, ScrapeError, looks_rate_limited  # noqa: E402
from scrapers.pain_points import is_pain_point, tag_topic  # noqa: E402
from scrapers.shortform import to_trend_video  # noqa: E402


def setUpModule():
    # No real network in unit tests: every platform "answers" the reachability check.
    patcher = mock.patch("scrapers.preflight", return_value="")
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def _cfg(tmp: str):
    cfg = load_config()
    cfg.cache_dir = Path(tmp)
    return cfg


class MetricsTest(unittest.TestCase):
    def test_engagement_ratio(self):
        v = TrendVideo("tiktok", "1", "", views=10_000, comments=100, shares=400)
        self.assertAlmostEqual(engagement_ratio(v), 0.05)
        v = TrendVideo("youtube", "2", "", views=10_000, comments=100, shares=None)
        self.assertAlmostEqual(engagement_ratio(v), 0.01)
        self.assertEqual(engagement_ratio(TrendVideo("x", "3", "", views=0, comments=5)), 0)

    def test_high_share_rate_is_flagged(self):
        vids = [TrendVideo("tiktok", str(i), "", views=50_000, comments=200, shares=100) for i in range(10)]
        vids.append(TrendVideo("tiktok", "hot", "", views=50_000, comments=1_500, shares=3_000))
        score_videos(vids)
        flagged = [v.video_id for v in vids if v.high_virality]
        self.assertEqual(flagged, ["hot"])
        self.assertEqual(top_formats(vids, 1)[0].video_id, "hot")

    def test_tiny_videos_never_flagged(self):
        v = TrendVideo("tiktok", "t", "", views=50, comments=40, shares=40)
        score_videos([v])
        self.assertFalse(v.high_virality)

    def test_trending_sounds_skip_original_sound(self):
        vids = [TrendVideo("tiktok", "a", "", views=5000, audio_title="original sound"),
                TrendVideo("tiktok", "b", "", views=5000, audio_title="Wub Check"),
                TrendVideo("youtube", "c", "", views=9000, audio_title="wub check")]
        score_videos(vids)
        sounds = trending_sounds(vids)
        self.assertEqual(len(sounds), 1)
        self.assertEqual(sounds[0].uses, 2)


class ClassifyTest(unittest.TestCase):
    def test_archetypes(self):
        self.assertEqual(classify(TrendVideo("t", "1", "", caption="Is riddim real music? hot take")), "ragebait_debate")
        self.assertEqual(classify(TrendVideo("t", "1", "", caption="turned my microwave into a bass growl")), "sound_design_challenge")
        self.assertEqual(classify(TrendVideo("t", "1", "", caption="crowd went insane at the festival")), "crowd_drop")


class PainPointTest(unittest.TestCase):
    def test_detection_and_topics(self):
        self.assertTrue(is_pain_point("How do I mix sub bass"))
        self.assertTrue(is_pain_point("My tearout drops sound empty"))
        self.assertFalse(is_pain_point("New track out now"))
        self.assertEqual(tag_topic("how to mix sub bass with the kick"), "sub bass / low end")
        self.assertEqual(tag_topic("tearout flow ideas"), "tearout / riddim flow")


class YtDlpMappingTest(unittest.TestCase):
    def test_tiktok_info(self):
        info = {"id": "7", "webpage_url": "https://www.tiktok.com/@a/video/7", "description": "wub #dubstep",
                "view_count": 1000, "like_count": 50, "comment_count": 10, "repost_count": 20,
                "track": "Wub Check", "artists": ["DJ X"], "uploader": "a", "upload_date": "20261214",
                "comments": [{"text": "low", "like_count": 1}, {"text": "top", "like_count": 99}]}
        v = to_trend_video(info, "tiktok", "dubstep", 1)
        self.assertEqual((v.shares, v.audio_title, v.audio_artist, v.top_comments), (20, "Wub Check", "DJ X", ["top"]))

    def test_rate_limit_detection(self):
        self.assertTrue(looks_rate_limited("HTTP Error 429: Too Many Requests"))
        self.assertFalse(looks_rate_limited("Video unavailable"))


class FallbackTest(unittest.TestCase):
    def test_rate_limit_falls_back_to_cache_then_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            cfg.scan.update(platforms=["tiktok"], hashtags=["dubstep", "riddim"])
            cfg.pain_points.update(subreddits=[])
            Cache(cfg.cache_dir).save("videos", "tiktok_dubstep", [TrendVideo("tiktok", "cached1", "").to_dict()])
            with mock.patch("scrapers.scrape_hashtag", side_effect=RateLimited("HTTP 429")):
                r = collect_trends(cfg)
            status = {s.source: s.status for s in r.sources}
            # Real (cached) data exists, so invented sample videos aren't mixed in.
            self.assertEqual(status, {"tiktok_dubstep": "cache", "tiktok_riddim": "failed"})
            self.assertEqual([v.video_id for v in r.videos], ["cached1"])
            self.assertTrue(all("rate limited" in s.error for s in r.sources))

    def test_live_success_is_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            cfg.scan.update(platforms=["youtube"], hashtags=["dubstep"])
            cfg.pain_points.update(subreddits=[])
            with mock.patch("scrapers.scrape_hashtag", return_value=[TrendVideo("youtube", "live1", "")]):
                r = collect_trends(cfg)
            self.assertEqual(r.sources[0].status, "live")
            items, _ = Cache(cfg.cache_dir).load_latest("videos", "youtube_dubstep")
            self.assertEqual(items[0]["video_id"], "live1")


class GeneratorTest(unittest.TestCase):
    def _fake_response(self, cfg):
        concept = {
            "title": "t", "archetype": "secret_trick", "inspired_by": [0], "pain_point": "",
            "hooks": {"visual": "v", "verbal": "w", "cta": "c"}, "script": "s",
            "shooting_guide": [{"step": "a", "seconds": 20}, {"step": "b", "seconds": 15}],
            "caption": "cap", "hashtags": ["#dubstep"],
            "audio": {"track_title": cfg.tracks[0].title, "segment": "drop", "why": "fits"},
            "posting_tip": "p",
        }
        data = {"formats": [{"video_index": 0, "archetype": "crowd_drop", "why_it_works": "energy", "audio_note": ""}],
                "concepts": [concept]}
        return SimpleNamespace(stop_reason="end_turn", model="claude-opus-5-5",
                               content=[SimpleNamespace(type="text", text=json.dumps(data))])

    def test_pipeline_with_mocked_claude(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            msg = self._fake_response(cfg)
            stream = mock.MagicMock()
            stream.__enter__.return_value.get_final_message.return_value = msg
            client = mock.MagicMock()
            client.beta.messages.stream.return_value = stream
            import anthropic
            with mock.patch.object(generator, "_client", return_value=(anthropic, client)):
                report = pipeline.run(cfg, offline=True)
            kwargs = client.beta.messages.stream.call_args.kwargs
            self.assertEqual(kwargs["model"], "claude-opus-5-5")
            self.assertEqual(kwargs["fallbacks"], "default")
            self.assertEqual(kwargs["output_config"]["format"]["type"], "json_schema")
            self.assertEqual(report["llm_error"], "")
            self.assertEqual(report["formats"][0]["archetype"], "crowd_drop")
            c = report["concepts"][0]
            self.assertEqual(c["total_seconds"], 35)
            self.assertTrue(c["over_time_budget"])
            self.assertTrue(c["audio"]["is_own_track"])

    def test_llm_failure_falls_back_to_templates(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            with mock.patch.object(generator, "_client", side_effect=generator.GeneratorError("no creds")):
                report = pipeline.run(cfg, offline=True)
            self.assertEqual(report["model"], "offline templates")
            self.assertEqual(len(report["concepts"]), cfg.generator["concepts_per_day"])
            self.assertTrue(all(c["total_seconds"] <= 30 for c in report["concepts"]))


class SpeedTest(unittest.TestCase):
    def _scan(self, **kw):
        cfg = load_config()
        return {**cfg.scan, **kw}

    def test_tiktok_listing_needs_no_per_video_requests(self):
        from scrapers import shortform
        listing = {"entries": [{"id": str(i), "view_count": 5000, "comment_count": 50, "repost_count": 30,
                                "description": "wub", "track": "Wub", "upload_date": "", "webpage_url": f"https://t/{i}"}
                               for i in range(15)]}
        with mock.patch.object(shortform, "_extract", return_value=listing) as ex:
            vids = shortform.scrape_hashtag("tiktok", "dubstep", self._scan())
        self.assertEqual(ex.call_count, 1)  # just the hashtag page
        self.assertEqual(len(vids), 15)
        self.assertEqual(vids[0].shares, 30)

    def test_youtube_stubs_fetched_once_across_hashtags(self):
        from scrapers import shortform
        stubs = {"entries": [{"_type": "url", "id": f"y{i}", "url": f"https://www.youtube.com/shorts/y{i}"} for i in range(6)]}

        def fake(url, opts):
            if "hashtag" in url:
                return stubs
            vid = url.rsplit("/", 1)[1]
            return {"id": vid, "view_count": 9000, "comment_count": 90, "duration": 30, "webpage_url": url}

        cache = shortform.VideoCache()
        with mock.patch.object(shortform, "_extract", side_effect=fake) as ex:
            a = shortform.scrape_hashtag("youtube", "dubstep", self._scan(videos_per_hashtag=6), cache)
            b = shortform.scrape_hashtag("youtube", "riddim", self._scan(videos_per_hashtag=6), cache)
        self.assertEqual((len(a), len(b)), (6, 6))
        self.assertEqual(ex.call_count, 2 + 6)  # two hashtag pages, each video only once

    def _cfg(self, tmp, **scan):
        cfg = _cfg(tmp)
        cfg.scan.update(platforms=["tiktok", "instagram", "youtube"],
                        hashtags=["dubstep", "riddim", "tearout", "djlife", "sounddesign", "edmproducer", "musicproducer"],
                        **scan)
        cfg.pain_points.update(subreddits=[])
        return cfg

    def test_sources_run_in_parallel(self):
        def slow(platform, tag, scan, cache):
            time.sleep(0.3)
            return [TrendVideo(platform, f"{platform}-{tag}", "")]
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._cfg(tmp)
            t0 = time.monotonic()
            with mock.patch("scrapers.scrape_hashtag", side_effect=slow):
                r = collect_trends(cfg)
            took = time.monotonic() - t0
        self.assertEqual(len(r.videos), 21)
        self.assertLess(took, 21 * 0.3 / 3)  # 6.3 s sequential; runs 6 at a time

    def test_breaker_stops_hammering_a_dead_platform(self):
        calls = []

        def fail(platform, tag, scan, cache):
            calls.append(platform)
            if platform == "instagram":
                raise ScrapeError("Unable to download webpage: timed out")
            return [TrendVideo(platform, f"{platform}-{tag}", "")]
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._cfg(tmp, platform_concurrency=1)
            with mock.patch("scrapers.scrape_hashtag", side_effect=fail):
                r = collect_trends(cfg)
        self.assertEqual(calls.count("instagram"), 2)
        self.assertEqual(calls.count("tiktok"), 7)
        skipped = [s for s in r.sources if s.error.startswith("skipped, instagram is failing")]
        self.assertEqual(len(skipped), 5)

    def test_time_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._cfg(tmp, max_scan_minutes=0)
            with mock.patch("scrapers.scrape_hashtag") as live:
                r = collect_trends(cfg)
        live.assert_not_called()
        self.assertTrue(all("time budget" in s.error for s in r.sources))

    def test_force_ipv4(self):
        import socket
        import netcheck
        real = socket.getaddrinfo
        seen = []
        with mock.patch.object(netcheck, "_real_getaddrinfo", side_effect=lambda *a: seen.append(a[2]) or []):
            try:
                netcheck._forced = False
                netcheck.force_ipv4()
                socket.getaddrinfo("example.com", 443)
            finally:
                socket.getaddrinfo = real
                netcheck._forced = False
        self.assertEqual(seen, [socket.AF_INET])

    def test_auto_switches_when_ipv6_broken(self):
        import netcheck
        with mock.patch.object(netcheck, "proxy_in_use", return_value=False), \
             mock.patch.object(netcheck, "probe", return_value=[netcheck.ProbeResult("h", "ok", "fail: TimeoutError")]), \
             mock.patch.object(netcheck, "force_ipv4") as force:
            msg = netcheck.apply("auto")
        force.assert_called_once()
        self.assertIn("IPv4", msg)


class ProxyTest(unittest.TestCase):
    CLEAN = {k: "" for k in ("TRENDHOOK_PROXY", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy",
                             "HTTP_PROXY", "http_proxy")}

    def _resolve(self, configured, **env):
        import proxy
        with mock.patch.dict(os.environ, {**self.CLEAN, **env}), \
             mock.patch.object(proxy.urllib.request, "getproxies", return_value={}), \
             mock.patch.object(proxy, "windows_proxy_settings", return_value={}), \
             mock.patch.object(proxy.sys, "platform", "linux"):
            return proxy.resolve(configured)

    def test_resolution_order(self):
        self.assertEqual(self._resolve("auto").url, None)
        self.assertEqual(self._resolve("auto", HTTPS_PROXY="corp:3128").url, "http://corp:3128")
        self.assertEqual(self._resolve("http://p:8080", HTTPS_PROXY="corp:3128").url, "http://p:8080")
        px = self._resolve("http://p:8080", TRENDHOOK_PROXY="socks5://u:pw@s:1080")
        self.assertEqual((px.url, px.source), ("socks5://u:pw@s:1080", "TRENDHOOK_PROXY"))
        self.assertEqual(px.masked, "socks5://u:***@s:1080")
        direct = self._resolve("none", HTTPS_PROXY="corp:3128")
        self.assertTrue(direct.forced_direct and direct.url is None)

    def test_system_proxy_setting(self):
        import proxy
        with mock.patch.dict(os.environ, self.CLEAN), \
             mock.patch.object(proxy.urllib.request, "getproxies", return_value={"https": "10.0.0.1:8080"}):
            self.assertEqual(proxy.resolve("auto").url, "http://10.0.0.1:8080")

    def test_every_client_uses_the_proxy(self):
        import proxy
        from scrapers import shortform
        from scrapers.pain_points import RedditClient
        px = proxy.ProxySetting("http://u:pw@p:8080", "test")
        scan = {**load_config().scan, "_proxy": px}
        self.assertEqual(shortform._ydl_opts(scan, flat=True)["proxy"], "http://u:pw@p:8080")
        self.assertEqual(RedditClient(proxy=px).session.proxies["https"], "http://u:pw@p:8080")
        import anthropic
        with mock.patch.object(anthropic, "DefaultHttpxClient") as hc, mock.patch.object(anthropic, "Anthropic"):
            generator._client(px)
        hc.assert_called_once_with(proxy="http://u:pw@p:8080")

    def test_forced_direct_ignores_env_proxy(self):
        import proxy
        from scrapers import shortform
        from scrapers.pain_points import RedditClient
        px = proxy.ProxySetting(None, "none", forced_direct=True)
        self.assertEqual(shortform._ydl_opts({**load_config().scan, "_proxy": px}, flat=True)["proxy"], "")
        self.assertFalse(RedditClient(proxy=px).session.trust_env)


class CheckNetworkTest(unittest.TestCase):
    def test_any_http_reply_counts_as_reachable(self):
        import cli
        import proxy
        import requests
        px = proxy.ProxySetting(None, "test")
        for code in (200, 301, 401, 404):
            with mock.patch.object(requests.Session, "get", return_value=SimpleNamespace(status_code=code)):
                self.assertIn("reachable", cli._https_status("https://api.anthropic.com/", px))
        with mock.patch.object(requests.Session, "get", return_value=SimpleNamespace(status_code=403)):
            self.assertIn("403", cli._https_status("https://www.instagram.com/", px))

    def test_anthropic_credentials_and_model(self):
        import anthropic
        import cli
        client = mock.MagicMock()
        with mock.patch("engine.generator._client", return_value=(anthropic, client)):
            self.assertIn("credentials work", cli._anthropic_auth(None, "claude-opus-5-5"))
        client.models.retrieve.assert_called_once_with("claude-opus-5-5")


class PreflightTest(unittest.TestCase):
    def test_unreachable_platform_goes_straight_to_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            cfg.scan.update(platforms=["tiktok", "youtube"], hashtags=["dubstep", "riddim"])
            cfg.pain_points.update(subreddits=[])
            reasons = {"tiktok": "can't reach https://www.tiktok.com/ (ConnectTimeout)", "youtube": ""}
            with mock.patch("scrapers.preflight", side_effect=lambda g, px: reasons[g]), \
                 mock.patch("scrapers.scrape_hashtag", side_effect=lambda p, t, s, c: [TrendVideo(p, t, "")]) as live:
                r = collect_trends(cfg)
            self.assertEqual(sorted(c.args[0] for c in live.call_args_list), ["youtube", "youtube"])
            tiktok = [s for s in r.sources if s.source.startswith("tiktok")]
            self.assertTrue(all("ConnectTimeout" in s.error and s.seconds == 0 for s in tiktok))

    def test_preflight_reasons(self):
        import requests
        scrapers = SimpleNamespace(preflight=real_preflight)
        with mock.patch.object(requests.Session, "head", return_value=SimpleNamespace(status_code=404)):
            self.assertEqual(scrapers.preflight("youtube", None), "")
        with mock.patch.object(requests.Session, "head", side_effect=requests.exceptions.ConnectTimeout()):
            self.assertIn("ConnectTimeout", scrapers.preflight("youtube", None))
        with mock.patch.object(requests.Session, "head", side_effect=requests.exceptions.ProxyError("407 Proxy Authentication Required")):
            self.assertIn("407", scrapers.preflight("tiktok", None))

    def test_windows_dotnet_proxy(self):
        import proxy
        def run(out):
            return mock.patch.object(proxy.subprocess, "run", return_value=SimpleNamespace(stdout=out))
        with mock.patch.object(proxy.sys, "platform", "win32"):
            with run("http://proxy.corp.local:8080/\n"):
                self.assertEqual(proxy.windows_dotnet_proxy()[0], "http://proxy.corp.local:8080")
            with run("https://www.tiktok.com/\n"):
                self.assertIsNone(proxy.windows_dotnet_proxy()[0])
            with run("DIRECT"):
                self.assertIsNone(proxy.windows_dotnet_proxy()[0])


class PlatformFixesTest(unittest.TestCase):
    def test_youtube_tops_up_with_recent_uploads_and_explains_drops(self):
        from scrapers import shortform
        old = {"entries": [{"id": f"o{i}", "view_count": 9000, "comment_count": 9, "upload_date": "20200101",
                            "duration": 30} for i in range(5)]}
        new = {"entries": [{"id": f"n{i}", "view_count": 9000, "comment_count": 9,
                            "upload_date": time.strftime("%Y%m%d"), "duration": 30} for i in range(5)]}
        pages = []

        def fake(url, opts):
            pages.append(url)
            return new if url.startswith("ytsearchdate") else (old if "hashtag" in url else {"entries": []})

        scan = {**load_config().scan, "videos_per_hashtag": 5, "max_age_days": 14}
        with mock.patch.object(shortform, "_extract", side_effect=fake):
            vids = shortform.scrape_hashtag("youtube", "dubstep", scan, shortform.VideoCache())
        self.assertEqual(sorted(v.video_id for v in vids), [f"n{i}" for i in range(5)])
        self.assertTrue(pages[-1].startswith("ytsearchdate"))

        with mock.patch.object(shortform, "_extract", return_value=old):
            with self.assertRaises(ScrapeError) as cm:
                shortform.scrape_listing("youtube", "https://www.youtube.com/hashtag/x/shorts", "#x", scan)
        self.assertIn("5 older than max_age_days=14", str(cm.exception))

    def test_known_errors_are_explained(self):
        from scrapers import shortform
        with mock.patch.object(shortform, "_extract", side_effect=ScrapeError("[tiktok:tag] dubstep: No working app info is available")):
            with self.assertRaises(ScrapeError) as cm:
                shortform.scrape_hashtag("tiktok", "dubstep", load_config().scan)
        self.assertIn("tiktok_creators", str(cm.exception))
        self.assertIn("cookies_file", shortform.explain("youtube", "Sign in to confirm you're not a bot"))

    def test_tiktok_creators_replace_hashtags(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            cfg.scan.update(platforms=["tiktok"], tiktok_creators=["@someproducer", "otherdj"])
            cfg.pain_points.update(subreddits=[])
            with mock.patch("scrapers.scrape_tiktok_creator", side_effect=lambda h, s, c: [TrendVideo("tiktok", h, "")]) as live, \
                 mock.patch("scrapers.scrape_hashtag") as tags:
                r = collect_trends(cfg)
            tags.assert_not_called()
            self.assertEqual(sorted(c.args[0] for c in live.call_args_list), ["otherdj", "someproducer"])
            self.assertEqual({s.source for s in r.sources}, {"tiktok_@someproducer", "tiktok_@otherdj"})

    def test_tiktok_creator_listing_has_stats(self):
        from scrapers import shortform
        listing = {"entries": [{"id": "1", "view_count": 50000, "comment_count": 500, "repost_count": 900,
                                "timestamp": int(time.time()), "track": "Wub", "description": "x"}]}
        with mock.patch.object(shortform, "_extract", return_value=listing) as ex:
            v = shortform.scrape_tiktok_creator("@someproducer", load_config().scan)[0]
        self.assertEqual(ex.call_args.args[0], "https://www.tiktok.com/@someproducer")
        self.assertEqual((v.shares, v.hashtag, v.upload_date), (900, "@someproducer", time.strftime("%Y%m%d", time.gmtime())))

    def test_reddit_403_falls_back_to_rss(self):
        from scrapers import pain_points
        feed = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>How do I mix sub bass?</title><link href="https://www.reddit.com/r/x/comments/1/a/"/>
          <content type="html">&lt;p&gt;it is muddy&lt;/p&gt;</content></entry>
          <entry><title>New track out</title><link href="https://www.reddit.com/r/x/comments/2/b/"/></entry>
        </feed>"""
        client = pain_points.RedditClient()
        responses = [SimpleNamespace(status_code=403, headers={}), SimpleNamespace(status_code=200, headers={}, content=feed)]
        with mock.patch.object(client.session, "get", side_effect=responses):
            pts = pain_points.scrape_subreddit(client, "x", "week", 50)
        self.assertEqual([p.title for p in pts], ["How do I mix sub bass?"])
        self.assertEqual(pts[0].url, "https://www.reddit.com/r/x/comments/1/a/")
        self.assertIn("muddy", pts[0].body)


class WindowsEncodingTest(unittest.TestCase):
    """Windows defaults to cp1252 for files and redirected output. Run the CLI with
    every implicit-encoding file call turned into an error and a cp1252 stdout."""

    def test_cli_has_no_locale_dependent_io(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "TRENDHOOK_CACHE_DIR": tmp, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
            base = [sys.executable, "-X", "warn_default_encoding", "-W", "error::EncodingWarning", "cli.py"]
            for args in (["--offline", "--no-llm", "--json", str(Path(tmp) / "r.json")], ["--last"]):
                r = subprocess.run(base + args, cwd=root, env=env, capture_output=True)
                self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[-2000:])
            report = json.loads((Path(tmp) / "r.json").read_text(encoding="utf-8"))
            self.assertTrue(report["concepts"])


if __name__ == "__main__":
    unittest.main()
