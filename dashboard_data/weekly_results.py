"""Weekly Results page - one Clean Record week of TOP-3, props TOP-3 and every model's predictions (owner 2026-11-29).

VIEWER ONLY. Pure builders over the committed files the app already reads, through their existing loaders:
  * output/prediction_gw_dataset.parquet   dashboard_data/prediction_gw_view.load()  (sums per GW x league x model x
                                           version x market x line x snapshot x Clean Record flag; no price)
  * output/top3_league_ledger.csv          dashboard_data/admin_board.read_csv() + top3_frame() (odds never passed)
  * output/props_top3_ledger.csv           dashboard_data/props_top3_view.load_picks()

RULES
  * Clean Record only: dataset rows with clean_record True, ledger picks issued at or after the Clean Record start
    (config/trustworthy_performance.json clean_record_start_utc, dashboard_data/clean_record.start_ts()).
  * Predictions: the FIRST-SIGHT snapshot only (the first prediction a model made for the match).
  * No bookmaker name and no price or odds column is ever returned. P/L in flat units is allowed (owner rule).
  * Rates are re-derived from the stored SUMS: success = hits / settled, expected = sum of the pick probabilities /
    settled, Brier = brier_sum / settled. A rate with no settled question is None and is shown as MISSING ("–"),
    never 0.
  * Pick vs Yes (owner 2026-12-03): "Pick success" is the side the model favoured (for rare props usually NO), so it
    is high by construction. The Yes columns score the event itself: Yes happened = single_y_sum / single_settled,
    Yes expected = single_p_sum / single_settled, Yes n = single_y_sum. No single question settled (0 or missing) is
    MISSING ("–"), never 0.
"""
from __future__ import annotations

import datetime as _dt

import pandas as pd

MISSING = "–"
SNAPSHOT = "first_sight"
#: graded results of the two ledgers; anything else (empty) is still pending
WIN, LOSS, VOID = "WIN", "LOSS", "VOID"
GRADED = (WIN, LOSS, VOID, "PUSH", "HALF_WIN", "HALF_LOSS")
#: never returned by any builder here (owner rule: the app shows Wowza predictions only)
PRICE_WORDS = ("odds", "price", "bookmaker", "book")
PICK_COLUMNS = ["League", "Tier", "Match", "Kickoff (UTC)", "Pick", "Stake", "Result", "P/L (units)"]
RATE_COLUMNS = ["Settled", "Pending", "Pick success %", "Pick expected %", "Pick diff (pp)", "Brier",
                "Yes happened %", "Yes expected %", "Yes diff (pp)", "Yes n"]
#: the single-question (YES side) sums of the gameweek dataset (src/prediction_gw_dataset.py SUMS)
YES_SUMS = ["single_settled", "single_p_sum", "single_y_sum"]
PICK_YES_CAPTION = "Pick = the side the model favoured (for rare props usually NO). Yes = the event itself happened."
#: Player props (owner 2026-12-03): a props NO is never staked or picked, it is learning data only; the goal is very
#: selective YES picks. Props tables show the YES columns FIRST (highlighted on the page) and label the pick side.
PROPS_MODELS = ("v9_props", "v9_props_challenger")
YES_COLUMNS = ["Yes happened %", "Yes expected %", "Yes diff (pp)", "Yes n"]
LEARNING = " (model learning, incl. NO side)"
PROPS_RENAME = {"Pick success %": "Pick success %" + LEARNING, "Pick expected %": "Pick expected %" + LEARNING,
                "Pick diff (pp)": "Pick diff (pp)" + LEARNING}
PROPS_RATE_COLUMNS = (["Settled", "Pending"] + YES_COLUMNS
                      + [PROPS_RENAME[c] for c in ("Pick success %", "Pick expected %", "Pick diff (pp)")] + ["Brier"])


# ── weeks ────────────────────────────────────────────────────────────────────────────────────────
def week_of(league_week_id) -> str:
    """'2026-W48' from 'Premier League|2026-W48'; '' when the id has no week."""
    s = str(league_week_id or "")
    return s.split("|", 1)[1] if "|" in s else ""


