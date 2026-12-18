"""The API-Football injury list of every props fixture, as the props run fetched it (schema pil/1.0).

Owner 2026-12-18, "injured or missing players never get picks". The props run asks /injuries?fixture=<id> for every
slate fixture (player_model/predict.py, api_football.get_fixture_injury_list) and skips a listed player's tips. This
module writes those same lists, unchanged, so the product can apply the same rule to the app's player picks and
pick accuracy (wowza-product availability.listed_out). Nothing is decided here; no tip, probability or ledger row
changes.

    output/props_injuries/<YYYY-MM>/<kickoff day UTC>.csv

* ONE LIST PER FIXTURE: the latest provider answer fetched before kickoff. A fixture fetched again replaces its rows;
  a fixture whose fetch failed this run keeps its previous rows. After kickoff a fixture leaves the slate, so its last
  pre-kickoff list stays as it was.
* A fetched list with nobody on it is one row with n_entries 0 and empty player fields ("nobody listed" is a real
  answer, different from "no list").
* first_seen_at: the earliest stored fetch in which the player was on this fixture's list (carried across rewrites).
* Missing values stay empty. Never raises into the serve loop (the caller guards too).
  PROPS_INJURY_LISTS=off switches the writer off.

    python -m player_model.props_injury_lists validate      # schema / uniqueness / pre-kickoff check
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import config

SCHEMA = "pil/1.0"
DIR_NAME = "props_injuries"
SOURCE = "api-football"
COLUMNS = ["schema", "fixture_id", "league", "kickoff_utc", "n_entries", "team_id", "team_name", "player_id",
           "player_name", "type", "reason", "first_seen_at", "fetched_at", "source"]
_TS = "%Y-%m-%dT%H:%M:%SZ"


def enabled() -> bool:
    return os.getenv("PROPS_INJURY_LISTS", "").strip().lower() not in ("off", "0", "false", "no")


def root() -> Path:
    return config.OUTPUT_DIR / DIR_NAME


def _utc(v) -> pd.Timestamp | None:
    if v is None or (isinstance(v, float) and v != v) or str(v).strip() in ("", "nan", "NaT", "None"):
        return None
    t = pd.to_datetime(str(v), utc=True, errors="coerce")
    return None if pd.isna(t) else t


def _z(t: pd.Timestamp | None) -> str:
    return "" if t is None else t.strftime(_TS)


def _int_str(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    return str(int(f)) if f == f else ""


def _txt(v) -> str:
    return "" if v is None or (isinstance(v, float) and v != v) else str(v)


def _slate(slate: pd.DataFrame) -> dict[int, dict]:
    """fixture id -> {league, kickoff (Timestamp | None), day 'YYYY-MM-DD' | None} from the run's slate rows."""
    out: dict[int, dict] = {}
    for r in slate.to_dict("records"):
        fid = _int_str(r.get("fixture_id"))
        if not fid or int(fid) in out:
            continue
        ko = _utc(r.get("kickoff_utc"))
        day = ko.strftime("%Y-%m-%d") if ko is not None else (str(r.get("date"))[:10] if _txt(r.get("date")) else None)
        out[int(fid)] = {"league": _txt(r.get("league")), "kickoff": ko, "day": day}
    return out


def rows_for(fid: int, lst: dict, meta: dict, fetched: str) -> list[dict]:
    base = {"schema": SCHEMA, "fixture_id": str(fid), "league": meta.get("league", ""),
            "kickoff_utc": _z(meta.get("kickoff")), "n_entries": str(len(lst.get("entries") or [])),
            "fetched_at": fetched, "source": SOURCE}
    ents = lst.get("entries") or []
    if not ents:
        return [{**{c: "" for c in COLUMNS}, **base}]
    return [{**base, "team_id": _int_str(e.get("team_id")), "team_name": _txt(e.get("team_name")),
             "player_id": _int_str(e.get("player_id")), "player_name": _txt(e.get("player_name")),
             "type": _txt(e.get("type")), "reason": _txt(e.get("reason")), "first_seen_at": fetched}
            for e in ents]


def _read(p: Path) -> pd.DataFrame:
    if not p.exists():
        return pd.DataFrame(columns=COLUMNS)
    d = pd.read_csv(p, dtype=str, keep_default_na=False)
    return d.reindex(columns=COLUMNS, fill_value="")


def _write(p: Path, d: pd.DataFrame) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".csv.tmp")
    d.to_csv(tmp, index=False, columns=COLUMNS, lineterminator="\n")
    os.replace(tmp, p)


