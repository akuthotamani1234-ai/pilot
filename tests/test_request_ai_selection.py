"""Provider routing at actual adapter boundaries; all credentials and responses are synthetic."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from backend import android_design, cost, ios, llm, privacy, requirements_api, server
from backend.config import resolved_model


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    monkeypatch.setattr(privacy, "POLICY_PATH", tmp_path / "policy.json")
    privacy.save_policy(privacy.PrivacyPolicy(mode="cloud", cloud_consent=True))
    monkeypatch.delenv("BLOWAI_PRIVACY_MODE", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-flash-lite-latest")
    started = {}
    monkeypatch.setattr(server, "jobs", started)
    monkeypatch.setattr(server, "RUNS", tmp_path)
    return started


def test_parallel_rest_and_ios_planners_use_only_their_request_credentials(cloud, tmp_path, monkeypatch):
    from appium import webdriver

    rendezvous = threading.Barrier(2)
    calls = []
    def post(url, *, headers, json, timeout):
        calls.append((url, json["model"], dict(headers)))
        rendezvous.wait(timeout=5)
        reply = '[{"case":"TC-1","not_possible":"no matching operation or control"}]'
        body = ({"choices": [{"message": {"content": reply}}]} if "openai.com" in url
                else {"content": [{"text": reply}]})
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: body)
    monkeypatch.setattr(llm.requests, "post", post)
    monkeypatch.setattr(webdriver, "Remote", lambda *a, **k: SimpleNamespace(quit=lambda: None))
    monkeypatch.setattr(ios, "explore", lambda *a, **k: {
        "screens": [{"id": "home", "path": [], "controls": []}], "skipped": [],
        "transitions": [], "context_switches": []})
    cases = [{"tc": "TC-1", "text": "Show the order", "title": "Order"}]
    api = requirements_api.ExecutionTarget(type="api", url="http://localhost", llm_provider="openai",
                                          llm_model="gpt-recording", api_key="first-fixture")
    mobile = requirements_api.ExecutionTarget(type="ios", ios={"bundle_id": "org.example.app"},
                                             llm_provider="anthropic", llm_model="claude-recording",
                                             api_key="second-fixture")
    ids = [requirements_api._launch_api(api, cases, ["TC-1"]),
           requirements_api._launch_ios(mobile, cases, ["TC-1"])]
    deadline = time.monotonic() + 10
    while any(cloud[n]["status"] == "running" for n in ids) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(calls) == 2
    assert any("openai.com" in u and m == api.llm_model and h["Authorization"] == "Bearer first-fixture"
               for u, m, h in calls)
    assert any("anthropic.com" in u and m == mobile.llm_model and h["x-api-key"] == "second-fixture"
               for u, m, h in calls)
    for job_id, target in zip(ids, (api, mobile)):
        job = cloud[job_id]
        assert job["status"] == "done", job["lines"]
        rows = cost.read_usage(tmp_path / job["run"])
        assert [(r["provider"], r["model"], r["ok"]) for r in rows] == [(target.llm_provider, target.llm_model, True)]
        assert target.api_key not in json.dumps(rows)


def test_generated_android_python_uses_selected_adapter_and_budget(cloud, tmp_path, monkeypatch):
    def post(url, *, headers, json, timeout):
        assert "openai.com" in url and json["model"] == "gpt-recording"
        assert headers["Authorization"] == "Bearer generator-fixture"
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "choices": [{"message": {"content": 'def test_home(mobile):\n    mobile.assert_visible("E1")'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 100}})
    monkeypatch.setattr(llm.requests, "post", post)
    config = llm.request_config("openai", "gpt-recording", "generator-fixture", budget=0.000001)
    with llm.request_scope(config, tmp_path):
        result = android_design.generate_scripts({"config": {"allow_rules_fallback": False}, "run_dir": tmp_path,
            "test_cases": [android_design.normalize_case({"id": "home", "plan": [["assert_visible", ["E1"]]]})]})
        assert result["script_sources"]["test_android_generated.py"] == "llm"
        with pytest.raises(llm.LLMError, match="budget"):
            llm.ask_llm("no second call")
    assert resolved_model("gemini", "") == "gemini-flash-lite-latest"
    assert llm.current_config() is llm.settings


def test_privacy_blocks_explicit_cloud_provider(cloud):
    privacy.save_policy(privacy.PrivacyPolicy(mode="local"))
    with pytest.raises(privacy.PrivacyError):
        llm.request_config("openai", "gpt-recording", "fixture")


def test_every_provider_key_is_excluded_from_resume_settings():
    from main import SECRET_SETTINGS
    assert {field for field, _, _ in llm._PROVIDER_KEYS.values()} <= SECRET_SETTINGS
    assert "test_accounts" in SECRET_SETTINGS


@pytest.mark.real_preflight
@pytest.mark.parametrize("explicit_model", ["", "private-fine-tuned-model"])
def test_web_worker_and_readiness_agree_on_model(cloud, explicit_model, monkeypatch):
    import subprocess
    import sys

    from backend import execution_preflight
    original_run = subprocess.run
    expected = explicit_model or "gemini-flash-lite-latest"
    monkeypatch.setenv("GEMINI_API_KEY", "worker-fixture")
    monkeypatch.setattr(execution_preflight, "_provider_entry", lambda p: {"has_key": True})
    seen = {}
    def launch(command, **opts):
        seen.update(opts["env"])
        return SimpleNamespace(stdout=[])
    with monkeypatch.context() as worker:
        worker.setattr(server.subprocess, "Popen", launch)
        worker.setattr(server, "_reader", lambda job: None)
        worker.setattr(server, "_audit", lambda *a, **k: None)
        server._launch_run(server.RunRequest(source="https://example.test", authorized=True, llm_provider="gemini",
                                             llm_model=explicit_model, llm_budget_usd=0.25), None)
    assert execution_preflight.ai_status("gemini", explicit_model)["model"] == expected
    check = original_run([sys.executable, "-c",
        "from backend.config import settings as s; print(s.llm_provider, s.llm_model, s.llm_budget_usd)"],
        cwd=server.ROOT, env=seen, check=True, capture_output=True, text=True)
    assert check.stdout.strip() == f"gemini {expected} 0.25"