def week_dates(week: str) -> tuple[str, str] | None:
    """(Monday, Sunday) as 'YYYY-MM-DD' of an ISO week id '2026-W48', or None when it is not one."""
    try:
        y, w = str(week).split("-W")
        mon = _dt.date.fromisocalendar(int(y), int(w), 1)
    except (ValueError, TypeError):
        return None
    return mon.isoformat(), (mon + _dt.timedelta(days=6)).isoformat()


def week_progress(week: str, s: dict | None = None, now=None) -> str | None:
    """'in progress' while the week's Sunday (UTC) has not ended, 'settling' when it has but a pick or prediction is
    still pending, None when the week is closed and fully settled. A partial week's totals are not the week's result:
    the page labels them (owner 2026-12-02)."""
    d = week_dates(week)
    if d is None:
        return None
    t = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    today = (t.tz_convert("UTC") if t.tzinfo else t).date()
    if today <= _dt.date.fromisoformat(d[1]):
        return "in progress"
    # a part with no pending count is unknown, not zero: only a counted pending row makes the week 'settling'
    counts = [s[k]["pending"] for k in ("top3", "props", "predictions")
              if s and isinstance(s.get(k), dict) and s[k].get("pending") is not None]
    return "settling" if any(int(c) > 0 for c in counts) else None


def _ts(s) -> pd.Series:
    return pd.to_datetime(s, utc=True, errors="coerce")


def clean_picks(ledger: pd.DataFrame | None, start) -> pd.DataFrame:
    """Ledger picks issued at or after the Clean Record start, with a `week` column. A pick without a readable
    issued_at is not Clean Record (never assumed in)."""
    if ledger is None or ledger.empty or "issued_at" not in ledger.columns:
        return pd.DataFrame(columns=list(ledger.columns if ledger is not None else []) + ["week"])
    d = ledger[_ts(ledger["issued_at"]) >= pd.Timestamp(start)].copy()
    d["week"] = d["league_week_id"].map(week_of)
    # a pick of an official ROUND (owner 2026-12-11 "per round": '<league>|<season>|R:<round>') is counted in the
    # GW-1 week of its own kickoff (src/gameweek, tip day) - this page stays weekly; no kickoff -> no week
    rnd = d["league_week_id"].astype(str).str.contains("|R:", regex=False)
    if rnd.any():
        from src.gameweek import league_week_id
        ko = d.loc[rnd, "kickoff_utc"] if "kickoff_utc" in d.columns else pd.Series(None, index=d.index[rnd])
        d.loc[rnd, "week"] = [week_of(league_week_id(str(lg), k)) if str(k or "").strip() else ""
                              for lg, k in zip(d.loc[rnd, "league"], ko)]
    return d[d["week"] != ""]


def clean_predictions(gw: pd.DataFrame | None) -> pd.DataFrame:
    """Clean Record, first-sight rows of the gameweek dataset."""
    if gw is None or gw.empty:
        return pd.DataFrame()
    return gw[(gw["clean_record"] == True) & (gw["snapshot"] == SNAPSHOT)]   # noqa: E712 - bool column


def weeks(gw_clean: pd.DataFrame, top3_clean: pd.DataFrame, props_clean: pd.DataFrame) -> list[str]:
    """Every Clean Record week with any prediction or pick, newest first."""
    found = set()
    if gw_clean is not None and len(gw_clean):
        found |= set(gw_clean["gw"].astype(str))
    for d in (top3_clean, props_clean):
        if d is not None and len(d):
            found |= set(d["week"].astype(str))
    return sorted((w for w in found if week_dates(w)), reverse=True)


def default_week_index(week_list: list[str], now=None) -> int:
    """Index in `week_list` (newest first) of the week the page opens on: the newest week whose Sunday (UTC) has
    ended (owner 2026-12-15 "default to the last finished week"). The in-progress week stays in the list. When no
    listed week has ended yet, the newest one (0)."""
    t = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    today = (t.tz_convert("UTC") if t.tzinfo else t).date()
    for i, w in enumerate(week_list or []):
        d = week_dates(w)
        if d is not None and today > _dt.date.fromisoformat(d[1]):
            return i
    return 0


