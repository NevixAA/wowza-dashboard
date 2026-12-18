"""Props matchup context: the serve-time matchup values of every props player-fixture, persisted.
================================================================================================

    python -m player_model.props_matchup_context validate     # exit 1 on any violation of pmc/1.0 or pmc/1.1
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

PMC/1.1, THE LONG TEAM TABLE (owner 2026-12-18, "pitch view": the matchup numbers behind a pick, neutral context)
LAYOUT  output/props_matchup/long/<kickoff YYYY-MM>/<kickoff YYYY-MM-DD>.csv (beside the pmc/1.0 files, which are
        unchanged; the pmc/1.0 readers read <YYYY-MM>/<YYYY-MM-DD>.csv only)
KEY     (fixture_id, team_id, metric, snapshot), first write wins, append-only; one row per opponent value (the 17 OPP
        columns) of each team a props player of the fixture plays against
WHAT    value = the serving frame's own opp_* value, copied (as in pmc/1.0). Beside it, from the SAME team-match table
        the serve build used (feature_engineering.TEAM_TABLE_OBSERVERS: the table is read, never written):
          window_matches / window_first_day / window_last_day  the team's measured matches the value averages (the
              last rolling_n earlier matches that measure the quantity; min_matches = the engine's minimum);
          team_last_day, matches_after_window  the team's latest earlier match whose own player rows we hold, and how
              many such matches came AFTER the window's last one (0 = the value includes the team's latest match; a
              value whose source stopped being measured shows here, e.g. keeper goals conceded since 2026-11);
          league_norm / norm_team_matches / norm_first_day / norm_last_day  the same quantity's mean over the league's
              team-matches on EARLIER days (the engine's _league_asof method: >= 2 x MIN_LEAGUE_MATCHES team-matches,
              else empty), and the sample it averages.
        A window whose mean does not equal the serving value (1e-6) is not written (counted): the row would explain a
        number it did not produce. No value names a defender; nothing here is read by a model, gate, pick or alert.
"""
from __future__ import annotations

import collections
import csv
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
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

# ── pmc/1.1: the long team table (see the module docstring) ─────────────────────────────────────────────────────
LONG_SCHEMA_VERSION = "pmc/1.1"
LONG_DIR = DIR / "long"
LONG_COLUMNS = ["schema_version", "fixture_id", "league", "kickoff_utc", "snapshot", "computed_at",
                "minutes_to_kickoff", "team_id", "is_home", "metric", "value", "min_matches", "rolling_n",
                "window_matches", "window_first_day", "window_last_day", "team_last_day", "matches_after_window",
                "league_norm", "norm_team_matches", "norm_first_day", "norm_last_day", "git_sha", "run_id"]
LONG_KEY = ["fixture_id", "team_id", "metric", "snapshot"]
LONG_NUMBERS = ("value", "league_norm")
LONG_COUNTS = ("min_matches", "rolling_n", "window_matches", "matches_after_window", "norm_team_matches")
LONG_DAYS = ("window_first_day", "window_last_day", "team_last_day", "norm_first_day", "norm_last_day")
#: shares among the metrics (validate: value and norm in [0, 1])
LONG_RATES = ("opp_def_aerial_win_rate", "opp_gk_save_rate")
#: own-player quantities of the team-match table: a row carrying any of them is a match whose player rows we hold
HELD_COLS = ("sot_scored", "def_rating", "def_aerial", "def_height", "gk_saves", "mid_fouls_pg")
#: the window's mean equals the serving value within this tolerance, else the row is not written
WINDOW_TOL = 1e-6


def long_metrics() -> list:
    """(metric, team-table column, minimum attribute) of every opponent value, from the engine's own _TEAM_ROLL."""
    from player_model import feature_engineering as FE
    return [(feat, src, min_attr) for src, (feat, min_attr, side) in FE._TEAM_ROLL.items() if side == "opp"]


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


def long_files(root: Path | None = None) -> list:
    root = Path(root or LONG_DIR)
    return sorted(root.glob("*/*.csv")) if root.exists() else []


def _day(v) -> str:
    t = pd.to_datetime(v, errors="coerce")
    return "" if pd.isna(t) else f"{t:%Y-%m-%d}"


