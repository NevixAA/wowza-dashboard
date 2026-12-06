"""TIP TRUTH GATE - no duplicates, no unreal data, no unreal markets (owner 2026-11-24, verbatim: "no duplicates, no
unreal data, not unreal markets"). Fail closed: a tip is FROZEN or SENT only when every check below holds; otherwise
it is blocked with a logged reason and never sent.

WHY. Argentina Primera Division 2026-W48: T1 and T3 were the same match (Rosario Central v Barracas Central, BTTS
Yes, both staked) under two OddsAPI event ids (kickoffs 2026-11-28 15:00Z and 2026-11-29 21:00Z). The candidate
builder de-duplicated by (market, match DATE, home, away), so two event ids one day apart were two "matches".

THE FOUR CHECKS (one reason per tip, the first that fails, in this order):
  1. REAL FIXTURE   the tip resolves to EXACTLY ONE API-Football fixture: same league (registry api_football_id), both
                    clubs proven (API-Football team ids from output/af_history.parquet, club-name rule of
                    src/fixture_identity), the AF kickoff date within the +-1 day window of src/fixture_identity, AF
                    status not postponed / cancelled / abandoned. The AF kickoff is AUTHORITATIVE. Two-leg guard
                    (owner 2026-12-05): a REVERSE-order AF fixture of the same clubs in the same league within 48 h
                    of the stated kickoff makes the tip AF_FIXTURE_AMBIGUOUS (blocked), with or without a
                    stated-order match - a provisional label may name either leg (#173). Sources:
                    output/collect/upcoming_fixtures.parquet (NS / TBD), output/strength/competition_fixtures.parquet
                    (played) and output/prematch/fixtures/*/*.parquet (provider list snapshots: in-play gap). An OddsAPI-only event with no AF fixture is blocked (NO_AF_FIXTURE).
  2. NO DUPLICATES  one canonical match (its AF fixture id) carries at most ONE tip per market x side across all
                    slots, tiers, weeks and senders; and only ONE provider event per canonical match - the event whose
                    kickoff is closest to the AF kickoff - may feed tips (a stale / rescheduled event id is dropped,
                    STALE_EVENT_ID). Same-direction different markets stay allowed (src/tip_coherence).
  3. REAL PRICE     a captured bet-time price (odds > 1) from a NAMED bookmaker (any book: owner 2026-11-28, "a real
                    captured named-book price"), two-sided (the other
                    side's price was captured with it), with a capture time strictly before the send / freeze time.
                    Owner 2026-11-29: a candidate first seen before 2026-11-23 (entry-book capture start) with no
                    entry_bookmaker is exempt from the named-book checks (book_exempt); props are exempt from the
                    two-sided check only (PROPS_ONE_SIDED_EXEMPT).
                    A cross-book MEDIAN of real captured quotes is accepted when it names at least MEDIAN_MIN_BOOKS (2)
                    books (today's engine basis; PR #104's O/U 2.5 median of 3+ books passes too); a median naming fewer
                    is blocked (MEDIAN_ONLY_PRICE). No price without a book and a capture time is ever accepted -
                    nothing is defaulted or filled.
  4. REAL MARKET    the named book actually quoted that market / side for that
                    match in a captured snapshot at or before the price's capture time
                    (output/book_odds_snapshots.csv + archive; props: output/player_prop_odds_history.csv,
                    + its _archive/ when scanning frozen picks, + output/prop_quotes/<day>.csv)
                    (MARKET_NOT_OFFERED_BY_BOOK). Owner 2026-11-28 ("Show them, no stake (Recommended)"): a real
                    market means the bookmaker quoted it, NOT that it has an approved bar. A pick with no approved
                    bar passes this gate and is shown with "No stake: no approved bar" (owner 2026-11-22 "show all 3
                    per league; stake by proof"); the bar decides the stake, never whether the tip is real.

Pure apart from TipTruth.load (reads the committed files once). Never prints a price.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
TRUTH_VERSION = "tip-truth/1.0"

# ── reasons ──────────────────────────────────────────────────────────────────────────────────────
NO_AF_FIXTURE = "NO_AF_FIXTURE"
AF_TEAM_UNRESOLVED = "AF_TEAM_UNRESOLVED"
AF_AMBIGUOUS = "AF_FIXTURE_AMBIGUOUS"
AF_KICKOFF_MISMATCH = "AF_KICKOFF_MISMATCH"
AF_NOT_PLAYABLE = "AF_POSTPONED_OR_CANCELLED"
NO_LEAGUE_AF_ID = "NO_LEAGUE_AF_ID"
DUPLICATE = "DUPLICATE_MATCH_PICK"
STALE_EVENT = "STALE_EVENT_ID"
NO_PRICE = "NO_PRICE"
NO_BOOK = "NO_NAMED_BOOK"
MEDIAN_ONLY = "MEDIAN_ONLY_PRICE"
BOOK_NOT_APPROVED = "BOOK_NOT_APPROVED"
NO_CAPTURE = "NO_CAPTURE_TIME"
CAPTURED_LATE = "CAPTURED_AFTER_SEND"
ONE_SIDED = "ONE_SIDED_PRICE"
#: owner 2026-12-02 "Yes, 3+ books everywhere": a team price quoted by fewer than 3 two-sided books is no price
UNDER_3_BOOKS = "PRICE_UNDER_3_BOOKS"
NOT_IN_BARS = "MARKET_NOT_IN_APPROVED_BARS"
NOT_OFFERED = "MARKET_NOT_OFFERED_BY_BOOK"

FIXTURE_REASONS = (NO_LEAGUE_AF_ID, AF_TEAM_UNRESOLVED, NO_AF_FIXTURE, AF_AMBIGUOUS, AF_KICKOFF_MISMATCH,
                   AF_NOT_PLAYABLE)
DUP_REASONS = (DUPLICATE, STALE_EVENT)
PRICE_REASONS = (NO_PRICE, UNDER_3_BOOKS, NO_BOOK, MEDIAN_ONLY, BOOK_NOT_APPROVED, NO_CAPTURE, CAPTURED_LATE, ONE_SIDED)
MARKET_REASONS = (NOT_IN_BARS, NOT_OFFERED)        # NOT_IN_BARS: history only (scan of picks before 2026-11-28)
CHECK_OF = {**{r: "1_real_fixture" for r in FIXTURE_REASONS}, **{r: "2_no_duplicates" for r in DUP_REASONS},
            **{r: "3_real_price" for r in PRICE_REASONS}, **{r: "4_real_market" for r in MARKET_REASONS}}

DAY_WINDOW = 1                                   # src.fixture_identity.DAY_WINDOW (the settlement finder's +-1 day)
#: owner 2026-12-05 two-leg playoff guard: a reverse-order fixture of the same clubs (same league) whose AF kickoff is
#: within this of the stated kickoff makes the pick AF_FIXTURE_AMBIGUOUS (Liga MX Liguilla, AF 1653453 / 1653456, #173)
REVERSE_LEG_WINDOW = pd.Timedelta(hours=48)
#: API-Football statuses of a match that will not be played as scheduled
BAD_STATUS = {"PST", "CANC", "ABD", "SUSP", "AWD", "WO", "INT"}


def _approved_books() -> tuple[str, ...]:
    from src.bars_opt import oddsapi_prices as OP
    return tuple(OP.BOOK_ORDER) + tuple(OP.O1_FALLBACK_BOOKS)


#: provider spellings of the approved books -> the OddsAPI key (API-Football names props books "Bet365", "1xBet")
_BOOK_ALIAS = {"bet365": "bet365", "pinnacle": "pinnacle", "williamhill": "williamhill", "1xbet": "onexbet",
               "onexbet": "onexbet", "ladbrokes": "ladbrokes_uk", "ladbrokesuk": "ladbrokes_uk"}


def book_key(name) -> str:
    """The OddsAPI key of a bookmaker name ('' when blank). Unknown books keep their normalised spelling."""
    s = str(name or "").strip()
    if not s or s.lower() == "nan":
        return ""
    k = re.sub(r"[^a-z0-9]", "", s.lower())
    return _BOOK_ALIAS.get(k, s.lower())


#: a cross-book median is a real price only over at least this many NAMED books (src.btts_odds.book_label writes
#: "median:" + the sorted distinct book keys). Owner 2026-12-02 "Yes, 3+ books everywhere": 3 (was 2), the same
#: floor as src.market_anchor.MIN_BOOKS_FOR_MEDIAN.
MEDIAN_MIN_BOOKS = 3
#: owner 2026-12-02: a TEAM pick's price must be backed by at least this many two-sided books (its n_books)
MIN_BOOKS_TEAM = 3
#: PROPS ARE EXEMPT from the 3-book rule (owner 2026-12-02 "Keep props as no-stake learning picks"): props TOP-3
#: keeps its single named-book price, is always shown "no stake, learning only" (src/props_top3: stake 0,
#: STAKE_LABEL_DEFAULT) and is never staked. A props median label keeps the pre-2026-12-02 minimum of 2 named books.
PROPS_MEDIAN_MIN_BOOKS = 2


def median_books(label) -> list[str] | None:
    """The named books of a "median:a;b;c" label (None when the label is not a median)."""
    s = str(label or "").strip()
    if not s.lower().startswith("median"):
        return None
    _, _, rest = s.partition(":")
    return sorted({book_key(b) for b in rest.split(";") if book_key(b)})


#: entry-book capture (entry_bookmaker / entry_captured_at) started 2026-11-23. Owner 2026-11-29 ("(b) Full, old picks
#: exempt (Recommended)"): a candidate first seen BEFORE this instant that carries no entry_bookmaker is never
#: back-filled, so the named-book checks (NO_NAMED_BOOK and the book-based checks that hang on it: capture time /
#: captured after send, MARKET_NOT_OFFERED_BY_BOOK) do not block it. Everything else still blocks it: no AF fixture,
#: duplicates / stale event ids, no price, one-sided price. Any row carrying a named book is judged in full.
BOOK_CAPTURE_START = pd.Timestamp("2026-11-23", tz="UTC")


#: owner 2026-11-29 "Exempt props + fix data (Recommended)": props are not blocked as ONE_SIDED (see _two_sided).
PROPS_ONE_SIDED_EXEMPT = True


def book_exempt(r: dict) -> bool:
    """True when the row predates entry-book capture (first_seen_at < BOOK_CAPTURE_START) and has no entry_bookmaker."""
    raw = str(r.get("entry_bookmaker") or "").strip()
    if raw and raw.lower() != "nan":
        return False
    first = pd.to_datetime(r.get("first_seen_at"), utc=True, errors="coerce")
    return isinstance(first, pd.Timestamp) and pd.notna(first) and first < BOOK_CAPTURE_START


def _f(v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return float("nan")
    return x


def _ts(v) -> pd.Timestamp:
    t = pd.to_datetime(v, utc=True, errors="coerce")
    return t if isinstance(t, pd.Timestamp) else pd.NaT


# ── 1. API-Football fixtures ─────────────────────────────────────────────────────────────────────
class AFIndex:
    """API-Football fixtures (upcoming + played) and the league's club -> AF team id map."""

    def __init__(self, fixtures: pd.DataFrame, names: pd.DataFrame, league_ids: dict):
        f = fixtures.copy()
        f["fixture_id"] = f["fixture_id"].astype("int64")
        f["kickoff"] = pd.to_datetime(f["kickoff"], utc=True, errors="coerce")
        f["day"] = f["kickoff"].dt.tz_localize(None).dt.normalize()
        self.fx = f
        self.by_id = {int(r.fixture_id): r for r in f.itertuples(index=False)}
        self.by_league = {int(k): g for k, g in f.groupby("league_id")}
        self.league_ids = league_ids
        self.names: dict = {}                       # league -> {spelling: team id}
        for lg, g in names.groupby("league"):
            m: dict = {}
            for n, i in zip(g["name"], g["team_id"]):
                if pd.notna(i):
                    m.setdefault(str(n), set()).add(int(i))
            self.names[str(lg)] = {n: next(iter(ids)) for n, ids in m.items() if len(ids) == 1}
        self._memo: dict = {}

    @classmethod
    def load(cls, root: Path | None = None) -> "AFIndex":
        root = Path(root) if root else ROOT
        parts = []
        up = root / "output" / "collect" / "upcoming_fixtures.parquet"
        if up.exists():
            u = pd.read_parquet(up)
            u = pd.DataFrame({"fixture_id": u["fixture_id"], "league_id": u["league_id"],
                              "kickoff": pd.to_datetime(u["kickoff_ts"], unit="s", utc=True),
                              "status": u["status"].astype(str), "home_id": u["home_id"], "away_id": u["away_id"]})
            parts.append(u)
        cf = root / "output" / "strength" / "competition_fixtures.parquet"
        names = []
        if cf.exists():
            c = pd.read_parquet(cf, columns=["fixture_id", "league_id", "league", "date", "home_id", "home_name",
                                             "away_id", "away_name", "status"])
            parts.append(pd.DataFrame({"fixture_id": c["fixture_id"], "league_id": c["league_id"],
                                       "kickoff": pd.to_datetime(c["date"], utc=True, errors="coerce"),
                                       "status": c["status"].astype(str), "home_id": c["home_id"],
                                       "away_id": c["away_id"]}))
            for side in ("home", "away"):
                names.append(pd.DataFrame({"league": c["league"].astype(str), "name": c[f"{side}_name"].astype(str),
                                           "team_id": c[f"{side}_id"]}))
        # Provider fixture-list snapshots (server prematch capture, API-Football /fixtures by date). A match that
        # has kicked off has left upcoming_fixtures and is not yet in competition_fixtures; without this source a
        # real in-play / just-finished AF fixture read as NO_AF_FIXTURE (2026-11-29, 3 props picks). Lowest
        # priority: the latest capture per id, used only for ids the two sources above do not carry.
        snaps = sorted((root / "output" / "prematch" / "fixtures").glob("*/*.parquet"))
        if snaps:
            cols = ["captured_at_utc", "fixture_id", "league_id", "kickoff_utc", "status_short", "home_id", "away_id"]
            ps = pd.concat([pd.read_parquet(f, columns=cols) for f in snaps], ignore_index=True)
            ps = ps.dropna(subset=["fixture_id"]).sort_values("captured_at_utc").drop_duplicates("fixture_id", keep="last")
            parts.append(pd.DataFrame({"fixture_id": ps["fixture_id"], "league_id": ps["league_id"],
                                       "kickoff": pd.to_datetime(ps["kickoff_utc"], utc=True, errors="coerce"),
                                       "status": ps["status_short"].astype(str), "home_id": ps["home_id"],
                                       "away_id": ps["away_id"]}))
        ah = root / "output" / "af_history.parquet"
        if ah.exists():
            h = pd.read_parquet(ah, columns=["league", "home_team", "home_team_id", "away_team", "away_team_id"])
            for side in ("home", "away"):
                names.append(pd.DataFrame({"league": h["league"].astype(str), "name": h[f"{side}_team"].astype(str),
                                           "team_id": h[f"{side}_team_id"]}))
        fx = (pd.concat(parts, ignore_index=True) if parts
              else pd.DataFrame(columns=["fixture_id", "league_id", "kickoff", "status", "home_id", "away_id"]))
        # an upcoming row (exact kickoff) wins over a played row's date-only kickoff for the same id
        fx = fx.drop_duplicates("fixture_id", keep="first")
        nm = pd.concat(names, ignore_index=True) if names else pd.DataFrame(columns=["league", "name", "team_id"])
        nm = nm.dropna(subset=["team_id"]).drop_duplicates()
        from src import league_registry as LR
        ids = {}
        for e in LR.leagues() if callable(getattr(LR, "leagues", None)) else []:
            e = e if isinstance(e, dict) else getattr(e, "__dict__", {})
            if e.get("api_football_id") is not None:
                ids[str(e.get("name"))] = int(e["api_football_id"])
        return cls(fx, nm, ids)

    def league_id(self, league: str) -> int | None:
        lid = self.league_ids.get(str(league))
        if lid is None:
            try:
                from src import league_registry as LR
                e = LR.entry(str(league)) or {}
                lid = e.get("api_football_id")
            except Exception:                                          # noqa: BLE001
                lid = None
        return int(lid) if lid is not None else None

    def team_id(self, league: str, name: str) -> int | None:
        key = (str(league), str(name))
        if key in self._memo:
            return self._memo[key]
        pool = self.names.get(str(league), {})
        tid = pool.get(str(name))
        if tid is None and pool:
            from src.fixture_identity import _Clubs
            clubs = _Clubs(list(pool) + [str(name)])
            hits = {pool[n] for n in pool if clubs.same(str(name), n)}
            tid = next(iter(hits)) if len(hits) == 1 else None
        self._memo[key] = tid
        return tid

    @staticmethod
    def reverse_leg(g: pd.DataFrame, hid: int, aid: int, ko: pd.Timestamp) -> bool:
        """True when `g` (one league's AF fixtures) holds a fixture of `aid` v `hid` (the stated clubs in REVERSE
        order) whose AF kickoff lies within REVERSE_LEG_WINDOW of the stated kickoff `ko`."""
        rv = g[(g["home_id"] == aid) & (g["away_id"] == hid)]
        if rv.empty or pd.isna(ko):
            return False
        return bool(((rv["kickoff"] - ko).abs() <= REVERSE_LEG_WINDOW).any())

    def resolve(self, league: str, kickoff, home: str, away: str, af_fixture_id=None) -> dict:
        """{reason, af_fixture_id, af_kickoff_utc, af_status}; reason '' = exactly one real AF fixture."""
        ko = _ts(kickoff)
        out = {"reason": "", "af_fixture_id": None, "af_kickoff_utc": pd.NaT, "af_status": ""}
        if af_fixture_id not in (None, "") and str(af_fixture_id).strip().isdigit():
            r = self.by_id.get(int(str(af_fixture_id).strip()))
            if r is None:
                return out | {"reason": NO_AF_FIXTURE}
            # two-leg guard on the AF id path too (props): the reverse leg within 48 h of the stated kickoff (else
            # of this fixture's own kickoff) means the pick's quotes / label may belong to either leg
            g = self.by_league.get(int(r.league_id)) if pd.notna(r.league_id) else None
            if g is not None and self.reverse_leg(g, r.home_id, r.away_id, ko if pd.notna(ko) else r.kickoff):
                return out | {"reason": AF_AMBIGUOUS}
            cands = [r]
        else:
            lid = self.league_id(league)
            if lid is None:
                return out | {"reason": NO_LEAGUE_AF_ID}
            hid, aid = self.team_id(league, home), self.team_id(league, away)
            if hid is None or aid is None:
                return out | {"reason": AF_TEAM_UNRESOLVED}
            g = self.by_league.get(lid)
            if g is None or pd.isna(ko):
                return out | {"reason": NO_AF_FIXTURE}
            day = ko.tz_localize(None).normalize()
            m = g[(g["home_id"] == hid) & (g["away_id"] == aid) & ((g["day"] - day).abs() <= pd.Timedelta(days=DAY_WINDOW))]
            cands = list(m.itertuples(index=False))
            # two-leg guard (owner 2026-12-05, after #173): a REVERSE-order fixture of the same two clubs in the same
            # league within REVERSE_LEG_WINDOW of the stated kickoff (a two-leg playoff / Liguilla tie) means the
            # provider label may name either leg - alongside or instead of a stated-order match it is ambiguous
            if self.reverse_leg(g, hid, aid, ko):
                return out | {"reason": AF_AMBIGUOUS}
            if not cands:
                return out | {"reason": NO_AF_FIXTURE}
            if len(cands) > 1:
                return out | {"reason": AF_AMBIGUOUS}
        r = cands[0]
        out.update(af_fixture_id=int(r.fixture_id), af_kickoff_utc=r.kickoff, af_status=str(r.status))
        if str(r.status) in BAD_STATUS:
            return out | {"reason": AF_NOT_PLAYABLE}
        if pd.notna(ko) and pd.notna(r.kickoff) and abs((r.day - ko.tz_localize(None).normalize()).days) > DAY_WINDOW:
            return out | {"reason": AF_KICKOFF_MISMATCH}
        return out


