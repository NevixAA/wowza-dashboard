"""Bars & rules page - "Ledger promotion" tab (owner rule 2026-12-04). VIEWER ONLY.

Reads output/ledger_promotion/latest.json, written weekly by scripts/ledger_promotion_report.py (src/ledger_promotion.py).
The report holds aggregates only (counts, hit rates, ROI %, CLV %); no price, odds or bookmaker value. Candidates are
PROPOSALS: nothing here joins TOP-3, gets a bar or a stake. A missing figure is shown as '–', never 0.
Column names avoid the price words the page test forbids: "3+ source cov %" = share of the cell's settled rows with a
valid captured price (tip_truth: 3+ books for team markets); "No capture" = NO_PRICE rows (no captured price).
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
LATEST = ROOT / "output" / "ledger_promotion" / "latest.json"
STATUSES = ("CANDIDATE", "NEAR", "NOT_YET", "NO_PRICE")
COLUMNS = ["Status", "League", "Model", "Market", "Line", "Side", "Settled", "Hit %", "Expected %", "Bar basis", "Bar",
           "Bets at bar", "ROI %", "CLV %", "CLV n", "3+ source cov %", "No capture", "Rejected (tip_truth)",
           "Failing"]


def load_latest(path: Path | None = None) -> dict | None:
    """The latest report, or None when absent / unreadable (the page then says so)."""
    p = Path(path or LATEST)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def tiles(rep: dict) -> list[dict]:
    sc, rw = rep["status_counts"], rep["rows"]
    helps = {"CANDIDATE": "All five criteria hold. A proposal for the owner; nothing is tipped or staked.",
             "NEAR": "At least 2 of criteria 1-4, 75+ settled live predictions, and a value check holds: "
                     "criterion 2 (ROI at the bar) or 3 (CLV measured >= 0). Volume + calibration alone is not near.",
             "NOT_YET": "The failing criteria are named per cell.",
             "NO_PRICE": "Not one settled live row of the cell has a captured price: ROI and CLV cannot be judged."}
    out = [{"label": k.replace("_", " "), "value": str(sc[k]), "help": helps[k]} for k in STATUSES]
    out.append({"label": "Settled live rows", "value": f"{rw['settled_live']:,}",
                "help": f"{rw['priced_valid']:,} with a valid captured price; {rw['no_price']:,} NO_PRICE; "
                        f"{rw['price_rejected']:,} captured but rejected by tip_truth."})
    return out


def _txt(x) -> str:
    return "–" if x is None else str(x)


def cells_frame(rep: dict | None, statuses: tuple = STATUSES) -> pd.DataFrame:
    """Display rows (text; '–' = missing)."""
    if not rep or not rep.get("cells"):
        return pd.DataFrame(columns=COLUMNS)
    rows = []
    for c in rep["cells"]:
        if c["status"] not in statuses:
            continue
        rows.append([c["status"], c["league"], c["model_id"], c["market"], str(c["line"]), c["selection"],
                     c["n_settled"], _txt(c["hit_rate_pct"]), _txt(c["expected_pct"]), c["bar_basis"],
                     _txt(c["bar"].get("bar")), c["bar_bets"], _txt(c["roi_pct"]), _txt(c["clv_mean_pct"]),
                     c["clv_n"], _txt(c["books_coverage_pct"]), c["no_price"], int(sum(c["price_rejected"].values())),
                     ", ".join(c["failing"]) if c["failing"] else "all met"])
    return pd.DataFrame(rows, columns=COLUMNS)
