"""Product wireframes - the Phase A screen designs of the Wowza product (owner 2026-12-02). ADMIN.

VIEWER ONLY. Embeds docs/product/phase_a_wireframes.html as-is (a copy of wowza-product docs/phase_a/wireframes.html,
private v9 data mirrored at runtime). Design only: no live data, no price (Wowza probabilities only); its sample
figures are frozen examples. A small script is added at render time so the wireframe's #section links switch screens
inside the frame instead of navigating it.
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard_access import require as _require_tier  # noqa: E402
_require_tier("admin")  # tier guard (dashboard_access.PAGES) - owner only, never a public tier

st.set_page_config(page_title="Wowza | Product wireframes", page_icon="🧱", layout="wide")

import streamlit.components.v1 as components  # noqa: E402

import dashboard_ui as ui  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WIREFRAMES = ROOT / "docs" / "product" / "phase_a_wireframes.html"
HEIGHT = 1400

#: In an srcdoc frame a bare '#today' link resolves against the PARENT page's URL and would load the whole app inside
#: the frame. Keep hash links inside the frame.
_HASH_SHIM = """<script>
document.addEventListener('click', function (e) {
  var a = e.target.closest && e.target.closest('a[href^="#"]');
  if (!a) return;
  e.preventDefault();
  try { location.hash = a.getAttribute('href'); } catch (err) {}
}, true);
</script>"""

ui.page_header("Product wireframes",
               "Phase A design, not live; the product API is Phase B milestone 2.",
               eyebrow_text="Research Lab · admin")
st.caption("Screens of the planned Wowza product (Today, Match, League, Players, Performance, History). Figures are "
           "frozen samples. Wowza probabilities only, no prices. Source: wowza-product docs/phase_a/wireframes.html.")


@st.cache_data(ttl=3600, show_spinner=False)
def _load() -> tuple[str | None, str]:
    try:
        return WIREFRAMES.read_text(encoding="utf-8"), ""
    except OSError as e:
        return None, f"docs/product/phase_a_wireframes.html cannot be read ({type(e).__name__})"


HTML, ERR = _load()
if HTML is None:
    ui.empty_state("ERROR", f"{ERR}. Nothing is shown in its place.")
    st.stop()

body_end = HTML.rfind("</body>")
page = HTML[:body_end] + _HASH_SHIM + HTML[body_end:] if body_end >= 0 else HTML + _HASH_SHIM
if hasattr(st, "iframe"):          # Streamlit >= 1.5x: the successor of components.v1.html (scrolls at fixed height)
    st.iframe(page, height=HEIGHT)
else:
    components.html(page, height=HEIGHT, scrolling=True)