# ── 4. captured book snapshots ───────────────────────────────────────────────────────────────────
TEAM_SNAP_MARKET = {"OU25": "OU25", "BTTS": "BTTS", "OVER15": "OU15", "OVER35": "OU35"}


class Snapshots:
    """First capture time of (book, league, match, market, side) in the team snapshots, and of (book, player_id,
    market, match_date) in the props quote history. Prices are never read."""

    def __init__(self, team: pd.DataFrame | None, props: pd.DataFrame | None, quotes: pd.DataFrame | None = None):
        self.team: dict = {}
        if team is not None and len(team):
            t = team.copy()
            t["k"] = list(zip(t["bookmaker"].map(book_key), t["league"].astype(str), t["match"].astype(str),
                              t["market"].astype(str), t["side"].astype(str)))
            t["ts"] = pd.to_datetime(t["snapshot_ts"], utc=True, errors="coerce")
            t["d"] = pd.to_datetime(t["match_date"], errors="coerce")
            for k, g in t.groupby("k"):
                self.team[k] = list(zip(g["d"], g["ts"]))
        self.props: dict = {}
        if props is not None and len(props):
            p = props.copy()
            p["ts"] = pd.to_datetime(p["snapshot_ts"], utc=True, errors="coerce")
            for k, g in p.groupby([p["bookmaker"].map(book_key), p["player_id"].astype(str), p["market"].astype(str)]):
                self.props[k] = list(zip(pd.to_datetime(g["match_date"], errors="coerce"), g["ts"]))
        # player_id -> the quoted (normalised) player names the props history itself attached to that id: the bridge
        # to the per-book quote log, which names players only (never guessed: no id in the history -> no bridge)
        self.pid_names: dict = {}
        if props is not None and len(props) and "player" in props.columns:
            for pid, n in zip(props["player_id"].astype(str).str.split(".").str[0], props["player"].astype(str)):
                if n and n.lower() != "nan":
                    self.pid_names.setdefault(pid, set()).add(n)
        # output/prop_quotes/<day>.csv: every per-book over/yes quote (OddsAPI + API-Football) with its book. The
        # props history drops the book of OddsAPI quotes, so without this only API-Football Bet365 could be matched.
        self.quotes: dict = {}
        if quotes is not None and len(quotes):
            q = quotes[quotes["side"].astype(str).str.lower().isin(("over", "yes"))].copy()
            q["ts"] = pd.to_datetime(q["snapshot_ts"], utc=True, errors="coerce")
            for k, g in q.groupby([q["bookmaker"].map(book_key), q["player"].astype(str), q["market"].astype(str)]):
                self.quotes[k] = list(zip(pd.to_datetime(g["match_date"], errors="coerce"), g["ts"]))

    @classmethod
    def load(cls, out_dir: Path | None = None, props_archive: bool = False) -> "Snapshots":
        """`props_archive=True` (the frozen-ledger scan) also reads output/player_prop_odds_history_archive/: the
        history is a ROLLING file (src/rolling_store) whose played match dates move there, so without it a frozen
        pick's evidence - its quote rows AND the player_id -> quoted-name bridge to prop_quotes/ - ages out and an
        already-passing pick flips to MARKET_NOT_OFFERED_BY_BOOK days later. The production gate keeps the live
        file only (default False): fresh candidates are upcoming matches, whose complete quote history the live
        file holds, so their verdicts stay exactly as before."""
        od = Path(out_dir) if out_dir else ROOT / "output"
        cols = ["snapshot_ts", "league", "match_date", "match", "bookmaker", "market", "side"]
        frames = []
        for p in [od / "book_odds_snapshots.csv"] + sorted((od / "book_odds_snapshots_archive").glob("*.csv")):
            if p.exists():
                try:
                    frames.append(pd.read_csv(p, usecols=lambda c: c in cols, dtype=str))
                except (ValueError, OSError) as e:
                    log.warning(f"[tip_truth] snapshot file {p.name} unreadable ({type(e).__name__})")
        team = pd.concat(frames, ignore_index=True) if frames else None
        props = None
        pp = od / "player_prop_odds_history.csv"
        pcols = ("snapshot_ts", "match_date", "market", "bookmaker", "player_id", "player")
        if props_archive:
            from src import rolling_store
            props = rolling_store.read_all(pp, usecols=lambda c: c in pcols, dtype=str)
            props = props.dropna(subset=["player_id"]) if "player_id" in props.columns else None
        elif pp.exists():
            props = pd.read_csv(pp, usecols=lambda c: c in pcols, dtype=str).dropna(subset=["player_id"])
        qf = []
        for p in sorted((od / "prop_quotes").glob("*.csv")):
            try:
                qf.append(pd.read_csv(p, usecols=lambda c: c in ("snapshot_ts", "match_date", "player", "market",
                                                                 "side", "bookmaker"), dtype=str))
            except (ValueError, OSError) as e:
                log.warning(f"[tip_truth] prop quote file {p.name} unreadable ({type(e).__name__})")
        quotes = pd.concat(qf, ignore_index=True) if qf else None
        return cls(team, props, quotes)

    def team_offered(self, book: str, league: str, home: str, away: str, market: str, side: str,
                     match_date, by: pd.Timestamp) -> bool:
        k = (book, str(league), f"{home} vs {away}", TEAM_SNAP_MARKET.get(str(market), str(market)), str(side))
        d = pd.to_datetime(str(match_date)[:10], errors="coerce")
        for sd, ts in self.team.get(k, []):
            if pd.notna(ts) and ts <= by and (pd.isna(d) or pd.isna(sd) or abs((sd - d).days) <= DAY_WINDOW):
                return True
        return False

    def prop_offered(self, book: str, player_id: str, market: str, match_date, by: pd.Timestamp) -> bool:
        d = pd.to_datetime(str(match_date)[:10], errors="coerce")
        pid = str(player_id).split(".")[0]
        seen = list(self.props.get((book, pid, str(market)), []))
        for name in self.pid_names.get(pid, ()):
            seen += self.quotes.get((book, name, str(market)), [])
        for sd, ts in seen:
            if pd.notna(ts) and ts <= by and (pd.isna(d) or pd.isna(sd) or abs((sd - d).days) <= DAY_WINDOW):
                return True
        return False