def team_windows(t: pd.DataFrame, n: int, rows, metrics: list, min_league: int) -> dict:
    """{(fixture_id, team key): {"league", "day", "team_last_day", "metrics": {metric: {...}}}} for the team-match
    table rows `rows` (positions in `t`). `t` is the engine's table (team_match_table: sorted by (_tkey, date,
    fixture_id)); it is read, never written. Each metric's window is the engine's _roll_measured window: the team's
    last n EARLIER rows that measure the column; its mean is the engine's value when window_matches >= the minimum.
    The league norm is the engine's _league_asof method for the column: the mean over the league's rows on earlier
    days, empty below 2 x min_league rows."""
    out: dict = {}
    rows = [int(i) for i in rows]
    if t is None or t.empty or not rows:
        return out
    from player_model import config
    keys = t["_tkey"].to_numpy()
    by_team = t.groupby("_tkey", sort=False).indices
    days = pd.to_datetime(t["_day"], errors="coerce")
    leagues = t["league"].astype(str).to_numpy()
    num = {src: pd.to_numeric(t[src], errors="coerce").to_numpy(dtype=float)
           for _, src, _ in metrics if src in t.columns}
    held = np.zeros(len(t), dtype=bool)
    for c in HELD_COLS:
        if c in t.columns:
            held |= pd.to_numeric(t[c], errors="coerce").notna().to_numpy()
    norms: dict = {}
    for i in rows:
        k = keys[i]
        if not isinstance(k, str):
            continue
        fid = pd.to_numeric(t["fixture_id"].iat[i], errors="coerce")
        if pd.isna(fid):
            continue
        arr = by_team.get(k)
        prior = arr[arr < i] if arr is not None else np.array([], dtype=int)
        hp = prior[held[prior]] if len(prior) else prior
        d0, lg = days.iat[i], leagues[i]
        if (lg, d0) not in norms:
            m = (leagues == lg) & (days < d0).to_numpy()
            norms[(lg, d0)] = {}
            for metric, src, _ in metrics:
                if src not in num:
                    continue
                ok = m & ~np.isnan(num[src])
                cnt = int(ok.sum())
                norms[(lg, d0)][metric] = {
                    "league_norm": float(num[src][ok].mean()) if cnt >= 2 * min_league else None,
                    "norm_team_matches": cnt,
                    "norm_first_day": _day(days[ok].min()) if cnt else "",
                    "norm_last_day": _day(days[ok].max()) if cnt else ""}
        per = {}
        for metric, src, min_attr in metrics:
            if src not in num:
                continue
            v = num[src][prior] if len(prior) else np.array([], dtype=float)
            win = prior[~np.isnan(v)][-n:] if len(prior) else prior
            last = days.iat[win[-1]] if len(win) else None
            min_n = int(getattr(config, min_attr))
            per[metric] = {
                "mean": float(num[src][win].mean()) if len(win) >= min_n else None,
                "min_matches": min_n, "window_matches": int(len(win)),
                "window_first_day": _day(days.iat[win[0]]) if len(win) else "",
                "window_last_day": _day(last) if last is not None else "",
                "matches_after_window": (int((days.iloc[hp] > last).sum()) if last is not None else int(len(hp))),
                **norms[(lg, d0)].get(metric, {})}
        out[(int(fid), k)] = {"league": lg, "day": _day(d0),
                              "team_last_day": _day(days.iat[hp[-1]]) if len(hp) else "", "metrics": per}
    return out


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
        self.long_root = LONG_DIR if root is None else Path(root) / "long"
        self.long_rows: list = []
        self.long_skipped: collections.Counter = collections.Counter()
        self._windows: dict = {}                     # (fixture_id, team key) -> team_windows() entry (pmc/1.1)
        self._attached = False

    # ── pmc/1.1: the team-match table of the serve build, observed (feature_engineering.TEAM_TABLE_OBSERVERS) ──
    def attach(self) -> "Recorder":
        """Observe the serve build's team-match table (read-only). Idempotent."""
        from player_model import feature_engineering as FE
        if self.observe not in FE.TEAM_TABLE_OBSERVERS:
            FE.TEAM_TABLE_OBSERVERS.append(self.observe)
        self._attached = True
        return self

    def detach(self) -> None:
        from player_model import feature_engineering as FE
        while self.observe in FE.TEAM_TABLE_OBSERVERS:
            FE.TEAM_TABLE_OBSERVERS.remove(self.observe)

    def observe(self, t: pd.DataFrame, n: int) -> None:
        """Windows + league norms of the rows dated from yesterday on (the upcoming fixtures of a serve build).
        Reads `t`, never writes it; never raises."""
        try:
            if t is None or t.empty or int(n) != self.rolling_n:
                return
            if not {"_tkey", "_day", "fixture_id", "league"} <= set(t.columns):
                return
            from player_model import config
            now = pd.Timestamp(self.now or datetime.now(timezone.utc))
            now = now.tz_convert(None) if now.tzinfo is not None else now
            days = pd.to_datetime(t["_day"], errors="coerce")
            rows = np.flatnonzero((days >= now.normalize() - pd.Timedelta(days=1)).to_numpy())
            self._windows.update(team_windows(t, self.rolling_n, rows, long_metrics(), config.MIN_LEAGUE_MATCHES))
        except Exception as ex:                                        # noqa: BLE001
            print(f"[props_matchup] team table not observed ({type(ex).__name__}: {ex})")

    def _skip(self, why: str, k: int = 1) -> None:
        self.long_skipped[why] += k

    def _add_long(self, feat_df: pd.DataFrame, *, fid: str, league: str, home: str, away: str, ko, now,
                  mtk: float, due: list, git_sha: str, run_id: str) -> None:
        """pmc/1.1 rows of every team a player of this fixture plays against. Never raises."""
        try:
            if not self._windows:                    # not attached (tests, PROPS run without the observer): no rows
                return
            from player_model import feature_engineering as FE
            # the opponent key of each serving row, by the engine's own rule (team ids, else the club resolved by
            # name in the fixture's competition): the key its opp_* values were merged on
            cols = [c for c in ("fixture_id", "league", "team", "opponent", "home_team", "away_team", "is_home",
                                "team_id", "opponent_id") if c in feat_df.columns]
            sub = feat_df[cols].copy()
            for c, v in (("league", league), ("home_team", home), ("away_team", away)):
                if c not in sub.columns:
                    sub[c] = v
            _, okey = FE._team_keys(sub)
            okey = okey.reset_index(drop=True)
            f = feat_df.reindex(columns=["is_home", *OPP]).reset_index(drop=True)
            for o in sorted(set(k for k in okey.dropna() if isinstance(k, str))):
                if not o.startswith("af:") or not o[3:].isdigit():
                    self._skip("opponent_without_af_team_id", len(OPP))
                    continue
                g = f[(okey == o).to_numpy()]
                ih = pd.to_numeric(g["is_home"], errors="coerce").dropna().unique()
                if len(ih) != 1:
                    self._skip("side_unknown", len(OPP))
                    continue
                w = self._windows.get((int(fid), o))
                if w is None:
                    self._skip("no_team_window", len(OPP))
                    continue
                for metric in OPP:
                    vals = pd.to_numeric(g[metric], errors="coerce").dropna().unique()
                    if len(vals) > 1:
                        self._skip("value_differs_between_players")
                        continue
                    value = float(vals[0]) if len(vals) else None
                    m = w["metrics"].get(metric)
                    if m is None:
                        self._skip("metric_not_in_team_table")
                        continue
                    mean = m.get("mean")
                    if (value is None) != (mean is None) or (
                            value is not None and abs(value - mean) > WINDOW_TOL * max(1.0, abs(value))):
                        self._skip("window_differs_from_value")
                        continue
                    row = {"schema_version": LONG_SCHEMA_VERSION, "fixture_id": fid, "league": _text(league),
                           "kickoff_utc": self._pl.iso(ko), "computed_at": self._pl.iso(now),
                           "minutes_to_kickoff": _num(round(mtk, 1)), "team_id": o[3:],
                           "is_home": "0" if float(ih[0]) > 0.5 else "1", "metric": metric,
                           "value": _num(value), "min_matches": str(m["min_matches"]),
                           "rolling_n": str(self.rolling_n), "window_matches": str(m["window_matches"]),
                           "window_first_day": m["window_first_day"], "window_last_day": m["window_last_day"],
                           "team_last_day": w["team_last_day"],
                           "matches_after_window": str(m["matches_after_window"]),
                           "league_norm": _num(m.get("league_norm")),
                           "norm_team_matches": str(m.get("norm_team_matches", "")),
                           "norm_first_day": m.get("norm_first_day", ""), "norm_last_day": m.get("norm_last_day", ""),
                           "git_sha": git_sha, "run_id": run_id}
                    for snap in due:
                        self.long_rows.append({**row, "snapshot": snap})
        except Exception as ex:                                        # noqa: BLE001
            print(f"[props_matchup] fixture {fid}: long rows not recorded ({type(ex).__name__}: {ex})")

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
            self._add_long(feat_df, fid=fid, league=league, home=home, away=away, ko=ko, now=now, mtk=mtk,
                           due=due, git_sha=git_sha, run_id=run_id)
        except Exception as ex:                                        # noqa: BLE001
            print(f"[props_matchup] fixture {fixture_id}: not recorded ({type(ex).__name__}: {ex})")

    def flush(self) -> dict:
        """Append the rows whose key is not stored yet. {"offered", "written", "duplicate_skipped", "files"} for
        pmc/1.0, and "long": the same for pmc/1.1 (+ "skipped" reasons)."""
        st: dict = {"offered": 0, "written": 0}
        try:
            if self.rows:
                st = _append(self.rows, self.root, COLUMNS, KEY)
                self.rows = []
        except Exception as ex:                                        # noqa: BLE001
            print(f"[props_matchup] flush failed ({type(ex).__name__}: {ex})")
            st = {"error": f"{type(ex).__name__}: {ex}"}
        try:
            if self._attached and not self._windows and st.get("offered"):
                self._skip("no_team_table_observed")
            if self.long_rows or self.long_skipped:
                lt = _append(self.long_rows, self.long_root, LONG_COLUMNS, LONG_KEY) if self.long_rows \
                    else {"offered": 0, "written": 0}
                st["long"] = {**lt, "skipped": dict(sorted(self.long_skipped.items()))}
                self.long_rows, self.long_skipped = [], collections.Counter()
        except Exception as ex:                                        # noqa: BLE001
            print(f"[props_matchup] long flush failed ({type(ex).__name__}: {ex})")
            st["long"] = {"error": f"{type(ex).__name__}: {ex}"}
        return st


