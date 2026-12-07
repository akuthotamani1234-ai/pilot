"""(S1) The one place backend/ opens a URL with urllib: only http and https are allowed.

urllib.request.urlopen also opens file:// and other schemes, so a URL from configuration could read local files.
Every urllib call in backend/ goes through safe_urlopen, which refuses any other scheme before opening, so the
rule is enforced in one place (and Bandit's B310 has one site to review instead of seventeen).
"""
from __future__ import annotations

import urllib.request
from urllib.parse import urlsplit

ALLOWED_SCHEMES = ("http", "https")


def check_url(url: str) -> str:
    """The URL unchanged when its scheme is http or https; ValueError otherwise."""
    scheme = urlsplit(str(url or "")).scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise ValueError(f"refused URL scheme {scheme or '(none)'!r}: only http and https are opened")
    return url


def safe_urlopen(target, *args, **kwargs):
    """urllib.request.urlopen for an http(s) URL or Request; any other scheme raises ValueError (nothing opened)."""
    check_url(target.full_url if isinstance(target, urllib.request.Request) else target)
    return urllib.request.urlopen(target, *args, **kwargs)  # noqa: S310  (the scheme was checked above)
