"""W11 per-run AI caps, all with local fake AI answers (no AI call, no credit used):

  token cap      LLM_MAX_TOKENS_RUN is enforced by reservation, across worker PROCESSES, also for an unpriced model
  retry cap      LLM_MAX_RETRIES_RUN stops retries once the run made that many (counted once per retry)
  estimate       a LOW - HIGH range before the run, from history or stated assumptions, clipped by the caps
  live           the Studio's live cost shows what is left of each cap and warns at 80 %
  restart        the key's total cap (QPILOT_AI_CREDENTIAL_BUDGET_USD) survives a restart: it is in the shared file
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from backend import cost, llm
from backend.llm import coordination as co

ROOT = Path(__file__).resolve().parent.parent


def _reserve(execution="run-w11", est_in=100, out=100, token_budget=None, est_cost=None, budget=None):
    return co.reserve(provider="openai", model="m", credential="openai:x", execution=execution, est_in=est_in,
                      reserved_out=out, est_cost=est_cost, budget_usd=budget, max_in_flight=50, ttl_s=60,
                      token_budget=token_budget)


def test_token_cap_counts_reported_usage_and_held_reservations():
    a = _reserve(token_budget=500)                       # holds 200
    co.release(a, status="ok", in_tokens=50, out_tokens=30, measured=True)  # now 80 used
    _reserve(token_budget=500)                           # holds 200 -> 280
    _reserve(token_budget=500)                           # 480
    with pytest.raises(co.AdmissionRefused, match=r"token cap of 500 .*used or reserved 480"):
        _reserve(token_budget=500)
    assert _reserve(execution="another-run", token_budget=500)  # (another run has its own cap)
    u = co.usage("run-w11", token_budget=500)
    assert u["tokens_used_or_held"] == 480 and u["tokens_remaining"] == 20


def test_token_cap_also_limits_a_model_whose_price_is_unknown():
    for _ in range(2):
        _reserve(token_budget=450, est_cost=None, budget=1.0)  # (no price: the USD budget cannot count it)
    with pytest.raises(co.AdmissionRefused, match="LLM_MAX_TOKENS_RUN"):
        _reserve(token_budget=450, est_cost=None, budget=1.0)


def test_parallel_worker_processes_cannot_together_pass_the_token_cap():
    code = ("from backend.llm import coordination as co\n"
            "try:\n    co.reserve(provider='openai', model='m', credential='openai:x', execution='px', est_in=100,"
            " reserved_out=100, est_cost=None, budget_usd=None, max_in_flight=50, ttl_s=60, token_budget=1000)\n"
            "    print('ok')\nexcept co.AdmissionRefused:\n    print('refused')\n")
    procs = [subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True)
             for _ in range(8)]
    got = [p.communicate(timeout=120)[0].strip() for p in procs]
    assert got.count("ok") == 5 and got.count("refused") == 3, got
    assert co.usage("px")["tokens_used_or_held"] == 1000


def test_retry_cap_stops_retries_for_the_whole_run(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setenv("QPILOT_EXECUTION_ID", "run-retries")

    def busy_error(*a, **k):  # an HTTP 503 as the provider would answer it (a retryable failure)
        calls.append(1)
        resp = llm.requests.Response()
        resp.status_code = 503
        try:
            raise llm.requests.HTTPError(response=resp)
        except llm.requests.HTTPError as cause:
            raise llm.LLMError("openai is busy (HTTP 503).", diagnostics={"classification": "temporary",
                                                                           "retry_after_s": 0.0}) from cause
    monkeypatch.setattr(llm, "_ask_once", busy_error)
    config = replace(llm.settings, llm_provider="openai", llm_model="gpt-4o-mini", openai_api_key="k",
                     llm_max_retries_run=3, llm_budget_usd=0)
    with llm.request_scope(config):
        for _ in range(3):
            with pytest.raises(llm.LLMError):
                llm.ask_llm("hello", max_attempts=3)
    # 1st call: 1 try + 2 retries; 2nd call: 1 try + 1 retry (cap 3 reached); 3rd call: 1 try, no retry
    assert len(calls) == 6, len(calls)
    assert co.retries_used("run-retries") == 3
    assert co.usage("run-retries", retry_cap=3)["retries_remaining"] == 0


def test_without_a_retry_cap_retries_are_unchanged(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setenv("QPILOT_EXECUTION_ID", "run-free")

    def busy_error(*a, **k):
        calls.append(1)
        resp = llm.requests.Response()
        resp.status_code = 503
        try:
            raise llm.requests.HTTPError(response=resp)
        except llm.requests.HTTPError as cause:
            raise llm.LLMError("busy", diagnostics={"classification": "temporary", "retry_after_s": 0.0}) from cause
    monkeypatch.setattr(llm, "_ask_once", busy_error)
    with llm.request_scope(replace(llm.settings, llm_provider="openai", llm_model="gpt-4o-mini", openai_api_key="k",
                                   llm_max_retries_run=0, llm_budget_usd=0)):
        for _ in range(2):
            with pytest.raises(llm.LLMError):
                llm.ask_llm("hello", max_attempts=3)
    assert len(calls) == 6


def test_usage_counts_each_retry_once():
    rid = _reserve(execution="rx")
    co.release(rid, status="failed", retries=0)
    for k in (1, 2):
        co.release(_reserve(execution="rx"), status="failed" if k == 1 else "ok", retries=k)
    assert co.usage("rx")["retries"] == 2 and co.retries_used("rx") == 2


def test_estimate_is_a_range_from_assumptions_and_the_caps_clip_it(tmp_path):
    est = cost.estimate_range(test_cases=100, provider="openai", model="gpt-4o-mini", runs_dir=tmp_path)
    assert est["ai"] and "assumptions" in est["basis"] and est["calls"] == [5, 80]
    assert est["cost_usd"][0] < est["cost_usd"][1] and "not a quote" in est["note"]
    capped = cost.estimate_range(test_cases=100, provider="openai", model="gpt-4o-mini", runs_dir=tmp_path,
                                 budget_usd=0.01, token_budget=10_000)
    assert capped["cost_usd"][1] == 0.01 and "stops using AI there" in capped["budget_limits"]
    assert "token cap" in capped["token_cap_limits"]
    assert cost.estimate_range(test_cases=10, provider="none")["ai"] is False
    unknown = cost.estimate_range(test_cases=10, provider="openai", model="some-new-model", runs_dir=tmp_path)
    assert unknown["cost_usd"] is None and unknown["pricing"].startswith("unknown")


def test_estimate_learns_from_this_installations_earlier_runs(tmp_path):
    for n, (calls, cases, tin) in enumerate([(10, 50, 100_000), (20, 50, 300_000), (5, 25, 40_000)]):
        d = tmp_path / f"run{n}"
        d.mkdir()
        (d / "cost.json").write_text(json.dumps({"calls": calls, "test_cases": cases, "tokens_in": tin,
                                                 "tokens_out": calls * 100}))
    est = cost.estimate_range(test_cases=100, provider="openai", model="gpt-4o-mini", runs_dir=tmp_path)
    assert "last 3 runs" in est["basis"] and est["calls"] == [20, 40]
    assert est["input_tokens"] == [20 * 8000, 40 * 15000]


def test_live_view_shows_what_is_left_and_warns_near_a_cap(tmp_path, monkeypatch):
    run = tmp_path / "run-live"
    run.mkdir()
    monkeypatch.setattr(cost.settings, "llm_provider", "openai")
    monkeypatch.setattr(cost.settings, "llm_budget_usd", 1.0)
    monkeypatch.setattr(cost.settings, "llm_max_tokens_run", 1000)
    monkeypatch.setattr(cost.settings, "llm_max_retries_run", 5)
    cost.write_limits(run)
    assert json.loads((run / "ai_limits.json").read_text()) == {
        "budget_usd": 1.0, "token_budget": 1000, "retry_cap": 5, "provider": "openai"}
    co.release(_reserve(execution="run-live"), status="ok", in_tokens=100, out_tokens=50, measured=True)
    calm = cost.live_limits(run, 0.10)
    assert calm["budget_remaining_usd"] == 0.9 and calm["tokens_remaining"] == 850 and "warning" not in calm
    _reserve(execution="run-live", est_in=500, out=200)  # 850 of 1000 used or held
    hot = cost.live_limits(run, 0.85)
    assert "85% of the AI budget" in hot["warning"] and "of the AI token cap (1000)" in hot["warning"]
    assert "continues with its built-in rules" in hot["warning"]


def test_the_live_api_carries_the_caps(tmp_path, monkeypatch):
    from backend import server
    run = tmp_path / "run-api"
    run.mkdir()
    (run / "ai_limits.json").write_text(json.dumps({"budget_usd": 2.0, "token_budget": None, "retry_cap": None,
                                                    "provider": "openai"}))
    (run / "llm_usage.jsonl").write_text(json.dumps({"tokens_in": 10, "tokens_out": 5, "cost_usd": 1.9}) + "\n")
    monkeypatch.setattr(server, "RUNS", tmp_path)
    c = server._live_cost(run)
    assert c["cost_usd"] == 1.9 and c["budget_remaining_usd"] == pytest.approx(0.1) and "95%" in c["warning"]


def test_the_preview_api_returns_the_estimate_and_caps(monkeypatch):
    from fastapi.testclient import TestClient

    from backend import server
    from backend.config import settings
    monkeypatch.setattr(settings, "llm_max_tokens_run", 50_000)
    client = TestClient(server.app, base_url="http://127.0.0.1")
    r = client.post("/api/profiles/resolve", headers={"X-Agentic-QA": "1"},
                                    json={"profile": "quick", "provider": "openai", "model": "gpt-4o-mini"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ai_estimate"]["ai"] and body["ai_caps"]["token_budget"] == 50_000
    assert body["ai_caps"]["budget_usd"] == body["effective"]["llm_budget_usd"]
    off = client.post("/api/profiles/resolve", headers={"X-Agentic-QA": "1"},
                                      json={"profile": "quick", "provider": "none"}).json()
    assert off["ai_estimate"]["ai"] is False


def test_the_keys_total_cap_survives_a_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_AI_CREDENTIAL_BUDGET_USD", "0.05")
    co.release(_reserve(execution="before-restart", est_cost=0.03), status="ok", cost=0.04, measured=True)
    code = ("from backend.llm import coordination as co\n"  # (a NEW process: as after a restart of the Studio)
            "try:\n    co.reserve(provider='openai', model='m', credential='openai:x', execution='after', est_in=1,"
            " reserved_out=1, est_cost=0.02, budget_usd=None, max_in_flight=5, ttl_s=60)\n    print('ok')\n"
            "except co.AdmissionRefused as e:\n    print('refused', e)\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120,
                         check=False).stdout
    assert out.startswith("refused") and "total cap of $0.05" in out
