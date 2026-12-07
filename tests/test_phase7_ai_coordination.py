"""Phase 7 acceptance: AI requests coordinated across worker PROCESSES, budgets by reservation, honest usage and cost.

Real separate OS processes share the coordinator's SQLite file (A-D); provider answers are local fakes (no AI call).

  A  workers sharing one credential never exceed its request limit
  B  separate credentials do not wait for each other
  C  simultaneous reservations cannot together pass the run's budget
  D  a crashed worker's reservation is recovered (expired), and says so
  D2 ... but its estimate stays charged to the run's budget and the key's cap (the provider may have billed it);
     a worker that releases late replaces the estimate with the reported usage
  E  readiness probes go through the same accounting
  F  Retry-After is respected
  G  exhausted quota is not retried
  H  unknown pricing stays unknown
  I  no raw credential in coordination records or cost reports
  J  approved cases stay accounted for when the budget is used up
  K  a cancelled request is released and recorded; history is kept
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from backend import cost, llm
from backend.llm import coordination as co

ROOT = Path(__file__).resolve().parent.parent
SECRET = "sk-phase7-raw-key-never-stored-123"


def _workers(n, *, credential, hold, limit, budget=None, est_cost=None, execution="ex-1", ttl=60, release=True,
             together=False):
    """n worker processes reserving one AI request each. together=True: they all reserve at the same moment (a start
    barrier) - starting a process can take longer than `hold` on a busy machine, and a worker that already finished
    has released its reservation."""
    start = time.time() + 8 if together else 0
    code = (
        "import sys, time; from backend.llm import coordination as co\n"
        f"while time.time() < {start!r}:\n    time.sleep(0.005)\n"
        f"try:\n"
        f"    rid = co.reserve(provider='openai', model='m', credential={credential!r}, execution={execution!r},"
        f" est_in=10, reserved_out=10, est_cost={est_cost!r}, budget_usd={budget!r}, max_in_flight={limit},"
        f" ttl_s={ttl})\n"
        f"except co.AdmissionRefused:\n    print('refused'); sys.exit(0)\n"
        f"time.sleep({hold})\n"
        + ("co.release(rid, status='ok', cost=0.0, measured=True)\n" if release else "")
        + "print('done')\n")
    procs = [subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True)
             for _ in range(n)]
    return [p.communicate(timeout=120)[0].strip() for p in procs]


def _rows():
    db = sqlite3.connect(str(co.db_path()))
    db.row_factory = sqlite3.Row
    return [dict(r) for r in db.execute("SELECT * FROM ai_requests ORDER BY created")]


def _max_overlap(rows, credential):
    events = sorted([(r["created"], 1) for r in rows if r["credential"] == credential]
                    + [(r["finished"] or r["expires"], -1) for r in rows if r["credential"] == credential])
    cur = peak = 0
    for _t, d in events:
        cur += d
        peak = max(peak, cur)
    return peak


def test_a_workers_sharing_one_credential_respect_its_limit():
    out = _workers(6, credential="openai:same", hold=0.4, limit=2)
    assert out == ["done"] * 6
    assert _max_overlap(_rows(), "openai:same") <= 2


def test_b_separate_credentials_are_isolated():
    start = time.monotonic()
    procs = [subprocess.Popen([sys.executable, "-c",
             "import time; from backend.llm import coordination as co\n"
             f"rid = co.reserve(provider='openai', model='m', credential='openai:k{i}', execution='e', est_in=1,"
             " reserved_out=1, est_cost=None, budget_usd=None, max_in_flight=1, ttl_s=60)\n"
             "time.sleep(1.0); co.release(rid, status='ok')"], cwd=ROOT) for i in range(3)]
    for p in procs:
        p.wait(timeout=60)
    assert time.monotonic() - start < 2.8  # (three different keys run side by side, not one after another)
    assert all(_max_overlap(_rows(), f"openai:k{i}") == 1 for i in range(3))


def test_c_simultaneous_reservations_cannot_pass_the_budget():
    out = _workers(6, credential="openai:b", hold=0.5, limit=10, budget=1.0, est_cost=0.4, together=True)
    assert out.count("done") == 2 and out.count("refused") == 4  # (0.4 + 0.4 <= 1.0 < 0.4 * 3)


def test_d_a_crashed_workers_reservation_is_recovered():
    assert _workers(1, credential="openai:crash", hold=0, limit=1, ttl=0.2, release=False) == ["done"]
    time.sleep(0.3)
    assert _workers(1, credential="openai:crash", hold=0, limit=1) == ["done"]  # (its slot came back)
    states = [r["state"] for r in _rows() if r["credential"] == "openai:crash"]
    assert states[0] == "expired" and "did not release" in _rows()[0]["status"]


def test_d2_a_crashed_workers_estimate_stays_charged_until_its_usage_is_known(monkeypatch):
    monkeypatch.setenv("QPILOT_AI_CREDENTIAL_BUDGET_USD", "1.0")
    # the worker crashed after the provider answered: its slot comes back, its spending must not vanish
    assert _workers(1, credential="openai:cr2", hold=0, limit=1, ttl=0.2, release=False, budget=1.0, est_cost=0.6,
                    execution="ex-crash") == ["done"]
    time.sleep(0.3)
    # 0.6 (expired, still charged) + 0.6 > 1.0: refused for the run's budget AND for the key's total cap
    assert _workers(1, credential="openai:cr2", hold=0, limit=1, budget=1.0, est_cost=0.6,
                    execution="ex-crash") == ["refused"]
    assert _workers(1, credential="openai:cr2", hold=0, limit=1, est_cost=0.6, execution="ex-other") == ["refused"]
    crashed = next(r for r in _rows() if r["credential"] == "openai:cr2")
    assert crashed["state"] == "expired"
    u = co.usage("ex-crash", budget_usd=1.0)
    assert u["expired"] == 1 and u["expired_estimate_usd"] == 0.6 and u["estimated_cost_usd"] == 0.6
    assert u["budget_remaining_usd"] == 0.4
    assert co.credential_usage("openai:cr2")["estimated_cost_usd"] == 0.6
    # the worker was only slow: its late release records what the provider reported, which replaces the estimate
    co.release(crashed["id"], status="ok", in_tokens=10, out_tokens=3, cost=0.05, measured=True)
    u = co.usage("ex-crash", budget_usd=1.0)
    assert u["expired"] == 0 and u["estimated_cost_usd"] == 0.05 and u["measured_requests"] == 1
    assert _workers(1, credential="openai:cr2", hold=0, limit=1, budget=1.0, est_cost=0.6,
                    execution="ex-crash") == ["done"]


@pytest.mark.real_preflight
def test_e_readiness_probes_are_accounted(monkeypatch):
    import importlib.util  # (the suite stubs probe_provider everywhere: a fresh copy is the real one)
    spec = importlib.util.find_spec("backend.execution_preflight")
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    monkeypatch.setattr(llm, "_ask_once", lambda *a, **k: ("OK", 7, 1))
    ai = real.probe_provider({"provider": "openai", "model": "gpt-4o-mini"}, SECRET)
    assert ai.get("ready", True) is not False
    probes = [r for r in _rows() if r["execution"] == "readiness:openai"]
    assert len(probes) == 1 and probes[0]["measured"] == 1 and probes[0]["in_tokens"] == 7
    assert SECRET not in json.dumps(probes) and probes[0]["credential"].startswith("openai:")


def _fail_with(diagnostics, message):
    def fake(*a, **k):
        import requests
        response = requests.Response()
        response.status_code = 429
        raise llm.LLMError(message, diagnostics=dict(diagnostics)) from requests.HTTPError("HTTP 429", response=response)
    return fake


def test_f_retry_after_is_respected(monkeypatch):
    waited, calls = [], []
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm.time, "sleep", lambda s: waited.append(s))

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            return _fail_with({"classification": "temporary", "retry_after_s": 1.5}, "openai is rate-limited (HTTP 429).")()
        return ("fine", 5, 2)
    monkeypatch.setattr(llm, "_ask_once", flaky)
    with llm.request_scope(replace(llm.settings, llm_provider="openai", llm_model="gpt-4o-mini", openai_api_key="k")):
        assert llm.ask_llm("hello") == "fine"
    assert sum(waited) >= 1.5 and len(calls) == 2
    assert any(r["rate_limited"] for r in _rows())


def test_g_exhausted_quota_is_not_retried(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "_ask_once", lambda *a, **k: calls.append(1) or _fail_with(
        {"classification": "quota", "error_code": "insufficient_quota"}, "openai API quota reached (HTTP 429).")())
    with llm.request_scope(replace(llm.settings, llm_provider="openai", llm_model="gpt-4o-mini", openai_api_key="k")):
        with pytest.raises(llm.LLMError):
            llm.ask_llm("hello")
    assert len(calls) == 1


def test_h_unknown_pricing_stays_unknown(tmp_path, monkeypatch):
    assert cost.pricing("huggingface", "meta-llama/x") == "unknown"
    assert cost.pricing("openai", "some-unpriced-model") == "unknown"
    assert cost.pricing("openai", "gpt-4o-mini") == "known" and cost.pricing("ollama", "x") == "local"
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "_ask_once", lambda *a, **k: ("fine", 0, 0))  # (no usage reported: estimated)
    run = tmp_path / "run_h"
    run.mkdir()
    config = replace(llm.settings, llm_provider="huggingface", llm_model="meta-llama/x", huggingface_api_key=SECRET)
    with llm.request_scope(config, run):
        llm.ask_llm("hello")
        report = cost.write_report(run, [], [])
    assert report["pricing"] == "unknown" and "NOT estimated" in report["note"]
    assert report["usage_basis"] == {"measured_calls": 0, "estimated_calls": 1}
    assert report["coordination"]["unknown_price_requests"] == 1 and report["coordination"]["estimated_requests"] == 1
    # I: no raw credential anywhere
    assert SECRET not in (run / "cost.json").read_text() and SECRET.encode() not in co.db_path().read_bytes()


def test_j_approved_cases_stay_accounted_when_the_budget_is_used_up(monkeypatch):
    from backend import api_testing
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "_ask_once", lambda *a, **k: ("[]", 10, 10))
    config = replace(llm.settings, llm_provider="openai", llm_model="gpt-4o", openai_api_key="k", llm_budget_usd=0.0000001)
    with llm.request_scope(config, None):
        with pytest.raises(llm.LLMError) as err:
            llm.ask_llm("plan " * 2000)
    kind = llm.ai_failure(err.value)
    assert kind["category"] == "budget_exhausted" and kind["retryable"] is False
    why = {"TC-J-1": api_testing.planning_failure(err.value, "API tests")}
    rec = api_testing.to_run_cases([], why, ["TC-J-1"])[0]
    assert rec["execution_status"] == "Blocked" and rec["blocked_by_provider"]  # (said, never dropped)


def test_k_a_cancelled_request_is_released_and_recorded():
    with pytest.raises(RuntimeError):
        with co.slot(provider="openai", model="m", credential="openai:k", execution="ex-k", est_in=1, reserved_out=1,
                     est_cost=0.01, budget_usd=None, max_in_flight=1, ttl_s=60):
            raise RuntimeError("the run was stopped")
    row = [r for r in _rows() if r["execution"] == "ex-k"][0]
    assert row["state"] == "done" and row["status"] == "cancelled"
    assert co.usage("ex-k")["in_flight"] == 0  # (its slot is free again)


def test_l_a_rules_only_run_is_not_reported_as_unknown_pricing(tmp_path):
    assert cost.pricing("none", "") == "none"
    run = tmp_path / "run_l"
    run.mkdir()
    with llm.request_scope(replace(llm.settings, llm_provider="none", llm_model=""), run):
        report = cost.write_report(run, [], [])
    assert report["pricing"] == "none" and "no AI cost" in report["note"] and "NOT estimated" not in report["note"]
