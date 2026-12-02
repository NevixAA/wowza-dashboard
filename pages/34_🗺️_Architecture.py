"""Architecture - where every part of Wowza runs and how data flows per market (owner 2026-12-02). ADMIN.

VIEWER ONLY. Replaces the static data map of 2026-11-24 (wowza-exec docs/ARCHITECTURE.html), which predates the move of
every job to the Wowza server. The content is config/architecture_map.json (edited by hand, private v9 data mirrored at
runtime); the live job list comes from output/ops_status.json (the Migration page's hourly server status).

This page's CODE ships to the PUBLIC wowza-dashboard repo, so it holds no content of its own beyond labels. The data
file names roles only: no address, hostname, path, key, token or price. Server access details stay in the private
exec guide docs/MIGRATION_AND_DEPLOY.md.
"""
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard_access import require as _require_tier  # noqa: E402
_require_tier("admin")  # tier guard (dashboard_access.PAGES) - owner only, never a public tier

st.set_page_config(page_title="Wowza | Architecture", page_icon="🗺️", layout="wide")

import dashboard_ui as ui  # noqa: E402
from dashboard_data import ops_status_view as V  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MAP = ROOT / "config" / "architecture_map.json"

ui.page_header("Architecture",
               "Where every part of Wowza runs, which repo holds what, and how data moves from source to tip for "
               "each market.", eyebrow_text="System · admin")


@st.cache_data(ttl=600, show_spinner=False)
def _load():
    try:
        doc = json.loads(MAP.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, f"config/architecture_map.json cannot be read ({type(e).__name__})", None
    status, _err = V.load_status()
    return doc, None, status


DOC, ERR, STATUS = _load()
if DOC is None:
    ui.empty_state("ERROR", f"{ERR}. Nothing is shown in its place.")
    st.stop()

st.caption(f"Updated {DOC.get('updated', '–')} from {DOC.get('sources', '–')}. Server access, paths and secret "
           "names: the private exec guide docs/MIGRATION_AND_DEPLOY.md.")

# ═══ DIAGRAM ══════════════════════════════════════════════════════════════════════════════════════════════════════
ui.section_header("The big picture", "Solid = files written or pushed by a job. Dashed = read at runtime, no copy "
                                     "kept in git. Dotted = manual release.")
if DOC.get("diagram_dot"):
    st.graphviz_chart(DOC["diagram_dot"], width="stretch")

# ═══ PIECES ═══════════════════════════════════════════════════════════════════════════════════════════════════════
ui.section_header("Where things run")
ui.compact_table(pd.DataFrame([{"Piece": p.get("piece"), "Where": p.get("where"), "What it does": p.get("does")}
                               for p in DOC.get("pieces", [])]),
                 {"What it does": ui.text_col("What it does", width="large")})

ui.section_header("Repos")
ui.compact_table(pd.DataFrame([{"Repo": r.get("repo"), "Visibility": r.get("visibility"), "Role": r.get("role")}
                               for r in DOC.get("repos", [])]),
                 {"Role": ui.text_col("Role", width="large")})

ui.section_header("How code reaches production")
st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(DOC.get("deploy_steps", []), 1)))

# ═══ JOBS ═════════════════════════════════════════════════════════════════════════════════════════════════════════
groups = DOC.get("jobs", [])
listed = [j for g in groups for j in g.get("jobs", [])]
ui.section_header(f"Server jobs ({len(listed)})",
                  "Every scheduled job runs on the Wowza server. Last result from the hourly server status.")
live = {j.get("job"): j for j in (STATUS or {}).get("jobs") or []}
rows = []
for g in groups:
    for j in g.get("jobs", []):
        s = live.get(j)
        rows.append({"Group": g.get("group"), "Job": j,
                     "Last result": (s.get("last_result") or "–") if s else ("–" if STATUS is None else "not on the server"),
                     "Last finished": V.fmt_time(s.get("last_finished_utc")) if s else "–"})
ui.compact_table(pd.DataFrame(rows), height=min(640, 38 + 35 * max(len(rows), 1)))
if STATUS is None:
    st.caption("Server status file not available: last results are missing, not OK.")
else:
    # timers switched off on purpose are named in jobs_off (one only generically: its name carries a bookmaker's)
    on = {j for j, s in live.items() if s.get("timer") == "enabled"}
    extra = sorted(on - set(listed))
    if extra:
        st.warning(f"On the server but not on this map: {', '.join(extra)}. Update config/architecture_map.json.")
if DOC.get("jobs_off"):
    st.caption("Switched off on purpose (owner): " + ", ".join(DOC["jobs_off"]) + ".")
if DOC.get("jobs_total") and DOC["jobs_total"] != len(listed):
    st.warning(f"The map lists {len(listed)} jobs; the deploy guide says {DOC['jobs_total']}.")

# ═══ FLOWS ════════════════════════════════════════════════════════════════════════════════════════════════════════
ui.section_header("Data flow per market",
                  "Source → collector job → v9 files → model → TOP-3 / ledger → settlement → dashboard / Telegram / "
                  "product DB. Prices stay in the private exec stores; no page shows one.")
FLOW_COLS = [("market", "Market"), ("source", "Source"), ("collector", "Collector jobs"), ("files", "Files"),
             ("model", "Model"), ("gates", "TOP-3 / ledger"), ("settled_by", "Settled by"), ("outputs", "Goes to")]
for f in DOC.get("flows", []):
    with st.expander(f.get("market", "–")):
        for key, label in FLOW_COLS[1:]:
            st.markdown(f"**{label}:** {f.get(key) or '–'}")

from utils.disclaimer import disclaimer_footer  # noqa: E402
disclaimer_footer()
