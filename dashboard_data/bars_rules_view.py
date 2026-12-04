"""Bars & rules page (ADMIN, owner 2026-11-29): every bar in force, how it was decided, and the rules behind it.

Owner: "how can we see all the current bars, how they decide, what our rules behind every bar for every league x market
x model - we need also to see this as a page".

VIEWER ONLY. Everything is read from committed files; nothing is hard-coded as a rule:
  * the bar in force per league x market x side x track: admin_board.bars_frame() = the APPLIED params files read through
    the one serving rule (src/bars_opt/serve.served_cell), with the proposal each entry was applied from;
  * approval: config/threshold_applied.json history (applied / approved at, approved by) + config/threshold_approvals.json
    (owner's words, protocol, scope);
  * protocol: config/p11_bars_tiers_protocol_v3.json + its addenda (rules quoted from them);
  * historical evidence: the served cell (walk-forward bets / ROI, study bets / ROI / 95% CI / CLV);
  * live evidence: Clean Record TOP-3 picks of output/top3_league_ledger.csv on that league x market x side x track;
  * tiers: config/top3_tiers_p11.json; stake drought: output/stake_drought.json; props: config/props_top3.json and
    output/props_top3_ledger.csv.
NO price and NO bookmaker name: the odds filter of a cell is a rule (a bound), shown as such; no ledger price column is
read for display. A missing value is '–', never 0.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
APPROVALS = ROOT / "config" / "threshold_approvals.json"
APPLIED = ROOT / "config" / "threshold_applied.json"
TIERS = ROOT / "config" / "top3_tiers_p11.json"
PROTOCOL = ROOT / "config" / "p11_bars_tiers_protocol_v3.json"
ADDENDA = ("config/p11_bars_tiers_protocol_v3_addendum_d1.json", "config/p11_bars_tiers_protocol_v3_addendum_median.json",
           "config/p11_bars_tiers_protocol_v3_addendum_median_a.json",
           "config/p11_bars_tiers_protocol_v3_addendum_efl_1202.json")
DROUGHT = ROOT / "output" / "stake_drought.json"
PROPS_CFG = ROOT / "config" / "props_top3.json"
MISSING = "–"

#: TOP-3 ledger market/side -> admin_board.bars_frame (Market, Side)
LEDGER_CELL = {("OU25", "OVER"): ("O/U 2.5", "OVER"), ("OU25", "UNDER"): ("O/U 2.5", "UNDER"),
               ("BTTS", "YES"): ("BTTS", "YES"), ("OVER15", "OVER"): ("O/U 1.5", "OVER"),
               ("OVER35", "OVER"): ("O/U 3.5", "OVER")}
#: the owner's three words for a cell's state
VERDICT = {"PROVEN": "PROVEN", "PROMISING": "not proven", "UNPROVEN": "not proven",
           "OFF": "no approved bar", "NOT APPLIED": "no approved bar", "NO BAR": "no approved bar"}


def read_json(p) -> tuple[dict | None, str]:
    path = Path(p) if Path(p).is_absolute() else ROOT / p
    try:
        return json.loads(path.read_text(encoding="utf-8")), ""
    except FileNotFoundError:
        return None, f"{path.relative_to(ROOT).as_posix()} is absent"
    except (OSError, ValueError) as e:
        return None, f"{path.relative_to(ROOT).as_posix()} cannot be read ({type(e).__name__})"


def _s(v) -> str:
    return MISSING if v is None or (isinstance(v, float) and pd.isna(v)) or str(v) == "" else str(v)


# ── approvals ────────────────────────────────────────────────────────────────────────────────────
def approvals_index(applied: dict | None, approvals: dict | None) -> dict[str, dict]:
    """{proposal id: applied_at / approved_at / approved_by / owner_words / protocol / scope / supersedes / entries}."""
    out: dict[str, dict] = {}
    for h in (applied or {}).get("history") or []:
        pid = str(h.get("proposal_id") or "")
        out.setdefault(pid, {}).update({"applied_at": h.get("applied_at"), "approved_at": h.get("approved_at"),
                                        "approved_by": h.get("approved_by"), "entries": len(h.get("entries") or [])})
    for a in (approvals or {}).get("approvals") or []:
        pid = str(a.get("proposal_id") or "")
        d = out.setdefault(pid, {})
        for k in ("owner_words", "protocol", "scope", "supersedes"):
            d[k] = a.get(k)
        d.setdefault("approved_at", a.get("approved_at"))
        d.setdefault("approved_by", a.get("approved_by"))
    return out


def proposals_frame(idx: dict[str, dict], bars: pd.DataFrame) -> pd.DataFrame:
    """The proposals that serve at least one cell today (admin_board.bars_frame 'Proposal'), newest approval first."""
    cols = ["Proposal", "Cells serving", "Approved", "Approved by", "Protocol", "Scope", "Owner's words", "Supersedes"]
    if bars is None or bars.empty:
        return pd.DataFrame(columns=cols)
    n = bars["Proposal"].dropna().value_counts()
    rows = [{"Proposal": pid, "Cells serving": int(c),
             "Approved": _s(str((idx.get(pid) or {}).get("approved_at") or "")[:16].replace("T", " ")),
             "Approved by": _s((idx.get(pid) or {}).get("approved_by")), "Protocol": _s((idx.get(pid) or {}).get("protocol")),
             "Scope": _s((idx.get(pid) or {}).get("scope")), "Owner's words": _s((idx.get(pid) or {}).get("owner_words")),
             "Supersedes": _s((idx.get(pid) or {}).get("supersedes"))} for pid, c in n.items()]
    return pd.DataFrame(rows, columns=cols).sort_values("Approved", ascending=False, kind="mergesort")         .reset_index(drop=True)


# ── live evidence ────────────────────────────────────────────────────────────────────────────────
def live_counts(ledger_clean: pd.DataFrame) -> pd.DataFrame:
    """Clean Record TOP-3 picks per (Track, League, Market, Side): picks, staked, settled, won, flat P/L."""
    from dashboard_data import admin_board as AB
    cols = ["Track", "League", "Market", "Side", "Live picks", "Live staked", "Live settled", "Live won", "Live P/L (u)"]
    if ledger_clean is None or ledger_clean.empty:
        return pd.DataFrame(columns=cols)
    rows = []
    for r in ledger_clean.to_dict("records"):
        cell = LEDGER_CELL.get((str(r.get("market") or "").upper(), str(r.get("side") or "").upper()))
        if cell is None:
            continue
        res = str(r.get("result") or "").strip().upper()
        pnl = pd.to_numeric(pd.Series([r.get("flat_pnl")]), errors="coerce").iloc[0]
        rows.append({"Track": AB.TRACK_LABEL.get(str(r.get("model_type")), str(r.get("model_type"))),
                     "League": r.get("league"), "Market": cell[0], "Side": cell[1],
                     "staked": AB.stake_label(r)[0] is True, "settled": res in ("WIN", "LOSS"), "won": res == "WIN",
                     "pnl": pnl if res in ("WIN", "LOSS") else None})
    if not rows:
        return pd.DataFrame(columns=cols)
    d = pd.DataFrame(rows)
    g = d.groupby(["Track", "League", "Market", "Side"], sort=True)
    out = g.agg(**{"Live picks": ("won", "size"), "Live staked": ("staked", "sum"), "Live settled": ("settled", "sum"),
                   "Live won": ("won", "sum")}).reset_index()
    pl = g["pnl"].apply(lambda s: round(float(pd.to_numeric(s, errors="coerce").dropna().sum()), 2)
                        if pd.to_numeric(s, errors="coerce").notna().any() else None).reset_index(name="Live P/L (u)")
    return out.merge(pl, on=["Track", "League", "Market", "Side"], how="left")[cols]


# ── the main table ───────────────────────────────────────────────────────────────────────────────
def bars_table(bars: pd.DataFrame, idx: dict[str, dict], live: pd.DataFrame) -> pd.DataFrame:
    """One row per track x league x market x side: verdict, bar, decision, proposal, approval, historical and live
    evidence. Text cells; missing = '–'."""
    if bars is None or bars.empty:
        return pd.DataFrame()
    d = bars.merge(live, on=["Track", "League", "Market", "Side"], how="left") if live is not None and len(live) \
        else bars.assign(**{c: None for c in ["Live picks", "Live staked", "Live settled", "Live won", "Live P/L (u)"]})

    def appr(pid, k):
        return _s(((idx.get(str(pid)) or {}).get(k))) if pid else MISSING

    def num(v, fmt):
        x = pd.to_numeric(pd.Series([v]), errors="coerce").iloc[0]
        return MISSING if pd.isna(x) else fmt.format(x)

    out = pd.DataFrame({
        "Model": d["Track"], "League": d["League"], "Market": d["Market"], "Side": d["Side"],
        "Verdict": d["Status"].map(VERDICT).fillna(d["Status"]), "Status": d["Status"],
        "Bar %": [num(v, "{:.1f}") for v in d["Bar %"]], "Measure": d["Measure"].map(_s), "Mode": d["Mode"].map(_s),
        "Odds filter (rule)": d["Odds range"].map(_s),
        "Proposal": d["Proposal"].map(_s),
        "Approved": [appr(p, "approved_at")[:16].replace("T", " ") for p in d["Proposal"]],
        "Approved by": [appr(p, "approved_by") for p in d["Proposal"]],
        "Protocol": [appr(p, "protocol") for p in d["Proposal"]],
        "WF bets": [num(v, "{:.0f}") for v in d["WF bets"]], "WF ROI %": [num(v, "{:+.1f}") for v in d["WF ROI %"]],
        "Study bets": [num(v, "{:.0f}") for v in d["Study bets"]],
        # recorded by src/bars_opt/study.score since 2026-11-30; studies before that kept no win count ('–')
        "Study won": [num(v, "{:.0f}") for v in (d["Study won"] if "Study won" in d.columns else [None] * len(d))],
        "Study ROI %": [num(v, "{:+.1f}") for v in d["Study ROI %"]], "Study ROI 95% CI": d["ROI 95% CI"].map(_s),
        "Study CLV %": [num(v, "{:+.2f}") for v in d["CLV %"]],
        "Live picks": [num(v, "{:.0f}") for v in d["Live picks"]],
        "Live staked": [num(v, "{:.0f}") for v in d["Live staked"]],
        "Live settled": [num(v, "{:.0f}") for v in d["Live settled"]],
        "Live won": [num(v, "{:.0f}") for v in d["Live won"]],
        "Live P/L (u)": [num(v, "{:+.2f}") for v in d["Live P/L (u)"]],
        "Why no bar": d["Why no bar"].map(_s),
    })
    order = {"PROVEN": 0, "PROMISING": 1, "UNPROVEN": 2, "OFF": 3, "NOT APPLIED": 4, "NO BAR": 5}
    out["_o"] = [order[s] if s in order else len(order) for s in out["Status"]]
    return out.sort_values(["_o", "Model", "League", "Market", "Side"], kind="mergesort").drop(columns="_o") \
        .reset_index(drop=True)


def verdict_counts(t: pd.DataFrame) -> dict:
    v = t["Verdict"].value_counts() if len(t) else pd.Series(dtype=int)
    return {k: int(v[k]) if k in v.index else 0 for k in ("PROVEN", "not proven", "no approved bar")}


# ── rules, read from the config files ────────────────────────────────────────────────────────────
def rules(protocol: dict | None, tiers: dict | None, drought: dict | None, approvals: dict | None,
          props_cfg: dict | None, bars: pd.DataFrame | None) -> list[dict]:
    """[{rule, words, source}] - every text quoted from its file; a file that is missing makes its rule '–'."""
    pb = (protocol or {}).get("bars") or {}
    out = [
        {"rule": "Every league has its own bars, never a global one",
         "words": _s(pb.get("method")), "source": "config/p11_bars_tiers_protocol_v3.json · bars.method"},
        {"rule": "The strict PROVEN rule", "words": _s(pb.get("proven_rule")),
         "source": "config/p11_bars_tiers_protocol_v3.json · bars.proven_rule"},
        {"rule": "Only owner-approved entries serve", "words": _s((approvals or {}).get("about")),
         "source": "config/threshold_approvals.json · about"},
    ]
    t = (tiers or {}).get("tiers") or {}
    g = (tiers or {}).get("gates") or {}
    out.append({"rule": "TOP-3 tiers T1 / T2 / T3",
                "words": (" · ".join(f"{k}: {v}" for k, v in t.items()) + (" | gates: " + " · ".join(
                    f"{k}: {v}" for k, v in g.items()) if g else "")) if t else MISSING,
                "source": "config/top3_tiers_p11.json · tiers, gates"})
    out.append({"rule": "Stake", "words": _s((tiers or {}).get("stake")), "source": "config/top3_tiers_p11.json · stake"})
    if drought:
        w = f"{drought.get('rule', MISSING)} Window {drought.get('window_days', MISSING)} days ({drought.get('version', MISSING)}); " \
            f"first possible flag: " + ", ".join(f"{k} {v}" for k, v in (drought.get("first_possible_flag") or {}).items()) \
            + ". " + _s(drought.get("about"))
    else:
        w = MISSING
    out.append({"rule": "Stake drought (30 days without a staked pick)", "words": w,
                "source": "output/stake_drought.json · rule, window_days, about"})
    nb = int((bars["Status"].isin(["NO BAR", "NOT APPLIED", "OFF"])).sum()) if bars is not None and len(bars) else None
    from dashboard_data import admin_board as AB
    out.append({"rule": "Why 'No stake: no approved bar' appears",
                "words": (f"A TOP-3 pick whose league × market × side has no owner-applied cell carries the label "
                          f"'{AB.NO_STAKE_LABEL['NO_STAKE_NO_APPROVED_BAR']}'. Today {nb} of {len(bars)} cells have no "
                          "served bar (NO BAR / NOT APPLIED / OFF); the reason of each is in the column 'Why no bar'.")
                if nb is not None else MISSING,
                "source": "served cells (src/bars_opt/serve.served_cell) + config/threshold_applied.json"})
    out.append({"rule": "Props", "words": (f"{_s((props_cfg or {}).get('about'))} Stake fraction "
                                           f"{_s((props_cfg or {}).get('stake_fraction'))}; label "
                                           f"'{_s((props_cfg or {}).get('stake_label'))}'.") if props_cfg else MISSING,
                "source": "config/props_top3.json"})
    return out


def tier_leagues_frame(tiers: dict | None) -> pd.DataFrame:
    """Per track x league: the tier gate and T3 floor in force and how they were fitted."""
    rows = []
    for k, v in ((tiers or {}).get("leagues") or {}).items():
        track, _, league = k.partition("|")
        rows.append({"Model": {"standard": "Standard", "new_format": "New-Format"}.get(track, track), "League": league,
                     "Gate": _s(v.get("gate")), "T3 floor": _s(v.get("t3_floor")),
                     "Gate basis": _s(v.get("gate_basis")), "T3 basis": _s(v.get("t3_basis"))})
    return pd.DataFrame(rows, columns=["Model", "League", "Gate", "T3 floor", "Gate basis", "T3 basis"])


def protocol_frame() -> pd.DataFrame:
    """The protocol in force and its addenda: protocol id, addendum, status (quoted, first sentence)."""
    rows = []
    for rel in ("config/p11_bars_tiers_protocol_v3.json",) + ADDENDA:
        d, err = read_json(rel)
        rows.append({"File": rel, "Protocol": _s((d or {}).get("protocol")), "Addendum": _s((d or {}).get("addendum")),
                     "Status": _s(str((d or {}).get("status") or err).split(". ")[0])})
    return pd.DataFrame(rows)


# ── props ────────────────────────────────────────────────────────────────────────────────────────
def props_frame(props_clean: pd.DataFrame, props_cfg: dict | None) -> pd.DataFrame:
    """Props have no bar of their own: per league x prop market, the Clean Record props TOP-3 record (no stake)."""
    cols = ["League", "Market", "Bar", "Stake", "Picks", "Settled", "Won", "Void", "Flat P/L (u)"]
    if props_clean is None or props_clean.empty:
        return pd.DataFrame(columns=cols)
    from dashboard_data import props_top3_view as PV
    d = props_clean.copy()
    d["R"] = d["result"].astype(str).str.strip().str.upper()
    rows = []
    for (lg, mk), g in d.groupby(["league", "market"], sort=True):
        s = g[g["R"].isin(["WIN", "LOSS"])]
        pnl = pd.to_numeric(s["flat_pnl"], errors="coerce").dropna()
        rows.append({"League": lg, "Market": PV.MARKET_TEXT.get(mk, mk), "Bar": "no props bar (not proven)",
                     "Stake": _s((props_cfg or {}).get("stake_label")), "Picks": len(g), "Settled": len(s),
                     "Won": int((s["R"] == "WIN").sum()), "Void": int((g["R"] == "VOID").sum()),
                     "Flat P/L (u)": f"{pnl.sum():+.2f}" if len(pnl) else MISSING})
    return pd.DataFrame(rows, columns=cols)
