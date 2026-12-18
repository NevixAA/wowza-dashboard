# wowza-dashboard (GENERATED - do not edit by hand)

This repository is the code of the Wowza admin dashboard (Streamlit). It is **generated** from the v9
production repo (NevixAA/wowza-betting) by `scripts/build_dashboard_repo.py` and pushed as a whole by the
Wowza server job `dashboard_sync` (runs every 30 minutes, commits only when the code changed). Any hand edit
here is overwritten by the next build: change the code in v9 instead.

* Built from v9 commit: `5121a478a8f84f22f4d77b1332436ad895b6d882` at 2026-12-18T11:47:05Z. Build id `a157ea5657a9450f`, dashboard schema 1.
* Code: the dashboard's pages and the modules they import, listed in `deploy/dashboard_manifest.json`.
  No data, no models and no prices are in this repo.
* Where it runs: self-hosted on the Wowza server, behind a login. The server pulls
  this repo's `main` every 30 minutes and restarts the app only when the code changed. The Streamlit Cloud app
  is retired (owner 2026-12-07; v9 `docs/DATA_STORE.md`, decision 2).
* Data: on the server, `dashboard_data/remote_mirror.py` copies the manifest's data files from a local copy of
  v9's files (`WOWZA_LOCAL_DATA_ROOT`, refreshed every 20 minutes from the current v9 snapshot) and the private
  price files from `WOWZA_PRIVATE_LOCAL_ROOT`; no GitHub token is needed. Without `WOWZA_LOCAL_DATA_ROOT` it
  downloads the files from GitHub, which needs a read token because v9 is private (`dashboard_data/gh_read.py`).
* Code/data skew: `deploy/BUILD_INFO.json` records this build; the app compares it with v9's manifest at the
  mirrored data SHA and warns (STALE_BUILD / INCOMPATIBLE / UNKNOWN) when they disagree.

## What the dashboard shows

* **Clean Record first.** Every results figure counts only tips generated and played on or after the owner's
  Clean Record start, 2026-11-19T06:41:48Z, the go-live merge (owner 2026-11-18; v9
  `config/trustworthy_performance.json`, read by `config.CLEAN_RECORD_START`).
* **Before the repairs** (older models and the retired SNIPER / MARKSMAN / VALUABLE tiers, shown as Big /
  Medium / Small gap) is a separate, labelled section, for comparison only, never in a Clean Record total.
* **TOP-3 per league** (T1 best value, T2 safest, T3 risky value) under the owner-approved per-league bars
  (v9 `config/top3_tiers_p11.json`). Only a pick that clears its league's own bar and the league's gate shows
  the flat "0.5% stake"; every other pick shows "No stake: <reason>". No program places a bet.
* **Bars**: every league x market cell of the serving bars with its one bar and status (PROVEN / PROMISING /
  UNPROVEN / OFF); there is no global bar. "Staked" has one definition everywhere (v9 `src/staked.py`).
* Operations pages: System Health, Migration, Admin Board, Weekly Results.

Deploy notes: `deploy/README_DASHBOARD_DEPLOY.md` (written for the earlier Streamlit Cloud deployment).