# ── summary tiles ────────────────────────────────────────────────────────────────────────────────
def _result(d: pd.DataFrame) -> pd.Series:
    return d["result"].astype(str).str.strip().str.upper() if "result" in d.columns else pd.Series(dtype=str)


def _record(d: pd.DataFrame) -> dict:
    """picks / settled / won / lost / void / pending / flat P/L (None when no graded pick carries a P/L). `settled`
    leaves VOID out (owner 2026-12-05 "leave voids out"): a VOID pick is graded (not pending), shown with P/L 0 and
    counted in `void`, never a settled bet."""
    r = _result(d)
    graded = r.isin(GRADED)
    pnl = pd.to_numeric(d.loc[graded, "flat_pnl"], errors="coerce").dropna() if "flat_pnl" in d.columns \
        else pd.Series(dtype=float)
    return {"picks": int(len(d)), "settled": int((graded & (r != VOID)).sum()), "won": int((r == WIN).sum()),
            "lost": int((r == LOSS).sum()), "void": int((r == VOID).sum()),
            "pending": int(len(d) - graded.sum()),
            "pnl": round(float(pnl.sum()), 2) if len(pnl) else None}


def is_staked(d: pd.DataFrame) -> pd.Series:
    """A pick carries the logical 0.5% stake (either ledger shape, admin_board.stake_label; 'cannot tell' = not
    counted as staked)."""
    from dashboard_data import admin_board as AB
    if d is None or d.empty:
        return pd.Series(False, index=getattr(d, "index", None), dtype=bool)
    return pd.Series([AB.stake_label(r)[0] is True for r in d.to_dict("records")], index=d.index, dtype=bool)


def summary(top3_week: pd.DataFrame, props_week: pd.DataFrame, gw_week: pd.DataFrame) -> dict:
    """The page's tiles for one week."""
    t = top3_week if top3_week is not None else pd.DataFrame()
    p = props_week if props_week is not None else pd.DataFrame()
    staked = t[is_staked(t)] if len(t) else t
    scored = int(gw_week["settled"].sum()) if gw_week is not None and len(gw_week) else 0
    pending = int(gw_week["pending"].sum()) if gw_week is not None and len(gw_week) else 0
    return {"top3": _record(t), "staked": _record(staked), "props": _record(p),
            "predictions": {"scored": scored, "pending": pending,
                            "models": int(gw_week["model_id"].nunique()) if gw_week is not None and len(gw_week) else 0}}


def fmt_units(x) -> str:
    return MISSING if x is None or pd.isna(x) else f"{float(x):+.2f}u"


def fmt_rate(x, dp: int = 1) -> str:
    return MISSING if x is None or pd.isna(x) else f"{float(x):.{dp}f}"


def fmt_diff(x) -> str:
    return MISSING if x is None or pd.isna(x) else f"{round(float(x), 1) + 0.0:+.1f}"     # never '-0.0'


def tiles(s: dict) -> list[dict]:
    """metric_grid items: label / value / help. Missing figures are '–'."""
    t, k, p, q = s["top3"], s["staked"], s["props"], s["predictions"]
    return [
        {"label": "TOP-3 settled", "value": f"{t['settled']} / {t['picks']}",
         "help": f"{t['won']} won · {t['lost']} lost · {t['void']} void · flat P/L {fmt_units(t['pnl'])} "
                 "(1 unit per pick)."},
        {"label": "TOP-3 flat P/L", "value": fmt_units(t["pnl"]),
         "help": f"{t['won']} won of {t['settled']} settled; {t['pending']} still to play."},
        {"label": "Staked (logical 0.5%)", "value": f"{k['won']} / {k['settled']} won",
         "help": f"{k['picks']} staked picks, {k['void']} void; flat P/L {fmt_units(k['pnl'])}."},
        {"label": "Staked flat P/L", "value": fmt_units(k["pnl"]),
         "help": "Flat units on the staked picks only."},
        {"label": "Props TOP-3", "value": f"{p['won']} / {p['settled']} won",
         "help": f"{p['picks']} picks, {p['void']} void, {p['pending']} still to play; flat P/L "
                 f"{fmt_units(p['pnl'])}. No stake: props are not proven yet."},
        {"label": "Predictions scored", "value": f"{q['scored']:,}",
         "help": f"Settled first-sight predictions of {q['models']} models this week; {q['pending']:,} pending."},
    ]