def _append(rows: list, root: Path, columns: list, key: list) -> dict:
    by_file: dict = {}
    for r in rows:
        by_file.setdefault(partition(root, pd.Timestamp(r["kickoff_utc"])), []).append(r)
    written = dup = 0
    for path, rs in sorted(by_file.items()):
        have = _keys(path, key)
        new = []
        for r in rs:
            k = tuple(r[c] for c in key)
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
            w = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
            if fresh:
                w.writeheader()
            w.writerows(new)
        written += len(new)
    return {"offered": len(rows), "written": written, "duplicate_skipped": dup, "files": len(by_file)}


def _keys(path: Path, key: list = KEY) -> set:
    if not path.exists():
        return set()
    with path.open(newline="", encoding="utf-8") as fh:
        return {tuple(r[c] for c in key) for r in csv.DictReader(fh)}


def recorder():
    """The recorder predict.py uses, or None when switched off / it cannot load. Never raises."""
    if not enabled():
        print(f"[props_matchup] recorder off ({SWITCH_ENV})")
        return None
    try:
        return Recorder().attach()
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
    return issues + validate_long(root / "long")


def validate_long(root: Path | None = None) -> list:
    """Every violation of pmc/1.1 (the long team table) on disk, as text. Empty = clean."""
    from src import prediction_ledger as PL
    root = Path(root or LONG_DIR)
    issues = []
    metrics = set(OPP)
    for p in long_files(root):
        rel = "long/" + p.relative_to(root).as_posix()
        try:
            d = read(p)
        except Exception as e:                                         # noqa: BLE001
            issues.append(f"{rel}: unreadable ({e})")
            continue
        if list(d.columns) != LONG_COLUMNS:
            issues.append(f"{rel}: columns are not {LONG_SCHEMA_VERSION}")
            continue
        if (d["schema_version"] != LONG_SCHEMA_VERSION).any():
            issues.append(f"{rel}: schema_version is not {LONG_SCHEMA_VERSION}")
        if d.duplicated(LONG_KEY).any():
            issues.append(f"{rel}: {int(d.duplicated(LONG_KEY).sum())} duplicate key(s)")
        if (~d["snapshot"].isin(PL.SNAPSHOT_LABELS)).any():
            issues.append(f"{rel}: unknown snapshot label")
        if (~d["metric"].isin(metrics)).any():
            issues.append(f"{rel}: unknown metric")
        if (~d["is_home"].isin(["0", "1"])).any() or (pd.to_numeric(d["team_id"], errors="coerce") <= 0).any() \
                or pd.to_numeric(d["team_id"], errors="coerce").isna().any():
            issues.append(f"{rel}: team id or side missing")
        ko = pd.to_datetime(d["kickoff_utc"], errors="coerce", utc=True)
        at = pd.to_datetime(d["computed_at"], errors="coerce", utc=True)
        late = ko.isna() | at.isna() | (at >= ko)
        if late.any():
            issues.append(f"{rel}: {int(late.sum())} row(s) not strictly before kickoff")
        if (ko.notna() & (ko.dt.strftime("%Y-%m-%d") != p.stem)).any():
            issues.append(f"{rel}: row(s) whose kickoff day is not the file's")
        kday = ko.dt.strftime("%Y-%m-%d")
        for c in LONG_DAYS:
            s = d[c].astype(str).str.strip()
            dd = pd.to_datetime(s.where(s != ""), errors="coerce", format="%Y-%m-%d")
            if (s.ne("") & dd.isna()).any():
                issues.append(f"{rel}: {c} is not a day")
            if c != "norm_last_day" and (s.ne("") & (s >= kday)).any():
                issues.append(f"{rel}: {c} not before the kickoff day")
            if c == "norm_last_day" and (s.ne("") & (s >= kday)).any():
                issues.append(f"{rel}: league norm reads the kickoff day or later")
        for c in LONG_NUMBERS + LONG_COUNTS:
            s = d[c].astype(str).str.strip()
            v = pd.to_numeric(s.where(s != ""), errors="coerce")
            if (s.ne("") & v.isna()).any():
                issues.append(f"{rel}: {c} holds a non-number")
            if c in LONG_COUNTS and ((v < 0) | (v != v.round())).any():
                issues.append(f"{rel}: {c} is not a count")
            if c in LONG_NUMBERS:
                rate = d["metric"].isin(LONG_RATES)
                if ((v < 0) | (rate & (v > 1))).any():
                    issues.append(f"{rel}: {c} out of range")
        wn = pd.to_numeric(d["window_matches"], errors="coerce")
        if (wn > pd.to_numeric(d["rolling_n"], errors="coerce")).any():
            issues.append(f"{rel}: window larger than rolling_n")
        has_v = d["value"].astype(str).str.strip().ne("")
        if (has_v & (wn < pd.to_numeric(d["min_matches"], errors="coerce"))).any():
            issues.append(f"{rel}: a value below its minimum window")
        if (has_v & d["window_last_day"].astype(str).str.strip().eq("")).any():
            issues.append(f"{rel}: a value without its window")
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
    lparts = [read(p) for p in long_files(root / "long")]
    if lparts:
        ld = pd.concat(lparts, ignore_index=True)
        ll = ld.sort_values("computed_at").drop_duplicates(["fixture_id", "team_id", "metric"], keep="last")
        after = pd.to_numeric(ll["matches_after_window"], errors="coerce")
        out["long"] = {"rows": int(len(ld)), "fixture_team_metrics": int(len(ll)),
                       "fixtures": int(ll["fixture_id"].nunique()),
                       "value_present": round(float((ll["value"] != "").mean()), 3),
                       "norm_present": round(float((ll["league_norm"] != "").mean()), 3),
                       "includes_latest_match": round(float((after == 0).mean()), 3),
                       "by_metric_includes_latest_match": {
                           m: round(float((pd.to_numeric(g["matches_after_window"], errors="coerce") == 0).mean()), 3)
                           for m, g in ll.groupby("metric")}}
    return out


def main(argv=None) -> int:
    import json
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "validate"
    if cmd == "validate":
        bad = validate()
        for b in bad:
            print(b)
        print(f"[props_matchup] {len(files())} pmc/1.0 + {len(long_files())} pmc/1.1 file(s), {len(bad)} issue(s)")
        return 1 if bad else 0
    if cmd == "summary":
        print(json.dumps(summary(), indent=1, sort_keys=True))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
