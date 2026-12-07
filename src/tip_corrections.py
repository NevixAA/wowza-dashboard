"""VOID_* tip-truth corrections - the ONE place every TOP-3 / props TOP-3 grader reads them (owner 2026-12-05).

output/corrections/tip_truth_corrections.csv sits BESIDE the frozen ledgers (src/tip_truth.CORRECTIONS). A row whose
`action` starts with VOID_ (VOID_DUPLICATE, VOID_RESCHEDULED, any later VOID_*) for a pick of ledger `top3`
(output/top3_league_ledger.csv) or `props_top3` (output/props_top3_ledger.csv) decides that pick's grade: VOID - no
win, no loss, flat P/L 0 - whatever the match did. The owner's rule: corrections sit beside the originals and decide
the grading; nothing is deleted.

  * The ledger row is never deleted and its frozen columns never change. A pick still pending is settled VOID by its
    settler (src/top3_league.settle_picks, src/props_top3.settle_picks, `voided=`). A pick already graded keeps its
    graded columns in the ledger file as written (the original); every reader applies the correction at read time
    with apply_voids() (never written back), so all pages, reports and messages agree.
  * apply_voids() adds two columns: `correction` (the VOID_* action, '' elsewhere) and `graded_result` (the result
    the ledger file holds, kept beside the corrected one).
  * FLAGGED_* and KEEP_* rows are not VOID rows: a FLAGGED_* pick keeps its graded record as written; KEEP_*_CORRECTED
    is src/top3_league.corrected_fixtures. A missing corrections file voids nothing (no default verdict).
"""
from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

VOID_PREFIX = "VOID_"
LEDGERS = ("top3", "props_top3")
#: under the output directory (src/tip_truth.CORRECTIONS is the same file from the repo root)
FILE = Path("corrections") / "tip_truth_corrections.csv"
VOID = "VOID"


def _out_dir(out_dir=None) -> Path:
    if out_dir is not None:
        return Path(out_dir)
    import config
    return Path(config.OUTPUT_DIR)


def read(out_dir=None) -> pd.DataFrame | None:
    """The corrections file of `out_dir` (default config.OUTPUT_DIR), or None when absent / unreadable."""
    p = _out_dir(out_dir) / FILE
    if not p.exists() or p.stat().st_size == 0:
        return None
    try:
        return pd.read_csv(p, dtype=str, keep_default_na=False)
    except Exception as e:                                              # noqa: BLE001 - logged, nothing voided
        log.warning(f"[tip_corrections] {p} unreadable ({type(e).__name__}: {e}) - no VOID correction applied")
        return None


def void_actions(corr: pd.DataFrame | None, ledger: str) -> dict:
    """{pick_id: VOID_* action} of `ledger` ('top3' / 'props_top3'); two VOID rows of one pick are joined with '+'."""
    if ledger not in LEDGERS:
        raise ValueError(f"unknown ledger {ledger!r} (expected one of {LEDGERS})")
    if corr is None or not len(corr) or not {"pick_id", "ledger", "action"} <= set(corr.columns):
        return {}
    act = corr["action"].astype(str).str.strip()
    c = corr[(corr["ledger"].astype(str).str.strip() == ledger) & act.str.startswith(VOID_PREFIX)]
    out: dict = {}
    for pid, a in zip(c["pick_id"].astype(str).str.strip(), c["action"].astype(str).str.strip()):
        if pid:
            out[pid] = "+".join(sorted(set(out[pid].split("+")) | {a})) if pid in out else a
    return out


def voids(ledger: str, out_dir=None) -> dict:
    return void_actions(read(out_dir), ledger)


def _blank(col: pd.Series):
    return float("nan") if pd.api.types.is_numeric_dtype(col) else ""


def _zero(col: pd.Series):
    return 0.0 if pd.api.types.is_numeric_dtype(col) else "0.0"


def apply_voids(df: pd.DataFrame | None, ledger: str, out_dir=None, actions: dict | None = None) -> pd.DataFrame | None:
    """A copy of ledger frame `df` with its VOID_* corrections applied (never written back): result VOID, won blank,
    flat_pnl 0, settle_status SETTLED, `correction` = the action; `graded_result` keeps the file's own result.
    `actions` ({pick_id: action}) skips the file read (tests); else read from `out_dir`/corrections."""
    if df is None or "pick_id" not in getattr(df, "columns", ()):
        return df
    acts = actions if actions is not None else voids(ledger, out_dir)
    d = df.copy()
    res = d["result"] if "result" in d.columns else pd.Series("", index=d.index)
    d["graded_result"] = res.where(res.notna(), "").astype(str).replace("nan", "")
    d["correction"] = ""
    if not acts or d.empty:
        return d
    hit = d["pick_id"].astype(str).str.strip().isin(set(acts))
    if not hit.any():
        return d
    d.loc[hit, "correction"] = d.loc[hit, "pick_id"].astype(str).str.strip().map(acts)
    for col, val in (("result", lambda s: VOID), ("won", _blank), ("flat_pnl", _zero),
                     ("settle_status", lambda s: "SETTLED")):
        if col not in d.columns:
            continue
        v = val(d[col])
        if isinstance(v, str) and pd.api.types.is_numeric_dtype(d[col]):
            d[col] = d[col].astype(object)
        d.loc[hit, col] = v
    return d