# ── the gate ─────────────────────────────────────────────────────────────────────────────────────
class TipTruth:
    """check(row, now, kind) -> (reason, info). kind 'team' (TOP-3 / side / HT tips keyed by league + clubs) or
    'props' (fixture_id = API-Football id). `bars_ok(league, market, side) -> bool` is the caller's own approved-bar
    test. It is NOT a truth check (owner 2026-11-28: a real market = the book quoted it); kept so callers can still
    pass it, it never blocks a tip."""

    def __init__(self, af: AFIndex, snaps: Snapshots, bars_ok=None, books: tuple | None = None):
        self.af, self.snaps, self.bars_ok = af, snaps, bars_ok
        self.books = tuple(books) if books is not None else _approved_books()

    @classmethod
    def load(cls, out_dir: Path | None = None, root: Path | None = None, bars_ok=None) -> "TipTruth":
        return cls(AFIndex.load(root), Snapshots.load(out_dir), bars_ok)

    def fixture(self, r: dict, kind: str = "team") -> dict:
        return self.af.resolve(r.get("league"), r.get("kickoff_utc") or r.get("match_date"),
                               r.get("home_team"), r.get("away_team"),
                               af_fixture_id=r.get("fixture_id") if kind == "props" else r.get("af_fixture_id"))

    def price(self, r: dict, now, kind: str = "team") -> str:
        if not _f(r.get("odds")) > 1.0:
            return NO_PRICE
        # owner 2026-12-02 "Yes, 3+ books everywhere" (1-2 books = unpriced) - TEAM markets only; props are exempt
        # ("Keep props as no-stake learning picks", see PROPS_MEDIAN_MIN_BOOKS)
        if kind == "team" and not _f(r.get("n_books")) >= MIN_BOOKS_TEAM:
            return UNDER_3_BOOKS
        raw = str(r.get("entry_bookmaker") or "").strip()
        if not raw or raw.lower() == "nan":
            if not book_exempt(r):
                return NO_BOOK
            # old pick (owner 2026-11-29): no book / capture-time checks; the two-sided check still applies
            return ONE_SIDED if not self._two_sided(r, kind) else ""
        books = median_books(raw)
        if books is not None:
            # the cross-book MEDIAN basis (coordinator 2026-11-24): today's engine median (2+ named books) and
            # PR #104's O/U 2.5 median of 3+ real books are both a real price; a "median" naming < 2 books is not
            if len(books) < (MEDIAN_MIN_BOOKS if kind == "team" else PROPS_MEDIAN_MIN_BOOKS):
                return MEDIAN_ONLY
        # owner 2026-11-28 (coordinator answer, the owner's words "a real captured named-book price", "as many
        # bookmakers as we can have"): ANY named bookmaker counts - no approved-order restriction. BOOK_NOT_APPROVED
        # stays only as a history reason of picks scanned before 2026-11-28.
        cap = _ts(r.get("entry_captured_at"))
        if pd.isna(cap):
            return NO_CAPTURE
        if not cap < _ts(now):
            return CAPTURED_LATE
        return "" if self._two_sided(r, kind) else ONE_SIDED

    @staticmethod
    def _two_sided(r: dict, kind: str) -> bool:
        if kind == "props":
            # owner 2026-11-29 "Exempt props + fix data (Recommended)": props TOP-3 is exempt from ONE_SIDED only -
            # an assumed_overround fair basis is allowed until the opposite (Under / No) side of props quotes is
            # captured and devigged two-sided (queued data fix). Every other rule still applies to props, and props
            # keep the "No stake: props not proven" label.
            return PROPS_ONE_SIDED_EXEMPT or str(r.get("fair_basis") or "") == "two_sided_devig"
        return _f(r.get("opposite_side_odds")) > 1.0

    def market(self, r: dict, kind: str = "team", now=None) -> str:
        # owner 2026-11-28: no approved-bar test here - a no-bar pick is shown with "No stake: no approved bar"
        if book_exempt(r):          # owner 2026-11-29: an old pick with no named book has no book to check
            return ""
        book = book_key(r.get("entry_bookmaker"))
        by = _ts(r.get("entry_captured_at"))
        med = median_books(r.get("entry_bookmaker"))
        if med is not None and kind != "props":
            # a median price: at least MEDIAN_MIN_BOOKS of its named books quoted that market / side in a snapshot
            n = sum(self.snaps.team_offered(b, r.get("league"), r.get("home_team"), r.get("away_team"),
                                            r.get("market"), r.get("side"), r.get("match_date"), by) for b in med)
            return "" if n >= MEDIAN_MIN_BOOKS else NOT_OFFERED
        if kind == "props":
            # props: the quote log rows are written when the provider answer is stored, minutes after the answer's
            # fetch time (= entry_captured_at), so the book must have quoted it in a snapshot at or before the
            # FREEZE / SEND time (rule 3 already holds the capture before it). A "tie:A;B" price: any named book.
            pby = _ts(now) if pd.notna(_ts(now)) else by
            raw = str(r.get("entry_bookmaker") or "").strip()
            books = [book_key(b) for b in (raw[4:].split(";") if raw.lower().startswith("tie:") else [raw])]
            hit = any(self.snaps.prop_offered(b, r.get("player_id"), r.get("market"), r.get("match_date"), pby)
                      for b in books if b)
        else:
            hit = self.snaps.team_offered(book, r.get("league"), r.get("home_team"), r.get("away_team"),
                                          r.get("market"), r.get("side"), r.get("match_date"), by)
        return "" if hit else NOT_OFFERED

    def check(self, r: dict, now, kind: str = "team") -> tuple[str, dict]:
        """(first failing reason or '', fixture info). Order: 1 real fixture, 3 real price, 4 real market (2 is
        a property of a SET of tips: dedupe())."""
        info = self.fixture(r, kind)
        if info["reason"]:
            return info["reason"], info
        why = self.price(r, now, kind) or self.market(r, kind, now)
        return why, info

    def gate(self, df: pd.DataFrame, now, kind: str = "team", prior: set | None = None,
             key_cols=("market", "side")) -> pd.DataFrame:
        """`df` + columns truth_reason, canonical_match (AF fixture id), af_kickoff_utc. Rows failing 1/3/4 carry
        their reason; among the rest, dedupe() flags stale event ids and duplicate (match, market, side) picks
        (including against `prior`: keys already frozen / sent). Pure apart from logging."""
        d = df.copy()
        reasons, canon, afko = [], [], []
        for r in d.to_dict("records"):
            why, info = self.check(r, r.get("_now") or now, kind)
            reasons.append(why)
            canon.append("" if info["af_fixture_id"] is None else f"af:{info['af_fixture_id']}")
            afko.append(info["af_kickoff_utc"])
        d["truth_reason"], d["canonical_match"], d["af_kickoff_utc"] = reasons, canon, afko
        return dedupe(d, prior, key_cols)


