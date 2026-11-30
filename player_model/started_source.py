"""Where a player_history row's `started` comes from (owner data-truth rule, 2026-11-30).

ONE READING, IN THIS ORDER
  1. LINEUPS. The provider's /fixtures/lineups answer, stored by scripts/collect_lineups.py in
     output/collect/lineups/players_<league>_<season>.parquet: role 'start' (startXI) -> 1,
     role 'sub' (substitutes) -> 0. This is the definition of a starter.
  2. THE /fixtures/players SUBSTITUTE FLAG, ONLY WHEN THE TEAM'S FLAGS ARE TRUSTWORTHY: exactly 11
     of the team's players flagged substitute=false and at least one flagged true. A team block
     where nobody is flagged a substitute is not an answer about who started.
  3. Otherwise None (missing). Never a guess from minutes.

WHY (found 2026-11-30). From 2026-08 API-Football began answering /fixtures/players with
substitute=false for EVERY player of a team in a growing share of fixtures (cache 2026-11-30: 2,374
of 4,826 team blocks, 82% of the November fixtures, still so on a live re-fetch). The collect read
`started = not substitute`, so every substitute of those fixtures was stored as a starter: 100% of
the Premier League 1-59 minute appearances of 2026-11 were marked started. The stored lineups agree
with the stored `started` on 100% of the rows matched through 2026-05, so they are the reference.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
LINEUPS_DIR = ROOT / "output" / "collect" / "lineups"
#: round-7 single-file layout (scripts/collect_lineups.LEGACY): read if present, never written
LEGACY_PLAYERS = ROOT / "output" / "collect" / "lineups_players.parquet"
STARTERS_PER_TEAM = 11

ROLE_START = {"start": 1, "sub": 0}


def substitute_flag_trusted(players: Iterable[dict]) -> bool:
    """True when this team block's /fixtures/players substitute flags say who started: exactly
    STARTERS_PER_TEAM players flagged false and at least one flagged true."""
    n_false = n_true = 0
    for e in players or []:
        st = (e or {}).get("statistics") or [{}]
        g = ((st[0] if st else {}) or {}).get("games") or {}
        s = g.get("substitute")
        if s is True:
            n_true += 1
        elif s is False:
            n_false += 1
    return n_false == STARTERS_PER_TEAM and n_true >= 1


def started_from(lineup_role: Optional[int], substitute, flag_trusted: bool) -> Optional[int]:
    """The rule above for one player: lineup role, else the trusted flag, else None."""
    if lineup_role is not None and not (isinstance(lineup_role, float) and np.isnan(lineup_role)):
        return int(lineup_role)
    if flag_trusted and substitute is not None:
        return int(not bool(substitute))
    return None


def read_lineup_roles(root: Path | None = None, legacy: Path | None = None) -> pd.DataFrame:
    """(fixture_id, player_id, lineup_started) for every stored lineup player with a provider id.
    A (fixture, player) listed with two different roles is dropped (no answer), never resolved."""
    root = Path(root) if root is not None else LINEUPS_DIR
    legacy = Path(legacy) if legacy is not None else LEGACY_PLAYERS
    cols = ["fixture_id", "player_id", "role"]
    paths = ([legacy] if legacy.exists() else []) + (sorted(root.glob("players_*.parquet"))
                                                     if root.exists() else [])
    parts = [pd.read_parquet(p, columns=cols) for p in paths]
    if not parts:
        return pd.DataFrame({"fixture_id": pd.Series(dtype="int64"),
                             "player_id": pd.Series(dtype="int64"),
                             "lineup_started": pd.Series(dtype="int8")})
    d = pd.concat(parts, ignore_index=True)
    d["lineup_started"] = d["role"].map(ROLE_START)
    d["fixture_id"] = pd.to_numeric(d["fixture_id"], errors="coerce")
    d["player_id"] = pd.to_numeric(d["player_id"], errors="coerce")
    d = d.dropna(subset=["fixture_id", "player_id", "lineup_started"])
    d = d[d["player_id"] > 0]
    d = d.drop_duplicates(["fixture_id", "player_id", "lineup_started"])
    conflict = d.duplicated(["fixture_id", "player_id"], keep=False)
    d = d[~conflict]
    return pd.DataFrame({"fixture_id": d["fixture_id"].astype("int64").to_numpy(),
                         "player_id": d["player_id"].astype("int64").to_numpy(),
                         "lineup_started": d["lineup_started"].astype("int8").to_numpy()})


class LineupStore:
    """Lookup of the stored lineup role per (fixture_id, player_id), read once per process."""

    def __init__(self, roles: pd.DataFrame | None = None):
        self._roles = roles
        self._fid = self._pid = self._val = None

    def _load(self) -> None:
        if self._fid is not None:
            return
        r = self._roles if self._roles is not None else read_lineup_roles()
        r = r.sort_values(["fixture_id", "player_id"], kind="mergesort")
        self._fid = r["fixture_id"].to_numpy(dtype="int64")
        self._pid = r["player_id"].to_numpy(dtype="int64")
        self._val = r["lineup_started"].to_numpy(dtype="int64")

    def roles(self, fixture_id) -> dict[int, int]:
        """{player_id: 1 started | 0 substitute} of one fixture ({} = no stored lineup)."""
        self._load()
        try:
            f = int(fixture_id)
        except (TypeError, ValueError):
            return {}
        lo, hi = np.searchsorted(self._fid, f, "left"), np.searchsorted(self._fid, f, "right")
        return dict(zip(self._pid[lo:hi].tolist(), self._val[lo:hi].tolist()))


_STORE: LineupStore | None = None


def store() -> LineupStore:
    """The process-wide store of the committed lineups (tests may replace it with set_store)."""
    global _STORE
    if _STORE is None:
        _STORE = LineupStore()
    return _STORE


def set_store(s: LineupStore | None) -> None:
    global _STORE
    _STORE = s


def fixture_lineup_roles(fixture_id) -> dict[int, int]:
    """Stored lineup roles of one fixture; {} when the store cannot be read (no lineup answer)."""
    try:
        return store().roles(fixture_id)
    except Exception as e:                     # a missing / unreadable store is "no lineup", loudly
        print(f"[started] lineups store unreadable ({e}) - started from trusted flags only")
        set_store(LineupStore(read_lineup_roles(root=Path("/nonexistent"),
                                                legacy=Path("/nonexistent"))))
        return {}


# ── One-off restatement of the stored `started` (owner rules: corrections beside originals, nothing
# deleted, missing stays missing) ─────────────────────────────────────────────────────────────────

RESTATE_KEY = ["fixture_id", "player_id"]
REASON_LINEUP = "lineup_differs"          # stored value != the stored lineup role: lineup value
REASON_FILL = "lineup_fills_empty"        # stored empty, lineup role known: lineup value
REASON_UNPROVEN = "no_lineup_unproven_block"   # no lineup role, the team's stored flags unproven: missing


def block_flags_proven(h: pd.DataFrame) -> pd.Series:
    """Per row: True when its (fixture_id, team) block of STORED rows looks like a trustworthy
    substitute-flag answer - at least one row stored started=0 and at most 11 stored started=1.
    A block where every stored player is a starter is the 2026-08+ provider signature (or cannot be
    told from it), so its rows without a lineup role are not proven."""
    s = pd.to_numeric(h["started"], errors="coerce")
    blk = [h["fixture_id"], h["team"].astype(str)]
    n1 = s.eq(1).groupby(blk).transform("sum")
    n0 = s.eq(0).groupby(blk).transform("sum")
    return (n0 >= 1) & (n1 <= STARTERS_PER_TEAM)


def restate_started(h: pd.DataFrame, roles: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(history with `started` restated, sidecar of every changed cell, counts). Pure.

      * lineup role known  -> started = the role (a differing stored value replaced, an empty one
                              filled; both recorded with the old value);
      * no lineup role, block proven (block_flags_proven) -> stored value kept;
      * no lineup role, block not proven -> stored value set MISSING, old value recorded.
    No other column and no row is touched."""
    out = h.copy()
    k = h[RESTATE_KEY].apply(pd.to_numeric, errors="coerce")
    r = roles.drop_duplicates(RESTATE_KEY)
    lu = k.merge(r, on=RESTATE_KEY, how="left")["lineup_started"].to_numpy(dtype="float64")
    old = pd.to_numeric(h["started"], errors="coerce").to_numpy(dtype="float64")
    has_lu = ~np.isnan(lu)
    stored = ~np.isnan(old)
    proven = block_flags_proven(h).to_numpy()
    replace = has_lu & stored & (lu != old)
    fill = has_lu & ~stored
    blank = ~has_lu & stored & ~proven
    new = old.copy()
    new[replace | fill] = lu[replace | fill]
    new[blank] = np.nan
    out["started"] = _like(new, h["started"])
    changed = replace | fill | blank
    reason = np.where(replace, REASON_LINEUP, np.where(fill, REASON_FILL, REASON_UNPROVEN))
    cols = [c for c in ("fixture_id", "player_id", "date", "league", "team", "minutes") if c in h.columns]
    side = h.loc[changed, cols].copy().reset_index(drop=True)
    side["date"] = side["date"].astype(str).str[:10] if "date" in side else None
    side["column"] = "started"
    side["old_value"] = old[changed]
    side["new_value"] = new[changed]
    side["reason"] = reason[changed]
    counts = {"rows": int(len(h)), "lineup_role_known": int(has_lu.sum()),
              "stored_equal_lineup_kept": int((has_lu & stored & (lu == old)).sum()),
              "replaced_from_lineup": int(replace.sum()),
              "replaced_1_to_0": int((replace & (old == 1)).sum()),
              "replaced_0_to_1": int((replace & (old == 0)).sum()),
              "filled_from_lineup": int(fill.sum()),
              "no_lineup_proven_kept": int((~has_lu & stored & proven).sum()),
              "no_lineup_unproven_to_missing": int(blank.sum()),
              "missing_stays_missing": int((~has_lu & ~stored).sum()),
              "after_non_null": int((~np.isnan(new)).sum())}
    return out, side, counts


def _like(values: np.ndarray, like: pd.Series) -> pd.Series:
    """`values` (float, NaN = missing) in a dtype that holds a missing value next to 0 / 1."""
    if like.dtype.kind == "f":
        return pd.Series(values, index=like.index).astype(like.dtype)
    return pd.Series(values, index=like.index).astype("float64")
