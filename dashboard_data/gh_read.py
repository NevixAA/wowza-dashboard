"""Authenticated GitHub reads for the dashboard (Plan B private-repo readiness, 2026-11-29).

While NevixAA/wowza-betting and NevixAA/wowza_v11 are public, every reader here works anonymously. After a repo
goes private, raw.githubusercontent.com and api.github.com answer 404 to an anonymous read. So every dashboard read
of those repos sends a read token WHEN ONE IS CONFIGURED, and behaves exactly as before when none is.

Where the token comes from (first non-empty wins; Streamlit secret, then environment variable of the same name):
  WOWZA_READ_TOKEN      fine-grained token, "Contents: read-only" on wowza-betting + wowza_v11 (+ wowza-dashboard)
  PRICE_STORE_RO_TOKEN  the existing private-store token, IF the owner adds those repos to it
No token -> anonymous, as today.

A token GitHub refuses never breaks a read that works anonymously: raw.githubusercontent.com answers a refused or
out-of-scope token with 404 (measured 2026-11-29 on a public repo), so a 401/403/404 with a token is retried once
without it. The token never reaches a page, a log or an error message.
"""
from __future__ import annotations

import functools
import os
import urllib.error
import urllib.request

SECRETS = ("WOWZA_READ_TOKEN", "PRICE_STORE_RO_TOKEN")
GITHUB_HOSTS = ("https://raw.githubusercontent.com/", "https://api.github.com/")
_RETRY_ANON = (401, 403, 404)


@functools.lru_cache(maxsize=1)
def read_token() -> str:
    """The configured read token, or '' (Streamlit restarts the app when its secrets change)."""
    for name in SECRETS:
        tok = None
        try:
            import streamlit as st
            tok = st.secrets.get(name)
        except Exception:                                               # noqa: BLE001 - no secrets file / no streamlit
            tok = None
        tok = str(tok or os.getenv(name) or "").strip()
        if tok:
            return tok
    return ""


def auth_headers(url: str, token: str | None = None) -> dict:
    """{'Authorization': ...} for a GitHub URL when a token is configured, else {}."""
    if not str(url).startswith(GITHUB_HOSTS):
        return {}
    tok = read_token() if token is None else token
    return {"Authorization": f"Bearer {tok}"} if tok else {}


def urlopen(url: str, headers: dict | None = None, timeout: float = 30):
    """urllib.request.urlopen(GET url) with the read token; a 401/403/404 with the token is retried anonymously.
    Raises like urlopen (HTTPError keeps its code; 304 arrives as HTTPError as usual)."""
    base = dict(headers or {})
    auth = auth_headers(url)
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers={**base, **auth}), timeout=timeout)
    except urllib.error.HTTPError as e:
        if auth and e.code in _RETRY_ANON:
            return urllib.request.urlopen(urllib.request.Request(url, headers=base), timeout=timeout)
        raise