def dedupe(d: pd.DataFrame, prior: set | None = None, key_cols=("market", "side"), event_col="fixture_id",
           order_col: str | None = None) -> pd.DataFrame:
    """Rule 2 on rows already carrying canonical_match / af_kickoff_utc / truth_reason. Per canonical match only
    the provider event whose kickoff is closest to the AF kickoff feeds tips (others: STALE_EVENT_ID); then one
    row per (canonical match, *key_cols) - the first in `order_col` order (else row order) - and none whose key
    is in `prior` (DUPLICATE_MATCH_PICK)."""
    d = d.copy()
    prior = set(prior or ())
    live = d[(d["truth_reason"] == "") & (d["canonical_match"] != "")]
    if event_col in d.columns and len(live):
        ko = pd.to_datetime(live["kickoff_utc"], utc=True, errors="coerce")
        afk = pd.to_datetime(live["af_kickoff_utc"], utc=True, errors="coerce")
        gap = (ko - afk).abs()
        for cm, g in live.assign(_gap=gap).groupby("canonical_match"):
            ev = g.groupby(g[event_col].astype(str))["_gap"].min().sort_values(kind="mergesort")
            if len(ev) > 1 and pd.notna(ev.iloc[0]):          # stale only against a known AF kickoff
                keep = ev.index[0]
                stale = g.index[g[event_col].astype(str) != keep]
                d.loc[stale, "truth_reason"] = STALE_EVENT
    seen = set(prior)
    idx = d.index if order_col is None else d.sort_values(order_col, kind="mergesort").index
    for i in idx:
        if d.at[i, "truth_reason"] or not d.at[i, "canonical_match"]:
            continue
        k = (d.at[i, "canonical_match"],) + tuple(str(d.at[i, c]) for c in key_cols)
        if k in seen:
            d.at[i, "truth_reason"] = DUPLICATE
        else:
            seen.add(k)
    return d