# ── TOP-3 picks ──────────────────────────────────────────────────────────────────────────────────
def picks_table(top3_week: pd.DataFrame, now=None, hide_upcoming: bool = False) -> tuple[pd.DataFrame, int]:
    """(display rows sorted by kickoff, number of upcoming picks hidden). Built with admin_board.top3_frame WITHOUT
    odds; every price column is dropped. `hide_upcoming` drops picks that have not kicked off (Free tier)."""
    from dashboard_data import admin_board as AB
    if top3_week is None or top3_week.empty:
        return pd.DataFrame(columns=PICK_COLUMNS), 0
    d = top3_week.drop(columns=[c for c in AB.PRICE_COLUMNS if c in top3_week.columns])
    hidden = 0
    if hide_upcoming:
        now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
        ko = pd.Series([AB.pick_kickoff(r) for r in d.to_dict("records")], index=d.index)
        keep = ko.notna() & (ko <= now)
        hidden = int((~keep).sum())
        d = d[keep]
    f = AB.top3_frame(d, None)
    f = f.sort_values(["Kickoff (UTC)", "League", "Tier"], kind="mergesort")
    out = pd.DataFrame({
        "League": f["League"], "Tier": f["Tier"], "Match": f["Match"], "Kickoff (UTC)": f["Kickoff (UTC)"],
        "Pick": f["Pick"], "Stake": f["Stake"],
        "Result": f["Result"].astype(str).str.upper().replace({"PENDING": "pending"}),
        "P/L (units)": [fmt_units(x) for x in f["P/L (units)"]]})
    return out.reset_index(drop=True), hidden


