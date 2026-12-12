"""TOP-3 PER OFFICIAL ROUND (owner 2026-12-11, "per round, prepare the fix").

The TOP-3 (src/top3_league) and props TOP-3 (src/props_top3) are chosen per OFFICIAL LEAGUE ROUND (API-Football
fixture.league.round, midweek rounds included), not per ISO calendar week. Seen 2026-12-08: Championship 2026-W50
froze once at Tue 17:45 (LOCK = the earliest kickoff minus TOP3_FREEZE_LEAD_MIN) and covered the Tuesday round AND
Saturday's round; Saturday's other fixtures were never considered.

THE ROUND OF A CANDIDATE. Its API-Football fixture (the truth gate's own resolver, src/tip_truth: league + clubs +
kickoff day; props carry the AF fixture id) -> the round the daily collector already stores per AF fixture id:
    output/collect/upcoming_fixtures.parquet       (API-Football /fixtures, NS fixtures, next 168 h; wins)
    output/strength/competition_fixtures.parquet   (played fixtures)
No new provider call. The week id is GW-1's official-round branch (src/gameweek.league_week_id):
'<league>|<season>|R:<round>'. A candidate whose fixture or round is unknown is NOT given one (never inferred, never
the ISO week as a fallback: an ISO group beside the round groups would give a league a second TOP-3 in the same days)
- it is left out of the round rule with a counted reason (NO_AF_FIXTURE_FOR_ROUND / NO_OFFICIAL_ROUND).

THE SWITCH AND THE TRANSITION. config/top3_round_rule.json {"rule": "OFFICIAL_ROUND", "from_utc": <ISO time>}.
Absent / unreadable / another rule -> None: the ISO rule exactly as before (no default). With it:
  * a league-week (ISO) whose FREEZE is before from_utc is decided as before (every such week is already decided -
    picks already frozen, e.g. 2026-W50, are never rewritten);
  * an ISO week whose FREEZE is at/after from_utc is never decided again;
  * a ROUND is decided when its FREEZE (its own earliest kickoff minus the lead) is at/after from_utc AND after the
    league's latest ISO-week decision (frozen_at) AND the ISO week it began in is not one decided under the ISO rule:
    such a round is covered by that week (a late merge or a mid-week from_utc cannot decide a period twice). Its
    candidates are counted (ROUND_STARTED_BEFORE_RULE). from_utc is best a Monday, so no ISO week straddles it.
Stakes, bars, tiers, the coherence and truth gates and every eligibility rule are unchanged: a round is decided by
the same freeze_due() code as a week.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from src.gameweek import league_week_id

ROOT = Path(__file__).resolve().parents[1]
RULE_FILE = Path("config") / "top3_round_rule.json"
RULE = "OFFICIAL_ROUND"
UPCOMING = Path("output") / "collect" / "upcoming_fixtures.parquet"
PLAYED = Path("output") / "strength" / "competition_fixtures.parquet"

R_NO_AF = "NO_AF_FIXTURE_FOR_ROUND"       # the candidate resolves to no single API-Football fixture
R_NO_ROUND = "NO_OFFICIAL_ROUND"          # its AF fixture carries no round in the stored fixture lists
#: a fixture of round R played after a LATER round of its league has started (a postponed / rearranged match, e.g.
#: League One 'Regular Season - 9' on Tue 2026-12-15 after 'Regular Season - 19' started on 12-12). Its round's TOP-3
#: is long gone; alone it would form a one-match "round" with up to 3 picks on one fixture - left out, counted.
R_REARRANGED = "REARRANGED_AFTER_LATER_ROUND"
#: a round that began before the switch (or before the league's last ISO-week decision): its days belong to the ISO
#: weeks already decided, never decided twice - its later candidates (e.g. a Monday game) are counted here
R_BEFORE_RULE = "ROUND_STARTED_BEFORE_RULE"


def rule_from(root: Path | None = None) -> pd.Timestamp | None:
    """from_utc of the round rule, or None (rule off: ISO weeks as before). No default."""
    try:
        d = json.loads(((Path(root) if root else ROOT) / RULE_FILE).read_text(encoding="utf-8"))
    except Exception:                                                  # noqa: BLE001
        return None
    if not isinstance(d, dict) or d.get("rule") != RULE or not d.get("from_utc"):
        return None
    try:
        ts = pd.Timestamp(d["from_utc"])
    except (TypeError, ValueError):
        return None
    if pd.isna(ts):
        return None
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _season(v) -> str:
    s = str(v).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return "" if s.lower() in ("", "nan", "none", "<na>") else s


def _round(v) -> str:
    s = re.sub(r"\s+", " ", str(v)).strip()
    return "" if s.lower() in ("", "nan", "none", "<na>") else s


class RoundIndex:
    """{AF fixture id: (season, round)} from the stored API-Football fixture lists, and each round's start (its
    earliest listed kickoff; played fixtures carry the day only)."""

    def __init__(self, rounds: dict, meta: dict | None = None):
        self.rounds = rounds
        self.meta = meta or {}               # AF id -> (league_id, kickoff)
        self.starts: dict = {}               # (league_id, season) -> {round: earliest kickoff}
        for k, (s, r) in rounds.items():
            m = self.meta.get(k)
            if m is None or pd.isna(m[1]):
                continue
            d = self.starts.setdefault((m[0], s), {})
            if r not in d or m[1] < d[r]:
                d[r] = m[1]

    @classmethod
    def from_frames(cls, frames: list) -> "RoundIndex":
        """frames: columns fixture_id, season, round (+ league_id, kickoff for the rearranged-fixture rule); earlier
        frames win (upcoming before played)."""
        out: dict = {}
        meta: dict = {}
        for f in frames:
            if f is None or f.empty or not {"fixture_id", "season", "round"} <= set(f.columns):
                continue
            lid = f["league_id"] if "league_id" in f.columns else pd.Series(None, index=f.index)
            ko = (pd.to_datetime(f["kickoff"], utc=True, errors="coerce") if "kickoff" in f.columns
                  else pd.Series(pd.NaT, index=f.index))
            for fid, ss, rd, li, k in zip(f["fixture_id"], f["season"], f["round"], lid, ko):
                try:
                    key = int(fid)
                except (TypeError, ValueError):
                    continue
                s, r = _season(ss), _round(rd)
                if key in out or not (s and r):
                    continue
                out[key] = (s, r)
                if li is not None and not pd.isna(li):
                    meta[key] = (int(li), k)
        return cls(out, meta)

    @classmethod
    def load(cls, root: Path | None = None) -> "RoundIndex":
        root = Path(root) if root else ROOT
        frames = []
        up = root / UPCOMING
        if up.exists():
            u = pd.read_parquet(up, columns=["fixture_id", "league_id", "season", "round", "kickoff_ts"])
            frames.append(u.assign(kickoff=pd.to_datetime(u["kickoff_ts"], unit="s", utc=True)))
        pl = root / PLAYED
        if pl.exists():
            c = pd.read_parquet(pl, columns=["fixture_id", "league_id", "season", "round", "date"])
            frames.append(c.assign(kickoff=pd.to_datetime(c["date"], utc=True, errors="coerce")))
        return cls.from_frames(frames)

    def of(self, af_fixture_id) -> tuple[str, str] | None:
        try:
            return self.rounds.get(int(str(af_fixture_id).split(".")[0]))
        except (TypeError, ValueError):
            return None

    def round_start(self, af_fixture_id):
        """The earliest listed kickoff of the fixture's round (NaT when unknown)."""
        try:
            k = int(str(af_fixture_id).split(".")[0])
        except (TypeError, ValueError):
            return pd.NaT
        sr, m = self.rounds.get(k), self.meta.get(k)
        if sr is None or m is None:
            return pd.NaT
        t = self.starts.get((m[0], sr[0]), {}).get(sr[1])
        return pd.NaT if t is None else t

    def rearranged(self, af_fixture_id, kickoff) -> bool:
        """True when a LATER round of the fixture's league and season (a round starting after this fixture's own
        round started) started before this fixture's kickoff. False when unknown (no league / start / kickoff)."""
        try:
            k = int(str(af_fixture_id).split(".")[0])
        except (TypeError, ValueError):
            return False
        sr, m = self.rounds.get(k), self.meta.get(k)
        ko = pd.to_datetime(kickoff, utc=True, errors="coerce")
        if sr is None or m is None or pd.isna(ko):
            return False
        starts = self.starts.get((m[0], sr[0]), {})
        own = starts.get(sr[1])
        if own is None:
            return False
        return any(own < t < ko for r, t in starts.items() if r != sr[1])


