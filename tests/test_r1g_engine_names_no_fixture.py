"""R1-g: the engine in backend/ names no test fixture, no public practice website and no new domain-only word.

Scope (what 'the engine' is):
  every .py file under backend/ EXCEPT
  - backend/vendor/ (third-party code);
  - the ops drill harness: modules named *_drill.py, ops_readiness.py and blueprint_progress.py (they exist to drive
    the local fixtures and index the evidence they write), and the server's ops_* endpoints that start them.
  The harness is identified by those structural rules only - no per-file allow-list.
Fixture and practice-site names must have 0 hits in the engine.
Domain-only words (shop vocabulary) are a RATCHET until R1-u (Phase 3) moves the shop helpers into the template
library: outside the template library (TEMPLATE_LIBRARY) a file may not use them more often than the recorded
baseline (tests/guards/r1g_domain_terms_baseline.json), and a file not in the baseline may not use them at all.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
BASELINE = ROOT / "tests" / "guards" / "r1g_domain_terms_baseline.json"
HARNESS_MODULES = {"ops_readiness.py", "blueprint_progress.py"}
TEMPLATE_LIBRARY = {"backend/order_journey.py", "backend/workflow_context.py", "backend/journey_map.py"}

FIXTURE_NAMES = re.compile(
    r"DemoStore|demo_store|ClassicShop|classic_shop|AdminPortal|tests[./]admin_portal|TravelSite|travel_site|"
    r"BankSite|bank_site|OrderShop|order_shop|BigStore|big_store|tests\.\w+_site\b|127\.0\.0\.1:87\d\d")
PRACTICE_SITES = re.compile(
    r"demoblaze|saucedemo|orangehrm|opencart|herokuapp|automationexercise|practicetestautomation|juice-?shop|"
    r"swagger\.io/petstore|petstore\.swagger|reqres\.in|parabank|guru99|tutorialsninja|magento\.softwaretesting",
    re.I)
DOMAIN_WORDS = re.compile(r"\b(?:cart|carts|checkout|basket|wishlist|coupon|shopping)\b", re.I)


def _engine_files():
    for path in sorted(BACKEND.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if "/vendor/" in rel or "__pycache__" in rel or path.name.endswith("_drill.py") or path.name in HARNESS_MODULES:
            continue
        yield rel, path


def _engine_text(rel: str, path: Path) -> str:
    """The file's text without the server's ops_* drill endpoints (the harness's entry points)."""
    text = path.read_text(encoding="utf-8")
    if rel != "backend/server.py":
        return text
    lines = text.splitlines()
    drop = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("ops_"):
            first = min([node.lineno] + [d.lineno for d in node.decorator_list])
            drop.update(range(first, node.end_lineno + 1))
    return "\n".join(line for n, line in enumerate(lines, 1) if n not in drop)


def domain_counts() -> dict[str, int]:
    out = {}
    for rel, path in _engine_files():
        if rel in TEMPLATE_LIBRARY:
            continue
        n = len(DOMAIN_WORDS.findall(_engine_text(rel, path)))
        if n:
            out[rel] = n
    return out


def test_the_engine_names_no_fixture_and_no_practice_site():
    hits = []
    for rel, path in _engine_files():
        for line in _engine_text(rel, path).splitlines():
            for rx in (FIXTURE_NAMES, PRACTICE_SITES):
                m = rx.search(line)
                if m:
                    hits.append(f"{rel}: {m.group(0)!r} in {line.strip()[:100]}")
    assert hits == [], "\n".join(hits[:40])


def test_domain_only_words_never_spread_outside_the_template_library():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))["counts"]
    grew = {f: (baseline.get(f, 0), n) for f, n in domain_counts().items() if n > baseline.get(f, 0)}
    assert grew == {}, ("domain-only words grew outside the template library (baseline, now): "
                        f"{grew}. Put shop knowledge in the template library, or lower the count.")


def test_the_guard_catches_what_it_should():
    assert FIXTURE_NAMES.search("from tests.demo_store import DemoStore")
    assert FIXTURE_NAMES.search("if '127.0.0.1:8768' in url")
    assert PRACTICE_SITES.search("https://www.demoblaze.com/")
    assert DOMAIN_WORDS.search("add to cart")
    assert not FIXTURE_NAMES.search("ADMIN_PORTAL_URL")  # (an explicit configuration key, approved by R0-d)