# ── model x market tables ────────────────────────────────────────────────────────────────────────
def rates(d: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Sums per `by` and the re-derived rates (fractions; None where nothing settled)."""
    sums = ["predictions", "settled", "pending", "hits", "pick_prob_sum", "brier_sum"]
    yes = ["yes_happened", "yes_expected", "yes_diff"]
    if d is None or d.empty:
        return pd.DataFrame(columns=by + sums + YES_SUMS + ["versions", "success", "expected", "diff", "brier"] + yes)
    # a dataset without the single-question sums keeps them missing (NaN), never 0; min_count=1 keeps an all-missing
    # group missing too
    d = d.assign(**{c: float("nan") for c in YES_SUMS if c not in d.columns})
    g = d.groupby(by, sort=True, dropna=False)[sums].sum().reset_index()
    ys = d.groupby(by, sort=True, dropna=False)[YES_SUMS].sum(min_count=1).reset_index()
    g = g.merge(ys, on=by, how="left")
    v = d.groupby(by, sort=True, dropna=False)["model_version"].nunique().reset_index(name="versions")
    g = g.merge(v, on=by, how="left")
    n = g["settled"].where(g["settled"] > 0)
    g["success"] = g["hits"] / n
    g["expected"] = g["pick_prob_sum"] / n
    g["diff"] = g["success"] - g["expected"]
    g["brier"] = g["brier_sum"] / n
    ns = g["single_settled"].where(g["single_settled"] > 0)
    g["yes_happened"] = g["single_y_sum"] / ns
    g["yes_expected"] = g["single_p_sum"] / ns
    g["yes_diff"] = g["yes_happened"] - g["yes_expected"]
    g["single_y_sum"] = g["single_y_sum"].where(ns.notna())     # Yes n with nothing settled is missing, not 0
    return g


def _labels():
    from dashboard_data import predictions_view as V
    return V.model_label, V.market_label


def model_label(m) -> str:
    """The Predictions page's model label without its parenthetical note ('Pro combos')."""
    return _labels()[0](m).split(" (")[0]


def split_props(d: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(player-props rows, every other row) of a gameweek slice; nothing dropped."""
    if d is None or d.empty or "model_id" not in d.columns:
        e = pd.DataFrame(columns=list(d.columns) if d is not None else [])
        return e, e
    m = d["model_id"].isin(PROPS_MODELS)
    return d[m], d[~m]


def props_rate_table(d: pd.DataFrame, with_league: bool, settled_only: bool = False) -> pd.DataFrame:
    """rate_table of the player-props rows with the YES columns first and the pick-side columns labelled
    '(model learning, incl. NO side)' (owner 2026-12-03). Same figures, nothing removed."""
    t = rate_table(split_props(d)[0], with_league, settled_only).rename(columns=PROPS_RENAME)
    head = (["League"] if with_league else []) + ["Model", "Market"]
    return t[head + PROPS_RATE_COLUMNS + ["Versions"]]


def rate_table(d: pd.DataFrame, with_league: bool, settled_only: bool = False) -> pd.DataFrame:
    """Display table: (League,) Model, Market, Settled, Pending, Pick success %, Pick expected %, Pick diff (pp),
    Brier, Yes happened %, Yes expected %, Yes diff (pp), Yes n, Versions, Note. Rates as text with one decimal (Brier
    three); a rate with nothing settled is '–' (the Yes columns: nothing single-settled)."""
    by = (["league"] if with_league else []) + ["model_id", "market"]
    g = rates(d, by)
    if settled_only:
        g = g[g["settled"] > 0]
    if g.empty:
        return pd.DataFrame(columns=(["League"] if with_league else []) + ["Model", "Market"] + RATE_COLUMNS
                            + ["Versions", "Note"])
    _, mk = _labels()
    out = pd.DataFrame({"League": g["league"]} if with_league else {})
    out["Model"] = g["model_id"].map(model_label)
    out["Market"] = g["market"].map(mk)
    out["Settled"] = g["settled"].astype(int)
    out["Pending"] = g["pending"].astype(int)
    out["Pick success %"] = [fmt_rate(None if pd.isna(x) else 100 * x) for x in g["success"]]
    out["Pick expected %"] = [fmt_rate(None if pd.isna(x) else 100 * x) for x in g["expected"]]
    out["Pick diff (pp)"] = [fmt_diff(None if pd.isna(x) else 100 * x) for x in g["diff"]]
    out["Brier"] = [fmt_rate(x, 3) for x in g["brier"]]
    out["Yes happened %"] = [fmt_rate(None if pd.isna(x) else 100 * x) for x in g["yes_happened"]]
    out["Yes expected %"] = [fmt_rate(None if pd.isna(x) else 100 * x) for x in g["yes_expected"]]
    out["Yes diff (pp)"] = [fmt_diff(None if pd.isna(x) else 100 * x) for x in g["yes_diff"]]
    out["Yes n"] = [_int_text(x) for x in g["single_y_sum"]]
    out["Versions"] = g["versions"].astype(int)
    from dashboard_data import predictions_view as V
    out["Note"] = [V.model_note(m, k) for m, k in zip(g["model_id"], g["market"])]
    return out.reset_index(drop=True)


def week_slice(d: pd.DataFrame, week: str, col: str) -> pd.DataFrame:
    if d is None or d.empty or col not in d.columns:
        return pd.DataFrame(columns=list(d.columns) if d is not None else [])
    return d[d[col].astype(str) == str(week)]


# ── EFL goal-scorer props calibration line (owner 2026-12-02, EFL mission proposal 4) ─────────────────────────────
#: written by scripts/build_prediction_gw_dataset.py (src/props_calibration.py) after settlement; display only
PROPS_CAL_FILE = "output/props_goals_calibration_efl.csv"
PROPS_CAL_ALL = "CLEAN_RECORD"
PROPS_CAL_TOP_BAND = "P >= 0.30"
PROPS_CAL_COLUMNS = ["Scope", "P band", "Settled", "Scored", "Predicted %", "Observed %", "Gap (pp)", "z",
                     "Significant", "Scored needed (not significant)"]
PROPS_STOP_RULE = ("Goal-scorer props stay UNSTAKED. No props bar may be proposed while the Clean Record EFL gap at "
                   "P >= 0.30 is significant (|z| >= 2). Questions of one match are correlated, so z overstates the "
                   "evidence: a non-significant gap is a precondition, never proof.")


def load_props_calibration(path=None) -> pd.DataFrame:
    """The stored calibration line; an empty frame when absent (shown as missing, never as 0)."""
    from pathlib import Path
    from dashboard_data import admin_board as AB
    p = Path(path) if path is not None else Path(__file__).resolve().parents[1] / PROPS_CAL_FILE
    return AB.read_csv(p)


def _int_text(x) -> str:
    return MISSING if x is None or pd.isna(x) else f"{int(x)}"


def _sig_text(x) -> str:
    if x is None or pd.isna(x) or str(x).strip() == "":
        return MISSING
    return "YES" if str(x).strip().lower() in ("true", "1") else "no"


def props_calibration_table(cal: pd.DataFrame, week: str, scope: str | None = None) -> pd.DataFrame:
    """Display rows for one week (or PROPS_CAL_ALL = the Clean Record to date), optionally one scope. A missing
    figure is '–'."""
    if cal is None or cal.empty or "week" not in cal.columns:
        return pd.DataFrame(columns=PROPS_CAL_COLUMNS)
    d = cal[cal["week"].astype(str) == str(week)]
    if scope:
        d = d[d["scope"] == scope]
    if d.empty:
        return pd.DataFrame(columns=PROPS_CAL_COLUMNS)
    return pd.DataFrame({
        "Scope": d["scope"].astype(str), "P band": d["band"].astype(str),
        "Settled": [_int_text(x) for x in d["n"]], "Scored": [_int_text(x) for x in d["hits"]],
        "Predicted %": [fmt_rate(x) for x in d["predicted_pct"]],
        "Observed %": [fmt_rate(x) for x in d["observed_pct"]],
        "Gap (pp)": [fmt_diff(x) for x in d["gap_pp"]],
        "z": [fmt_rate(x, 2) for x in d["z"]],
        "Significant": [_sig_text(x) for x in d["significant"]],
        "Scored needed (not significant)": [_int_text(x) for x in d["hits_needed_not_significant"]],
    }).reset_index(drop=True)


def props_stop_rule(cal: pd.DataFrame) -> dict:
    """BLOCKED while the Clean Record EFL top-band gap is significant; MET when it is not (a precondition only);
    NO_DATA when nothing is stored or settled."""
    if cal is None or cal.empty or "week" not in cal.columns:
        return {"status": "NO_DATA"}
    r = cal[(cal["week"].astype(str) == PROPS_CAL_ALL) & (cal["scope"] == "EFL")
            & (cal["band"] == PROPS_CAL_TOP_BAND)]
    if r.empty or pd.isna(r.iloc[0]["n"]) or int(r.iloc[0]["n"]) == 0 or pd.isna(r.iloc[0]["z"]):
        return {"status": "NO_DATA"}
    x = r.iloc[0]
    s = _sig_text(x["significant"])
    sig = abs(float(x["z"])) >= 2.0 if s == MISSING else s == "YES"
    need = x["hits_needed_not_significant"]
    return {"status": "BLOCKED" if sig else "MET", "n": int(x["n"]), "hits": int(x["hits"]),
            "predicted_pct": float(x["predicted_pct"]), "observed_pct": float(x["observed_pct"]),
            "z": float(x["z"]), "hits_needed": None if pd.isna(need) else int(need)}


def leaks_price(df: pd.DataFrame) -> list[str]:
    """Columns whose name carries a price / bookmaker word (must be empty for every table of the page)."""
    return [c for c in df.columns if any(w in str(c).lower() for w in PRICE_WORDS)]
