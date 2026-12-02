"""Bankroll — Pro's TOP-3 bankroll review on the Clean Record (advisory only), then the legacy staking layer.

DISPLAY ONLY. Nothing on this page changes a stake, a tip or a policy.

TOP-3 era (owner 2026-12-02, "update the bankroll page"): Pro's review is now the TOP-3 Clean Record review
(calculation_version top3-review-1.0.0, ADVISORY_ONLY): output/bankroll/current_policy_recommendation.json +
track_evidence.json, tracks = league x market x tier (T1 best value / T2 safest / T3 risky value). The real
TOP-3 stake is the owner's flat manual stake (config/bankroll_policy.json top3_league, decided 2026-11-17).

Removed with the old review (its files are no longer published): the per-track decision cards, the
"since last formal review" panel, policy candidates, stress tests, walk-forward, convergence and the
drawdown replay. Kept, relabelled: the legacy automatic staking layer (config/bankroll_policy.json tracks +
output/stake_plan.csv), whose tracks are all PAPER / BLOCKED since the TOP-3 era. No price, odds or
bookmaker is shown. Presentation helpers: dashboard_data/bankroll_view.py.
"""
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard_access import require as _require_tier  # noqa: E402
_require_tier("pro")  # tier guard (dashboard_access.PAGES), 2026-10-18

import dashboard_ui as ui  # noqa: E402
from dashboard_data import bankroll_view as V, pro  # noqa: E402
from dashboard_data import freshness as _fresh  # noqa: E402  (P1-3: never show stale evidence as current)


st.set_page_config(page_title="Wowza | Bankroll", page_icon="💰", layout="wide")

REC_FILE = "output/bankroll/current_policy_recommendation.json"


@st.cache_data(ttl=300, show_spinner="Reading Pro's bankroll review…")
def _pro_bankroll() -> dict:
    b = pro.bankroll() if pro.available() else {}
    b.pop("freshness", None)                       # not displayed on this page; keeps the cache picklable
    return b


ROOT = Path(__file__).resolve().parents[1]
prod_path = ROOT / "config" / "bankroll_policy.json"
prod = json.loads(prod_path.read_text(encoding="utf-8")) if prod_path.exists() else {}
b = _pro_bankroll()
rec = b.get("recommendation") or {}
ev = b.get("track_evidence") or {}
fmt = b.get("format")
_man = _fresh.manifest()

# ═══ HEADER ═══════════════════════════════════════════════════════════════════════════════════════
_rstate, _rchip = _fresh.header_badge(REC_FILE, "Pro bankroll review", _man)
ui.page_header("TOP-3 bankroll review (Clean Record, advisory only)",
               "Pro's review of every TOP-3 track (league × market × tier) on the Clean Record.",
               eyebrow_text="Performance · bankroll",
               freshness=ui.status_chip("REVIEW", label="ADVISORY ONLY", tone="INFO") + " " + _rchip)
if _rstate != "FRESH":                              # the long STALE / HISTORICAL / dated-study explanation
    _fresh.banner(st, REC_FILE, "Pro bankroll review", _man)
st.info("**Nothing on this page changes stakes.** The review is advisory only: it never edits a stake, a tip, "
        "config/bankroll_policy.json or any v9 file. Stakes change only by an owner decision and a reviewed PR.")

if fmt is None:
    ui.empty_state("NOT_CONNECTED" if not pro.available() else "NO_DATA",
                   pro.absent_reason() if not pro.available() else
                   "Pro has not published a bankroll review (output/bankroll/current_policy_recommendation.json "
                   "+ track_evidence.json).")
elif fmt == "legacy":
    ui.empty_state("NO_DATA", "Pro's published bankroll review is the OLD per-track format (before the TOP-3 era). "
                   "Its figures are not shown: the TOP-3 review (calculation_version top3-review) is not published "
                   f"yet. Old file generated {rec.get('generated_at') or '–'}.")
