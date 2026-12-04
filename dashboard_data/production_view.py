"""Read-only views for the Production page: today's stake plan and the canonical track registry.

  * output/stake_plan.csv      src/stake_plan.py, written by predict.yml: every current tip with the
                               approved bankroll policy applied (deployment_state, final stake, reason)
  * config/track_registry.json scripts/build_track_registry.py: production state per league x market x
                               side x track, research regime (PROTECTED / REPAIR / LEARNING), owner lock

Display only. Nothing here sizes a stake, changes a state or re-applies the policy; it shows what the
writers recorded. Both files are small (stake_plan ~45 KB, registry ~210 KB) and column-projected.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.tier_labels import TIER_LABEL

ROOT = Path(__file__).resolve().parents[1]
STAKE_PLAN = ROOT / "output" / "stake_plan.csv"
REGISTRY = ROOT / "config" / "track_registry.json"

PLAN_COLS = ["date", "fixture", "league", "track", "market", "side", "signal_tier", "odds", "deployment_state",
             "base_fraction", "final_fraction", "stake_amount", "reason", "decision_state", "ev_lower_bound",
             "policy_version", "generated_at"]
REG_COLS = ["key", "league", "market", "side", "model_type", "research_regime", "owner_locked",
            "production_state", "track_state", "real_money", "paper_league", "sent", "evidence_status",
            "evidence_n", "independent_matchdays", "evidence_cutoff", "evidence_reason"]


def stake_plan(path: Path | None = None, today: str | None = None) -> pd.DataFrame:
    p = path or STAKE_PLAN
    if not Path(p).exists():
        return pd.DataFrame(columns=PLAN_COLS)
    try:
        d = pd.read_csv(p, usecols=lambda c: c in PLAN_COLS).reindex(columns=PLAN_COLS)
    except Exception:                                                 # noqa: BLE001
        return pd.DataFrame(columns=PLAN_COLS)
    # a final_fraction the plan did not record stays missing (dashtruth 2026-11-05: it was fillna(0.0),
    # which showed an unrecorded stake as 0.000%)
    d["final_fraction"] = pd.to_numeric(d["final_fraction"], errors="coerce")
    d["date"] = d["date"].astype(str).str[:10]
    if today:
        d = d[d["date"] >= today]
    d["stake_pct"] = (d["final_fraction"] * 100).round(3)
    return d.sort_values(["date", "stake_pct"], ascending=[True, False], kind="mergesort").reset_index(drop=True)


def plan_summary(plan: pd.DataFrame) -> pd.DataFrame:
    if plan.empty:
        return pd.DataFrame(columns=["deployment_state", "tips", "staked", "stake_pct_total"])
    from src.staked import plan_staked                     # THE staked definition (owner 2026-11-04)
    return (plan.assign(staked=plan_staked(plan))
            .groupby("deployment_state", dropna=False)
            .agg(tips=("fixture", "size"), staked=("staked", "sum"), stake_pct_total=("stake_pct", "sum"))
            .reset_index().sort_values("stake_pct_total", ascending=False))


def registry(path: Path | None = None) -> tuple[dict, pd.DataFrame]:
    try:
        r = json.loads(Path(path or REGISTRY).read_text(encoding="utf-8"))
    except Exception:                                                 # noqa: BLE001
        return {}, pd.DataFrame(columns=REG_COLS)
    meta = {k: r.get(k) for k in ("registry_version", "generated_for", "policy_version", "selection_engine_version",
                                  "global", "production_state_counts", "n_entries")}
    d = pd.DataFrame(r.get("entries") or []).reindex(columns=REG_COLS)
    return meta, d


def protected(reg: pd.DataFrame) -> pd.DataFrame:
    if reg.empty:
        return reg
    m = reg["research_regime"].eq("PROTECTED") | reg["owner_locked"].fillna(False).astype(bool)
    return reg[m].reset_index(drop=True)


# ── threshold proposals (owner rule 2026-10-26: the monthly backtest PROPOSES, the owner approves) ──
PROPOSAL_LATEST = ROOT / "output" / "threshold_proposals" / "latest.json"
APPROVALS = ROOT / "config" / "threshold_approvals.json"
APPLIED = ROOT / "config" / "threshold_applied.json"


def threshold_proposal(latest: Path | None = None, approvals: Path | None = None,
                       applied: Path | None = None) -> dict:
    """The newest threshold proposal and where it stands: AWAITING_OWNER / APPROVED_NOT_APPLIED / APPLIED /
    NO_SERVING_CHANGE, or {} when the monthly job has not written one yet. Reads three small JSON files."""
    def _j(p):
        try:
            return json.loads(Path(p).read_text(encoding="utf-8"))
        except Exception:                                             # noqa: BLE001
            return {}
    lt = _j(latest or PROPOSAL_LATEST)
    if not lt.get("proposal_id"):
        return {}
    pid = lt["proposal_id"]
    appr = [a for a in (_j(approvals or APPROVALS).get("approvals") or []) if a.get("proposal_id") == pid]
    hist = [h for h in (_j(applied or APPLIED).get("history") or []) if h.get("proposal_id") == pid]
    if hist:
        state = "APPLIED"
    elif appr:
        state = "APPROVED_NOT_APPLIED"
    else:
        state = lt.get("status") or "AWAITING_OWNER"
    rows = pd.DataFrame([{
        "entry": c.get("entry_id"), "change": c.get("change"),
        f"{TIER_LABEL['SNIPER']} now": (c.get("served_now") or {}).get("sniper"),
        f"{TIER_LABEL['SNIPER']} if approved": (c.get("served_if_approved") or {}).get("sniper"),
        f"{TIER_LABEL['MARKSMAN']} now": (c.get("served_now") or {}).get("marksman"),
        f"{TIER_LABEL['MARKSMAN']} if approved": (c.get("served_if_approved") or {}).get("marksman"),
        "OOS n": c.get("bets_oos"), "OOS match-days": c.get("oos_matchdays"), "OOS ROI %": c.get("roi_oos"),
        "OOS ROI 95% CI": (str(c.get("oos_roi_ci95")) if c.get("oos_roi_ci95") else None)}
        for c in lt.get("serving_changes") or []])
    return {**lt, "state": state, "approved_by": (appr[0].get("approved_by") if appr else None),
            "applied_at": (hist[-1].get("applied_at") if hist else None), "rows": rows}


#: the monthly bar re-measure's own pointer (owner 2026-12-02: its own namespace, never the approved pointer)
MONTHLY_LATEST = ROOT / "output" / "threshold_proposals" / "bars_monthly" / "latest.json"


def monthly_bars_proposal(latest: Path | None = None, approvals: Path | None = None,
                          applied: Path | None = None) -> dict:
    """The newest monthly bar re-measure proposal (src/bars_opt/live.py), or {} before the first run. Rows show
    the ONE qualifying bar per cell (retired tier words are never shown) and `basis` says what it rests on."""
    tp = threshold_proposal(latest or MONTHLY_LATEST, approvals, applied)
    if not tp:
        return {}
    rows = pd.DataFrame([{
        "entry": c.get("entry_id"), "change": c.get("change"),
        "Qualifying bar now": (c.get("served_now") or {}).get("valuable"),
        "Qualifying bar if approved": (c.get("served_if_approved") or {}).get("valuable")}
        for c in tp.get("serving_changes") or []])
    return {**tp, "rows": rows, "basis_label": (tp.get("basis") or {}).get("label")}


def pending_proposals(proposal_dir: Path | None = None, approvals: Path | None = None,
                      applied: Path | None = None) -> list[dict]:
    """Every threshold proposal still waiting for the owner. Read from the main pointer
    output/threshold_proposals/latest.json AND each folder's <folder>/latest.json: a one-off study (e.g. the EFL
    re-measure, bars_efl_1202) writes its own folder and never moves the main pointer, so the main card alone would
    not show it. Pending = state AWAITING_OWNER (no approval and no applied history names it). Newest first; one row
    per proposal id; 'folder' is '' for the main pointer."""
    d = Path(proposal_dir) if proposal_dir is not None else PROPOSAL_LATEST.parent
    paths = [d / "latest.json"] + sorted(p for p in d.glob("*/latest.json") if p.parent.name != "candidates")
    out, seen = [], set()
    for p in paths:
        if not p.exists():
            continue
        tp = threshold_proposal(p, approvals, applied)
        if not tp or tp["state"] != "AWAITING_OWNER" or tp["proposal_id"] in seen:
            continue
        seen.add(tp["proposal_id"])
        out.append(tp | {"folder": "" if p.parent == d else p.parent.name})
    return sorted(out, key=lambda x: str(x.get("created_at") or ""), reverse=True)


def _pct(x) -> str:
    return "–" if x is None else f"{float(x) * 100:+.1f}"


def _ci(c) -> str:
    return "–" if not c or c[0] is None or c[1] is None else f"[{float(c[0]) * 100:+.1f}, {float(c[1]) * 100:+.1f}]"


def review_frame(tp: dict) -> pd.DataFrame:
    """A pending proposal's per-cell review (latest.json 'cell_review', written by a one-off study): action, bar,
    BACKTEST walk-forward / study n and ROI with 95% CI, LIVE Clean Record picks, verdict. Empty when the proposal
    carries no review. Bars are edge / EV rules; no price, odds or bookmaker field is read."""
    cols = ["League", "Cell", "Action", "Bar now", "Bar proposed", "WF n (backtest)", "WF ROI %", "WF ROI 95% CI",
            "Study n (backtest)", "Live settled", "Live won", "Live ROI %", "Live ROI 95% CI", "Verdict", "Entry"]

    def n(v):
        return "–" if v is None else str(v)
    rows = [{"League": r.get("league"), "Cell": r.get("cell"), "Action": r.get("action"),
             "Bar now": r.get("bar_served_text") or "–", "Bar proposed": r.get("bar_proposed_text") or "–",
             "WF n (backtest)": n(r.get("wf_bets")), "WF ROI %": _pct(r.get("wf_roi")),
             "WF ROI 95% CI": _ci(r.get("wf_ci95")), "Study n (backtest)": n(r.get("study_bets")),
             "Live settled": n(r.get("live_settled")), "Live won": n(r.get("live_won")),
             "Live ROI %": _pct(r.get("live_roi")), "Live ROI 95% CI": _ci(r.get("live_ci95")),
             "Verdict": r.get("verdict") or "–", "Entry": r.get("entry_id") or "–"}
            for r in (tp.get("cell_review") or [])]
    return pd.DataFrame(rows, columns=cols)


def pending_frame(pending: list[dict]) -> pd.DataFrame:
    """One row per pending proposal: id, folder, created, state, entries, cells that change, where to read it."""
    cols = ["Proposal", "Folder", "Created", "State", "Entries", "Cells that change", "Read"]
    rows = [{"Proposal": t.get("proposal_id"), "Folder": t.get("folder") or "(main)",
             "Created": str(t.get("created_at") or "–")[:16].replace("T", " "), "State": t.get("state"),
             "Entries": "–" if t.get("n_entries") is None else str(t["n_entries"]),
             "Cells that change": str(t["n_cell_changes"]) if t.get("n_cell_changes") is not None else
             ("–" if t.get("n_serving_changes") is None else str(t["n_serving_changes"])),
             "Read": t.get("summary_md") or "–"} for t in pending]
    return pd.DataFrame(rows, columns=cols)
