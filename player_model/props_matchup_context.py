"""Props matchup context: the serve-time matchup values of every props player-fixture, persisted.
================================================================================================

    python -m player_model.props_matchup_context validate     # exit 1 on any violation of pmc/1.0
    python -m player_model.props_matchup_context summary      # coverage per league (counts only)

OWNER (2026-12-15 / 12-17, "matchup notes, stage 2"): "if an attacker plays against a defender he has an
advantage on, note it". Stage 2 = persist the matchup values the props models already compute at serve time,
send them to the app feed, show them as notes labelled "context, not proven".

WHAT THE VALUES ARE. The props serving rows (predict.run_player_predictions -> build_upcoming_features, the
TRAINING code on history + the upcoming rows) carry, per player x fixture:
  * the OPPONENT's pre-match rolling team quantities (feature_engineering._TEAM_ROLL, side "opp"): mean of
    its last ROLLING_N fixtures that measure the quantity (min MIN_OPP_MATCHES / MIN_GK_MATCHES), e.g. its
    defenders' duel win share (opp_def_aerial_win_rate = duels won / duels of its D players: ALL duels, the
    name says "aerial" but the provider count is every duel), the mean height of the defenders it fielded,
    goals / shots on target conceded to forwards and to midfielders, its keeper's save share;
  * the league's own averages of the same quantities on earlier dates (lg_*);
  * the player's own inputs (height, duel win share over his last ROLLING_N matches);
  * the hand composites the models read (aerial_matchup_score, height_diff_vs_opp_def, ...).
They are OPPONENT-TEAM AGGREGATES. No value here names a defender: a named attacker-vs-defender view needs
lineups and is a separate owner decision.

CONTEXT ONLY. No lift evidence exists for any of them as a stand-alone signal. Nothing reads this file for a
probability, tier, gate, stake, bar, pick or alert. The recorder copies values out of the serving frame and
never writes into it; it never raises into predict (tests/test_props_matchup_context.py runs the predict
loop with and without it and compares every tip).

LAYOUT  output/props_matchup/<kickoff YYYY-MM>/<kickoff YYYY-MM-DD>.csv   (UTC kickoff day; ~1-2 MB a day)
KEY     (fixture_id, player_id, snapshot), first write wins, append-only
SNAPSHOTS  the prediction ledger's (src/prediction_ledger.SNAPSHOTS): first_sight, and final (first run inside
        the last 120 min before kickoff). Same run, same windows as the props ledger rows of the fixture.
MISSING STAYS MISSING: a value the serving frame does not hold is written empty, never filled.
Switch: PROPS_MATCHUP_CONTEXT=off disables the recorder (default on).
"""
from __future__ import annotations

import csv
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA_VERSION = "pmc/1.0"
DIR = ROOT / "output" / "props_matchup"
SWITCH_ENV = "PROPS_MATCHUP_CONTEXT"

IDENT = ["schema_version", "fixture_id", "league", "kickoff_utc", "home_team", "away_team", "player_id",
         "player_name", "team", "is_home", "position", "position_source", "snapshot", "computed_at",
         "minutes_to_kickoff", "rolling_n", "git_sha", "run_id"]
#: the opponent's rolling team quantities (feature_engineering.roll_features("opp"); a test pins the set)
OPP = ["opp_goals_conceded_pg", "opp_sot_conceded_pg", "opp_def_aerial_win_rate", "opp_def_fouls_pg",
       "opp_def_cards_pg", "opp_def_player_rating_pg", "opp_top_def_rating", "opp_def_mean_height",
       "opp_gk_save_rate", "opp_gk_saves_pg", "opp_goals_conceded_vs_fwd_pg", "opp_sot_conceded_vs_fwd_pg",
       "opp_goals_conceded_vs_mid_pg", "opp_sot_conceded_vs_mid_pg", "opp_mid_fouls_pg", "opp_mid_cards_pg",
       "opp_corners_conceded_pg"]
#: the league's own averages on earlier dates (feature_engineering._LEAGUE_NORMS)
LEAGUE = ["lg_goals_per_team", "lg_corners_per_team", "lg_def_rating", "lg_def_rating_top", "lg_def_aerial"]
#: the player's own inputs the notes compare with the opponent
PLAYER = ["height_cm", "aerial_won_rate"]
#: the player x opponent composites the serving frame carries (feature_engineering._add_composites)
COMPOSITE = ["aerial_matchup_score", "foul_draw_matchup_score", "opp_def_aggression", "height_diff_vs_opp_def",
             "height_advantage_score", "forward_matchup_score", "mid_threat_vs_defense",
             "box_threat_vs_leaky_defense", "efficiency_vs_leaky_keeper", "kp_vs_aggressive_defense",
             "team_momentum_forward_matchup", "dribbler_vs_defensive_line", "att_vs_gk_threat", "clinical_vs_gk",
             "opp_strength_index", "opp_def_player_quality", "tackle_dribble_clash", "corner_matchup_index"]
