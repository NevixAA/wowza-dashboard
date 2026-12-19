"""Wowza Bankroll - every Wowza model on one bankroll, at REAL prices captured before kickoff (owner 2026-12-19). ADMIN.

Owner: "can the play money be the wowza picks auto staking? to see the bankroll changing? ... every wowza model that
predicts need to be part of the bankroll. but we need to see statistic per model - league - market, to see which models
gain and which lost." Decided the same day: the admin dashboard only, real captured prices, never play money and
never the web app. The headline is the approved plan (every TOP-3 tip at 0.5% flat, priced at send time); every other
line is RESEARCH and never changes a real stake. VIEWER ONLY (dashboard_data/wowza_bankroll_view.py over
output/wowza_bankroll/, written by scripts/wowza_bankroll_report.py); aggregates only, no price.
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard_access import require as _require_tier  # noqa: E402
_require_tier("admin")  # tier guard (dashboard_access.PAGES) - owner only, never a public tier

st.set_page_config(page_title="Wowza | Wowza Bankroll", page_icon="🏦", layout="wide")

import dashboard_ui as ui  # noqa: E402
from dashboard_data import wowza_bankroll_view as V  # noqa: E402

ui.page_header("Wowza Bankroll",
               "Every Wowza model on one bankroll at real prices captured before kickoff. The headline is the "
               "approved plan; every other line is research and changes no real stake.",
               eyebrow_text="Performance · admin · private")


@st.cache_data(ttl=600, show_spinner=False)
def _load():
    return V.load_latest(), V.load_cells()


REP, CELLS = _load()
#: percentages here are 0-100 (dashboard_ui maps "Hit %" to a 0-1 fraction by default)
PCT = {c: ui.num_col(c, fmt="%.1f") for c in ("Hit %", "Wowza expected %", "Captured %", "To 150 %",
                                             "ROI all captured %")}
if REP is None:
    ui.empty_state("NO_DATA", "output/wowza_bankroll/latest.json is not there yet: scripts/wowza_bankroll_report.py "
                              "has not run. Nothing is shown in its place.")
    st.stop()

st.caption(f"Generated {REP.get('generated_at', V.DASH)} · live forward only, from the Clean Record start "
           f"{REP.get('clean_record_start_utc', V.DASH)} · {REP.get('units', '')} · ROI is a simulated return at the "
           "captured price, not an executed bet · repos read: " + ", ".join(REP.get("repos_read") or []))

tab_curves, tab_models, tab_unpriced, tab_inv, tab_rules = st.tabs(
    ["Bankroll curves", "Gain / loss per model", "No price yet", "Inventory", "Rules"])

with tab_curves:
    ui.section_header("Headline: TOP-3 staked, approved plan",
                      "Every TOP-3 pick with a frozen stake > 0, at the price it was sent with (the Clean Record "
                      "results). 95% CI by match-date block bootstrap.")
    ui.metric_grid(V.headline_tiles(REP), per_row=3)
    lines = REP.get("lines") or []
    labels = {ln["id"]: ln["label"] for ln in lines}
    default = [i for i in labels if i in ("headline_top3_staked", "ledger_bar_flat1", "ledger_bar_kelly8",
                                          "tier_team_T1", "tier_team_T2", "tier_team_T3")]
    pick = st.multiselect("Lines on the chart", list(labels), default=default, format_func=lambda i: labels[i],
                          key="wb_lines")
    cv = V.curves(REP, pick)
    if cv.empty:
        ui.empty_state("NO_DATA", "No settled bet on the chosen lines yet.")
    else:
        import altair as alt
        base = alt.Chart(cv).encode(
            x=alt.X("date:T", title=None),
            y=alt.Y("bankroll:Q", title="bankroll (start 100)", scale=alt.Scale(zero=False)),
            color=alt.Color("line:N", title=None, legend=alt.Legend(orient="bottom", columns=2)),
            tooltip=[alt.Tooltip("line:N"), alt.Tooltip("date:T"), alt.Tooltip("bankroll:Q", format=".2f"),
                     alt.Tooltip("bets:Q", title="bets settled that day")])
        rule = alt.Chart(cv.head(1).assign(start=100.0)).mark_rule(strokeDash=[4, 4], size=1).encode(y="start:Q")
        st.altair_chart((base.mark_line(point=True, interpolate="step-after") + rule).properties(height=380),
                        use_container_width=True)
    ui.section_header("All lines", "Tag 'research' = never a real stake. Bets = settled bets; units = % of the "
                                   "starting bankroll.")
    grp = st.multiselect("Groups", list(V.GROUPS), default=list(V.GROUPS), format_func=lambda g: V.GROUPS[g],
                         key="wb_groups")
    ui.compact_table(V.lines_frame(REP, tuple(grp)).drop(columns=["id"]),
                     {"Rule": ui.text_col("Rule", width="large"),
                      "Staked (u)": ui.num_col("Staked (u)"), "P/L (u)": ui.num_col("P/L (u)", fmt="%+.2f"),
                      "ROI %": ui.num_col("ROI %", fmt="%+.1f"), "Hit %": ui.num_col("Hit %", fmt="%.1f"),
                      "Bankroll": ui.num_col("Bankroll"), "Max DD (u)": ui.num_col("Max DD (u)")})

with tab_models:
    ui.section_header("Which models gain and which lose",
                      "One row per model x version x league x market x side. Bets = live predictions with a "
                      "captured price where Wowza's probability x the price > 1 (props: YES only), 1 unit each. "
                      "n settled < 150 is an early read (ledger promotion rule 1).")
    cells = CELLS
    if cells is None or cells.empty:
        ui.empty_state("NO_DATA", "output/wowza_bankroll/cells.csv is missing or empty.")
    else:
        gain, loss = V.movers(cells)
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Top gainers** (current version, P/L units)")
            ui.compact_table(gain)
        with c2:
            st.markdown("**Top losers** (current version, P/L units)")
            ui.compact_table(loss)
        f1, f2, f3, f4 = st.columns(4)
        models = f1.multiselect("Model", sorted(cells["model_id"].dropna().unique()), key="wb_m")
        leagues = f2.multiselect("League", sorted(cells["league"].dropna().unique()), key="wb_l")
        markets = f3.multiselect("Market", sorted(cells["market"].dropna().unique()), key="wb_k")
        fams = f4.multiselect("Family", sorted(cells["family"].dropna().unique()), key="wb_f")
        g1, g2, g3 = st.columns(3)
        cur = g1.checkbox("Current version only", value=True, key="wb_cur")
        bets_only = g2.checkbox("Cells with bets only", value=True, key="wb_bets")
        min_n = g3.number_input("Min settled", min_value=0, value=0, step=10, key="wb_min")
        t = V.filter_cells(cells, models=models, leagues=leagues, markets=markets, families=fams, current_only=cur,
                           min_n=int(min_n), bets_only=bets_only)
        st.caption(f"{len(t):,} cells. Sort by clicking a column header.")
        ui.compact_table(t, {**PCT, "P/L (u)": ui.num_col("P/L (u)", fmt="%+.2f"),
                             "ROI %": ui.num_col("ROI %", fmt="%+.1f"),
                             "CI low %": ui.num_col("CI low %", fmt="%+.1f"),
                             "CI high %": ui.num_col("CI high %", fmt="%+.1f"),
                             "CLV %": ui.num_col("CLV %", fmt="%+.2f"), "Gap pp": ui.num_col("Gap pp", fmt="%+.1f")},
                         height=520)

with tab_unpriced:
    ui.section_header("Models with no captured price yet",
                      "Hit rate against Wowza's own expected rate, counted as 'no price'. They join the bankroll "
                      "only when a real pre-kickoff price is captured; Wowza's own fair price is never used.")
    ui.compact_table(V.unpriced_frame(REP), {**PCT, "Gap pp": ui.num_col("Gap pp", fmt="%+.1f")}, height=420)
    ui.section_header("Price-collection proposal (needs the owner's OK)",
                      "Nothing is collected from this page. Endpoints, extra calls per day and where the data would "
                      "live (private).")
    ui.compact_table(V.proposal_frame(REP), {"How": ui.text_col("How", width="large")})

with tab_inv:
    ui.section_header("Every model that predicts",
                      "Storage, live since, settled per league and the share of settled rows with a valid captured "
                      "pre-kickoff price. '–' settled = the repo was not read in this run.")
    ui.compact_table(V.inventory_frame(REP), {**PCT, "Capture source": ui.text_col("Capture source", width="large"),
                                             "Settled per league": ui.text_col("Settled per league", width="large")},
                     height=520)

with tab_rules:
    for k, v in (REP.get("rules") or {}).items():
        st.markdown(f"- **{k}**: {v}")
    st.caption(f"Report {REP.get('report_version', V.DASH)} · returns label {REP.get('returns_label', V.DASH)} · "
               f"backtest rows {REP.get('backtest_rows', V.DASH)}.")