def counted(df: pd.DataFrame | None) -> pd.Series:
    """THE settled-bet mask of a TOP-3 / props TOP-3 ledger frame (owner 2026-12-05 "leave voids out"): settle_status
    SETTLED and a result that is not VOID. A VOID pick stays a row (P/L 0) but is never a settled bet: it is left out
    of every settled count, hit rate and ROI denominator. Apply apply_voids() first so VOID_* corrections count."""
    if df is None or not len(df):
        return pd.Series(False, index=df.index if df is not None else pd.RangeIndex(0), dtype=bool)
    st = df.get("settle_status", pd.Series("", index=df.index)).astype(str).str.strip().str.upper().eq("SETTLED")
    res = df.get("result", pd.Series("", index=df.index)).fillna("").astype(str).str.strip().str.upper()
    return st & res.ne(VOID)


def is_void(df: pd.DataFrame | None) -> pd.Series:
    """Rows graded VOID (after apply_voids): shown with P/L 0, counted apart, never a settled bet."""
    if df is None or not len(df):
        return pd.Series(False, index=df.index if df is not None else pd.RangeIndex(0), dtype=bool)
    return df.get("result", pd.Series("", index=df.index)).fillna("").astype(str).str.strip().str.upper().eq(VOID)


# ── team tips: bets_ledger.csv / side_bets_ledger.csv (owner 2026-12-05 "yes, leave voids out there too") ────────
def team_void(df: pd.DataFrame | None, result: str = "result", pnl: str = "pnl") -> pd.Series:
    """Team-tip rows graded VOID. The team settlers write result VOID with P/L 0, and no other result carries a
    P/L of exactly 0 (O/U 2.5, BTTS, O/U 1.5, O/U 3.5 have no push line), so either mark is the same fact: a frame
    that carries only one of the two columns is still read right."""
    if df is None or not len(df):
        return pd.Series(False, index=df.index if df is not None else pd.RangeIndex(0), dtype=bool)
    v = pd.Series(False, index=df.index)
    if result in df.columns:
        v |= df[result].fillna("").astype(str).str.strip().str.upper().eq(VOID)
    if pnl in df.columns:
        v |= pd.to_numeric(df[pnl], errors="coerce").eq(0)
    return v


def team_counted(df: pd.DataFrame | None, result: str = "result", pnl: str = "pnl") -> pd.Series:
    """THE settled-bet mask of a team-tip frame: a recorded P/L and not VOID. A VOID tip stays a row (P/L 0, shown
    on results lists) but is never a settled bet: out of every settled count, hit-rate and ROI denominator."""
    if df is None or not len(df):
        return pd.Series(False, index=df.index if df is not None else pd.RangeIndex(0), dtype=bool)
    if pnl not in df.columns:
        raise KeyError(f"team_counted: no P/L column {pnl!r}")
    return pd.to_numeric(df[pnl], errors="coerce").notna() & ~team_void(df, result, pnl)


def changes(df: pd.DataFrame | None, ledger: str, out_dir=None, actions: dict | None = None) -> pd.DataFrame:
    """The picks whose result the VOID corrections change: pick_id, league_week_id, action, old result, new result.
    No P/L and no price column (a winning flat P/L is the price minus 1)."""
    cols = ["ledger", "pick_id", "league_week_id", "correction", "old_result", "new_result"]
    d = apply_voids(df, ledger, out_dir, actions)
    if d is None or "correction" not in getattr(d, "columns", ()) or not (d["correction"] != "").any():
        return pd.DataFrame(columns=cols)
    h = d[d["correction"] != ""]
    out = pd.DataFrame({"ledger": ledger, "pick_id": h["pick_id"].astype(str),
                        "league_week_id": h.get("league_week_id", pd.Series("", index=h.index)),
                        "correction": h["correction"], "old_result": h["graded_result"].replace("", "(pending)"),
                        "new_result": h["result"]})
    return out[out["old_result"] != out["new_result"]].reindex(columns=cols)


def _cli(argv: list[str]) -> int:
    """python -m src.tip_corrections [OUT_DIR]   dry-run: every pick whose result the VOID corrections change."""
    from src.research import league_weekly as LW
    od = _out_dir(argv[0] if argv else None)
    frames = [changes(LW._read(od / name), lg, od)
              for lg, name in (("top3", "top3_league_ledger.csv"), ("props_top3", "props_top3_ledger.csv"))]
    ch = pd.concat(frames, ignore_index=True)
    print(ch.to_string(index=False) if len(ch) else "no result changes")
    print({lg: int((ch["ledger"] == lg).sum()) for lg in LEDGERS})
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_cli(sys.argv[1:]))
