"""TrendHook local web UI.  Run:  streamlit run app.py"""
from __future__ import annotations

import json

import streamlit as st

from config import load_config
from engine.pipeline import run
from scrapers.cache import Cache

st.set_page_config(page_title="TrendHook", page_icon="🔊", layout="wide")

cfg = load_config()
cache = Cache(cfg.cache_dir)

with st.sidebar:
    st.title("🔊 TrendHook")
    st.caption(f"{cfg.producer.get('artist_name', '')} · {cfg.producer.get('subgenre', '')}")
    if cfg.profile_path.name.endswith(".example.toml"):
        st.warning("Using the example profile. Copy it to producer_profile.toml and edit it.")
    offline = st.toggle("Offline (cached / sample trends)", value=False)
    no_llm = st.toggle("Skip Claude (template concepts)", value=False)
    go = st.button("Run today's scan", type="primary", width="stretch")
    st.divider()
    st.caption("Hashtags: " + ", ".join(f"#{h}" for h in cfg.scan["hashtags"]))
    st.caption("Platforms: " + ", ".join(cfg.scan["platforms"]))

if go:
    with st.status("Scanning…", expanded=False) as status:
        report = run(cfg, offline=offline, no_llm=no_llm, progress=lambda m: status.update(label=f"Scanning {m}…"))
        status.update(label="Done", state="complete")
    st.session_state["report"] = report

report = st.session_state.get("report")
if report is None:
    hit = cache.load_latest_report()
    if hit:
        report = hit[0]
if report is None:
    st.info("No report yet. Press **Run today's scan** in the sidebar.")
    st.stop()

st.header(f"Daily report · {report['generated_at']}")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Videos scanned", report["videos_scanned"])
c2.metric("High-virality", report["viral_count"])
c3.metric("Concepts", len(report["concepts"]))
c4.metric("Generator", report["model"])
if report.get("scan_seconds") is not None:
    st.caption(f"Scan took {report['scan_seconds']:.0f}s · network: {report.get('network', '?')}")

bad = [s for s in report["sources"] if s["status"] != "live"]
if bad:
    with st.expander(f"⚠️ {len(bad)} source(s) using fallback data", expanded=False):
        st.dataframe(bad, width="stretch", hide_index=True)
if report.get("llm_error"):
    st.warning(f"Concept generator: {report['llm_error']} Showing template concepts.")

tab_formats, tab_concepts, tab_pain = st.tabs(["Today's viral formats", "Custom video concepts", "Community pain points"])

with tab_formats:
    for i, f in enumerate(report["formats"]):
        with st.container(border=True):
            left, right = st.columns([3, 2])
            with left:
                flame = " 🔥" if f["high_virality"] else ""
                st.markdown(f"**{i}. {f['archetype_name']}**{flame}  \n`{f['platform']}` · #{f['hashtag']} · @{f['uploader']}")
                st.write(f["caption"][:300])
                if f.get("audio_title"):
                    st.caption(f"♪ {f['audio_title']} — {f.get('audio_artist', '')}")
                if f.get("url"):
                    st.markdown(f"[Open video]({f['url']})")
            with right:
                m1, m2, m3 = st.columns(3)
                m1.metric("Views", f"{f['views']:,}")
                m2.metric("Engagement", f"{f['engagement_ratio']:.1%}")
                m3.metric("Share rate", f"{f['share_rate']:.1%}" if f.get("shares") is not None else "n/a")
                st.markdown(f"**Why it's working:** {f['why_it_works']}")
                if f.get("audio_note"):
                    st.caption(f["audio_note"])
    if report["sounds"]:
        st.subheader("Trending sounds")
        st.dataframe(report["sounds"], width="stretch", hide_index=True)

with tab_concepts:
    for i, c in enumerate(report["concepts"], 1):
        with st.container(border=True):
            st.subheader(f"{i}. {c['title']}")
            st.caption(c.get("archetype_name", ""))
            h1, h2, h3 = st.columns(3)
            h1.markdown(f"**🎥 Visual hook**  \n{c['hooks']['visual']}")
            h2.markdown(f"**🗣️ Verbal hook (0–2 s)**  \n“{c['hooks']['verbal']}”")
            h3.markdown(f"**👉 CTA**  \n{c['hooks']['cta']}")
            if c.get("pain_point"):
                st.markdown(f"**Answers:** {c['pain_point']}")
            st.markdown(f"**Script:** {c['script']}")
            total = c.get("total_seconds", 0)
            label = f"Shooting guide · {total}s" + (" ⚠️ over 30 s" if c.get("over_time_budget") else "")
            st.markdown(f"**{label}**")
            for j, s in enumerate(c["shooting_guide"], 1):
                st.markdown(f"{j}. {s['step']} *({s['seconds']}s)*")
            a = c["audio"]
            warn = "" if a.get("is_own_track", True) else " ⚠️ not in your track list"
            st.info(f"🎵 **{a['track_title']}**{warn} · {a['segment']}\n\n{a['why']}")
            st.code(f"{c['caption']}\n\n{' '.join(c['hashtags'])}", language=None)
            st.caption(f"Tip: {c['posting_tip']}")

with tab_pain:
    if report["pain_points"]:
        st.dataframe(
            [{k: p[k] for k in ("topic", "title", "score", "num_comments", "source", "url")} for p in report["pain_points"]],
            width="stretch", hide_index=True,
            column_config={"url": st.column_config.LinkColumn("link")},
        )
    else:
        st.write("No pain points collected.")

st.download_button("Download report JSON", json.dumps(report, indent=2, ensure_ascii=False),
                   file_name="trendhook_report.json", mime="application/json")