def truth_resolver(truth, kind: str = "team"):
    """AF fixture id of a candidate row by the truth gate's own resolver (None when it does not resolve)."""
    af = getattr(truth, "af", None)

    def resolve(r: dict):
        if kind == "props":
            v = str(r.get("fixture_id") or "").split(".")[0].strip()
            return int(v) if v.isdigit() else None
        if af is None:
            return None
        info = af.resolve(r.get("league"), r.get("kickoff_utc") or r.get("match_date"),
                          r.get("home_team"), r.get("away_team"))
        return info.get("af_fixture_id")
    return resolve


def round_week_ids(cands: pd.DataFrame, resolve, index: RoundIndex) -> tuple[list, list, list]:
    """(round week id per row, '' when none; reason per row, '' when it has one; the round's official start per row,
    NaT when unknown). Pure apart from `resolve`."""
    ids, why, st = [], [], []
    memo: dict = {}
    for r in (cands.to_dict("records") if cands is not None and len(cands) else []):
        k = (str(r.get("league")), str(r.get("kickoff_utc")), str(r.get("home_team")), str(r.get("away_team")),
             str(r.get("fixture_id")))
        if k not in memo:
            af = resolve(r)
            if af is None:
                memo[k] = ("", R_NO_AF, pd.NaT)
            else:
                sr = index.of(af)
                if sr is None:
                    memo[k] = ("", R_NO_ROUND, pd.NaT)
                elif index.rearranged(af, r.get("kickoff_utc")):
                    memo[k] = ("", R_REARRANGED, pd.NaT)
                else:
                    memo[k] = (league_week_id(str(r.get("league")), official_round=sr[1], season=sr[0]), "",
                               index.round_start(af))
        ids.append(memo[k][0])
        why.append(memo[k][1])
        st.append(memo[k][2])
    return ids, why, st