VALUES = OPP + LEAGUE + PLAYER + COMPOSITE
COLUMNS = IDENT + VALUES
KEY = ["fixture_id", "player_id", "snapshot"]
#: shares: a measured value outside [0, 1] is a source fault (validate)
RATE_COLS = ("opp_def_aerial_win_rate", "opp_gk_save_rate", "lg_def_aerial", "aerial_won_rate")


def enabled() -> bool:
    return os.getenv(SWITCH_ENV, "").strip().lower() not in ("0", "off", "false", "no")


def _num(v) -> str:
    """A finite number as text (6 significant digits), else '' (missing stays missing)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(f):
        return ""
    return format(f, ".6g")


def _id(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    return str(int(f)) if math.isfinite(f) and f > 0 and f == int(f) else ""


def _text(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    s = str(v).strip()
    return "" if s.lower() in ("nan", "none") else s


def partition(root: Path, kickoff: pd.Timestamp) -> Path:
    return Path(root) / f"{kickoff:%Y-%m}" / f"{kickoff:%Y-%m-%d}.csv"


def files(root: Path | None = None) -> list:
    root = Path(root or DIR)
    return sorted(root.glob("*/*.csv")) if root.exists() else []


class Recorder:
    """Collects the matchup values of every serving player-fixture of a props run; flush() appends the due
    snapshots. add() reads the frame and copies; it never writes into it and never raises."""

    def __init__(self, *, now: datetime | None = None, root: Path | None = None, rolling_n: int | None = None):
        from src import prediction_ledger as PL
        self._pl = PL
        self.now = now
        self.root = Path(root or DIR)
        if rolling_n is None:
            from player_model import config
            rolling_n = config.ROLLING_N
        self.rolling_n = int(rolling_n)
        self.rows: list = []

    def add(self, feat_df: pd.DataFrame, *, fixture_id, league: str, kickoff_utc, home: str = "",
            away: str = "") -> None:
        try:
            if feat_df is None or feat_df.empty:
                return
            now = pd.Timestamp(self.now or datetime.now(timezone.utc))
            ko = self._pl.utc_ts(kickoff_utc)
            fid = _id(fixture_id)
            if ko is None or not fid:
                return
            mtk = (ko - now).total_seconds() / 60.0
            due = self._pl.snapshots_due(mtk)
            if not due:
                return
            vals = feat_df.reindex(columns=VALUES)              # a new frame: the serving frame is not touched
            meta = feat_df.reindex(columns=["player_id", "player_name", "team", "is_home", "position",
                                            "position_source"])
            git_sha = (os.getenv("GITHUB_SHA") or "")[:12]
            run_id = os.getenv("GITHUB_RUN_ID", "")
            for i in range(len(feat_df)):
                pid = _id(meta["player_id"].iat[i])
                if not pid:
                    continue
                ih = pd.to_numeric(meta["is_home"].iat[i], errors="coerce")
                base = {"schema_version": SCHEMA_VERSION, "fixture_id": fid, "league": _text(league),
                        "kickoff_utc": self._pl.iso(ko), "home_team": _text(home), "away_team": _text(away),
                        "player_id": pid, "player_name": _text(meta["player_name"].iat[i]),
                        "team": _text(meta["team"].iat[i]),
                        "is_home": "" if pd.isna(ih) else ("1" if float(ih) > 0.5 else "0"),
                        "position": _text(meta["position"].iat[i]).upper()[:1],
                        "position_source": _text(meta["position_source"].iat[i]),
                        "computed_at": self._pl.iso(now), "minutes_to_kickoff": _num(round(mtk, 1)),
                        "rolling_n": str(self.rolling_n), "git_sha": git_sha, "run_id": run_id}
                base.update({c: _num(vals[c].iat[i]) for c in VALUES})
                for snap in due:
                    self.rows.append({**base, "snapshot": snap})
        except Exception as ex:                                        # noqa: BLE001
            print(f"[props_matchup] fixture {fixture_id}: not recorded ({type(ex).__name__}: {ex})")

    def flush(self) -> dict:
        """Append the rows whose key is not stored yet. {"offered", "written", "duplicate_skipped", "files"}."""
        try:
            if not self.rows:
                return {"offered": 0, "written": 0}
            by_file: dict = {}
            for r in self.rows:
                by_file.setdefault(partition(self.root, pd.Timestamp(r["kickoff_utc"])), []).append(r)
            written = dup = 0
            for path, rows in sorted(by_file.items()):
                have = _keys(path)
                new = []
                for r in rows:
                    k = tuple(r[c] for c in KEY)
                    if k in have:
                        dup += 1
                        continue
                    have.add(k)
                    new.append(r)
                if not new:
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                fresh = not path.exists() or path.stat().st_size == 0
                with path.open("a", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
                    if fresh:
                        w.writeheader()
                    w.writerows(new)
                written += len(new)
            st = {"offered": len(self.rows), "written": written, "duplicate_skipped": dup, "files": len(by_file)}
            self.rows = []
            return st
        except Exception as ex:                                        # noqa: BLE001
            print(f"[props_matchup] flush failed ({type(ex).__name__}: {ex})")
            return {"error": f"{type(ex).__name__}: {ex}"}


def _keys(path: Path) -> set:
    if not path.exists():
        return set()
    with path.open(newline="", encoding="utf-8") as fh:
        return {tuple(r[c] for c in KEY) for r in csv.DictReader(fh)}


def recorder():
    """The recorder predict.py uses, or None when switched off / it cannot load. Never raises."""
    if not enabled():
        print(f"[props_matchup] recorder off ({SWITCH_ENV})")
        return None
    try:
        return Recorder()
    except Exception as ex:                                            # noqa: BLE001
        print(f"[props_matchup] recorder unavailable ({type(ex).__name__}: {ex})")
        return None


def read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def validate(root: Path | None = None) -> list:
    """Every violation of pmc/1.0 on disk, as text. Empty = clean."""
    from src import prediction_ledger as PL
    root = Path(root or DIR)
    issues = []
    for p in files(root):
        rel = p.relative_to(root).as_posix()
        try:
            d = read(p)
        except Exception as e:                                         # noqa: BLE001
            issues.append(f"{rel}: unreadable ({e})")
            continue
        if list(d.columns) != COLUMNS:
            issues.append(f"{rel}: columns are not {SCHEMA_VERSION}")
            continue
        if (d["schema_version"] != SCHEMA_VERSION).any():
            issues.append(f"{rel}: schema_version is not {SCHEMA_VERSION}")
        if d.duplicated(KEY).any():
            issues.append(f"{rel}: {int(d.duplicated(KEY).sum())} duplicate key(s)")
        if (~d["snapshot"].isin(PL.SNAPSHOT_LABELS)).any():
            issues.append(f"{rel}: unknown snapshot label")
        ko = pd.to_datetime(d["kickoff_utc"], errors="coerce", utc=True)
        at = pd.to_datetime(d["computed_at"], errors="coerce", utc=True)
        late = ko.isna() | at.isna() | (at >= ko)
        if late.any():
            issues.append(f"{rel}: {int(late.sum())} row(s) not strictly before kickoff")
        wrong_day = ko.notna() & (ko.dt.strftime("%Y-%m-%d") != p.stem)
        if wrong_day.any():
            issues.append(f"{rel}: {int(wrong_day.sum())} row(s) whose kickoff day is not the file's")
        for c in VALUES:
            s = d[c].astype(str).str.strip()
            v = pd.to_numeric(s.where(s != ""), errors="coerce")
            if (s.ne("") & v.isna()).any():
                issues.append(f"{rel}: {c} holds a non-number")
            if c in RATE_COLS and ((v < 0) | (v > 1)).any():
                issues.append(f"{rel}: {c} outside [0, 1]")
    return issues


def summary(root: Path | None = None) -> dict:
    """Counts only: player-fixtures and the share of each note input that is present, per league."""
    root = Path(root or DIR)
    parts = [read(p) for p in files(root)]
    if not parts:
        return {"rows": 0}
    d = pd.concat(parts, ignore_index=True)
    latest = d.sort_values("computed_at").drop_duplicates(["fixture_id", "player_id"], keep="last")
    out = {"rows": int(len(d)), "player_fixtures": int(len(latest)), "fixtures": int(latest["fixture_id"].nunique()),
           "by_position": latest["position"].replace("", "?").value_counts().to_dict(), "leagues": {}}
    note_cols = ["height_diff_vs_opp_def", "aerial_won_rate", "opp_def_aerial_win_rate", "lg_def_aerial",
                 "opp_goals_conceded_vs_fwd_pg", "opp_goals_conceded_vs_mid_pg", "opp_gk_save_rate"]
    for lg, g in latest.groupby("league"):
        out["leagues"][lg] = {"player_fixtures": int(len(g)), "fixtures": int(g["fixture_id"].nunique()),
                              **{c: round(float((g[c] != "").mean()), 3) for c in note_cols}}
    return out


def main(argv=None) -> int:
    import json
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "validate"
    if cmd == "validate":
        bad = validate()
        for b in bad:
            print(b)
        print(f"[props_matchup] {len(files())} file(s), {len(bad)} issue(s)")
        return 1 if bad else 0
    if cmd == "summary":
        print(json.dumps(summary(), indent=1, sort_keys=True))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
