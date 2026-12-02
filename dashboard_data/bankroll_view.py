"""Presentation for pages/16_💰_Bankroll.py.

TOP-3 era (2026-12-02): the page leads with Pro's Clean Record TOP-3 bankroll review (calculation_version
top3-review-1.0.0, ADVISORY_ONLY): output/bankroll/current_policy_recommendation.json + track_evidence.json,
read through dashboard_data.pro.bankroll. Tracks are league x market x tier (T1 best value / T2 safest /
T3 risky value). The helpers below turn those two files into header facts, total tiles, a by-tier table, a
tracks table and the definitions, as DISPLAY STRINGS: a missing value (or a rate with no staked settled pick
behind it) is "–", never 0, and nothing is coloured as a win. No price, odds or bookmaker is read or shown.

The legacy automatic staking layer (config/bankroll_policy.json + output/stake_plan.csv) keeps plan_rows /
day_bars. Nothing here sizes, recommends or edits a stake.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import dashboard_ui as ui


def pct(x) -> str:
    """The page's own formatter (unchanged): a fraction as a percent with two decimals, '—' when missing."""
    return "—" if x is None or pd.isna(x) else f"{100 * float(x):.2f}%"


def plan_rows(sp: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(staked rows table, total stake % per day) — the same arithmetic as before the redesign. The table
    shows each row's side (Over/Under/Yes): O/U 2.5 is staked per side since 2026-10-26. Staked rows are
    THE definition (src.staked.plan_staked: real-money state, base > 0, stake > 0; owner 2026-11-04)."""
    from src.staked import plan_staked
    staked = sp[plan_staked(sp)]
    if "side" not in staked.columns:
        staked = staked.assign(side=pd.NA)
    by_day = (staked.groupby("date")["final_fraction"].sum() * 100).round(2).rename("% of bankroll").reset_index()
    by_day["tips"] = by_day["date"].map(staked.groupby("date").size()).fillna(0).astype(int)   # tooltip n only
    show = staked.assign(stake_pct=(staked["final_fraction"] * 100).round(3))[
        ["date", "fixture", "league", "track", "side", "stake_pct"]].sort_values(
        ["date", "stake_pct"], ascending=[True, False])
    return show.rename(columns={"stake_pct": "stake % of bankroll"}), by_day


PLAN_CONFIG = {"stake % of bankroll": ui.num_col("Stake % of bankroll", fmt="%.3f")}


def day_bars(by_day: pd.DataFrame, cap_fraction, h: int = 220):
    """Total stake per day (% of bankroll) against the daily cap — one measure, one scale, n in the tooltip."""
    import altair as alt
    t = ui.tokens()
    axis = dict(labelColor=t["TEXT_MUTED"], titleColor=t["TEXT_MUTED"], domainColor=t["BORDER"], tickColor=t["BORDER"])
    bars = alt.Chart(by_day).mark_bar(cornerRadiusEnd=3, size=22, color=ui.token("PRIMARY")).encode(
        x=alt.X("date:N", title=None, axis=alt.Axis(grid=False, labelAngle=0, **axis)),
        y=alt.Y("% of bankroll:Q", title="% of bankroll", axis=alt.Axis(grid=True, gridColor=t["BORDER"], **axis)),
        tooltip=[alt.Tooltip("date:N"), alt.Tooltip("% of bankroll:Q", format=".2f"),
                 alt.Tooltip("tips:Q", title="tips staked", format=",")])
    if cap_fraction is None or pd.isna(cap_fraction):
        return bars.properties(height=h)
    cap = alt.Chart(pd.DataFrame({"cap": [100 * float(cap_fraction)]})).mark_rule(
        color=t["BORDER_STRONG"], strokeDash=[4, 4], size=1).encode(y="cap:Q")
    return (bars + cap).properties(height=h, title="Total stake per day — dashed line is the daily cap")


# ═══ TOP-3 bankroll review (Pro, Clean Record, advisory only) ═════════════════════════════════════
TOP3_VERSION_PREFIX = "top3-review"
DASH = "–"
TIER_NAMES = {"T1": "T1 best value", "T2": "T2 safest", "T3": "T3 risky value"}


def _num(x):
    """A float, or None when the value is missing / not a number (never a typed-in 0)."""
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(v) else v


def _int(x):
    v = _num(x)
    return None if v is None else int(v)


def _text(x) -> str:
    return DASH if x is None or (isinstance(x, float) and pd.isna(x)) or str(x).strip() == "" else str(x)


def review_format(rec: dict, ev: dict) -> str | None:
    """'top3' for Pro's TOP-3 review, 'legacy' for the old per-track review, None when nothing is published."""
    versions = [str(((rec or {}).get("review") or {}).get("calculation_version") or ""),
                str((ev or {}).get("calculation_version") or "")]
    if any(v.startswith(TOP3_VERSION_PREFIX) for v in versions):
        return "top3"
    return "legacy" if (rec or ev) else None


def stake_text(stake: dict) -> str:
    """'flat 0.5% of bankroll, placed manually (decided 2026-11-17)' from current_top3_stake."""
    stake = stake or {}
    f = _num(stake.get("fraction"))
    if f is None:
        return DASH
    rule = str(stake.get("rule") or "").strip().lower()
    ex = str(stake.get("execution") or "").strip()
    execution = "placed manually" if ex.upper() == "MANUAL" else ex.lower()
    out = f"{rule + ' ' if rule else ''}{100 * f:g}% of bankroll"
    if execution:
        out += f", {execution}"
    if stake.get("decided"):
        out += f" (decided {stake['decided']})"
    return out


def minimums(rec: dict, ev: dict) -> tuple[int | None, int | None]:
    """(settled, matchdays) minimums from the review's own definition."""
    d = (ev or {}).get("definition") or (rec or {}).get("definition") or {}
    m = d.get("minimums") or {}
    return _int(m.get("settled")), _int(m.get("matchdays"))


def minimums_text(rec: dict, ev: dict) -> str:
    s, m = minimums(rec, ev)
    return f"n ≥ {_text(s)} staked settled, ≥ {_text(m)} match days"


def header_facts(rec: dict, ev: dict) -> dict:
    """The review's own dates, verdict and stake, as display strings."""
    rec, ev = rec or {}, ev or {}
    rv = rec.get("review") or {}
    return {"as_of": _text(rv.get("as_of") or ev.get("as_of")),
            "generated_at": _text(rec.get("generated_at") or ev.get("generated_at")),
            "evidence_cutoff": _text(rv.get("evidence_cutoff") or ev.get("evidence_cutoff")
                                     or rec.get("evidence_cutoff")),
            "clean_record_start": _text(rv.get("clean_record_start_utc") or ev.get("clean_record_start_utc")),
            "note": _text(rec.get("note")),
            "stake": stake_text(rec.get("current_top3_stake")),
            "change_recommended": _text(rv.get("POLICY_CHANGE_RECOMMENDED")),
            "recommended_policy": _text(rv.get("RECOMMENDED_POLICY")).replace("_", " "),
            "basis": _text(rv.get("basis")),
            "status": _text(rec.get("status")).replace("_", " "),
            "policy_version": _text(rec.get("policy_version"))}


def _settled(r: dict) -> int | None:
    return _int((r or {}).get("n_staked_settled"))


def wl_text(r: dict) -> str:
    """'9–1' from wins / losses; '–' when no staked pick has settled (an empty record is not 0–0)."""
    n, w, lo = _settled(r), _int((r or {}).get("wins")), _int((r or {}).get("losses"))
    return DASH if not n or w is None or lo is None else f"{w}–{lo}"


def units_text(r: dict) -> str:
    v = _num((r or {}).get("flat_units"))
    return DASH if not _settled(r) or v is None else f"{v:+.2f} u"


def roi_text(r: dict) -> str:
    v = _num((r or {}).get("flat_roi"))
    return DASH if not _settled(r) or v is None else f"{100 * v:+.1f}%"


def status_text(r: dict) -> str:
    return _text((r or {}).get("evidence_status")).replace("_", " ")


def evidence_chip(r: dict) -> str:
    """The evidence status as a chip. Insufficient evidence is a warning; even sufficient evidence is a
    neutral chip, never a success colour (a count passing its minimum is not proof of an edge)."""
    s = str((r or {}).get("evidence_status") or "")
    if not s:
        return ui.status_chip("NO_DATA", label="NO EVIDENCE STATUS", tone="NEUTRAL")
    tone = "WARNING" if "INSUFFICIENT" in s.upper() else "NEUTRAL"
    return ui.status_chip("NO_DATA", label=s.replace("_", " "), tone=tone)


def total_tiles(ev: dict, rec: dict | None = None) -> list[dict]:
    """The total row as card specs (label, value, supporting, n, chip). Values are display strings."""
    t = (ev or {}).get("total") or {}
    n = _settled(t)
    return [
        {"label": "Picks", "value": _text(_int(t.get("n_picks"))),
         "supporting": [("Not staked", _text(_int(t.get("n_not_staked"))))]},
        {"label": "Staked", "value": _text(_int(t.get("n_staked"))),
         "supporting": [("Open", _text(_int(t.get("n_staked_open"))))]},
        {"label": "Staked settled", "value": _text(n),
         "supporting": [("Match days", _text(_int(t.get("matchdays")))),
                        ("Last match", _text(t.get("last_match_date")))], "n": n},
        {"label": "W–L", "value": wl_text(t), "supporting": [("Staked settled", _text(n))], "n": n},
        {"label": "Flat units", "value": units_text(t), "supporting": [("Basis", "1 unit flat, settled only")],
         "n": n},
        {"label": "Flat ROI", "value": roi_text(t), "supporting": [("n", _text(n))], "n": n},
        {"label": "Evidence", "value": status_text(t), "supporting": [("Minimums", minimums_text(rec or {}, ev))],
         "chip": evidence_chip(t), "n": n},
    ]


_COUNT_COLS = ("Picks", "Staked", "Staked settled", "Open", "Not staked", "Match days")
_ROW_COLS = list(_COUNT_COLS) + ["W–L", "Flat units", "Flat ROI", "Last match", "Evidence", "Note"]


def _row(r: dict) -> dict:
    return {"Picks": _int(r.get("n_picks")), "Staked": _int(r.get("n_staked")),
            "Staked settled": _settled(r), "Open": _int(r.get("n_staked_open")),
            "Not staked": _int(r.get("n_not_staked")), "Match days": _int(r.get("matchdays")),
            "W–L": wl_text(r), "Flat units": units_text(r), "Flat ROI": roi_text(r),
            "Last match": _text(r.get("last_match_date")), "Evidence": status_text(r),
            "Note": _text(r.get("evidence_note"))}


def _ints(df: pd.DataFrame) -> pd.DataFrame:
    for c in _COUNT_COLS:
        if c in df.columns:
            df[c] = pd.array(df[c].tolist(), dtype="Int64")     # nullable: a missing count stays missing, never 0
    return df


def tier_rows(ev: dict) -> pd.DataFrame:
    """One row per tier, T1 / T2 / T3 in that order."""
    bt = (ev or {}).get("by_tier") or {}
    rows = [{"Tier": TIER_NAMES.get(k, k), **_row(bt[k] or {})}
            for k in sorted(bt, key=lambda k: (k not in TIER_NAMES, k))]
    return _ints(pd.DataFrame(rows, columns=["Tier"] + _ROW_COLS))


def track_rows(ev: dict) -> pd.DataFrame:
    """One row per league x market x tier track, sorted by staked settled (descending), then league,
    market, tier. 'tier_code' keeps the raw T1/T2/T3 for the filter."""
    rows = []
    for key, r in ((ev or {}).get("tracks") or {}).items():
        r = r or {}
        parts = str(key).split("|")
        league = r.get("league") or parts[0]
        market = r.get("market") or (parts[1] if len(parts) > 1 else None)
        tier = r.get("tier") or (parts[2] if len(parts) > 2 else None)
        rows.append({"League": _text(league), "Market": _text(market), "Tier": TIER_NAMES.get(tier, _text(tier)),
                     "tier_code": tier, **_row(r)})
    df = _ints(pd.DataFrame(rows, columns=["League", "Market", "Tier", "tier_code"] + _ROW_COLS))
    if df.empty:
        return df
    return (df.assign(_k=df["Staked settled"].astype("Float64"))
              .sort_values(["_k", "League", "Market", "Tier"], ascending=[False, True, True, True],
                           na_position="last", kind="mergesort")
              .drop(columns="_k").reset_index(drop=True))


def default_leagues(rows: pd.DataFrame, prefer: str = "Championship") -> list[str]:
    """Championship pre-selected when the review has it (the owner's EFL mission); otherwise no filter."""
    return [prefer] if len(rows) and prefer in set(rows["League"]) else []


def filter_tracks(rows: pd.DataFrame, leagues=None, tiers=None) -> pd.DataFrame:
    """Rows for the chosen leagues and tier codes (an empty choice = all). Order is kept."""
    out = rows
    if leagues:
        out = out[out["League"].isin(list(leagues))]
    if tiers:
        out = out[out["tier_code"].isin(list(tiers))]
    return out.reset_index(drop=True)


def definition_rows(rec: dict, ev: dict) -> pd.DataFrame:
    """Track / picks / staked / result / minimums, word for word from the review's definition."""
    d = (ev or {}).get("definition") or (rec or {}).get("definition") or {}
    rows = [{"Term": k.title(), "Definition": _text(d.get(k))} for k in ("track", "picks", "staked", "result")]
    rows.append({"Term": "Minimums", "Definition": minimums_text(rec, ev)
                 + " (below either one = insufficient evidence: no conclusion)"})
    return pd.DataFrame(rows, columns=["Term", "Definition"])


ROW_CONFIG = {"Note": ui.text_col("Note", width="large"), "Evidence": ui.text_col("Evidence"),
              "W–L": ui.text_col("W–L"), "Flat units": ui.text_col("Flat units"),
              "Flat ROI": ui.text_col("Flat ROI"), "Last match": ui.text_col("Last match"),
              **{c: st.column_config.NumberColumn(c, format="%d") for c in _COUNT_COLS}}


# ═══ Legacy automatic staking layer (config/bankroll_policy.json + output/stake_plan.csv) ═════════
#: states on which the legacy layer places a real stake (the real-money states of src/staked.py)
LEGACY_REAL_STATES = ("ACTIVE", "ACTIVE_LOW", "ACTIVE_STRONG", "PROBATION", "DEGRADED")


def legacy_track_states(prod: dict) -> pd.DataFrame:
    """The legacy layer's tracks: key, state, base stake % (no odds caps shown)."""
    rows = []
    for k, t in ((prod or {}).get("tracks") or {}).items():
        b = _num((t or {}).get("base_fraction"))
        rows.append({"Track": str(k).replace("|", " · "), "State": _text((t or {}).get("state")),
                     "Base stake": DASH if b is None else f"{100 * b:.2f}%"})
    return pd.DataFrame(rows, columns=["Track", "State", "Base stake"])


def legacy_all_paper(prod: dict) -> bool:
    """True when no legacy track is on a real-money state (PAPER / BLOCKED only)."""
    states = [str((t or {}).get("state") or "") for t in ((prod or {}).get("tracks") or {}).values()]
    return bool(states) and not any(s in LEGACY_REAL_STATES for s in states)
