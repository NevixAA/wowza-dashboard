"""Wowza Bankroll page helpers (owner 2026-12-19). VIEWER ONLY, ADMIN ONLY.

Reads output/wowza_bankroll/latest.json + cells.csv, written by scripts/wowza_bankroll_report.py
(src/wowza_bankroll.py). Both hold aggregates only: counts, units, ROI / CLV percentages and daily bankroll points;
no price, odds or bookmaker value. Every line except the headline is RESEARCH: nothing here changes a real stake.
A missing figure shows as '–', never 0. Column names avoid the price words the page tests forbid.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
LATEST = ROOT / "output" / "wowza_bankroll" / "latest.json"
CELLS = ROOT / "output" / "wowza_bankroll" / "cells.csv"
DASH = "–"
GROUPS = {"plan": "Approved plan", "ledger": "Ledger at approved bar", "tier": "TOP-3 tiers",
          "model_market": "Model x market"}


def load_latest(path: Path | None = None) -> dict | None:
    try:
        return json.loads(Path(path or LATEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_cells(path: Path | None = None) -> pd.DataFrame | None:
    p = Path(path or CELLS)
    try:
        return pd.read_csv(p, dtype={"model_version": str, "line": str, "selection": str}, keep_default_na=False,
                           na_values=[""])
    except (OSError, ValueError, pd.errors.EmptyDataError):
        return None


def _txt(x, fmt: str = "{}") -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return DASH
    return fmt.format(x)


def ci_text(ci) -> str:
    lo, hi = (ci or [None, None])[:2]
    if lo is None or hi is None:
        return DASH
    return f"{lo:+.1f}% to {hi:+.1f}%"


def headline_tiles(rep: dict) -> list[dict]:
    h = (rep or {}).get("headline") or {}
    n = h.get("n_bets")
    early = n is not None and n < 150
    return [
        {"label": "Settled staked tips", "value": _txt(n),
         "help": "TOP-3 picks with a frozen stake > 0, settled win / loss since the Clean Record start."
                 + (" Fewer than 150: an early read." if early else "")},
        {"label": "P/L (units)", "value": _txt(h.get("pnl_units"), "{:+.2f}"),
         "help": "1 unit = 1% of the starting bankroll; stake 0.5 units per tip, at the price each tip was sent with."},
        {"label": "ROI", "value": _txt(h.get("roi_pct"), "{:+.1f}%"),
         "help": "P/L / staked. 95% CI (match-date block bootstrap): " + ci_text(h.get("roi_ci_pct"))},
        {"label": "Bankroll now", "value": _txt(h.get("final_bankroll"), "{:.2f}"),
         "help": "Starting bankroll 100."},
        {"label": "Max drawdown (units)", "value": _txt(h.get("max_drawdown_units"), "{:.2f}"),
         "help": "Largest fall from a peak of the daily bankroll curve."},
        {"label": "Last settled day", "value": _txt(h.get("last_day")), "help": "Kickoff date (UTC)."},
    ]


LINE_COLS = ["Line", "Tag", "Group", "Bets", "Days", "Staked (u)", "P/L (u)", "ROI %", "ROI 95% CI", "Hit %",
             "Bankroll", "Max DD (u)", "Rule", "id"]


def lines_frame(rep: dict | None, groups: tuple | None = None) -> pd.DataFrame:
    if not rep or not rep.get("lines"):
        return pd.DataFrame(columns=LINE_COLS)
    rows = []
    for ln in rep["lines"]:
        if groups and ln["group"] not in groups:
            continue
        rows.append([ln["label"], ln["label_tag"], GROUPS.get(ln["group"], ln["group"]), ln["n_bets"], ln["n_days"],
                     ln["staked_units"], ln["pnl_units"], ln["roi_pct"], ci_text(ln.get("roi_ci_pct")), ln["hit_pct"],
                     ln["final_bankroll"], ln["max_drawdown_units"], ln["rule"], ln["id"]])
    return pd.DataFrame(rows, columns=LINE_COLS)


def curves(rep: dict | None, ids: list[str]) -> pd.DataFrame:
    """Long frame (date, line, bankroll, bets) of the chosen lines, starting at 100 the day before the first bet."""
    cols = ["date", "line", "bankroll", "bets"]
    if not rep or not ids:
        return pd.DataFrame(columns=cols)
    out = []
    for ln in rep.get("lines") or []:
        if ln["id"] not in ids or not ln.get("curve"):
            continue
        first = pd.Timestamp(ln["curve"][0][0]) - pd.Timedelta(days=1)
        out.append([first.strftime("%Y-%m-%d"), ln["label"], 100.0, 0])
        out += [[c[0], ln["label"], c[4], c[1]] for c in ln["curve"]]
    d = pd.DataFrame(out, columns=cols)
    if len(d):
        d["date"] = pd.to_datetime(d["date"])
    return d


CELL_VIEW = {"model_id": "Model", "model_version": "Version", "current": "Current", "family": "Family",
             "league": "League", "market": "Market", "line": "Line", "selection": "Side", "n_settled": "Settled",
             "hit_pct": "Hit %", "expected_pct": "Wowza expected %", "gap_pp": "Gap pp",
             "captured_cov_pct": "Captured %", "value_bets": "Bets (units)", "pnl_units": "P/L (u)",
             "roi_pct": "ROI %", "roi_ci_lo_pct": "CI low %", "roi_ci_hi_pct": "CI high %", "clv_mean_pct": "CLV %",
             "clv_n": "CLV n", "all_captured_roi_pct": "ROI all captured %", "progress_150_pct": "To 150 %",
             "early_read": "Early read", "main_gap_reason": "Main no-capture reason"}


def filter_cells(cells: pd.DataFrame | None, *, models=(), leagues=(), markets=(), families=(),
                 current_only: bool = True, min_n: int = 0, bets_only: bool = False) -> pd.DataFrame:
    if cells is None or cells.empty:
        return pd.DataFrame(columns=list(CELL_VIEW.values()))
    c = cells
    if current_only:
        c = c[c["current"].astype(str).str.lower().eq("true")]
    if models:
        c = c[c["model_id"].isin(models)]
    if leagues:
        c = c[c["league"].isin(leagues)]
    if markets:
        c = c[c["market"].isin(markets)]
    if families:
        c = c[c["family"].isin(families)]
    if min_n:
        c = c[pd.to_numeric(c["n_settled"], errors="coerce").fillna(0) >= min_n]
    if bets_only:
        c = c[pd.to_numeric(c["value_bets"], errors="coerce").fillna(0) > 0]
    c = c.sort_values(["pnl_units", "n_settled"], ascending=[False, False], na_position="last")
    return c[list(CELL_VIEW)].rename(columns=CELL_VIEW).reset_index(drop=True)


def movers(cells: pd.DataFrame | None, top: int = 10, by=("model_id", "league", "market")) -> tuple:
    """(gainers, losers): current-version value bets summed per model x league x market."""
    cols = ["Model", "League", "Market", "Bets (units)", "P/L (u)", "ROI %", "Settled", "Early read"]
    if cells is None or cells.empty:
        e = pd.DataFrame(columns=cols)
        return e, e
    c = cells[cells["current"].astype(str).str.lower().eq("true")]
    g = c.groupby(list(by), sort=True).agg(bets=("value_bets", "sum"), pnl=("pnl_units", "sum"),
                                           n=("n_settled", "sum")).reset_index()
    g = g[g["bets"] > 0]
    g["roi"] = (100 * g["pnl"] / g["bets"]).round(2)
    g["early"] = g["n"] < 150
    g = g.rename(columns={"model_id": "Model", "league": "League", "market": "Market", "bets": "Bets (units)",
                          "pnl": "P/L (u)", "roi": "ROI %", "n": "Settled", "early": "Early read"})[cols]
    g["P/L (u)"] = g["P/L (u)"].round(2)
    return (g.sort_values("P/L (u)", ascending=False).head(top).reset_index(drop=True),
            g.sort_values("P/L (u)", ascending=True).head(top).reset_index(drop=True))


UNPRICED_VIEW = {"model_id": "Model", "market": "Market", "family": "Family", "league": "League", "line": "Line",
                 "selection": "Side", "n_settled": "Settled", "hit_pct": "Hit %", "expected_pct": "Wowza expected %", "gap_pp": "Gap pp",
                 "progress_150_pct": "To 150 %", "main_gap_reason": "Why no capture"}


def unpriced_frame(rep: dict | None) -> pd.DataFrame:
    u = pd.DataFrame((rep or {}).get("unpriced") or [])
    if u.empty:
        return pd.DataFrame(columns=list(UNPRICED_VIEW.values()))
    return u.reindex(columns=list(UNPRICED_VIEW)).rename(columns=UNPRICED_VIEW)


INV_VIEW = {"model_id": "Model", "market": "Market", "family": "Family", "repo": "Repo", "live_since_utc": "Live since",
            "settled": "Settled", "captured_cov_pct": "Captured %", "value_bets": "Bets", "current_version": "Current",
            "versions": "Versions", "not_identified_settled": "Not identified", "price_source": "Capture source",
            "main_gap_reason": "Main gap / note", "storage": "Storage", "leagues": "Settled per league"}


def inventory_frame(rep: dict | None) -> pd.DataFrame:
    inv = (rep or {}).get("inventory") or []
    if not inv:
        return pd.DataFrame(columns=list(INV_VIEW.values()))
    rows = []
    for e in inv:
        lg = e.get("settled_by_league") or {}
        rows.append({**{k: e.get(k) for k in INV_VIEW if k != "leagues"},
                     "leagues": "; ".join(f"{k} {v}" for k, v in lg.items()) if lg else DASH,
                     "settled": e.get("settled") if e.get("read_in_this_run") else None})
    return pd.DataFrame(rows)[list(INV_VIEW)].rename(columns=INV_VIEW)


def proposal_frame(rep: dict | None) -> pd.DataFrame:
    p = (rep or {}).get("collection_proposal") or []
    cols = ["Market", "Endpoint", "Extra calls / day", "How", "Storage"]
    return pd.DataFrame([[x.get("market"), x.get("endpoint"), _txt(x.get("extra_calls_per_day")), x.get("how"),
                          x.get("storage") or DASH] for x in p], columns=cols)
