"""Bars & rules - every bar in force, how it was decided, and the rules behind it (owner 2026-11-29). ADMIN.

Owner: "how can we see all the current bars, how they decide, what our rules behind every bar for every league x market
x model". One row per model (Standard / New-Format) x league x market x side: the bar serving now and its proposal, the
approval (when, by whom, protocol), the historical evidence (walk-forward and study) next to the live Clean Record TOP-3
record, and why a cell has no bar. The rules are quoted from the committed config files, never written here. Props have
no bar of their own and are listed apart. VIEWER ONLY (dashboard_data/bars_rules_view.py); no price, no bookmaker name.
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard_access import require as _require_tier  # noqa: E402
_require_tier("admin")  # tier guard (dashboard_access.PAGES) - owner only, never a public tier

st.set_page_config(page_title="Wowza | Bars & rules", page_icon="📐", layout="wide")

import dashboard_ui as ui  # noqa: E402
from dashboard_data import bars_rules_view as R  # noqa: E402

ui.page_header("Bars & rules",
               "Every bar in force for every model × league × market, how it was decided and approved, the evidence "
               "behind it, and the rules in plain words from the config files.",
               eyebrow_text="System · admin")


@st.cache_data(ttl=600, show_spinner=False)
def _load():
    from dashboard_data import admin_board as AB
    from dashboard_data import clean_record as CR
    from dashboard_data import props_top3_view as PV
    from dashboard_data import weekly_results as W
    inp = AB.load_bars_inputs()
    bars = None if inp["problems"] else AB.bars_frame(inp)
    docs = {k: R.read_json(p) for k, p in (("applied", R.APPLIED), ("approvals", R.APPROVALS), ("tiers", R.TIERS),
                                           ("protocol", R.PROTOCOL), ("drought", R.DROUGHT), ("props", R.PROPS_CFG))}
    start = CR.start_ts()
    led = W.clean_picks(AB.read_csv(AB.LEDGER), start)
    props = W.clean_picks(PV.load_picks(), start)
    return inp["problems"], bars, docs, led, props, start


PROBLEMS, BARS, DOCS, LED, PROPS, START = _load()
for k, (doc, err) in DOCS.items():
    if doc is None:
        st.warning(f"{err}. The parts that read it show '–'.")
D = {k: v[0] for k, v in DOCS.items()}

tab_bars, tab_rules, tab_tiers, tab_props = st.tabs(["Bars in force", "Rules", "Tiers per league", "Props"])

with tab_bars:
    from dashboard_data import production_view as PVW
    _pending = PVW.pending_proposals()
    ui.section_header("Proposals awaiting the owner",
                      "Not live: nothing here serves until the owner approves entries in "
                      "config/threshold_approvals.json and src/threshold_apply applies them. One-off studies write "
                      "their own folder under output/threshold_proposals/.")
    if not _pending:
        ui.empty_state("NO_DATA", "No proposal is waiting for the owner.")
    else:
        ui.compact_table(PVW.pending_frame(_pending), {"Read": ui.text_col("Read", width="large")})
        for _tp in _pending:
            _rv = PVW.review_frame(_tp)
            if not _rv.empty:
                with st.expander(f"{_tp['proposal_id']} · per-cell review (state {_tp['state']})", expanded=True):
                    ui.compact_table(_rv)
                    st.caption("WF and study numbers are BACKTEST and prove nothing; live = Clean Record TOP-3 "
                               "picks. Bars are edge / EV rules, not prices.")
    if BARS is None:
        ui.empty_state("ERROR", "; ".join(PROBLEMS) + ". Nothing is shown in its place.")
    else:
        idx = R.approvals_index(D["applied"], D["approvals"])
        T = R.bars_table(BARS, idx, R.live_counts(LED))
        c = R.verdict_counts(T)
        ui.metric_grid([{"label": "PROVEN", "value": str(c["PROVEN"]), "help": "Cells meeting the strict PROVEN rule."},
                        {"label": "Not proven (bar serves)", "value": str(c["not proven"]),
                         "help": "PROMISING or UNPROVEN cells: their bar serves, the proof is not met."},
                        {"label": "No approved bar", "value": str(c["no approved bar"]),
                         "help": "NO BAR, NOT APPLIED or OFF: no tip of its own; a TOP-3 pick here carries "
                                 "'No stake: no approved bar'."}], per_row=3)
        ui.section_header("Proposals serving now", "Which approved proposal each served cell comes from.")
        ui.compact_table(R.proposals_frame(idx, BARS), {"Owner's words": ui.text_col("Owner's words", width="large")})
        ui.section_header("Every cell", "Historical = walk-forward (WF) and study bets of the protocol; live = TOP-3 "
                                        f"picks since the Clean Record start ({START:%d.%m.%Y %H:%M} UTC). '–' = not "
                                        "recorded or nothing yet.")
        f1, f2, f3, f4, f5 = st.columns(5)
        sel = {}
        for col, name in zip((f1, f2, f3, f4, f5), ("Model", "League", "Market", "Verdict", "Proposal")):
            sel[name] = col.multiselect(name, sorted(T[name].dropna().unique()), key=f"br_{name}")
        v = T
        for name, vals in sel.items():
            if vals:
                v = v[v[name].isin(vals)]
        ui.compact_table(v, {"Why no bar": ui.text_col("Why no bar", width="large"),
                             "Odds filter (rule)": ui.text_col("Odds filter (rule)",
                                                               help="The cell's odds bounds: a rule, not a price.")},
                         height=640)
        st.caption(f"{len(v)} of {len(T)} cells. Sources: models/best_params_*.json read through "
                   "src/bars_opt/serve.served_cell, config/threshold_applied.json, config/threshold_approvals.json, "
                   "output/top3_league_ledger.csv.")

with tab_rules:
    ui.section_header("The rules behind every bar", "Quoted from the files named beside each rule.")
    for r in R.rules(D["protocol"], D["tiers"], D["drought"], D["approvals"], D["props"], BARS):
        with st.container(border=True):
            st.markdown(f"**{r['rule']}**")
            st.write(r["words"])
            st.caption(f"Source: {r['source']}")
    ui.section_header("Protocol in force and its addenda")
    ui.compact_table(R.protocol_frame(), {"Status": ui.text_col("Status", width="large")})

with tab_tiers:
    ui.section_header("TOP-3 tier gate and T3 floor per league",
                      "From config/top3_tiers_p11.json: the gate every tier needs and the T3 odds floor, and whether "
                      "each was fitted or left at its definition.")
    ui.compact_table(R.tier_leagues_frame(D["tiers"]), height=560)

with tab_props:
    ui.section_header("Props", "No prop cell has a bar of its own (none is proven): every props TOP-3 pick carries no "
                               "stake. The Clean Record props TOP-3 record per league × market.")
    pf = R.props_frame(PROPS, D["props"])
    if pf.empty:
        ui.empty_state("NO_DATA", "No Clean Record props TOP-3 pick yet.")
    else:
        ui.compact_table(pf, height=520)

from utils.disclaimer import disclaimer_footer  # noqa: E402
disclaimer_footer()
