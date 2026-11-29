"""ONE 48-hour reschedule-void rule for every v9 settler (owner rule 2026-11-02; gap found 2026-11-29).

    from src import reschedule_void as RV
    ko = RV.ActualKickoffs()                    # API-Football fixture id -> the provider's ACTUAL kickoff
    why = RV.void_reason(snapshot_kickoff, ko.get(fixture_id), now)   # '' = not moved, else the VOID note

OWNER RULE. A match that is not played within 48 h of the kickoff a tip / prediction was made for is VOID for
it, and the correction goes BESIDE the original. The rule is the side-models ledger's
(src/side_models/ledger.py, RESCHEDULE_VOID_H): the snapshot's kickoff is compared with the API-Football
fixture's actual kickoff, never with the writer's own later snapshots (that gap settled the Nantes v Grenoble
props of 2026-11-20, played 2026-11-23: no later props snapshot existed).

ACTUAL KICKOFF (API-Football only; the fixture id survives a reschedule, the provider moves the fixture):
    finished, with the kickoff time   output/af_results_recent.parquet, output/af_team_cards_std.parquet
    finished, date only               output/strength/competition_fixtures.parquet, output/af_history.parquet
    not played yet (NS / TBD)         output/collect/upcoming_fixtures.parquet (the latest fetch)
A finished answer wins over an NS listing. Finished sources that disagree on the DATE by more than one day are a
conflict: no actual kickoff (missing stays missing), the row keeps its old verdict.

MOVED. With both kickoff times: |actual - snapshot| > 48 h. When either side is a date only (the legacy ledgers
carry a match_date): |actual date - snapshot date| > 48 h (exactly the side-models comparison). Brought forward
counts as moved too. An NS fixture moved more than 48 h is VOID only once the 48 h after the
snapshot kickoff have passed (the match was then certainly not played inside the window).
Pure readers; nothing here writes a ledger.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RESCHEDULE_VOID_H = 48
FINISHED = ("FT", "AET", "PEN")

AF_RESULTS = ROOT / "output" / "af_results_recent.parquet"
AF_STD_CARDS = ROOT / "output" / "af_team_cards_std.parquet"
COMPETITION_FIXTURES = ROOT / "output" / "strength" / "competition_fixtures.parquet"
AF_HISTORY = ROOT / "output" / "af_history.parquet"
UPCOMING = ROOT / "output" / "collect" / "upcoming_fixtures.parquet"


@dataclass(frozen=True)
class Kickoff:
    ts: pd.Timestamp          # UTC; midnight when `timed` is False
    timed: bool               # True = the provider's kickoff time, False = the match date only
    played: bool              # True = finished (FT/AET/PEN), False = still listed NS/TBD
    source: str


def _utc(v) -> pd.Timestamp | None:
    t = pd.to_datetime(v, errors="coerce", utc=True)
    return None if pd.isna(t) else t


def _has_time(v) -> bool:
    """False for a bare date ('2026-11-08' - the legacy ledgers' match_date), True for a kickoff timestamp."""
    return not (isinstance(v, str) and len(v.strip()) <= 10)


def hours_moved(snapshot_ko, actual: Kickoff | None) -> float | None:
    """Absolute hours between the snapshot's kickoff and the actual one. Date-level (both sides at midnight)
    when either side is only a date - exactly the side-models comparison."""
    snap = _utc(snapshot_ko)
    if snap is None or actual is None:
        return None
    timed = actual.timed and _has_time(snapshot_ko)
    a = actual.ts if timed else actual.ts.normalize()
    s = snap if timed else snap.normalize()
    return abs((a - s).total_seconds()) / 3600.0


def void_reason(snapshot_ko, actual: Kickoff | None, now=None) -> str:
    """'' when the fixture is not moved beyond 48 h (or nothing is known), else the VOID note."""
    h = hours_moved(snapshot_ko, actual)
    if h is None or h <= RESCHEDULE_VOID_H:
        return ""
    snap = _utc(snapshot_ko)
    stamp = "%Y-%m-%dT%H:%MZ" if _has_time(snapshot_ko) else "%Y-%m-%d"
    if not actual.played:
        now_ts = _utc(now) if now is not None else pd.Timestamp.now(tz="UTC")
        if now_ts is None or now_ts <= snap + pd.Timedelta(hours=RESCHEDULE_VOID_H):
            return ""
    when = actual.ts.strftime("%Y-%m-%dT%H:%MZ") if actual.timed else actual.ts.strftime("%Y-%m-%d")
    verb = "played" if actual.played else "rescheduled to"
    return (f"RESCHEDULED (snapshot kickoff {snap.strftime(stamp)} -> {verb} {when}, "
            f">{RESCHEDULE_VOID_H}h; {actual.source})")


def _int_ids(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").astype("Int64")


class ActualKickoffs:
    """API-Football fixture id -> Kickoff (see module doc). `conflicts` holds ids left without an answer."""

    def __init__(self, *, results=AF_RESULTS, std_cards=AF_STD_CARDS, competition=COMPETITION_FIXTURES,
                 af_history=AF_HISTORY, upcoming=UPCOMING):
        finished: dict = {}
        self.conflicts: set = set()

        def add(fid, ts, timed, src):
            if fid in self.conflicts:
                return
            old = finished.get(fid)
            if old is None:
                finished[fid] = Kickoff(ts, timed, True, src)
                return
            if abs((old.ts.normalize() - ts.normalize()).days) > 1:
                self.conflicts.add(fid)
                finished.pop(fid, None)
            elif timed and not old.timed:
                finished[fid] = Kickoff(ts, True, True, src)

        for path, col, timed, src in ((results, "kickoff_utc", True, "api-football results"),
                                      (std_cards, "kickoff_utc", True, "api-football std cards")):
            if Path(path).exists():
                d = pd.read_parquet(path, columns=["fixture_id", col, "status"])
                d = d[d["status"].isin(FINISHED)]
                for f, k in zip(_int_ids(d["fixture_id"]), d[col]):
                    t = _utc(k)
                    if pd.notna(f) and t is not None:
                        add(int(f), t, timed, src)
        if Path(competition).exists():
            d = pd.read_parquet(competition, columns=["fixture_id", "date", "status"])
            d = d[d["status"].isin(FINISHED)]
            for f, k in zip(_int_ids(d["fixture_id"]), d["date"]):
                t = _utc(k)
                if pd.notna(f) and t is not None:
                    add(int(f), t.normalize(), False, "api-football competition fixtures")
        if Path(af_history).exists():
            from src.af_history_corrections import apply_af_history_corrections
            d = apply_af_history_corrections(pd.read_parquet(af_history), tag="reschedule_void.af_history")
            for f, k in zip(_int_ids(d["fixture_id"]), d["date"]):
                t = _utc(k)
                if pd.notna(f) and t is not None:
                    add(int(f), t.normalize(), False, "api-football history")
        self._ko = dict(finished)
        if Path(upcoming).exists():
            u = pd.read_parquet(upcoming, columns=["fixture_id", "kickoff", "status", "fetched_at"])
            u = u.sort_values("fetched_at").drop_duplicates("fixture_id", keep="last")
            for f, k in zip(_int_ids(u["fixture_id"]), u["kickoff"]):
                t = _utc(k)
                if pd.notna(f) and t is not None and int(f) not in self._ko and int(f) not in self.conflicts:
                    self._ko[int(f)] = Kickoff(t, True, False, "api-football upcoming fixtures (NS)")

    def get(self, fixture_id) -> Kickoff | None:
        try:
            return self._ko.get(int(float(str(fixture_id).strip())))
        except (TypeError, ValueError):
            return None

    def __len__(self) -> int:
        return len(self._ko)