def pick_keys(d: pd.DataFrame, key_cols=("market", "side")) -> set:
    """(canonical match, *key_cols) of the rows that passed the gate."""
    ok = d[(d["truth_reason"] == "") & (d["canonical_match"] != "")]
    return {(cm,) + tuple(str(x) for x in rest) for cm, *rest in
            zip(ok["canonical_match"], *[ok[c] for c in key_cols])}


def log_blocks(d: pd.DataFrame, who: str) -> None:
    """One log line per blocked tip (reason only; never a price)."""
    for r in d[d["truth_reason"] != ""].to_dict("records"):
        log.warning(f"[tip_truth] BLOCK {who}: {r.get('league')} {r.get('home_team')} v {r.get('away_team')} "
                    f"{r.get('market')} {r.get('side', '')} - {r['truth_reason']}")


# ── loading (production) and the test seam ──────────────────────────────────────────────────────
#: tests/conftest.py installs a pass-all factory so the many synthetic-fixture tests of the TOP-3 / props / notifier
#: paths keep testing what they test; tests/test_tip_truth.py exercises the real gate. Production never sets it.
_factory = None


#: WHICH GATE PRODUCTION RUNS. 2026-11-29 morning (coordinator, owner away) production ran RULE 2 ONLY (DedupeOnly).
#: Owner 2026-11-29 decision "(b) Full, old picks exempt (Recommended)": the FULL fail-closed gate (rules 1-4) serves,
#: with the named-book checks waived only for candidates first seen before entry-book capture (book_exempt).
FULL_GATE = True


