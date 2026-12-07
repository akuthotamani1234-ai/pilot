"""S1: every urllib open in backend/ goes through safe_url.safe_urlopen - http and https only."""
from __future__ import annotations

import re
import urllib.request
from pathlib import Path

import pytest

from backend.safe_url import check_url, safe_urlopen

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.test/x", "data:text/plain,hi", "", "jar:x"])
def test_other_schemes_are_refused_before_anything_opens(url, monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("opened"))
    with pytest.raises(ValueError):
        safe_urlopen(url)
    with pytest.raises(ValueError):
        safe_urlopen(urllib.request.Request("file:///etc/hosts"))  # noqa: S310 (the refusal under test)


def test_http_and_https_are_opened(monkeypatch):
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda target, *a, **k: seen.append(target) or "ok")
    assert safe_urlopen("https://idp.example.test/.well-known/openid-configuration", timeout=5) == "ok"
    assert check_url("http://127.0.0.1:9/x") == "http://127.0.0.1:9/x"
    assert len(seen) == 1


def test_no_other_urlopen_call_is_left_in_backend():
    calls = []
    for path in (ROOT / "backend").rglob("*.py"):
        if "vendor" in path.parts or path.name == "safe_url.py":
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\burlopen\(", line) and "safe_urlopen(" not in line:
                calls.append(f"{path.relative_to(ROOT)}:{n}")
    assert calls == []
