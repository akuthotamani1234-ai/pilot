"""Phase 8: the phases working TOGETHER, through the production entry points.

  1  the whole pipeline (main.py) on the local DemoShop - REAL headless browser, rules only (no AI) - run with the
     exact environment the Studio's profile resolver hands a worker (Phase 5), with coverage continuation (Phase 4):
     the profile the worker recorded = the one resolved; the continuation round ran in its own files; the coverage
     gaps, the report section, the cost report with the coordinator's view (Phase 7) are all there and agree; no
     password and no key anywhere in the run folder
  2  provider independence: for each provider, REST planning (Phase 3 retrieval) and the typed verification's
     independent check (Phase 6) both use the SELECTED provider and model - recording adapters, no AI call - and the
     coordinator (Phase 7) records that provider's opaque credential, never the key
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from backend import llm, profiles

ROOT = Path(__file__).resolve().parent.parent
KEY = "sk-phase8-raw-key-never-stored-42"


@pytest.mark.slow
def test_1_the_whole_pipeline_with_a_profile_continuation_coverage_and_cost(tmp_path):
    from tests.demo_app import PASSWORD, USER, DemoApp
    resolved = profiles.resolve("custom", {"max_pages": 25, "max_test_cases": 12, "continuation_rounds": 1,
                                           "continuation_cases": 5, "max_actions_per_page": 8})
    env = os.environ.copy()
    env.update(profiles.env_for(resolved))
    env.update({"QPILOT_PROFILE_RESOLVED": json.dumps(resolved), "LLM_PROVIDER": "none", "HEADLESS": "true",
                "SLOW_MO_MS": "0", "TEST_WORKERS": "2", "RUNS_DIR": str(tmp_path / "runs"),
                "BASELINE_DIR": str(tmp_path / "baseline"), "WORKSPACE_DIR": str(tmp_path / "ws"),
                "TEST_USERNAME": USER, "TEST_PASSWORD": PASSWORD, "AUTO_REGISTER": "false",
                "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "OPENAI_API_KEY": KEY})
    app = DemoApp().start()
    try:
        r = subprocess.run([sys.executable, "main.py", app.url, "--no-open", "--max-pages",
                            str(resolved["effective"]["max_pages"]), "--max-depth", str(resolved["effective"]["max_depth"])],
                           check=False, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=1500)
    finally:
        app.stop()
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
    run = sorted((tmp_path / "runs").iterdir(), key=lambda p: p.name)[-1]
    # Phase 5: what the worker REALLY loaded is what was resolved
    loaded = json.loads((run / profiles.EFFECTIVE_FILE).read_text())
    assert json.loads((run / profiles.PROFILE_FILE).read_text())["effective"] == resolved["effective"]
    for key in ("max_pages", "max_test_cases", "max_actions_per_page", "continuation_rounds", "llm_budget_usd"):
        assert loaded[key] == resolved["effective"][key], key
    # Phase 4: the continuation round ran in its own files and was executed; gaps are reported
    gaps = json.loads((run / "coverage_gaps.json").read_text())
    assert gaps["continuation"]["rounds"] == 1 and gaps["continuation"]["stop_reason"]
    assert list((run / "generated_tests").glob("test_c1_*.py"))
    assert gaps["cases"]["designed"] >= gaps["cases"]["executed"] > 0
    report = (run / "report.html").read_text(encoding="utf-8")
    assert "Coverage gaps - what this run did not cover" in report
    # Phase 7: cost report says what its numbers are (rules only: no AI request)
    cost = json.loads((run / "cost.json").read_text())
    assert cost["coordination"]["requests"] == 0 and "not the provider's invoice" in cost["invoice_note"]
    # security: no password and no key anywhere in the run folder
    for f in run.rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            assert PASSWORD.encode() not in data and KEY.encode() not in data, f


PROVIDERS = [("openai", "gpt-4o-mini", "openai_api_key"), ("gemini", "gemini-2.5-flash", "gemini_api_key"),
             ("anthropic", "claude-sonnet-recording", "anthropic_api_key"),
             ("huggingface", "meta-llama/Recording", "huggingface_api_key"), ("ollama", "llama3.2", None)]


@pytest.mark.parametrize("provider,model,field", PROVIDERS)
def test_2_planning_and_verification_use_the_selected_provider_only(monkeypatch, provider, model, field):
    from backend import api_testing, requirement_tests as rt
    from backend.llm import coordination as co
    used = []

    def recording_ask_once(prompt, system, temperature, images=(), **kw):
        cfg = llm.current_config()
        used.append((cfg.llm_provider, cfg.llm_model))
        if "Turn each approved test case" in prompt:
            return (json.dumps([{"case": "TC-P-1", "tests": [{"name": "list", "method": "GET", "path": "/pets",
                                                              "expect_status": [200], "status_proves": [1]}]}]), 50, 20)
        return (json.dumps({"proving": ["1"]}), 30, 5)
    monkeypatch.setattr(llm, "_ask_once", recording_ask_once)
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    from backend import privacy
    monkeypatch.setattr(privacy, "guard_provider", lambda *a, **k: None)
    config = replace(llm.settings, llm_provider=provider, llm_model=model, **({field: KEY} if field else {}))
    ops = [{"method": "GET", "path": "/pets", "summary": "List pets", "params": [], "responses": {"200": {}}}]
    with llm.request_scope(config):
        planned, why = api_testing.tests_for_cases(
            [{"id": "TC-P-1", "title": "list pets", "expectations": ["The pets list answers"]}], ops,
            ask=llm.ask_structured, app="api.shop.test")
        coverage = rt.audit_typed(["The pet store welcomes the shopper"], [
            {"text": "GET /pets: status in [200]", "kind": "status", "value": [200], "target": "pets", "passed": True}],
            "rest", ask=llm.ask_structured)
    assert [t.path for t in planned] == ["/pets"] and not why
    assert used and set(used) == {(provider, model)}  # (planning AND the independent check: the selected model)
    assert coverage["conditions"][0].get("verified_by") is not None
    rows = __import__("sqlite3").connect(str(co.db_path())).execute(
        "SELECT credential, provider, model FROM ai_requests").fetchall()
    assert rows and all(r[1] == provider and r[2] == model and r[0].startswith(provider + ":") for r in rows)
    assert KEY.encode() not in co.db_path().read_bytes()