def _fi_key(league, home, away, day) -> str:
    from src import team_names as TN
    return f"fi:{league}|{TN.norm(str(home))}|{TN.norm(str(away))}|{day}"


class DedupeOnly(TipTruth):
    """Rule 2 only. Never blocks on rules 1 / 3 / 4. Canonical match = its API-Football fixture when it resolves
    ("af:<id>"), else the club identity of src.fixture_identity: same league, same clubs (team_names.norm), kickoff
    dates within DAY_WINDOW - clustered with the keys already frozen / sent (`prior`), so a second provider event id
    of the same match one day later is the same match."""

    @classmethod
    def load(cls, out_dir: Path | None = None, root: Path | None = None, bars_ok=None) -> "DedupeOnly":
        try:
            af = AFIndex.load(root)
        except Exception as e:                                         # noqa: BLE001  (identity only: never blocks)
            log.warning(f"[tip_truth] AF fixtures unreadable ({type(e).__name__}) - club identity only")
            af = AFIndex(pd.DataFrame(columns=["fixture_id", "league_id", "kickoff", "status", "home_id", "away_id"]),
                         pd.DataFrame(columns=["league", "name", "team_id"]), {})
        return cls(af, Snapshots(None, None), bars_ok)

    def check(self, r: dict, now, kind: str = "team") -> tuple[str, dict]:
        try:
            info = self.fixture(r, kind)
        except Exception:                                              # noqa: BLE001
            info = {"reason": "x"}
        if info.get("reason"):
            info = {"af_fixture_id": None, "af_kickoff_utc": pd.NaT, "af_status": ""}
        return "", {**info, "reason": ""}

    def gate(self, df: pd.DataFrame, now, kind: str = "team", prior: set | None = None,
             key_cols=("market", "side")) -> pd.DataFrame:
        d = df.copy()
        canon, afko = [], []
        for r in d.to_dict("records"):
            _why, info = self.check(r, r.get("_now") or now, kind)
            if info["af_fixture_id"] is not None:
                canon.append(f"af:{info['af_fixture_id']}")
            elif kind == "props" and str(r.get("fixture_id") or "").strip():
                canon.append(f"af:{str(r['fixture_id']).split('.')[0]}")      # props: fixture_id IS the AF id
            else:
                day = pd.to_datetime(r.get("kickoff_utc") or r.get("match_date"), utc=True, errors="coerce")
                canon.append(_fi_key(r.get("league"), r.get("home_team"), r.get("away_team"),
                                     day.strftime("%Y-%m-%d") if pd.notna(day) else ""))
            afko.append(info["af_kickoff_utc"])
        d["truth_reason"], d["canonical_match"], d["af_kickoff_utc"] = "", canon, afko
        d["canonical_match"] = _cluster_fi(d["canonical_match"].tolist(), prior)
        return dedupe(d, prior, key_cols)


