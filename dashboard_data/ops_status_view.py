"""Migration page (ADMIN) - Plan B progress, the server's jobs and what is still on GitHub (owner 2026-11-29).

VIEWER ONLY. Two committed files, both mirrored to the slim app like any other output:
  * output/ops_status.json   written HOURLY on the Wowza server by scripts/ops_status.py (systemd job v9_ops_status,
                             pushed to main with [skip ci]); schema wowza.ops_status/1. Names, results, times, counts,
                             disk %, RAM GB only - never an IP, hostname, path, key or token.
  * config/plan_b_steps.json the 7 Plan B steps with status and note, updated BY HAND.
Pure builders; nothing here fetches or writes anything. A missing value stays missing ('–'), never 0.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / "output" / "ops_status.json"
STEPS = ROOT / "config" / "plan_b_steps.json"
STATUS_SCHEMA = "wowza.ops_status/1"
STEPS_SCHEMA = "wowza.plan_b_steps/1"
STEP_STATES = ("done", "running", "waiting", "planned")
STALE_AFTER_H = 2.5          # the job runs hourly; two missed runs = stale
MISSING = "–"


def _read(path: Path, schema: str) -> tuple[dict | None, str]:
    """(document, problem). problem '' when the document is readable and of the expected schema."""
    p = Path(path)
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"{p.parent.name}/{p.name} is absent"
    except (OSError, ValueError) as e:
        return None, f"{p.parent.name}/{p.name} cannot be read ({type(e).__name__})"
    if not isinstance(doc, dict) or doc.get("schema") != schema:
        return None, f"{p.parent.name}/{p.name} is not a {schema} document"
    return doc, ""


def load_status(path: Path | None = None) -> tuple[dict | None, str]:
    return _read(path or STATUS, STATUS_SCHEMA)


def load_steps(path: Path | None = None) -> tuple[dict | None, str]:
    doc, err = _read(path or STEPS, STEPS_SCHEMA)
    if doc is not None:
        bad = [s for s in doc.get("steps") or [] if s.get("status") not in STEP_STATES]
        if bad or not doc.get("steps"):
            return None, (f"config/{Path(path or STEPS).name}: unknown status "
                          + ", ".join(str(s.get("status")) for s in bad) if bad else "has no steps")
    return doc, err


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _pos(v) -> bool:
    n = _int(v)
    return n is not None and n > 0


def _t(v) -> pd.Timestamp | None:
    t = pd.to_datetime(v, utc=True, errors="coerce") if v else None
    return None if t is None or pd.isna(t) else t


def fmt_time(v) -> str:
    t = _t(v)
    return MISSING if t is None else f"{t:%d.%m %H:%M} UTC"


def age_hours(doc: dict, now) -> float | None:
    t = _t((doc or {}).get("generated_at_utc"))
    return None if t is None else (pd.Timestamp(now) - t).total_seconds() / 3600


def is_stale(doc: dict, now) -> bool:
    a = age_hours(doc, now)
    return a is None or a > STALE_AFTER_H


# ── steps ────────────────────────────────────────────────────────────────────────────────────────
def steps_frame(steps_doc: dict) -> pd.DataFrame:
    rows = [{"#": str(s.get("n", "")), "Step": s.get("step") or MISSING, "Status": s.get("status"),
             "Note": s.get("note") or ""} for s in (steps_doc or {}).get("steps") or []]
    return pd.DataFrame(rows, columns=["#", "Step", "Status", "Note"])


def steps_done(steps_doc: dict) -> tuple[int, int]:
    st = [s.get("status") for s in (steps_doc or {}).get("steps") or []]
    return sum(1 for s in st if s == "done"), len(st)


# ── server ───────────────────────────────────────────────────────────────────────────────────────
def _state(j: dict) -> str:
    if j.get("running"):
        return "running"
    r = j.get("last_result")
    if r is None:
        return "never run"
    return "OK" if r == "success" else f"FAILED ({r})"


def jobs_frame(doc: dict) -> pd.DataFrame:
    """One row per server timer: problems first (failed last run, then failures in 24 h), then by name."""
    cols = ["Job", "Kind", "Timer", "Last result", "Last finished", "Next run", "Runs 24 h", "Failed 24 h"]
    jobs = (doc or {}).get("jobs") or []
    if not jobs:
        return pd.DataFrame(columns=cols)
    d = pd.DataFrame([{
        "Job": j.get("job"), "Kind": j.get("kind") or MISSING, "Timer": j.get("timer") or MISSING,
        "Last result": _state(j), "Last finished": fmt_time(j.get("last_finished_utc")),
        "Next run": fmt_time(j.get("next_run_utc")) if j.get("next_run_utc") else "not scheduled",
        "Runs 24 h": j.get("runs_24h"), "Failed 24 h": j.get("failures_24h"),
        "_o": (0 if str(_state(j)).startswith("FAILED") else 1 if _pos(j.get("failures_24h")) else 2)}
        for j in jobs])
    return d.sort_values(["_o", "Job"], kind="mergesort").drop(columns="_o").reset_index(drop=True)[cols]


def server_counts(doc: dict) -> dict:
    jobs = (doc or {}).get("jobs") or []
    srv = (doc or {}).get("server") or {}
    fu = srv.get("failed_units") or {}
    return {"timers": len(jobs),
            "enabled": sum(1 for j in jobs if j.get("timer") == "enabled"),
            "ok": sum(1 for j in jobs if _state(j) == "OK"),
            "failed_last": sum(1 for j in jobs if _state(j).startswith("FAILED")),
            "running": sum(1 for j in jobs if j.get("running")),
            "failures_24h": sum(_int(j.get("failures_24h")) for j in jobs if _pos(j.get("failures_24h"))),
            "failed_units": fu.get("count"), "failed_units_wowza": list(fu.get("wowza") or []),
            "failed_units_other": fu.get("other_count"),
            "disk_pct": srv.get("disk_used_pct"), "ram_used": srv.get("ram_used_gb"),
            "ram_total": srv.get("ram_total_gb")}


def fmt_num(v, suffix: str = "", dp: int = 1) -> str:
    return MISSING if v is None else f"{float(v):.{dp}f}{suffix}"


# ── GitHub ───────────────────────────────────────────────────────────────────────────────────────
def still_scheduled(w: dict) -> bool:
    """Enabled on GitHub AND scheduled: its file has a schedule trigger or a scheduled run happened in the window."""
    return w.get("state") == "active" and (w.get("has_schedule") is True or _pos(w.get("scheduled_runs_24h")))


def scheduled_frame(doc: dict) -> pd.DataFrame:
    cols = ["Repo", "Workflow", "File", "Scheduled runs 24 h", "Runs 24 h", "Failed 24 h"]
    rows = [{"Repo": r.get("repo"), "Workflow": w.get("name"), "File": w.get("file"),
             "Scheduled runs 24 h": w.get("scheduled_runs_24h"), "Runs 24 h": w.get("runs_24h"),
             "Failed 24 h": w.get("failed_24h")}
            for r in ((doc or {}).get("github") or {}).get("repos") or [] for w in r.get("workflows") or []
            if still_scheduled(w)]
    return pd.DataFrame(rows, columns=cols)


def repos_frame(doc: dict) -> pd.DataFrame:
    """Per repo: access, workflows enabled / turned off, still scheduled, failed runs 24 h."""
    cols = ["Repo", "Read", "Workflows", "Enabled", "Turned off", "Still scheduled", "Failed runs 24 h"]
    rows = []
    for r in ((doc or {}).get("github") or {}).get("repos") or []:
        ok = r.get("access") == "ok"
        wf = r.get("workflows") or []
        rows.append({"Repo": r.get("repo"), "Read": "ok" if ok else f"unknown: {r.get('access')}",
                     "Workflows": len(wf) if ok else None,
                     "Enabled": sum(1 for w in wf if w.get("state") == "active") if ok else None,
                     "Turned off": sum(1 for w in wf if str(w.get("state", "")).startswith("disabled")) if ok else None,
                     "Still scheduled": sum(1 for w in wf if still_scheduled(w)) if ok else None,
                     "Failed runs 24 h": len(r.get("failed_runs_24h") or []) if ok else None})
    d = pd.DataFrame(rows, columns=cols)
    for c in cols[2:]:
        d[c] = d[c].astype("Int64")
    return d


def failed_runs_frame(doc: dict) -> pd.DataFrame:
    """Every failed GitHub run of the window (newest first) and every failed server job of the window."""
    cols = ["Where", "What", "Trigger / kind", "Result", "When"]
    rows = []
    for r in ((doc or {}).get("github") or {}).get("repos") or []:
        for f in r.get("failed_runs_24h") or []:
            rows.append({"Where": f"GitHub {r.get('repo')}", "What": f.get("workflow"),
                         "Trigger / kind": f"{f.get('event')} · {f.get('branch')}" if f.get("branch") else f.get("event"),
                         "Result": f.get("conclusion"), "When": f.get("created_utc"), "_t": _t(f.get("created_utc"))})
    for j in (doc or {}).get("jobs") or []:
        n = _int(j.get("failures_24h"))
        if n is not None and n > 0:
            rows.append({"Where": "server", "What": j.get("job"), "Trigger / kind": j.get("kind"),
                         "Result": f"{n} failed run(s); last: {_state(j)}",
                         "When": j.get("last_finished_utc"), "_t": _t(j.get("last_finished_utc"))})
    if not rows:
        return pd.DataFrame(columns=cols)
    d = pd.DataFrame(rows)
    d["_k"] = d["_t"].map(lambda t: t.value if t is not None else 0)
    d = d.sort_values("_k", ascending=False, kind="mergesort")
    d["When"] = d["When"].map(fmt_time)
    return d[cols].reset_index(drop=True)


CI_COLS = ["Repo", "PR / branch", "Commit", "Check", "Result", "Minutes", "When"]


def ci_frame(doc: dict) -> pd.DataFrame:
    """Server CI (job server_ci, 2026-12-05): running and queued checks first, then the latest results, newest first.
    Empty when the status file carries no 'ci' block (the server CI is not installed or not reporting)."""
    ci = (doc or {}).get("ci") or {}
    rows = []
    for r in ci.get("running") or []:
        rows.append({"Repo": r.get("repo"), "PR / branch": r.get("ref"), "Commit": r.get("sha7"),
                     "Check": r.get("context") or MISSING, "Result": "running", "Minutes": None,
                     "When": fmt_time(r.get("started_utc"))})
    for r in ci.get("queued") or []:
        rows.append({"Repo": r.get("repo"), "PR / branch": r.get("ref"), "Commit": r.get("sha7"),
                     "Check": ", ".join(r.get("contexts") or []) or MISSING, "Result": "queued", "Minutes": None,
                     "When": MISSING})
    for r in ci.get("waiting") or []:
        rows.append({"Repo": r.get("repo"), "PR / branch": r.get("ref"), "Commit": r.get("sha7"), "Check": MISSING,
                     "Result": "waiting (no merge commit)", "Minutes": None, "When": MISSING})
    for r in ci.get("recent") or []:
        rows.append({"Repo": r.get("repo"), "PR / branch": r.get("ref"), "Commit": r.get("sha7"),
                     "Check": r.get("context"), "Result": r.get("state"), "Minutes": r.get("minutes"),
                     "When": fmt_time(r.get("finished_utc"))})
    return pd.DataFrame(rows, columns=CI_COLS)


def nightly_line(doc: dict) -> str | None:
    """One sentence on the nightly full suite (job ci_nightly, 2026-12-06), or None when the status file has no
    'ci.nightly' block. Missing values stay '–'; a run that has not reported is said so, never shown as OK."""
    n = ((doc or {}).get("ci") or {}).get("nightly")
    if n is None:
        return None
    if not n.get("available"):
        return f"Nightly full suite (ci_nightly): not available - {n.get('problem') or MISSING}. Missing, not OK."
    c = n.get("counts") or {}
    counts = ", ".join(f"{c[k]} {k}" for k in ("passed", "failed", "errors", "skipped") if k in c) or MISSING
    mins = n.get("minutes")
    extra = (" Timed out." if n.get("timed_out") else "") + ("" if n.get("tree_clean") else " Tree NOT clean.")
    failed = n.get("failed_tests") or []
    return (f"Nightly full suite (ci_nightly) on main {n.get('sha7') or MISSING}: {n.get('state') or MISSING} - "
            f"{counts}; {f'{mins:.0f} min' if isinstance(mins, (int, float)) else MISSING}; finished "
            f"{fmt_time(n.get('finished_utc'))}.{extra}"
            + (f" Failed: {', '.join(failed[:5])}" + (" ..." if len(failed) > 5 else "") if failed else ""))