def last_iso_decisions(weeks: pd.DataFrame | None) -> dict:
    """{league: latest frozen_at of its ISO-week decisions} (round decisions ignored)."""
    from src.gameweek import is_round_id
    if weeks is None or weeks.empty or not {"league", "league_week_id", "frozen_at"} <= set(weeks.columns):
        return {}
    w = weeks[[not is_round_id(x) for x in weeks["league_week_id"]]]
    t = pd.to_datetime(w["frozen_at"], utc=True, errors="coerce")
    return {str(k): v for k, v in t.groupby(w["league"].astype(str)).max().items() if pd.notna(v)}


def plan_units(cands: pd.DataFrame, lead_min: float, rfrom: pd.Timestamp | None, last_iso: dict | None,
               round_col: str = "round_week_id", reason_col: str = "round_reason") -> tuple[list, dict]:
    """The groups to decide: [(week id, candidate rows with league_week_id = week id, lock)], in lock order, and
    {reason: n candidates} left out of the round rule. Without `rfrom`: the ISO weeks exactly as before. Pure."""
    from collections import Counter
    out, skipped = [], Counter()
    ko = pd.to_datetime(cands["kickoff_utc"], utc=True, errors="coerce")
    lead = pd.Timedelta(minutes=float(lead_min))
    iso_old: set = set()                                   # ISO weeks decided under the ISO rule (freeze < rfrom)
    for week, g in cands.groupby("league_week_id", sort=True):
        lock = ko.loc[g.index].min()
        if not week or pd.isna(lock):
            continue
        if rfrom is not None and lock - lead >= rfrom:
            if round_col in g.columns:
                skipped.update(x for x in g[reason_col] if x)
            continue                                       # the round rule decides these days
        iso_old.add(week)
        out.append((week, g, lock))
    if rfrom is not None and round_col in cands.columns:
        rc = cands[cands[round_col].astype(str) != ""]
        for week, g in rc.groupby(round_col, sort=True):
            lock = ko.loc[g.index].min()
            if pd.isna(lock):
                continue
            freeze = lock - lead
            # the transition test uses the round's OFFICIAL start when it is earlier (a round that began before the
            # switch - e.g. its Saturday games - is covered by its ISO week even if only its Monday game is a candidate)
            st = pd.to_datetime(g["round_start"], utc=True, errors="coerce").min() if "round_start" in g.columns \
                else pd.NaT
            first = min(freeze, st - lead) if pd.notna(st) else freeze
            lg = str(g["league"].iloc[0])
            prev = (last_iso or {}).get(lg)
            began = st if pd.notna(st) and st < lock else lock
            if first < rfrom or (prev is not None and first <= prev) or league_week_id(lg, began) in iso_old:
                skipped[R_BEFORE_RULE] += len(g)           # covered by the ISO weeks already decided
                continue
            g = g.copy()
            g["league_week_id"] = week
            out.append((week, g, lock))
    if rfrom is not None:
        out.sort(key=lambda u: (u[2], u[0]))          # rule off: week-id order, exactly as before
    return out, dict(skipped)


def with_rounds(cands: pd.DataFrame, truth, rfrom: pd.Timestamp | None, root: Path | None = None,
                kind: str = "team", index: RoundIndex | None = None) -> tuple[pd.DataFrame, dict]:
    """`cands` + columns round_week_id / round_reason (rule on), and {reason: n} of candidates kicking off at/after
    `rfrom` without a round. Only those candidates are resolved (earlier ones belong to decided ISO weeks)."""
    if rfrom is None or cands is None or cands.empty:
        return cands, {}
    d = cands.copy()
    d["round_week_id"], d["round_reason"], d["round_start"] = "", "", ""
    ko = pd.to_datetime(d["kickoff_utc"], utc=True, errors="coerce")
    m = (ko >= rfrom).to_numpy()
    if m.any():
        ids, why, st = round_week_ids(d[m], truth_resolver(truth, kind), index or RoundIndex.load(root))
        d.loc[m, "round_week_id"], d.loc[m, "round_reason"] = ids, why
        d.loc[m, "round_start"] = [t.isoformat() if pd.notna(t) else "" for t in st]
    from collections import Counter
    return d, dict(Counter(x for x in d["round_reason"] if x))
