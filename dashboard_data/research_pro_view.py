"""Research & Pro outputs page (ADMIN, owner 2026-11-29): "the researches and pro tools must be readable as much as we
can in our dashboard admin pages".

VIEWER ONLY. Three sources, all read-only:
  * Pro's outputs as the server publishes them to the PRIVATE repo NevixAA/wowza-exec, branch pro-outputs, with the
    manifest pro_outputs_manifest.json (groups PUBLISHED / WITHHELD, as_of, producers, reason). Read through
    dashboard_data.core (exec_manifest / resolve_file: the existing read-only Streamlit secret PRICE_STORE_RO_TOKEN,
    sha256-checked against the manifest, never stale as current). No new secret.
  * config/research_tracker.json (the curated registry of research and Pro tools).
  * docs/*RESEARCH*.md (research write-ups), prices redacted.
PRICES NEVER REACH THE PAGE. The exec branch carries price columns (paper_1x2 o_* / m_* / c_* / overround, the
scoreboard's avg_odds / break_even, bet builder fair_odds ...). strip_frame / strip_obj drop every column or key that
names a price, odds, bookmaker, overround, closing line or price-derived EV; redact_prices removes '@1.91'-style prices
from text. tests/test_research_pro_view.py fails if one reaches a table.
BACKTESTS. The studies group (league_ratings, top_picks_weekly, research_index) are backtests: owner rule "backtests
prove nothing". They are shown only under the banner BACKTEST_BANNER, and today the server withholds them.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "config" / "research_tracker.json"
DOCS_GLOB = "docs/*RESEARCH*.md"
MISSING = "–"
BACKTEST_BANNER = "BACKTEST — not live proof"
BACKTEST_GROUPS = ("studies",)
#: the three sections v9's daily pack reads, shown first
NAMED = (("tip_scoreboard", "output/tip_scoreboard.json"), ("paper_1x2", "output/paper_1x2.csv"),
         ("bet_builder_daily", "output/bet_builder_daily.csv"))
MAX_ROWS = 500

#: a column / key that names a price, odds, a bookmaker, the overround, a closing line or a price-derived quantity
PRICE_RE = re.compile(r"(odds|price|overround|vig|book|clv|closing|break_?even|implied|fair|p_market|market_prob|"
                      r"^[omc]_(home|draw|away|over|under|yes|no)\b|(^|_)ev($|_)|(^|_)edge($|_))", re.I)
#: a price written in text: '@1.91', '@ 2.10'
TEXT_PRICE_RE = re.compile(r"@\s?\d+(?:[.,]\d+)?")


def is_price_key(k) -> bool:
    return bool(PRICE_RE.search(str(k)))


def strip_frame(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None:
        return pd.DataFrame()
    return df[[c for c in df.columns if not is_price_key(c)]]


def strip_obj(obj):
    """The object with every price-named key removed, at every depth."""
    if isinstance(obj, dict):
        return {k: strip_obj(v) for k, v in obj.items() if not is_price_key(k)}
    if isinstance(obj, list):
        return [strip_obj(v) for v in obj]
    return obj


def redact_prices(text: str) -> str:
    return TEXT_PRICE_RE.sub("@[price hidden]", text or "")


# ── manifest ─────────────────────────────────────────────────────────────────────────────────────
def manifest_frame(man: dict | None) -> pd.DataFrame:
    cols = ["Group", "Status", "Class", "As of", "Files", "Max age h", "Producers", "Reason / note"]
    rows = []
    for g, v in ((man or {}).get("groups") or {}).items():
        rows.append({"Group": g, "Status": v.get("status") or MISSING, "Class": v.get("class") or MISSING,
                     "As of": str(v.get("as_of") or MISSING)[:16].replace("T", " "),
                     "Files": v.get("n_files") if v.get("n_files") is not None else MISSING,
                     "Max age h": v.get("max_age_hours") if v.get("max_age_hours") is not None else MISSING,
                     "Producers": ", ".join(v.get("producers") or []) or "none on the server",
                     "Reason / note": " · ".join(str(x) for x in (v.get("reason"), v.get("note")) if x) or MISSING})
    return pd.DataFrame(rows, columns=cols)


def published_files(man: dict | None, group: str) -> list[str]:
    return sorted(f for f, m in ((man or {}).get("files") or {}).items() if m.get("group") == group)


def group_status(man: dict | None, group: str) -> tuple[str, str]:
    g = ((man or {}).get("groups") or {}).get(group) or {}
    return (g.get("status") or "NOT LISTED"), (g.get("reason") or "")


# ── readers (fetch injected: tests never touch the network) ───────────────────────────────────────
def exec_manifest() -> tuple[dict | None, str]:
    """(manifest, why) of the Pro server copy (dashboard_data.core: existing read-only secret, freshness checked)."""
    from dashboard_data import core
    return core.exec_manifest("pro")


def fetch_pro(rel: str):
    """Local path of one PUBLISHED Pro file (sha256-checked by dashboard_data.core), or None."""
    from dashboard_data import core
    return core.resolve_file("pro", rel)


def read_published(rel: str, fetch) -> tuple[object | None, str]:
    """(DataFrame for .csv / object for .json, problem). `fetch(rel)` -> local Path or None (core.resolve_file)."""
    p = fetch(rel)
    if p is None:
        return None, f"{rel}: not readable from the Pro server copy"
    try:
        if rel.endswith(".csv"):
            return strip_frame(pd.read_csv(p, dtype=str, keep_default_na=False)), ""
        if rel.endswith(".json"):
            return strip_obj(json.loads(Path(p).read_text(encoding="utf-8"))), ""
    except (OSError, ValueError) as e:
        return None, f"{rel}: cannot be read ({type(e).__name__})"
    return None, f"{rel}: not a table or JSON file"


def flatten(obj, prefix: str = "") -> pd.DataFrame:
    """A JSON object as (Key, Value) rows; lists of scalars joined, lists of objects counted."""
    rows = []

    def walk(o, p):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{p}.{k}" if p else str(k))
        elif isinstance(o, list):
            if all(not isinstance(x, (dict, list)) for x in o):
                rows.append({"Key": p, "Value": ", ".join(MISSING if x is None else str(x) for x in o) or MISSING})
            else:
                rows.append({"Key": p, "Value": f"{len(o)} entries"})
        else:
            rows.append({"Key": p, "Value": MISSING if o is None else str(o)})
    walk(obj, prefix)
    return pd.DataFrame(rows, columns=["Key", "Value"])


def records_frame(obj) -> pd.DataFrame | None:
    """The first list of objects found at the top level of a JSON object, as a table (price keys already gone)."""
    if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
        return pd.DataFrame(obj)
    if isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                return pd.DataFrame(v)
    return None


SCORE_METRICS = ["settled", "won", "hit_rate", "model_claimed", "expected_wins", "units", "roi", "roi_ci90",
                 "z_actual_vs_claimed"]


def scoreboard_frame(sb: dict | None) -> pd.DataFrame:
    """Pro's tip scoreboard (already price-stripped): one row per section x slice (headline, paper leagues, by pick)."""
    cols = ["Section", "Slice"] + SCORE_METRICS
    rows = []
    for sec, label in (("one_x_two", "1X2 tips"), ("bet_builder", "Bet Builder")):
        s = (sb or {}).get(sec) or {}
        slices = [("headline", s.get("headline")), ("paper leagues", s.get("paper_leagues"))]
        slices += [(f"pick {k}", v) for k, v in (s.get("by_pick") or {}).items()]
        for name, d in slices:
            if not isinstance(d, dict):
                continue
            r = {"Section": label, "Slice": name}
            for m in SCORE_METRICS:
                v = d.get(m)
                r[m] = (MISSING if v is None else
                        (f"{v[0]:+.3f} … {v[1]:+.3f}" if isinstance(v, list) and len(v) == 2 else str(v)))
            rows.append(r)
    return strip_frame(pd.DataFrame(rows, columns=cols))


# ── research library ─────────────────────────────────────────────────────────────────────────────
def tracker_frame(doc: dict | None) -> pd.DataFrame:
    cols = ["Tool", "Repo", "Schedule", "Purpose", "Record file", "Workflows"]
    repos = (doc or {}).get("repos") or {}
    rows = [{"Tool": t.get("name") or t.get("id"), "Repo": (repos.get(t.get("repo")) or {}).get("label") or t.get("repo"),
             "Schedule": t.get("schedule") or MISSING, "Purpose": t.get("purpose") or MISSING,
             "Record file": ((t.get("record") or {}).get("path")) or MISSING,
             "Workflows": ", ".join(t.get("workflows") or []) or MISSING} for t in (doc or {}).get("tools") or []]
    return pd.DataFrame(rows, columns=cols)


def research_docs(root: Path | None = None) -> dict[str, str]:
    """{relative path: text with prices redacted} of docs/*RESEARCH*.md."""
    r = Path(root) if root else ROOT
    out = {}
    for p in sorted(r.glob(DOCS_GLOB)):
        try:
            out[p.relative_to(r).as_posix()] = redact_prices(p.read_text(encoding="utf-8"))
        except OSError:
            continue
    return out


def price_columns_left(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if is_price_key(c)]
