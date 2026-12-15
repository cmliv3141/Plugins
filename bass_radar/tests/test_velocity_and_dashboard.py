from datetime import timedelta

from analytics.velocity import VelocityEngine
from core.matching import merge_signals, split_artist_title, track_key
from core.models import TrackSignal, utcnow
from generate_dashboard import render_dashboard


def sc(artist, title, plays, reposts, likes=None, age=5):
    return TrackSignal(source="soundcloud", title=title, artist=artist, plays=plays, reposts=reposts,
                       likes=likes if likes is not None else plays // 20, comments=plays // 500,
                       uploaded_at=utcnow() - timedelta(days=age))


def score(cfg, *signals):
    tracks = merge_signals(list(signals))
    assert len(tracks) == 1
    return VelocityEngine(cfg).score(tracks[0])


def test_matching_normalises_across_platforms():
    assert track_key("Grimwire feat. Nyxa", "Steel Lung (Original Mix)") == track_key("GRIMWIRE", "Steel Lung")
    assert track_key("Kessla & Grimwire", "X") == track_key("Kessla", "X")
    assert split_artist_title("Grimwire – Steel Lung") == ("Grimwire", "Steel Lung")


def test_ratio_beats_raw_plays(cfg):
    underground = score(cfg, sc("Small", "Buzz", plays=15_000, reposts=450))
    big = score(cfg, sc("Big", "Hit", plays=900_000, reposts=1_800))
    assert underground.components["engagement"] > big.components["engagement"]


def test_tier1_dj_multiplier_and_breakout(cfg):
    djs = ["Excision", "Subtronics", "Svdden Death b2b Marauda", "Some Local"]
    base = sc("Hollow Pyre", "Gnashing Teeth", plays=38_000, reposts=1_300)
    dj = TrackSignal(source="1001tracklists", title="Gnashing Teeth", artist="Hollow Pyre",
                     dj_support_count=4, supporting_djs=djs)
    t = score(cfg, base, dj)
    assert t.components["multiplier"] > 1
    assert "tier1_dj_support" in t.flags and "cross_platform" in t.flags
    assert t.tier == 1


def test_recency_decay(cfg):
    fresh = score(cfg, sc("A", "Fresh", 20_000, 400, age=5))
    old = score(cfg, sc("A", "Old", 20_000, 400, age=40))
    assert fresh.velocity > old.velocity * 2
    assert "fresh" in fresh.flags and "fresh" not in old.flags


def test_legacy_filter(cfg):
    tracks = merge_signals([sc("Legacy", "Anthem", 3_000_000, 90_000), sc("New", "Thing", 10_000, 300)])
    ranked = VelocityEngine(cfg).rank(tracks)
    assert [t.artist for t in ranked] == ["New"]


def test_unreleased_id_flag(cfg):
    t = score(cfg, TrackSignal(source="1001tracklists", title="ID", artist="Moth Engine", dj_support_count=5,
                               supporting_djs=["Excision", "Wooli", "Eptic", "x", "y"]))
    assert "unreleased_id" in t.flags
    assert 0 < t.velocity <= 100


def test_dashboard_escapes_scraped_text(cfg, tmp_path):
    evil = sc("</script><script>alert(1)</script>", "<img src=x onerror=alert(1)>", 10_000, 300)
    t = VelocityEngine(cfg).score(merge_signals([evil])[0])
    out = render_dashboard([t.to_row()], cfg, tmp_path / "r.html")
    html = out.read_text()
    assert "</script><script>alert(1)" not in html
    assert "<img src=x" not in html
    assert "Breakout Alerts" in html
