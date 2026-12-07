"""Migration - Plan B progress: the 7 steps, the server's jobs, and what is still on GitHub (owner 2026-11-29). ADMIN.

VIEWER ONLY (dashboard_data/ops_status_view.py). The Streamlit Cloud app cannot reach the server, so the server writes
output/ops_status.json every hour (scripts/ops_status.py, systemd job v9_ops_status, pushed to main with [skip ci])
and this page reads it like any other committed output. The step list is config/plan_b_steps.json (edited by hand).
The status file holds job names, results, times, counts, disk % and RAM GB only: no IP, hostname, path, key or token.
"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard_access import require as _require_tier  # noqa: E402
_require_tier("admin")  # tier guard (dashboard_access.PAGES) - owner only, never a public tier

st.set_page_config(page_title="Wowza | Migration", page_icon="🚚", layout="wide")

import dashboard_ui as ui  # noqa: E402
from dashboard_data import ops_status_view as V  # noqa: E402

ui.page_header("Migration",
               "Plan B: every scheduled job moves from GitHub Actions to the Wowza server, then the repos go "
               "private. The steps, the server's jobs and what is still scheduled on GitHub.",
               eyebrow_text="System · admin")


@st.cache_data(ttl=300, show_spinner=False)
def _load():
    return V.load_steps(), V.load_status()


(STEPS, steps_err), (DOC, doc_err) = _load()
NOW = pd.Timestamp.now(tz="UTC")

# ═══ PLAN ═════════════════════════════════════════════════════════════════════════════════════════════════════════
ui.section_header("Plan B steps", "Updated by hand in config/plan_b_steps.json.")
if STEPS is None:
    ui.empty_state("ERROR", f"{steps_err}. Nothing is shown in its place.")
else:
    done, total = V.steps_done(STEPS)
    st.progress(done / total if total else 0.0, text=f"{done} of {total} steps done (updated {STEPS.get('updated', '–')})")
    ui.compact_table(V.steps_frame(STEPS), {"Note": ui.text_col("Note", width="large")})

# ═══ SERVER ═══════════════════════════════════════════════════════════════════════════════════════════════════════
if DOC is None:
    ui.empty_state("NO_DATA", f"{doc_err}. The server job v9_ops_status writes it hourly; until it does, the server "
                              "and GitHub sections are missing, not empty.")
    st.stop()

age = V.age_hours(DOC, NOW)
if V.is_stale(DOC, NOW):
    ui.empty_state("STALE", f"Status written {V.fmt_time(DOC.get('generated_at_utc'))}"
                            + (f", {age:.1f} h ago" if age is not None else "")
                            + ": the hourly server job has not pushed since. Figures below are from then.")
else:
    st.caption(f"Status written {V.fmt_time(DOC.get('generated_at_utc'))} ({age * 60:.0f} min ago) by the server's "
               "hourly job.")
for p in DOC.get("problems") or []:
    st.warning(f"Collector: {p}.")

c = V.server_counts(DOC)
ui.metric_grid([
    {"label": "Jobs on the server", "value": str(c["timers"]),
     "help": f"{c['enabled']} timers enabled; {c['running']} running now."},
    {"label": "Last run OK", "value": f"{c['ok']} / {c['timers']}",
     "help": f"{c['failed_last']} failed last run; the rest are running or have never run."},
    {"label": "Failed job runs, 24 h", "value": str(c["failures_24h"]),
     "help": "Server job runs that ended in failure in the last 24 hours (Telegram alerts fire on each)."},
    {"label": "Failed units", "value": V.fmt_num(c["failed_units"], dp=0),
     "help": ("Wowza: " + (", ".join(c["failed_units_wowza"]) or "none") + f"; other system units: "
              f"{V.fmt_num(c['failed_units_other'], dp=0)} (boot-time cloud noise is usual).")},
    {"label": "Disk in use", "value": V.fmt_num(c["disk_pct"], "%")},
    {"label": "RAM in use", "value": f"{V.fmt_num(c['ram_used'])} / {V.fmt_num(c['ram_total'])} GB"},
], per_row=3)

ui.section_header("Jobs on the server", "One row per systemd timer. Problems first. 'never run' = the timer has not "
                                        "fired yet (or is disabled); 'running' = a run is in progress.")
jobs = V.jobs_frame(DOC)
kinds = sorted(jobs["Kind"].dropna().unique()) if len(jobs) else []
sel = st.multiselect("Kind", kinds, key="mig_kind")
jv = jobs[jobs["Kind"].isin(sel)] if sel else jobs
ui.compact_table(jv, {"Runs 24 h": ui.num_col("Runs 24 h", fmt="%d"), "Failed 24 h": ui.num_col("Failed 24 h", fmt="%d")},
                 height=min(700, 38 + 35 * max(len(jv), 1)))

# ═══ SERVER CI ════════════════════════════════════════════════════════════════════════════════════════════════════
ci = DOC.get("ci")
if ci is not None:
    c24 = ci.get("counts_24h") or {}
    ui.section_header("Server CI (pull-request and push checks)",
                      "The server job server_ci runs the checks GitHub Actions ran (tests, gates, ratchet, upgrades-wait; "
                      "v11 tests; product test) and posts each result to the PR as a commit status. Last 24 h: "
                      + (", ".join(f"{k} {v}" for k, v in sorted(c24.items())) or "no result") + ".")
    nl = V.nightly_line(DOC)          # the nightly full suite on the server (job ci_nightly, 2026-12-06)
    if nl:
        st.caption(nl)
    if not ci.get("available"):
        st.caption(f"Server CI summary not available: {ci.get('problem', '–')}. Results are missing, not OK.")
    else:
        cf = V.ci_frame(DOC)
        if cf.empty:
            st.caption("No check queued, running or finished yet.")
        else:
            ui.compact_table(cf, {"Minutes": ui.num_col("Minutes", fmt="%.0f")},
                             height=min(520, 38 + 35 * max(len(cf), 1)))

# ═══ GITHUB ═══════════════════════════════════════════════════════════════════════════════════════════════════════
gh = DOC.get("github") or {}
ui.section_header("GitHub workflows still scheduled",
                  "Enabled workflows whose file has a schedule trigger or that ran on a schedule in the last 24 h. "
                  f"Read {gh.get('read_as', '–')}; a repo that cannot be read is 'unknown', never 'none'.")
ui.compact_table(V.repos_frame(DOC))
sched = V.scheduled_frame(DOC)
if sched.empty:
    st.caption("No readable repo has a scheduled workflow left.")
else:
    ui.compact_table(sched)

ui.section_header("Failed runs, last 24 h", "GitHub runs that failed, timed out or could not start, and server jobs "
                                            "with a failed run, newest first.")
fr = V.failed_runs_frame(DOC)
if fr.empty:
    st.caption("No failed run in the last 24 hours in the readable repos and on the server.")
else:
    ui.compact_table(fr)
st.caption("Source: output/ops_status.json (server job v9_ops_status, hourly) and config/plan_b_steps.json.")

from utils.disclaimer import disclaimer_footer  # noqa: E402
disclaimer_footer()