def record(lists: dict, slate: pd.DataFrame, now: datetime | None = None) -> str:
    """Write the lists fetched this run ({fixture_id: get_fixture_injury_list answer}). `slate` = the run's fixture
    rows (fixture_id, league, kickoff_utc, date). Returns a one-line summary."""
    if not enabled():
        return "off (PROPS_INJURY_LISTS=off)"
    now_t = pd.Timestamp(now or datetime.now(timezone.utc))
    now_t = now_t.tz_localize("UTC") if now_t.tzinfo is None else now_t.tz_convert("UTC")
    meta = _slate(slate)
    by_day: dict[str, list[tuple[int, list[dict]]]] = {}
    skipped = {"no_kickoff_day": 0, "not_before_kickoff": 0}
    for fid, lst in (lists or {}).items():
        fid = int(fid)
        m = meta.get(fid) or {}
        if not m.get("day"):
            skipped["no_kickoff_day"] += 1
            continue
        fetched_t = _utc(lst.get("fetched_at")) or now_t
        if m.get("kickoff") is not None and not fetched_t < m["kickoff"]:
            skipped["not_before_kickoff"] += 1
            continue
        by_day.setdefault(m["day"], []).append((fid, rows_for(fid, lst, m, _z(fetched_t))))
    n_rows = n_fx = 0
    for day, items in sorted(by_day.items()):
        p = root() / day[:7] / f"{day}.csv"
        old = _read(p)
        mine = {str(f) for f, _ in items}
        first = {(r["fixture_id"], r["player_id"]): r["first_seen_at"]
                 for r in old.to_dict("records") if r["player_id"] and r["fixture_id"] in mine}
        new_rows = []
        for f, rows in items:
            for r in rows:
                fs = first.get((r["fixture_id"], r["player_id"])) if r["player_id"] else None
                if fs and (not r["first_seen_at"] or fs < r["first_seen_at"]):
                    r["first_seen_at"] = fs
                new_rows.append(r)
        keep = old[~old["fixture_id"].isin(mine)]
        out = pd.concat([keep, pd.DataFrame(new_rows, columns=COLUMNS)], ignore_index=True)
        # by fixture, then player; a fixture's empty-list row (no player id) sorts first (na_position)
        out = out.assign(_f=pd.to_numeric(out["fixture_id"], errors="coerce"),
                         _p=pd.to_numeric(out["player_id"], errors="coerce")) \
            .sort_values(["_f", "_p"], kind="mergesort", na_position="first").drop(columns=["_f", "_p"])
        _write(p, out)
        n_rows += len(new_rows)
        n_fx += len(items)
    return (f"{n_fx} fixture list(s), {n_rows} row(s) -> {root()}"
            + "".join(f"; {v} skipped: {k}" for k, v in skipped.items() if v))


def validate(base: Path | None = None) -> list[str]:
    """Problems of the stored files (empty = clean)."""
    base = base or root()
    probs: list[str] = []
    for p in sorted(base.glob("*/*.csv")):
        d = pd.read_csv(p, dtype=str, keep_default_na=False)
        rel = p.relative_to(base).as_posix()
        if list(d.columns) != COLUMNS:
            probs.append(f"{rel}: header {list(d.columns)}")
            continue
        if (d["schema"] != SCHEMA).any() or (d["source"] != SOURCE).any():
            probs.append(f"{rel}: schema/source")
        if p.stem[:7] != p.parent.name:
            probs.append(f"{rel}: month folder")
        listed = d[d["player_id"] != ""]
        if listed.duplicated(["fixture_id", "player_id"]).any():
            probs.append(f"{rel}: duplicate fixture x player")
        for fid, g in d.groupby("fixture_id"):
            n = {x for x in g["n_entries"]}
            if len(n) != 1 or int(next(iter(n)) or -1) != int((g["player_id"] != "").sum()):
                probs.append(f"{rel}: fixture {fid} n_entries does not match its rows")
            if g["fetched_at"].nunique() != 1:
                probs.append(f"{rel}: fixture {fid} mixes fetches")
        ko = pd.to_datetime(d["kickoff_utc"].replace("", None), utc=True, errors="coerce")
        fa = pd.to_datetime(d["fetched_at"], utc=True, errors="coerce")
        if fa.isna().any():
            probs.append(f"{rel}: fetched_at missing")
        if (ko.notna() & fa.notna() & (fa >= ko)).any():
            probs.append(f"{rel}: a list fetched at / after kickoff")
        if ko.notna().any() and (ko.dropna().dt.strftime("%Y-%m-%d") != p.stem).any():
            probs.append(f"{rel}: a kickoff outside the file's day")
    return probs


if __name__ == "__main__":
    if sys.argv[1:2] == ["validate"]:
        pr = validate()
        print("\n".join(pr) if pr else "props injury lists: clean")
        sys.exit(1 if pr else 0)
    print(__doc__)
