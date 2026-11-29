"""Research & Pro outputs - every research tool and Pro output the dashboard can read, in one admin page (owner 2026-11-29).

Owner: "the researches and pro tools must be readable as much as we can in our dashboard admin pages".
  1. Pro server copy: the manifest of NevixAA/wowza-exec@pro-outputs (every group PUBLISHED / WITHHELD with its as_of,
     producers and reason), then the tip scoreboard, paper 1X2 and Bet Builder daily sections and every other published
     file. Read with the existing read-only secret PRICE_STORE_RO_TOKEN (dashboard_data.core), price columns dropped.
  2. Backtests: the studies group, only under the banner "BACKTEST — not live proof" (owner rule: backtests prove nothing).
  3. Research library: config/research_tracker.json and docs/*RESEARCH*.md (prices redacted).
The deeper research views stay on their pages: Research (pages/7), League Repair Lab (pages/18) and the Admin Board's
"Research & Pro tools" tab (live GitHub state of each tool). VIEWER ONLY (dashboard_data/research_pro_view.py).
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard_access import require as _require_tier  # noqa: E402
_require_tier("admin")  # tier guard (dashboard_access.PAGES) - owner only, never a public tier

st.set_page_config(page_title="Wowza | Research & Pro", page_icon="🗂️", layout="wide")

import dashboard_ui as ui  # noqa: E402
from dashboard_data import research_pro_view as V  # noqa: E402

ui.page_header("Research & Pro outputs",
               "Every Pro output the server publishes, with its manifest, and the research registry and write-ups. "
               "Read-only; no price or bookmaker is shown.",
               eyebrow_text="Research Lab · admin", state="RESEARCH")


@st.cache_data(ttl=600, show_spinner=False)
def _manifest():
    return V.exec_manifest()


@st.cache_data(ttl=600, show_spinner=False)
def _published(rel: str):
    return V.read_published(rel, V.fetch_pro)


@st.cache_data(ttl=600, show_spinner=False)
def _library():
    tr = None
    try:
        import json
        tr = json.loads(V.TRACKER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        tr = None
    return tr, V.research_docs()


def _show(obj, key: str):
    if obj is None:
        return
    if hasattr(obj, "columns"):
        st.caption(f"{len(obj):,} rows" + (f" (first {V.MAX_ROWS} shown)" if len(obj) > V.MAX_ROWS else ""))
        ui.compact_table(obj.head(V.MAX_ROWS).reset_index(drop=True), height=420)
        return
    rec = V.records_frame(obj)
    if rec is not None:
        ui.compact_table(V.strip_frame(rec).head(V.MAX_ROWS).reset_index(drop=True), height=360)
    with st.expander("Every field", expanded=rec is None):
        ui.compact_table(V.flatten(obj), height=360)


MAN, WHY = _manifest()
tab_pro, tab_bt, tab_lib = st.tabs(["Pro server outputs", "Backtests", "Research library"])

with tab_pro:
    if MAN is None:
        ui.empty_state("NOT_CONNECTED", f"Pro server copy not readable: {WHY or 'no reason given'}. Nothing is shown "
                                        "in its place.")
    else:
        st.caption(f"Manifest produced {str(MAN.get('produced_at') or '–')[:16].replace('T', ' ')} UTC · "
                   f"{len(MAN.get('files') or {}):,} files published.")
        ui.compact_table(V.manifest_frame(MAN), {"Reason / note": ui.text_col("Reason / note", width="large")})
        ui.section_header("Tip scoreboard", "Pro's record of the 1X2 and Bet Builder tips it sent (price columns "
                                            "dropped: hit rate, model-claimed rate, units and ROI only).")
        sb, err = _published("output/tip_scoreboard.json")
        if sb is None:
            ui.empty_state("NO_DATA", f"{err}. {V.group_status(MAN, 'tip_scoreboard')[1]}")
        else:
            st.caption(f"Generated {sb.get('generated_at', '–')}.")
            ui.compact_table(V.scoreboard_frame(sb))
        for group, rel in V.NAMED[1:]:
            ui.section_header(group.replace("_", " ").capitalize(), f"{rel} on the Pro server copy, price columns "
                                                                    "dropped.")
            obj, err = _published(rel)
            if obj is None:
                ui.empty_state("NO_DATA", f"{err}. {V.group_status(MAN, group)[1]}")
            else:
                _show(obj, group)
        ui.section_header("Every other published section", "Pick a group and a file.")
        groups = [g for g in (MAN.get("groups") or {}) if V.published_files(MAN, g)
                  and g not in {n for n, _ in V.NAMED} | set(V.BACKTEST_GROUPS)]
        if groups:
            c1, c2 = st.columns([1, 3])
            g = c1.selectbox("Group", groups, key="rp_group")
            files = V.published_files(MAN, g)
            f = c2.selectbox(f"File ({len(files)})", files, key="rp_file")
            obj, err = _published(f)
            if obj is None:
                ui.empty_state("NO_DATA", err)
            else:
                _show(obj, f)

with tab_bt:
    ui.state_banner(V.BACKTEST_BANNER, "Backtests prove nothing (owner rule): never read these as a result.")
    for g in V.BACKTEST_GROUPS:
        status, reason = V.group_status(MAN, g)
        files = V.published_files(MAN, g)
        if status != "PUBLISHED" or not files:
            ui.empty_state("NO_DATA", f"Group '{g}' is {status} by the Pro server"
                                      + (f": {reason}" if reason else "") + ". Nothing is shown in its place.")
            continue
        for f in files:
            ui.section_header(f"{V.BACKTEST_BANNER} · {f}")
            obj, err = _published(f)
            if obj is None:
                ui.empty_state("NO_DATA", err)
            else:
                _show(obj, f)

with tab_lib:
    TR, DOCS = _library()
    ui.section_header("Research and Pro tools registry", "config/research_tracker.json. Live run state and each "
                                                          "tool's record: Admin Board, tab 'Research & Pro tools'.")
    if TR is None:
        ui.empty_state("ERROR", "config/research_tracker.json cannot be read.")
    else:
        st.caption(f"Registry updated {TR.get('updated', '–')}.")
        ui.compact_table(V.tracker_frame(TR), {"Purpose": ui.text_col("Purpose", width="large")}, height=520)
    ui.section_header("Research write-ups", "docs/*RESEARCH*.md, prices in the text hidden. The deeper research "
                                            "views: Research (Pro studies) and League Repair Lab pages.")
    if not DOCS:
        ui.empty_state("NO_DATA", "No docs/*RESEARCH*.md file.")
    else:
        d = st.selectbox("Document", list(DOCS), key="rp_doc")
        with st.container(border=True):
            st.markdown(DOCS[d])

from utils.disclaimer import disclaimer_footer  # noqa: E402
disclaimer_footer()
