"""Phase 5 acceptance: Quick / Standard / Thorough / Large application / Custom through ONE resolver.

  A  every profile resolves; Standard is the installation's own current defaults (its .env customisation kept)
  B  the preview equals what the worker REALLY loads: the run's environment and command, given to a real Python
     process that reads its settings (backend/config.py), against /api/profiles/resolve
  C  a requested value over a hard cap shows the effective value and why - in the preview and in the run's command
  D  limits apply only to the target types they belong to
  E  a run without a profile is exactly as before
  F  a Jira execution's profile is stored with its target, so launch and resume use it
  G  a profile cannot bypass authorization, hard caps or the validation of values
  H  stopping reasons are recorded (the profile's own limits)
  +  the Studio and the Jira Execution Center show the preview from the backend and send what they previewed
Recording / simulated: the worker process is started only to read its configuration; no website is tested here.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import profiles, server

ROOT = Path(__file__).resolve().parent.parent


def _launch(monkeypatch, **req):
    seen = {}

    def launch(command, **opts):
        seen.update(cmd=list(command), env=dict(opts["env"]))
        return SimpleNamespace(stdout=[])
    with monkeypatch.context() as m:
        m.setattr(server.subprocess, "Popen", launch)
        m.setattr(server, "_reader", lambda job: None)
        m.setattr(server, "_audit", lambda *a, **k: None)
        server._launch_run(server.RunRequest(source="https://example.test", authorized=True, llm_provider="none",
                                             **req), None)
    return seen["cmd"], seen["env"]


_launch_once = _launch


def _worker_loaded(cmd, env) -> dict:
    """A real Python process with the run's environment reads its settings - as main.py does - and applies the
    command's page / depth arguments; profiles.loaded reports what it holds."""
    pages, depth = cmd[cmd.index("--max-pages") + 1], cmd[cmd.index("--max-depth") + 1]
    out = subprocess.run([sys.executable, "-c",
        "import json; from backend.config import settings as s; from backend import profiles; "
        f"s.max_pages = {int(pages)}; s.max_depth = {int(depth)}; print(json.dumps(profiles.loaded(s)))"],
        cwd=ROOT, env=env, check=True, capture_output=True, text=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


# ------------------------------------------------------------------ A

def test_a_every_profile_resolves_and_standard_is_the_installations_own(monkeypatch):
    from backend.config import settings
    monkeypatch.setattr(settings, "max_test_cases", 420)  # (an installation's .env customisation)
    out = {n: profiles.resolve(n, {"max_test_cases": 77} if n == "custom" else None) for n in profiles.NAMES}
    assert out["standard"]["effective"]["max_test_cases"] == 420  # (kept, never replaced by a constant)
    assert out["quick"]["effective"]["max_test_cases"] == 60 and out["quick"]["effective"]["max_pages"] == 25
    assert out["thorough"]["effective"]["max_actions_per_page"] == 80
    assert out["thorough"]["effective"]["continuation_rounds"] == 2
    assert out["large"]["effective"]["max_test_cases"] == 1000
    assert out["large"]["requested"]["llm_budget_usd"] == 10.0  # (asked) ...
    assert out["large"]["effective"]["llm_budget_usd"] == min(10.0, settings.llm_budget_usd)  # (... within the ceiling)
    assert out["custom"]["effective"]["max_test_cases"] == 77
    assert all(r["profile"] == n for n, r in out.items())


# ------------------------------------------------------------------ B / C

@pytest.mark.parametrize("profile,custom", [("quick", {}), ("thorough", {}), ("large", {}),
                                            ("custom", {"max_test_cases": 123, "run_time_limit_min": 45,
                                                        "max_actions_per_page": 12})])
def test_b_the_preview_is_what_the_worker_really_loads(monkeypatch, profile, custom):
    from fastapi.testclient import TestClient
    client = TestClient(server.app, base_url="http://127.0.0.1:8000")
    preview = client.post("/api/profiles/resolve", headers={"X-Agentic-QA": "1"},
                          json={"profile": profile, "custom_limits": custom}).json()
    cmd, env = _launch(monkeypatch, profile=profile, custom_limits=custom)
    loaded = _worker_loaded(cmd, env)
    for key, value in preview["effective"].items():
        assert loaded[key] == value, (key, loaded[key], value)
    assert loaded["profile"] == profile
    assert json.loads(env["QPILOT_PROFILE_RESOLVED"])["effective"] == preview["effective"]


def test_c_a_value_over_the_hard_cap_shows_and_runs_the_effective_value(monkeypatch):
    from backend.config import settings
    monkeypatch.setattr(settings, "hard_page_cap", 500)
    r = profiles.resolve("custom", {"max_pages": 5000, "llm_budget_usd": 1000})
    limited = {x["key"]: x for x in r["limits"]}
    assert r["effective"]["max_pages"] == 500 and "HARD_PAGE_CAP = 500" in limited["max_pages"]["why"]
    assert r["effective"]["llm_budget_usd"] == settings.llm_budget_usd  # (the installation's AI budget ceiling)
    assert limited["llm_budget_usd"]["requested"] == 1000 and "LLM_BUDGET_USD" in limited["llm_budget_usd"]["why"]
    cmd, env = _launch(monkeypatch, profile="custom", custom_limits={"max_pages": 5000})
    assert cmd[cmd.index("--max-pages") + 1] == "500"  # (the run uses what the preview said)


# ------------------------------------------------------------------ D / E / F / G / H

def test_d_limits_apply_only_where_they_belong():
    api = profiles.resolve("large", target_type="api")
    assert set(api["effective"]) == {"llm_budget_usd"} and "max_pages" in api["not_applicable"]
    android = profiles.resolve("large", target_type="android")
    assert "max_test_cases" in android["effective"] and "max_pages" not in android["effective"]


def test_e_a_run_without_a_profile_is_unchanged(monkeypatch):
    cmd, env = _launch(monkeypatch, max_interactions_per_page=9)
    assert "QPILOT_PROFILE_RESOLVED" not in env and "QPILOT_EXECUTION_PROFILE" not in env
    assert env["MAX_INTERACTIONS_PER_PAGE"] == "9" and cmd[cmd.index("--max-pages") + 1] == "0"


def test_f_a_jira_executions_profile_survives_launch_and_resume():
    from backend.requirements_api import ExecutionTarget
    t = ExecutionTarget(url="https://shop.test", authorized=True, profile="custom", max_pages=7)
    stored = t.public()
    assert stored["profile"] == "custom" and stored["max_pages"] == 7
    again = ExecutionTarget.model_validate({k: v for k, v in stored.items() if k in ExecutionTarget.model_fields
                                            and v not in ("[set]",)})
    assert again.profile == "custom" and again.max_pages == 7


def test_g_a_profile_bypasses_nothing(monkeypatch):
    from fastapi.testclient import TestClient
    client = TestClient(server.app, base_url="http://127.0.0.1:8000")
    for bad in ({"max_pages": -1}, {"nonsense": 1}):
        r = client.post("/api/profiles/resolve", headers={"X-Agentic-QA": "1"},
                        json={"profile": "custom", "custom_limits": bad})
        assert r.status_code == 400
    r = client.post("/api/runs", headers={"X-Agentic-QA": "1"},
                    json={"source": "https://example.test", "authorized": False, "profile": "large"})
    assert r.status_code == 400 and "permission" in r.text  # (authorization first, whatever the profile)
    assert all("Authorization" in n or "action safety" in n for n in profiles.resolve("large")["notes"])


def test_h_the_profiles_own_limits_record_why_a_run_stopped(tmp_path, monkeypatch):
    from backend import coverage
    monkeypatch.setenv("QPILOT_CONTINUATION_ROUNDS", "2")
    monkeypatch.setenv("QPILOT_CONTINUATION_TIME_S", "0")
    out = coverage.coverage_continuation_agent({"run_dir": str(tmp_path), "target_type": "web", "test_cases": [],
                                                "results": [], "deferred_optional": [], "log": [],
                                                "continuation_started": 1.0})
    assert "time budget" in out["continuation_stop"]
    assert json.loads((tmp_path / coverage.GAPS_FILE).read_text())["continuation"]["stop_reason"]
    profiles.save(tmp_path, profiles.resolve("quick"))
    assert json.loads((tmp_path / profiles.PROFILE_FILE).read_text())["profile"] == "quick"
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "profiles.save(run_dir" in src and "profiles.loaded(settings, run_dir)" in src


# ------------------------------------------------------------------ the Studio and the Jira Execution Center

@pytest.fixture
def studio_page():
    from urllib.parse import urlsplit

    from playwright.sync_api import sync_playwright
    started, previews = [], []

    def route(request):
        path = urlsplit(request.request.url).path
        if path.startswith("/api/"):
            if path == "/api/runs" and request.request.method == "POST":
                started.append(request.request.post_data_json)
                data = {"id": 1, "status": "running"}
            elif path == "/api/profiles/resolve":  # (answered by the REAL resolver)
                body = request.request.post_data_json
                previews.append(body)
                try:
                    data = profiles.resolve(body["profile"], body.get("custom_limits"), body.get("target_type", "web"))
                except ValueError as error:
                    request.fulfill(status=400, content_type="application/json", body=json.dumps({"detail": str(error)}))
                    return
            elif path == "/api/check":
                data = {"kind": "website", "ok": True, "url": "https://shop.test/", "final_url": "https://shop.test/",
                        "status": 200, "ms": 5, "login": False, "has_test_account": False, "title": "Shop", "my_tests": []}
            elif path == "/api/settings/privacy":
                data = {"mode": "local", "allowed_providers": ["ollama", "none"], "allow_mcp": False}
            elif path in ("/api/history", "/api/schedules"):
                data = []
            elif path == "/api/providers":
                data = {"default": "none", "env_provider": "none", "providers": [
                    {"id": "none", "name": "Rules only", "models": [], "ready": True}],
                    "exploration": {"hard_page_cap": 500, "time_limit_min": 30, "default_actions": 15}}
            else:
                data = {}
            request.fulfill(content_type="application/json", body=json.dumps(data))
        elif path.startswith("/static/"):
            file = ROOT / "frontend" / path.removeprefix("/static/")
            request.fulfill(content_type="text/css" if file.suffix == ".css" else "text/javascript",
                            body=file.read_text(encoding="utf-8"))
        else:
            request.fulfill(content_type="text/html", body=(ROOT / "frontend" / "chat.html").read_text(encoding="utf-8"))

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        page.route("http://qpilot.fixture/**", route)
        page.route(re.compile(r"https://.*"), lambda r: r.abort())
        page.goto("http://qpilot.fixture/")
        page.fill("#msg", "https://shop.test/")
        page.click("#sendBtn")
        page.wait_for_selector("#aiIntensity")
        yield page, started, previews
        browser.close()


def test_the_studio_previews_the_backend_limits_and_sends_what_it_previewed(studio_page):
    from playwright.sync_api import expect
    page, started, previews = studio_page
    page.select_option("#aiIntensity", "custom")
    expect(page.locator("#aiCustCasesField")).to_be_visible()
    page.fill("#aiCustCases", "9000")
    page.locator("#aiCustCases").dispatch_event("change")
    expect(page.locator("#aiProfilePreview")).to_contain_text("This run's limits")
    expect(page.locator("#aiProfilePreview")).to_contain_text("Limited: max test cases 9000 → 5000")
    page.get_by_text("Rules only").first.click()
    page.check("#aiAuth")
    page.click("#aiStart")
    page.wait_for_timeout(500)
    assert started, page.locator("#aiNote").inner_text()
    sent = started[-1]
    assert sent["profile"] == "custom" and sent["custom_limits"] == previews[-1]["custom_limits"]
    assert sent["custom_limits"]["max_test_cases"] == 9000  # (the server applies the same cap the preview showed)


def test_r0a_the_studio_shows_sends_and_previews_items_per_listing(studio_page, monkeypatch):
    from playwright.sync_api import expect
    page, started, previews = studio_page
    monkeypatch.setenv("SWARM_SAMPLE", "3")  # (tests/conftest.py sets 0 for every test: the installation's own value)
    expect(page.locator("#aiCustSampleField")).to_be_hidden()  # (a named profile sets it: shown in the preview)
    page.select_option("#aiIntensity", "thorough")
    expect(page.locator("#aiProfilePreview")).to_contain_text("every listed item opened")
    page.select_option("#aiIntensity", "standard")
    expect(page.locator("#aiProfilePreview")).to_contain_text("3 items opened per listing")
    page.select_option("#aiIntensity", "custom")
    expect(page.locator("#aiCustSampleField")).to_be_visible()
    page.fill("#aiCustSample", "5")
    page.locator("#aiCustSample").dispatch_event("change")
    expect(page.locator("#aiProfilePreview")).to_contain_text("5 items opened per listing")
    assert previews[-1]["custom_limits"]["product_sample"] == 5
    page.get_by_text("Rules only").first.click()
    page.check("#aiAuth")
    page.click("#aiStart")
    page.wait_for_timeout(500)
    assert started and started[-1]["custom_limits"]["product_sample"] == 5  # (what was previewed is what runs)


# ------------------------------------------------------------------ R0-a: product sampling is a profile key

def test_r0a_product_sampling_is_a_profile_key_previewed_run_and_recorded(monkeypatch):
    monkeypatch.delenv("SWARM_SAMPLE", raising=False)
    jobs = {}
    monkeypatch.setattr(server, "jobs", jobs)

    def _launch(m, **req):  # (one launch after another: the earlier one is not 'running')
        jobs.clear()
        return _launch_once(m, **req)
    assert profiles.resolve("standard")["effective"]["product_sample"] == profiles.DEFAULT_PRODUCT_SAMPLE
    assert profiles.resolve("quick")["effective"]["product_sample"] == 2
    assert profiles.resolve("large")["effective"]["product_sample"] == 3
    assert profiles.resolve("custom", {"product_sample": 7})["effective"]["product_sample"] == 7
    assert "product_sample" in profiles.resolve("large", target_type="api")["not_applicable"]
    # the Thorough PROFILE alone (Jira / API / MCP send no tick) opens every listed item
    cmd, env = _launch(monkeypatch, profile="thorough")
    assert env["SWARM_SAMPLE"] == "0" and json.loads(env["QPILOT_PROFILE_RESOLVED"])["effective"]["product_sample"] == 0
    assert _worker_loaded(cmd, env)["product_sample"] == 0
    # the Thorough tick with another profile: every item too, and the record says so
    cmd, env = _launch(monkeypatch, profile="standard", thorough=True)
    assert env["SWARM_SAMPLE"] == "0" and json.loads(env["QPILOT_PROFILE_RESOLVED"])["effective"]["product_sample"] == 0
    # Standard: the sample the preview shows is the one the worker loads
    cmd, env = _launch(monkeypatch, profile="standard")
    assert env["SWARM_SAMPLE"] == "3" and _worker_loaded(cmd, env)["product_sample"] == 3
    # no profile: unchanged behaviour (3), and the worker's effective_config.json records it
    cmd, env = _launch(monkeypatch)
    assert env["SWARM_SAMPLE"] == "3" and _worker_loaded(cmd, env)["product_sample"] == 3