def _cluster_fi(keys: list, prior: set | None) -> list:
    """Map every "fi:league|home|away|day" key to the earliest key of the same league + clubs whose day is within
    DAY_WINDOW (the prior keys included), so one match under two event ids / dates is one canonical match."""
    pool = sorted({k for k in keys if str(k).startswith("fi:")}
                  | {p[0] for p in (prior or ()) if str(p[0]).startswith("fi:")})
    rep = {}
    by_pair: dict = {}
    for k in pool:
        pair, _, day = k.rpartition("|")
        by_pair.setdefault(pair, []).append((pd.to_datetime(day, errors="coerce"), k))
    for pair, items in by_pair.items():
        items.sort(key=lambda t: (pd.Timestamp.max if pd.isna(t[0]) else t[0], t[1]))
        head_day, head = items[0]
        for day, k in items:
            if pd.notna(day) and pd.notna(head_day) and (day - head_day).days > DAY_WINDOW:
                head_day, head = day, k
            rep[k] = head
    return [rep.get(k, k) for k in keys]


def default(out_dir: Path | None = None, root: Path | None = None, bars_ok=None):
    """The production gate: DedupeOnly while FULL_GATE is off (never raises), else TipTruth.load (raises when it
    cannot load: every caller then freezes / sends NOTHING)."""
    if _factory is not None:
        return _factory(out_dir=out_dir, root=root, bars_ok=bars_ok)
    if not FULL_GATE:
        return DedupeOnly.load(out_dir, root, bars_ok)
    return TipTruth.load(out_dir, root, bars_ok)


class PassAll:
    """Test double: every tip is a real fixture of its own provider event; rule 2 still applies."""

    def fixture(self, r: dict, kind: str = "team") -> dict:
        return {"reason": "", "af_fixture_id": None, "af_kickoff_utc": pd.NaT, "af_status": ""}

    def check(self, r: dict, now, kind: str = "team") -> tuple[str, dict]:
        return "", self.fixture(r, kind)

    def gate(self, df: pd.DataFrame, now, kind: str = "team", prior: set | None = None,
             key_cols=("market", "side")) -> pd.DataFrame:
        d = df.copy()
        d["truth_reason"] = ""
        d["canonical_match"] = ["ev:" + str(x) for x in d["fixture_id"]] if "fixture_id" in d.columns else ""
        d["af_kickoff_utc"] = d["kickoff_utc"] if "kickoff_utc" in d.columns else pd.NaT
        return dedupe(d, prior, key_cols)


