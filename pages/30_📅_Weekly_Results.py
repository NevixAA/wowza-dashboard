"""Weekly Results - one Clean Record week at a glance (owner 2026-11-29 "build weekly results page").

For the chosen week (default the last finished week, owner 2026-12-15; the in-progress week stays selectable):
TOP-3 settled / won / flat P/L, the staked picks (logical 0.5%), props TOP-3,
how many predictions were scored; the TOP-3 picks; every model x market over all leagues (settled, pending, pick
success %, pick expected %, diff, Brier, and the Yes side: how often the event itself happened vs expected); and league
x model x market with league and model filters (Championship pre-selected). Player props come first with their YES
columns first and highlighted: a props NO is never staked or picked, it is model learning data (owner 2026-12-03).

VIEWER ONLY, Clean Record weeks only (from config/trustworthy_performance.json clean_record_start_utc). Reads the
committed files the app already reads, through their existing loaders (dashboard_data/weekly_results.py): the
first-sight snapshot of output/prediction_gw_dataset.parquet, output/top3_league_ledger.csv and
output/props_top3_ledger.csv. NO bookmaker name and NO price or odds column is shown (owner rule: Wowza predictions
only); P/L is in flat units. A missing value is shown as '–', never as 0.
"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard_access import require, current_tier  # noqa: E402
require("pro")

st.set_page_config(page_title="Wowza | Weekly Results", page_icon="📅", layout="wide")

import dashboard_ui as ui  # noqa: E402
from dashboard_data import weekly_results as W  # noqa: E402

ui.page_header("Weekly Results",
               "Every prediction the models made in one week, first-sight snapshot, scored against real results, "
               "and the week's TOP-3 picks. Expected % is what the model itself predicted: success close to "
               "expected means honest probabilities. Pick = the model's favoured side; Yes = the event itself.",
               eyebrow_text="Performance · Clean Record weeks", state="LIVE")


@st.cache_data(ttl=300, show_spinner=False)
def _load():
    """(gw dataset Clean Record first sight, TOP-3 picks, props picks, problems, start)."""
    from dashboard_data import admin_board as AB
    from dashboard_data import clean_record as CR
    from dashboard_data import prediction_gw_view as GV
    from dashboard_data import props_top3_view as PV
    problems = []
    start = CR.start_ts()
    try:
        gw = W.clean_predictions(GV.load())
    except (OSError, ValueError, ImportError) as e:
        gw = pd.DataFrame()
        problems.append(f"output/{GV.DATASET.name} cannot be read ({type(e).__name__})")
    led = AB.read_ledger()
    if led.empty:
        problems.append("output/top3_league_ledger.csv is empty or absent")
    props = PV.load_picks()
    if props.empty:
        problems.append("output/props_top3_ledger.csv is empty or absent")
    return gw, W.clean_picks(led, start), W.clean_picks(props, start), problems, start


GW, TOP3, PROPS, PROBLEMS, START = _load()
for p in PROBLEMS:
    st.warning(f"{p}. Its part of the page is missing, not zero.")

WEEKS = W.weeks(GW, TOP3, PROPS)
if not WEEKS:
    ui.empty_state("NO_DATA", f"No Clean Record week yet (start {START:%d.%m.%Y %H:%M} UTC).")
    st.stop()


def _week_text(w: str) -> str:
    d = W.week_dates(w)
    a, b = (pd.Timestamp(d[0]), pd.Timestamp(d[1]))
    tag = " · in progress" if W.week_progress(w) == "in progress" else ""
    return f"Week {int(w.split('-W')[1])} · {a:%d %b} – {b:%d %b %Y}{tag}"


c1, c2 = st.columns([2, 3])
# opens on the last FINISHED week (owner 2026-12-15); the in-progress week is still in the list
week = c1.selectbox("Week", WEEKS, index=W.default_week_index(WEEKS), format_func=_week_text, key="wr_week")
c2.caption(f"Clean Record from {START:%d.%m.%Y %H:%M} UTC. Gameweek = Monday–Sunday (the TOP-3 league week). "
           "Late games, props, corners, cards and Pro settle the night after they are played.")

gw_w = W.week_slice(GW, week, "gw")
t3_w = W.week_slice(TOP3, week, "week")
pr_w = W.week_slice(PROPS, week, "week")

# ═══ SUMMARY ══════════════════════════════════════════════════════════════════════════════════════════════════════
S = W.summary(t3_w, pr_w, gw_w)
STATE = W.week_progress(week, S)
if STATE == "in progress":
    st.info(f"**In progress.** This week has not ended: the figures below count only what is settled so far "
            f"({S['top3']['pending']} TOP-3 pick(s) and {S['predictions']['pending']:,} prediction(s) still "
            "pending). They are not the week's result.")
elif STATE == "settling":
    st.info("**Settling.** The week has ended but some picks or predictions are not graded yet; the figures can "
            "still change.")
ui.metric_grid(W.tiles(S), per_row=3)

# ═══ TOP-3 PICKS ══════════════════════════════════════════════════════════════════════════════════════════════════
ui.section_header("TOP-3 picks", "T1 best value · T2 safest · T3 risky value. P/L in flat units (1 unit per pick); "
                                 "the stake label is the pick's frozen stake decision.")
picks, hidden = W.picks_table(t3_w, hide_upcoming=current_tier() == "free")
if picks.empty and not hidden:
    ui.empty_state("NO_DATA", "No TOP-3 pick this week.")
else:
    ui.compact_table(picks, {"P/L (units)": ui.text_col("P/L (units)", help="Flat units; '–' = not settled.")},
                     height=min(640, 38 + 35 * max(len(picks), 1)))
if hidden:
    st.caption(f"{hidden} upcoming pick(s) of this week are shown in Wowza Pro.")

# ═══ EVERY MODEL AND MARKET, ALL LEAGUES ══════════════════════════════════════════════════════════════════════════
RCFG = {"Pick success %": ui.text_col("Pick success %", help="The model's own pick happened: hits / settled. "
                                                             "For rare props the pick is usually NO."),
        "Pick expected %": ui.text_col("Pick expected %", help="The model's average probability for its pick, on "
                                                               "the settled predictions."),
        "Pick diff (pp)": ui.text_col("Pick diff (pp)", help="Pick success minus pick expected, percentage points."),
        "Brier": ui.text_col("Brier", help="Lower is better."),
        "Yes happened %": ui.text_col("Yes happened %", help="The event itself happened: YES outcomes / settled "
                                                             "single questions. '–' = none settled."),
        "Yes expected %": ui.text_col("Yes expected %", help="The model's average YES probability on the same "
                                                             "settled questions."),
        "Yes diff (pp)": ui.text_col("Yes diff (pp)", help="Yes happened minus Yes expected, percentage points. "
                                                           "Negative = the model over-predicts the event."),
        "Yes n": ui.text_col("Yes n", help="How many times the event happened."),
        "Versions": ui.num_col("Versions", fmt="%d", help="Model versions in this row (a refit during the week "
                                                         "adds one).")}
RCFG.update({W.PROPS_RENAME[c]: ui.text_col(W.PROPS_RENAME[c], help=h + " Props: model learning only, the NO side "
                                                                         "is never staked or picked.")
             for c, h in (("Pick success %", "The model's favoured side happened: hits / settled."),
                          ("Pick expected %", "The model's average probability for its favoured side."),
                          ("Pick diff (pp)", "Pick success minus pick expected, percentage points."))})


def _rate_tables(v: pd.DataFrame, with_league: bool, settled_only: bool) -> bool:
    """Player props first (YES columns first and highlighted: a props NO is never picked, it is learning data only;
    owner 2026-12-03), then every other model. False when both are empty."""
    props = W.props_rate_table(v, with_league, settled_only)
    other = W.rate_table(W.split_props(v)[1], with_league, settled_only)
    if props.empty and other.empty:
        return False
    if not props.empty:
        st.markdown("**Player props: YES first.** A props NO is never staked or picked; it is model learning data. "
                    "The goal is very selective YES picks.")
        hi = ui.token("SURFACE_MUTED")
        sty = props.style.set_properties(subset=W.YES_COLUMNS, **{"background-color": hi, "font-weight": "600"})
        ui.dataframe(sty, hide_index=True, width="stretch", column_config=RCFG,
                     height=min(640, 38 + 35 * len(props)))
    if not other.empty:
        if not props.empty:
            st.markdown("**Every other model**")
        ui.compact_table(other, RCFG, height=min(640, 38 + 35 * len(other)))
    st.caption(W.PICK_YES_CAPTION)
    return True


ui.section_header("Every model and market, all leagues",
                  "First-sight predictions of this week. '–' = nothing settled yet.")
if gw_w.empty:
    ui.empty_state("NO_DATA", "No Clean Record prediction in this week.")
else:
    only = st.toggle("Settled rows only", value=True, key="wr_tot_settled")
    if not _rate_tables(gw_w, with_league=False, settled_only=only):
        ui.empty_state("NO_DATA", "No settled row this week.")

# ═══ BY LEAGUE ════════════════════════════════════════════════════════════════════════════════════════════════════
ui.section_header("By league", "League × model × market. Small samples move a lot: read a rate next to its settled "
                               "count. For rare events (props, combos, goal bands) the most likely outcome is usually "
                               "NO, so success is high by construction: judge them on expected % and Brier.")
if not gw_w.empty:
    leagues = sorted(gw_w["league"].dropna().unique())
    models = sorted(gw_w["model_id"].dropna().unique(), key=W.model_label)
    f1, f2, f3 = st.columns([3, 3, 2])
    lg = f1.selectbox("League", ["ALL"] + leagues, key="wr_league",
                      index=(leagues.index("Championship") + 1) if "Championship" in leagues else 0,
                      format_func=lambda s: "All leagues" if s == "ALL" else s)
    md = f2.selectbox("Model", ["ALL"] + models, key="wr_model",
                      format_func=lambda m: "All models" if m == "ALL" else W.model_label(m))
    only_l = f3.toggle("Settled rows only", value=True, key="wr_lg_settled")
    v = gw_w
    if lg != "ALL":
        v = v[v["league"] == lg]
    if md != "ALL":
        v = v[v["model_id"] == md]
    if not _rate_tables(v, with_league=True, settled_only=only_l):
        ui.empty_state("NO_DATA", "No row for these filters.")
# ═══ EFL GOAL-SCORER PROPS CALIBRATION (owner 2026-12-02) ═════════════════════════════════════════════════════════
ui.section_header("EFL goal-scorer props calibration",
                  "Predicted P(score) vs how often the player scored, in bands of P, for this week and for the Clean "
                  "Record to date. Display only: goal-scorer props are not staked.")
CAL = W.load_props_calibration()
if CAL.empty:
    ui.empty_state("NO_DATA", f"{W.PROPS_CAL_FILE} is absent: the calibration line is missing, not zero.")
else:
    rule = W.props_stop_rule(CAL)
    if rule["status"] == "BLOCKED":
        st.warning(f"**Stop rule: BLOCKED.** Clean Record EFL, P >= 0.30: predicted {rule['predicted_pct']:.1f}% vs "
                   f"observed {rule['observed_pct']:.1f}% ({rule['hits']} of {rule['n']}, z {rule['z']:+.2f}). The gap "
                   f"stops being significant at {rule['hits_needed']} or more scorers at this n. {W.PROPS_STOP_RULE}")
    elif rule["status"] == "MET":
        st.info(f"**Stop rule: gap not significant** (z {rule['z']:+.2f}, n {rule['n']}). A precondition only: a "
                f"props bar still needs its own owner-approved proposal. {W.PROPS_STOP_RULE}")
    else:
        st.info(f"**Stop rule: no data yet.** {W.PROPS_STOP_RULE}")
    c_scope, c_when = st.columns([3, 3])
    scope = c_scope.selectbox("Scope", ["EFL", "Championship", "League One", "League Two"], key="wr_pc_scope",
                              format_func=lambda s: "EFL (all three leagues)" if s == "EFL" else s)
    when = c_when.radio("Period", ["week", "clean_record"], horizontal=True, key="wr_pc_when",
                        format_func=lambda s: "This week" if s == "week" else "Clean Record to date")
    pc = W.props_calibration_table(CAL, week if when == "week" else W.PROPS_CAL_ALL, scope)
    if pc.empty:
        ui.empty_state("NO_DATA", "No settled goal-scorer question for this scope and period.")
    else:
        ui.compact_table(pc, {c: ui.text_col(c) for c in W.PROPS_CAL_COLUMNS})
    st.caption("z = (scored - sum of P) / sqrt(sum P(1-P)). Void and pending questions are not scored. Source: "
               f"{W.PROPS_CAL_FILE} (src/props_calibration.py, rebuilt after settlement).")

st.caption("Sources: output/prediction_gw_dataset.parquet (first sight, Clean Record), output/top3_league_ledger.csv, "
           "output/props_top3_ledger.csv, output/props_goals_calibration_efl.csv. No price is read for display.")

from utils.disclaimer import disclaimer_footer  # noqa: E402
disclaimer_footer()