else:
    h = V.header_facts(rec, ev)
    with st.container(border=True):
        st.markdown(f"**{h['note']}**")
        st.markdown(f"As of **{h['as_of']}** · evidence cutoff **{h['evidence_cutoff']}** · Clean Record start "
                    f"**{h['clean_record_start']}** · generated {h['generated_at']}")
        st.markdown(f"Current TOP-3 stake: **{h['stake']}**")
        st.caption(f"Review verdict: policy change recommended **{h['change_recommended']}** "
                   f"({h['recommended_policy']}) · {h['basis']} · status {h['status']} · {h['policy_version']}")

    # ═══ TOTAL ════════════════════════════════════════════════════════════════════════════════════
    ui.section_header("Total — every TOP-3 pick on the Clean Record",
                      "Results are staked settled picks only, flat 1 unit each. A small sample is flagged; "
                      "nothing below the minimums is a conclusion.")
    if not (ev.get("total") or {}):
        ui.empty_state("NO_DATA", "track_evidence.json has no total block.")
    else:
        tiles = V.total_tiles(ev, rec)
        for i in range(0, len(tiles), 4):
            for col, t in zip(st.columns(4), tiles[i:i + 4]):
                ui.metric_card(t["label"], t["value"], supporting=t.get("supporting"),
                               status=t.get("chip", ""), n=t.get("n"), container=col)

    # ═══ BY TIER ══════════════════════════════════════════════════════════════════════════════════
    ui.section_header("By tier", "T1 best value · T2 safest · T3 risky value.")
    tr = V.tier_rows(ev)
    if tr.empty:
        ui.empty_state("NO_DATA", "track_evidence.json has no by_tier block.")
    else:
        ui.compact_table(tr, V.ROW_CONFIG)

    # ═══ TRACKS ═══════════════════════════════════════════════════════════════════════════════════
    ui.section_header("Tracks — league × market × tier",
                      "Sorted by staked settled picks. O/U 2.5 is split by side. '–' = no staked settled pick.")
    rows = V.track_rows(ev)
    if rows.empty:
        ui.empty_state("NO_DATA", "track_evidence.json has no tracks.")
    else:
        f1, f2 = st.columns([3, 2])
        leagues = f1.multiselect("League", sorted(rows["League"].unique()), default=V.default_leagues(rows),
                                 key="bk_leagues", help="Empty = every league")
        tiers = f2.multiselect("Tier", list(V.TIER_NAMES), format_func=V.TIER_NAMES.get,
                               key="bk_tiers", help="Empty = every tier")
        shown = V.filter_tracks(rows, leagues, tiers)
        st.caption(f"{len(shown)} of {len(rows)} tracks · {int(shown['Staked settled'].sum())} staked settled "
                   "picks in this view")
        if shown.empty:
            ui.empty_state("NO_DATA", "No track for this filter.")
        else:
            ui.compact_table(shown.drop(columns="tier_code"), V.ROW_CONFIG)

    # ═══ DEFINITIONS ══════════════════════════════════════════════════════════════════════════════
    with st.expander("Definitions — track, picks, staked, result, minimums"):
        ui.compact_table(V.definition_rows(rec, ev), {"Definition": ui.text_col("Definition", width="large")})

# ═══ LEGACY — the automatic staking layer (config/bankroll_policy.json + output/stake_plan.csv) ════
_all_paper = V.legacy_all_paper(prod)
ui.section_header("Legacy automatic staking layer" + (" (all tracks PAPER since the TOP-3 era)" if _all_paper else ""),
                  "The pre-TOP-3 policy layer: it still sizes every tip into output/stake_plan.csv. It is not the "
                  "TOP-3 stake above.")
if not prod:
    ui.empty_state("NO_DATA", "config/bankroll_policy.json is not readable.")
else:
    if not _all_paper:
        st.warning("At least one legacy track is on a real-money state — check config/bankroll_policy.json.")
    lt = V.legacy_track_states(prod)
    counts = lt["State"].value_counts()
    st.caption(f"Policy status {prod.get('status') or '–'} · tracks: "
               + (", ".join(f"{n} {s}" for s, n in counts.items()) or "none")
               + (". No legacy track places a real stake." if _all_paper else "."))
    from dashboard_data import cells_view as _CV  # noqa: E402
    _stk = _CV.staked(_CV.cells_frame(_CV.load()))
    st.caption("Per-cell staking (since 2026-11-11): "
               + ("; ".join(f"{r['League']} {r['Track']} {r['Market']} {r['Stake']}" for _, r in _stk.iterrows())
                  or "no staked cell") + ". Full cell list on the Bars & Cells page.")
    with st.expander("Legacy tracks — state and base stake"):
        ui.compact_table(lt)

    _sstate, _schip = _fresh.header_badge("output/stake_plan.csv", "stake plan", _man)
    _sp_path = ROOT / "output" / "stake_plan.csv"
    try:
        sp = pd.read_csv(_sp_path) if _sp_path.exists() else pd.DataFrame()
    except Exception:                                                    # noqa: BLE001
        sp = pd.DataFrame()
    st.markdown("**Stake plan (legacy layer, latest predict run)** " + _schip)
    if _sstate != "FRESH":
        _fresh.banner(st, "output/stake_plan.csv", "stake plan", _man)
    if sp.empty and _sp_path.exists() and len(sp.columns):
        ui.empty_state("NO_DATA", "The last predict run sized 0 tips — `output/stake_plan.csv` holds no current tip.")
    elif sp.empty:
        ui.empty_state("NO_DATA", "No stake plan yet — predict writes `output/stake_plan.csv` on its next run.")
    else:
        show, by_day = V.plan_rows(sp)
        st.caption(f"{len(sp):,} tips sized · {len(show):,} with a real stake. "
                   "Recommendations only: nothing here places a bet.")
        if len(show):
            pf = prod.get("portfolio") or {}
            st.altair_chart(V.day_bars(by_day, pf.get("daily_cap")), width="stretch")
            ui.compact_table(show, V.PLAN_CONFIG)
        if "reason" in sp.columns and "final_fraction" in sp.columns:
            with st.expander("Why tips got no stake (legacy layer)"):
                ui.compact_table(sp[sp["final_fraction"] <= 0]["reason"].value_counts().rename("tips").reset_index())