def prior_keys(truth, d: pd.DataFrame, kind: str = "team", key_cols=("market", "side")) -> set:
    """(canonical match, *key_cols) of tips ALREADY frozen / sent (their price status does not matter: a second
    tip on the same match x market x side is a duplicate either way)."""
    if d is None or d.empty:
        return set()
    g = truth.gate(d, None, kind, key_cols=key_cols)
    g = g[g["canonical_match"] != ""]
    return {(cm,) + tuple(str(x) for x in rest) for cm, *rest in zip(g["canonical_match"], *[g[c] for c in key_cols])}


# ── scan of the frozen ledgers (data truth rule 18 + the owner's per-failure counts) ───────────────────────────────
LEDGERS = {"top3": ("top3_league_ledger.csv", "team", ("market", "side")),
           "props_top3": ("props_top3_ledger.csv", "props", ("player_id", "market"))}
CORRECTIONS = Path("output") / "corrections" / "tip_truth_corrections.csv"
CORR_COLS = ["pick_id", "ledger", "league_week_id", "league", "home_team", "away_team", "market", "selection",
             "truth_check", "truth_reason", "action", "owner_action", "decided_at", "note"]


def _bars_for(kind: str, root: Path):
    if kind == "props":
        from src import props_top3 as PT
        return PT.truth_bars_ok
    from src import top3_league as TL
    return TL.truth_bars_ok(TL.bars_context(root))


def scan(root: Path | None = None, out_dir: Path | None = None) -> pd.DataFrame:
    """Every frozen TOP-3 / props TOP-3 pick with its truth verdict AT ITS ISSUE TIME (price captured before issue),
    rule 2 applied in issue order across the whole ledger. Columns: ledger, pick_id, ..., truth_reason, truth_check."""
    root = Path(root) if root else ROOT
    od = Path(out_dir) if out_dir else root / "output"
    af = AFIndex.load(root)
    snaps = Snapshots.load(od, props_archive=True)       # a frozen pick's evidence must not age out
    out = []
    for name, (fname, kind, keys) in LEDGERS.items():
        p = od / fname
        if not p.exists():
            continue
        d = pd.read_csv(p, dtype=str).fillna("")
        if d.empty:
            continue
        t = (TipTruth if FULL_GATE else DedupeOnly)(af, snaps, _bars_for(kind, root))
        d["_now"] = d["issued_at"]
        g = t.gate(d.sort_values(["issued_at", "pick_id"], kind="mergesort"), None, kind, key_cols=keys)
        # every check on its own (the owner's per-failure counts), not only the first failing one - reported, and
        # judged by data truth 18 only while the full gate serves (FULL_GATE); rule 2 is judged always
        recs = g.to_dict("records")
        g["fixture_reason"] = [t.fixture(r, kind)["reason"] for r in recs]
        g["price_reason"] = [t.price(r, r["issued_at"], kind) for r in recs]
        g["market_reason"] = [t.market(r, kind, r["issued_at"]) for r in recs]
        g["ledger"] = name
        g["selection"] = g["side"] if kind == "team" else g.get("player_name", g["player_id"])
        out.append(g)
    if not out:
        return pd.DataFrame(columns=["ledger", "pick_id", "truth_reason", "truth_check"])
    res = pd.concat(out, ignore_index=True)
    res["truth_check"] = res["truth_reason"].map(lambda r: CHECK_OF.get(r, "") if r else "")
    return res.drop(columns=["_now"], errors="ignore")


def read_corrections(root: Path | None = None) -> pd.DataFrame:
    p = (Path(root) if root else ROOT) / CORRECTIONS
    if not p.exists():
        return pd.DataFrame(columns=CORR_COLS)
    return pd.read_csv(p, dtype=str).fillna("")


def counts(res: pd.DataFrame) -> dict:
    """{ledger: {picks, pass, fail, by_check, by_reason}}."""
    out = {}
    for name, g in res.groupby("ledger"):
        bad = g[g["truth_reason"] != ""]
        each = {}
        for col in ("fixture_reason", "price_reason", "market_reason"):
            if col in g.columns:
                each[col] = {k: int(v) for k, v in g.loc[g[col] != "", col].value_counts().sort_index().items()}
        out[name] = {"picks": int(len(g)), "pass": int(len(g) - len(bad)), "fail": int(len(bad)), "each_check": each,
                     "by_check": {k: int(v) for k, v in bad["truth_check"].value_counts().sort_index().items()},
                     "by_reason": {k: int(v) for k, v in bad["truth_reason"].value_counts().sort_index().items()}}
    return out


def duplicate_picks(res: pd.DataFrame) -> pd.DataFrame:
    """Rule 2 on its own, whatever checks 1/3/4 say: picks that repeat an EARLIER pick's (canonical match, market,
    side) [props: (match, player, market)] in the same ledger. The canonical match is the AF fixture when resolved,
    else the src/fixture_identity group of the provider event ids (same league, same clubs, +-1 day)."""
    from src import fixture_identity as FI
    out = []
    for name, g in res.groupby("ledger"):
        g = g.sort_values(["issued_at", "pick_id"], kind="mergesort").copy()
        if name == "props_top3":
            g["_c"] = "af:" + g["fixture_id"].astype(str)
            keys = ["_c", "player_id", "market"]
        else:
            ref = [c if c else "oa:" + f for c, f in zip(g["canonical_match"], g["fixture_id"])]
            fx = pd.DataFrame({"fixture_ref": ref, "league_slug": g["league"].values, "league": g["league"].values,
                               "kickoff_utc": g["kickoff_utc"].values, "home_team": g["home_team"].values,
                               "away_team": g["away_team"].values})
            canon = FI.resolve_identities(fx).set_index("fixture_ref")["canonical_fixture_ref"]
            g["_c"] = [canon.get(r, r) for r in ref]
            keys = ["_c", "market", "side"]
        dup = g[g.duplicated(keys, keep="first")]
        out.append(dup.drop(columns="_c"))
    return pd.concat(out, ignore_index=True) if out else res.iloc[0:0]
