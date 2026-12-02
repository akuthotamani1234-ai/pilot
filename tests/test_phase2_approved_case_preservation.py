"""Phase 2 acceptance: every selected approved case, and every approved assertion, keeps a traceable outcome.

All tests here are SIMULATED or use RECORDING ADAPTERS (a fake AI that records the prompts it is given, a fake
Android device, stored run files written by the test). Nothing calls a paid AI, a real device or a real Jira.

  A  over-budget hybrid suite: approved cases are reserved first, never displaced by optional ones
  B  approved cases alone over the budget: the rest are DEFERRED, recorded and retryable - never silently cut
  C  long Android requirements (> 12 000 characters): the last case and its last expected result reach the planner
  D  several Android planning batches: every case once, none duplicated, none truncated, each with an outcome
  E  REST planning failures: credits, quota, rate limit, timeout, network, key, bad output, unsupported - classified
  F  iOS planning failures: the same classification
  G  an approved assertion removed by a repair / missing from a script: never fully validated
  H  an interrupted batched execution: completed and outstanding cases stay traceable
  I  resuming it: outstanding cases are run, earlier evidence and attempts are kept, no duplicate records
  J  UI / report totals reconcile with the stored records
  L  historical records (written before Phase 2) still read, count and reconcile
  +  no credential reaches a handoff file, ledger, deferred ledger or result
(K, the Phase 1 regression, is the existing suites: tests/test_request_ai_selection.py and the provider / MCP /
privacy / credential tests, run with these.)
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from backend import requirement_tests as rt
from backend.atlassian import bridge
from backend.llm import LLMError, ai_failure

SECRET_PASSWORD = "pw-Phase2-Secret-91x"
SECRET_KEY = "sk-phase2-never-shown-000"


# ------------------------------------------------------------------ helpers

def _case(cid, *, title=None, expected="the result is shown", assertions=(), req="QPL-9"):
    return {"id": cid, "tenant_id": "t", "requirement_id": req, "status": "approved", "fingerprint": cid, "version": 1,
            "kind": "positive", "title": title or cid, "preconditions": [], "steps": ["do it"], "expected": expected,
            "assertions": list(assertions), "test_data_needs": [], "source_key": f"jira:{req}", "source_version": 1,
            "criterion_ids": [f"{req}#AC-1"]}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, "refresh", lambda *a, **k: None)
    conn = bridge.connect(tmp_path / "req.db")
    yield conn
    conn.close()


def _plan(db, ids, target=None, **case_kw):
    for cid in ids:
        bridge._save(db, "t", _case(cid, **case_kw), "test")
    return bridge.plan(db, "t", ids, "requirements", target or {"type": "web", "url": "https://shop.test"})


def _run_dir(tmp_path, name, cases, deferred=None):
    run = tmp_path / name
    run.mkdir()
    (run / "test_cases.json").write_text(json.dumps(cases))
    if deferred is not None:
        rt.write_deferred(run, deferred, 100)
    return run


def _approved(n, start=1, title="Approved {}"):
    return [{"id": f"rq{i}", "requirement_test": f"TC-QPL-9-{i}", "my_test": f"rq_tc_qpl_9_{i}",
             "title": title.format(i), "steps": [f"step {i}"]} for i in range(start, start + n)]


def _optional(n):
    return [{"id": f"auto{i}", "title": f"Explore {i}", "steps": [f"look {i}"], "ai": True, "type": "exploratory"}
            for i in range(n)]


# ------------------------------------------------------------------ A / B: the hybrid suite budget

def test_a_over_budget_hybrid_keeps_every_approved_case_ahead_of_optional_ones():
    approved = _approved(100)
    approved[37]["title"] = "Checkout shows the order total"  # (a pay-ish title used to be ranked last and cut)
    optional = _optional(250)
    optional[0] = {"id": "dup", "title": approved[5]["title"], "steps": approved[5]["steps"]}  # repeats an approved case
    kept, left_out, deferred = rt.budget_suite(optional[:120] + approved + optional[120:], room=300)
    kept_ids = [c.get("requirement_test") for c in kept if c.get("requirement_test")]
    assert kept_ids == [c["requirement_test"] for c in approved]  # all 100, in their order, first
    assert kept[:100] == approved and not deferred
    assert len(kept) == 300 and "dup" not in {c["id"] for c in kept + left_out}  # (the duplicate optional case only)
    assert len(left_out) == 250 - 1 - 200  # optional cases beyond the budget: optional, counted, never approved


def test_a_your_own_tests_come_before_optional_cases_but_after_approved_ones():
    own = [{"id": "own1", "my_test": "mine_1", "title": "Mine"}]
    kept, left_out, deferred = rt.budget_suite(_optional(5) + own + _approved(2), room=3)
    assert [c["id"] for c in kept] == ["rq1", "rq2", "own1"] and len(left_out) == 5 and not deferred


def test_b_approved_cases_over_the_budget_are_deferred_recorded_and_retryable(db, tmp_path):
    approved = _approved(120)
    kept, left_out, deferred = rt.budget_suite(approved + _optional(10), room=100)
    assert len(kept) == 100 and len(deferred) == 20 and len(left_out) == 10
    assert {c["requirement_test"] for c in kept} | {c["requirement_test"] for c in deferred} == {
        c["requirement_test"] for c in approved}  # nothing approved is lost
    ids = [c["requirement_test"] for c in approved]
    ex = _plan(db, ids)["execution"]
    ran = [{"requirement_test": c["requirement_test"], "tc_id": c["requirement_test"], "execution_status": "Passed",
            "check_count": 2} for c in kept]
    run = _run_dir(tmp_path, "run", ran, deferred)
    out = bridge.outcome_of(bridge.collect(db, "t", ex["id"], run))
    res = {r["test_case_id"]: r for r in bridge.results(db, "t", ex["id"])}
    assert len(res) == 120  # every selected case has exactly one outcome
    late = [res[c["requirement_test"]] for c in deferred]
    assert all(r["status"] == "Not run" and r["deferred"] and r["phase"] == "Deferred" and r["retryable"]
               and "MAX_TEST_CASES=100" in r["reason"] for r in late)
    assert out["tally"]["executed"] == 100 and out["tally"]["deferred"] == 20 and out["tally"]["not_run"] == 20
    assert out["tally"]["passed"] == 100  # (a deferred case never counts as executed or passed)
    rows = bridge.ledger(db, "t", bridge.get_execution(db, "t", ex["id"]))
    assert len(rows) == 120 and sum(r["stage"] == "Deferred" for r in rows) == 20


def test_b_test_design_uses_the_reserved_budget(monkeypatch):
    """The hybrid suite of test_design calls budget_suite (no second selection logic)."""
    import inspect

    from backend.agents import test_design
    src = inspect.getsource(test_design)
    assert "requirement_tests.budget_suite(designed, room)" in src and "designed[:room]" not in src
    assert "requirement_tests.write_deferred(" in src


# ------------------------------------------------------------------ C / D: Android structured handoff

def _android_tests(n, words=120):
    out = []
    for i in range(1, n + 1):
        body = " ".join(f"step{i}-{w}" for w in range(words))
        out.append({"id": f"rq_tc_qpl_9_{i}", "tc": f"TC-QPL-9-{i}", "title": f"Add an item and see the badge ({i})", "text": body,
                    "expectations": [f"result {i}.1 is shown", f"FINAL-ASSERTION-{i}: the badge reads {i}"],
                    "requirement": "QPL-9", "criteria": [f"QPL-9#AC-{i}"]})
    return out


def _android_session(tmp_path, tests):
    from tests.test_android_real_tester import FakeApp, _session
    session, _ = _session(FakeApp("shop"), tmp_path)
    session.device.config["requirement_tests"] = rt.android_handoff(tests)
    return session


JOURNEY = {"title": "x journey", "start": "S1",
           "steps": [{"action": "tap", "element": "E2"}, {"action": "assert_visible", "element": "E1"}]}


def _recording_ask(prompts, plan_all=True):
    def ask(prompt, shape):  # a recording adapter in place of the AI: what it was asked, and a valid answer
        prompts.append(prompt)
        refs = json.loads(prompt[prompt.index('{"screens"'):]).get("owner_tests") or []
        journeys = [dict(JOURNEY, case=r["ref"]) for r in refs] if plan_all else []
        return TypeAdapter(shape).validate_python({"journeys": journeys})
    return ask


def test_c_long_android_requirements_reach_the_planner_whole(tmp_path):
    tests = _android_tests(14)
    joined = "\n".join(f"[{t['tc']}] {t['text']}" for t in tests)
    assert len(joined) > 12000  # (the old handoff cut this at 12 000 characters: the last cases were lost)
    session, prompts = _android_session(tmp_path, tests), []
    session.yours_first(_recording_ask(prompts), "")
    everything = "\n".join(prompts)
    last = tests[-1]
    assert last["text"] in everything and last["expectations"][-1] in everything  # the final case, whole
    assert all(t["text"] in everything and all(e in everything for e in t["expectations"]) for t in tests)
    titles = [f["flow"]["title"] for f in session.flows]
    assert all(any(f"[{t['tc']}]" in title for title in titles) for t in tests)


def test_c_the_launcher_hands_android_structured_cases_not_a_cut_text(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from backend import requirements_api as rapi, server
    seen = {}

    async def fake(**kw):
        seen.update(kw)
        return {"id": 7}
    monkeypatch.setattr(server, "start_mobile_run", fake)
    monkeypatch.setattr(asyncio, "run", lambda coro: asyncio.new_event_loop().run_until_complete(coro))
    t = SimpleNamespace(android_mode="installed", device_id="emulator-5554", package_name="com.shop", url="",
                        app_activity="", appium_url="http://127.0.0.1:4723", privacy_mode=None, llm_provider=None,
                        llm_model=None, llm_budget_usd=None, api_key="", test_username="", test_password="")
    tests = _android_tests(14)
    assert rapi._launch_android(t, tests, None, None, only=True) == 7
    handed = rt.android_handoff(json.loads(seen["requirement_tests"]))
    assert [c["tc"] for c in handed] == [t["tc"] for t in tests] and seen["requirements"] == ""
    assert handed[-1]["expectations"][-1] == tests[-1]["expectations"][-1] and handed[-1]["text"] == tests[-1]["text"]
    assert seen["requirements_only"] is True


def test_d_android_batches_plan_every_case_once(tmp_path):
    from backend.android_interact import OWNER_BATCH
    tests = _android_tests(2 * OWNER_BATCH + 2, words=5)
    session, prompts = _android_session(tmp_path, tests), []
    session.yours_first(_recording_ask(prompts), "")
    assert len(prompts) == 3  # bounded batches: 6 + 6 + 2
    per_prompt = [[t["tc"] for t in tests if f"\"title\": \"{t['title']}\"" in p] for p in prompts]
    flat = [tc for batch in per_prompt for tc in batch]
    assert flat == [t["tc"] for t in tests]  # each case in exactly one batch, in order: no duplicate, no loss
    tagged = [f["flow"]["title"] for f in session.flows]
    assert sorted(t for t in tagged if "[TC-" in t) == sorted(f"Your test: [{t['tc']}] {t['title']}" for t in tests)


def test_d_a_case_the_ai_skips_or_repeats_is_said_once(tmp_path):
    tests = _android_tests(3, words=5)
    session = _android_session(tmp_path, tests)

    def ask(prompt, shape):  # T1 twice, T2 missing, T3 without its ref (guessed refs are never trusted)
        return TypeAdapter(shape).validate_python({"journeys": [
            dict(JOURNEY, case="T1"), dict(JOURNEY, case="T1"), dict(JOURNEY, title="a journey for something")]})
    session.yours_first(ask, "")
    flows = [f["flow"]["title"] for f in session.flows if "[TC-" in f["flow"]["title"]]
    assert flows == ["Your test: [TC-QPL-9-1] Add an item and see the badge (1)"]
    missing = {t["check"] for t in session.tried if t["outcome"] == "not automated"}
    assert {"Your test: [TC-QPL-9-2] Add an item and see the badge (2)",
            "Your test: [TC-QPL-9-3] Add an item and see the badge (3)"} <= missing


def test_d_without_an_ai_and_after_a_provider_failure_every_android_case_is_said(tmp_path):
    tests = _android_tests(9, words=3)
    session = _android_session(tmp_path, tests)
    session.yours_first(None, "")
    assert sum("[TC-QPL-9-" in t["check"] for t in session.tried) == 9  # (no longer only the first 4)
    session = _android_session(tmp_path, tests)

    def down(prompt, shape):
        raise LLMError("openai API quota or billing limit reached (HTTP 429). Add API credits.",
                       diagnostics={"classification": "quota", "error_code": "credit_balance_exhausted"})
    session.yours_first(down, "")
    said = [t for t in session.tried if "[TC-QPL-9-" in t["check"]]
    assert len(said) == 9 and all(t["outcome"] == "incomplete" and t.get("provider_failure") for t in said)
    run = tmp_path / "android_run"
    run.mkdir()
    (run / "android_interaction.json").write_text(json.dumps({"flows": [], "tried": session.tried}))
    res = bridge._android_results(run)
    assert len(res) == 9 and all(r["execution_status"] == "Blocked" and r.get("blocked_by_provider")
                                 for r in res.values())


def test_d_an_oversize_case_is_reported_for_itself_and_never_cut(tmp_path):
    tests = _android_tests(2, words=5)
    tests[1]["text"] = "x " * (rt.ANDROID_CASE_TEXT // 2 + 10)
    handed = rt.android_handoff(tests)
    assert handed[1]["oversize"] and handed[1]["text"] == " ".join(tests[1]["text"].split())
    session, prompts = _android_session(tmp_path, tests), []
    session.yours_first(_recording_ask(prompts), "")
    assert "TC-QPL-9-2" not in "".join(prompts)
    said = next(t for t in session.tried if "[TC-QPL-9-2]" in t["check"])
    assert said["outcome"] == "not automated" and "split this test case" in said["detail"]


def test_android_handoff_refuses_malformed_or_duplicate_cases():
    with pytest.raises(ValueError):
        rt.android_handoff([{"tc": "TC-1", "text": "a"}, {"tc": "TC-1", "text": "b"}])
    with pytest.raises(ValueError):
        rt.android_handoff([{"tc": "not-an-id", "text": "a"}])
    with pytest.raises(ValueError):
        rt.android_handoff("[TC-1] text")


# ------------------------------------------------------------------ E / F: classification of AI failures

FAILURES = {
    "insufficient_credits": LLMError("openai API quota or billing limit reached (HTTP 429). Add API credits.",
                                     diagnostics={"classification": "quota", "error_code": "credit_balance_exhausted"}),
    "quota_exhausted": LLMError("gemini API quota or billing limit reached (HTTP 429).",
                                diagnostics={"classification": "quota", "error_code": "project_spend_limit_exceeded"}),
    "rate_limited": LLMError("openai is rate-limited (HTTP 429). Retry when capacity is available.",
                             diagnostics={"classification": "temporary"}),
    "provider_unavailable": LLMError("openai is temporarily unavailable (HTTP 503).",
                                     diagnostics={"classification": "temporary", "http_status": 503}),
    "provider_timeout": LLMError("openai timed out after 90s.", diagnostics={"classification": "timeout"}),
    "network": LLMError("openai could not be reached (ConnectionError).", diagnostics={"classification": "connection"}),
    "invalid_credentials": LLMError("openai rejected the API key (HTTP 401).",
                                    diagnostics={"classification": "credentials", "http_status": 401}),
    "unsupported_model": LLMError("openai model or endpoint was not found (HTTP 404).",
                                  diagnostics={"classification": "model", "http_status": 404}),
    "invalid_ai_output": LLMError("the AI's answer was not valid JSON after a corrective retry: x"),
}
RETRYABLE = {"rate_limited", "provider_unavailable", "provider_timeout", "network", "invalid_ai_output"}


@pytest.mark.parametrize("category", list(FAILURES))
def test_e_ai_failures_are_classified_with_their_retryability(category):
    kind = ai_failure(FAILURES[category])
    assert kind["category"] == category and kind["retryable"] is (category in RETRYABLE)
    assert kind["provider"] is (category != "invalid_ai_output")
    assert ai_failure(ValueError("bad shape"))["category"] == "invalid_ai_output"


@pytest.mark.parametrize("category", list(FAILURES))
def test_e_rest_planning_failures_are_never_a_permanent_limitation(category):
    from backend import api_testing
    ops = [{"method": "GET", "path": "/pets", "summary": "", "params": [], "responses": {"200": {}}}]

    def ask(*a, **k):  # a recording adapter that fails exactly like the provider would
        raise FAILURES[category]
    planned, why = api_testing.tests_for_cases([{"id": "TC-A-1", "title": "list pets"}], ops, ask=ask)
    rec = api_testing.to_run_cases([], why, ["TC-A-1"])[0]
    assert not planned and "Not automated" not in rec["skip_reason"]
    assert rec["provider_category"] == category and rec["retryable"] is (category in RETRYABLE)
    if category == "invalid_ai_output":
        assert rec["execution_status"] == "Not run" and rec["skip_reason"].startswith("Design failed")
        assert bridge._result_status(rec) == "Blocked"
    else:
        assert rec["execution_status"] == "Blocked" and rec["blocked_by_provider"]


def test_e_unsupported_behaviour_and_a_real_assertion_failure_keep_their_meaning(db, tmp_path):
    from backend import api_testing
    from backend.api_testing import _Plan
    ops = [{"method": "GET", "path": "/pets", "summary": "", "params": [], "responses": {"200": {}}}]
    planned, why = api_testing.tests_for_cases(
        [{"id": "TC-A-1"}, {"id": "TC-A-2"}], ops,
        ask=lambda *a, **k: [_Plan(case="TC-A-1", not_possible="no documented operation uploads files"),
                             _Plan(case="TC-A-2", tests=[{"name": "list", "method": "GET", "path": "/pets"}])])
    results = [{"case": "TC-A-2", "name": "list", "status": "Failed", "category": "Application defect",
                "reason": "expected 200, got 500", "method": "GET", "path": "/pets", "checks": [{}]}]
    recs = {r["tc_id"]: r for r in api_testing.to_run_cases(results, why, ["TC-A-1", "TC-A-2"])}
    assert recs["TC-A-1"]["skip_reason"].startswith("Not automated") and "uploads files" in recs["TC-A-1"]["skip_reason"]
    assert recs["TC-A-2"]["execution_status"] == "Failed"  # a genuine application failure stays Failed
    ex = _plan(db, ["TC-A-1", "TC-A-2"], {"type": "api", "url": "https://api.test"})["execution"]
    run = _run_dir(tmp_path, "api_run", list(recs.values()))
    bridge.collect(db, "t", ex["id"], run)
    res = {r["test_case_id"]: r for r in bridge.results(db, "t", ex["id"])}
    assert res["TC-A-1"]["status"] == "Not automated" and res["TC-A-1"]["retryable"] is False
    assert res["TC-A-2"]["status"] == "Failed"


def test_e_a_provider_blocked_rest_case_is_blocked_by_the_provider_in_the_execution(db, tmp_path):
    from backend import api_testing
    ex = _plan(db, ["TC-A-1"], {"type": "api", "url": "https://api.test"})["execution"]
    why = {"TC-A-1": api_testing.planning_failure(FAILURES["insufficient_credits"], "API tests")}
    run = _run_dir(tmp_path, "api_run", api_testing.to_run_cases([], why, ["TC-A-1"]))
    out = bridge.outcome_of(bridge.collect(db, "t", ex["id"], run))
    r = bridge.results(db, "t", ex["id"])[0]
    assert r["status"] == "Blocked" and r["blocked_by_provider"] and r["retryable"] is False
    assert "credits" in r["corrective_action"].lower() and out["outcome"] == "provider_blocked"
    assert out["tally"]["executed"] == 0 and out["tally"]["passed"] == 0


@pytest.mark.parametrize("category", list(FAILURES))
def test_f_ios_planning_failures_are_classified_the_same_way(category, tmp_path):
    from backend import ios

    def ask(*a, **k):
        raise FAILURES[category]
    plans = ios.plan_cases([{"id": "TC-I-1", "title": "open the cart"}], [{"type": "button", "name": "Cart", "label": "Cart", "value": ""}], ask=ask)
    rec = ios.IosRun(None, tmp_path).run_case(plans[0])
    assert "Not automated" not in rec["skip_reason"] and rec["provider_category"] == category
    assert rec["retryable"] is (category in RETRYABLE)
    assert rec["execution_status"] == ("Not run" if category == "invalid_ai_output" else "Blocked")


def test_f_ios_plans_many_cases_in_bounded_batches():
    from backend import ios
    calls = []

    def ask(prompt, shape, **k):
        calls.append(prompt)
        return []
    cases = [{"id": f"TC-I-{i}", "title": f"t{i}"} for i in range(ios.PLAN_BATCH * 2 + 3)]
    plans = ios.plan_cases(cases, [{"type": "button", "name": "Cart", "label": "Cart", "value": ""}], ask=ask)
    assert len(calls) == 3 and [p.case for p in plans] == [c["id"] for c in cases]
    assert all(p.not_possible == "the AI gave no iOS steps for it" for p in plans)  # (each said, none lost)


# ------------------------------------------------------------------ G: approved assertions are never weakened

def test_g_a_repair_that_removes_an_approved_assertion_is_refused():
    from backend.agents.self_healing import _safe_repair
    old = ('from playwright.sync_api import expect\n\n\ndef test_cart(page):\n    page.goto("https://shop.test/")\n'
           '    expect(page.locator("#badge")).to_have_text("1")\n    expect(page.locator("#total")).to_have_text("$9")\n'
           '\n\nQA_EXPECTS_test_cart = ["the badge reads 1", "the total is $9"]\n')
    no_expects = old.replace('\n\nQA_EXPECTS_test_cart = ["the badge reads 1", "the total is $9"]\n', "\n")
    weaker = old.replace('    expect(page.locator("#total")).to_have_text("$9")\n', "")
    changed = old.replace('to_have_text("$9")', 'to_have_text("$0")')
    assert "QA_EXPECTS" in (_safe_repair(old, no_expects) or "")
    assert "assertions removed" in (_safe_repair(old, weaker) or "")
    assert _safe_repair(old, changed)  # (WHAT is checked may never change in a repair)
    assert _safe_repair(old, old.replace('"#badge"', '"[data-test=badge]"')) is None  # (HOW it is found may)


def test_g_a_passing_script_missing_an_approved_assertion_is_not_passed_or_stored(db, tmp_path):
    ex = _plan(db, ["TC-G-1"], expected="the badge reads 1", assertions=["the total is $9"])["execution"]
    rec = {"requirement_test": "TC-G-1", "tc_id": "TC-G-1", "execution_status": "Passed", "check_count": 1,
           "approved_expectations": ["the badge reads 1", "the total is $9"],
           "requirement_coverage": {"status": "partial", "pytest": ["passed"], "conditions": [
               {"expectation": "the badge reads 1", "condition": "badge", "assertions": [{"line": 6}]},
               {"expectation": "the total is $9", "condition": "total", "assertions": []}]}}
    run = _run_dir(tmp_path, "run", [rec])
    out = bridge.outcome_of(bridge.collect(db, "t", ex["id"], run))
    r = bridge.results(db, "t", ex["id"])[0]
    assert r["status"] == "Requires review" and "Missing: total" in r["reason"]
    assert out["tally"]["passed"] == 0 and out["tally"]["assertions_verified"] == 0
    from backend.atlassian import automations
    assert automations.get(db, "t", "TC-G-1") is None  # (an incomplete script is never kept as validated)
    row = bridge.ledger(db, "t", bridge.get_execution(db, "t", ex["id"]))[0]
    assert row["assertion_verification"] == "partial" and row["required_assertions"] == [
        "the badge reads 1", "the total is $9"]


def test_g_an_unverified_audit_is_never_a_pass(db, tmp_path):
    ex = _plan(db, ["TC-G-2"])["execution"]
    rec = {"requirement_test": "TC-G-2", "tc_id": "TC-G-2", "execution_status": "Passed", "check_count": 1,
           "approved_expectations": ["x"]}  # (the verifier never finished)
    bridge.collect(db, "t", ex["id"], _run_dir(tmp_path, "run", [rec]))
    assert bridge.results(db, "t", ex["id"])[0]["status"] == "Requires review"


# ------------------------------------------------------------------ H / I: interruption and resume

def _batched(db, ids, size=2):
    from backend.atlassian import scheduler
    ex = _plan(db, ids)["execution"]
    ex["batches"] = scheduler.plan_batches(ex["case_ids"], [{"id": c} for c in ids], {}, size)
    bridge.save_execution(db, "t", ex)
    return ex


def test_h_i_an_interrupted_execution_keeps_every_case_and_resumes_only_the_rest(db, tmp_path, monkeypatch):
    from backend import requirements_api as rapi, server
    ids = ["TC-H-1", "TC-H-2", "TC-H-3", "TC-H-4"]
    ex = _batched(db, ids)
    first = ex["batches"][0]
    done = [{"requirement_test": c, "tc_id": c, "execution_status": "Passed", "check_count": 3}
            for c in first["case_ids"]]
    bridge.collect(db, "t", ex["id"], _run_dir(tmp_path, "batch1", done), "done", only=first["case_ids"], final=False)
    ex = bridge.get_execution(db, "t", ex["id"])
    first_at = {r["test_case_id"]: r["at"] for r in bridge.results(db, "t", ex["id"])}
    ex["batches"][0]["status"] = "done"
    ex["batches"][1].update(status="running", run_id="41")
    ex.update(status="running", run_id="41", studio_boot="an-earlier-studio-process")  # (then the Studio stopped)
    bridge.save_execution(db, "t", ex)
    monkeypatch.setattr(server, "jobs", {})
    ex = rapi._settle_execution(db, "t", ex)
    ex = bridge.get_execution(db, "t", ex["id"])
    assert ex["status"] == "interrupted" and ex["batches"][1]["status"] == "interrupted"
    rows = {r["test_case_id"]: r for r in bridge.ledger(db, "t", ex)}
    assert [rows[c]["status"] for c in ids] == ["Passed", "Passed", "Not run", "Not run"]  # (H: all traceable)
    assert all(rows[c]["retryable"] for c in ids[2:]) and not any(rows[c]["retryable"] for c in ids[:2])
    # I: resume runs only the outstanding batch; earlier evidence and the interrupted attempt are kept
    from backend.atlassian import scheduler
    nxt = scheduler.next_batch(ex)
    assert nxt["n"] == 2 and nxt.get("attempt_ids", nxt["case_ids"]) == ids[2:]
    rerun = [{"requirement_test": c, "tc_id": c, "execution_status": "Passed", "check_count": 1} for c in ids[2:]]
    bridge.collect(db, "t", ex["id"], _run_dir(tmp_path, "batch2", rerun), "done", only=ids[2:], final=True)
    res = {r["test_case_id"]: r for r in bridge.results(db, "t", ex["id"])}
    assert len(res) == 4 == db.execute("SELECT COUNT(*) FROM req_results WHERE execution_id = ?",
                                       (ex["id"],)).fetchone()[0]  # (no duplicate records)
    assert {c: res[c]["at"] for c in ids[:2]} == first_at and not res["TC-H-1"].get("previous_attempts")
    for c in ids[2:]:
        assert res[c]["status"] == "Passed" and [a["status"] for a in res[c]["previous_attempts"]] == ["Not run"]
        assert "the Studio stopped" in res[c]["previous_attempts"][0]["reason"]  # (why the first attempt ended)


def test_i_a_cancelled_run_leaves_every_case_with_an_outcome(db, tmp_path):
    ex = _plan(db, ["TC-C-1", "TC-C-2"])["execution"]
    ran = [{"requirement_test": "TC-C-1", "tc_id": "TC-C-1", "execution_status": "Passed", "check_count": 1}]
    out = bridge.outcome_of(bridge.collect(db, "t", ex["id"], _run_dir(tmp_path, "run", ran), "stopped"))
    res = {r["test_case_id"]: r for r in bridge.results(db, "t", ex["id"])}
    assert res["TC-C-2"]["status"] == "Cancelled" and out["state"] == "Cancelled"
    assert out["tally"]["executed"] == 1 and out["tally"]["not_run"] == 1


# ------------------------------------------------------------------ J: UI / report reconciliation

def test_j_totals_reconcile_with_the_stored_records(db, tmp_path):
    ids = [f"TC-J-{i}" for i in range(1, 8)]
    ex = _plan(db, ids)["execution"]
    complete = {"status": "complete", "pytest": ["passed"], "conditions": [
        {"expectation": "x", "condition": "x", "assertions": [{"line": 1}]}]}
    recs = [
        {"requirement_test": "TC-J-1", "execution_status": "Passed", "check_count": 2,
         "approved_expectations": ["x"], "requirement_coverage": complete},
        {"requirement_test": "TC-J-2", "execution_status": "Failed", "check_count": 2, "failure_category": "Assertion failure"},
        {"requirement_test": "TC-J-3", "execution_status": "Blocked", "skip_reason": "Blocked: login refused"},
        {"requirement_test": "TC-J-4", "execution_status": "Not run", "skip_reason": "Not automated: no such screen"},
        {"requirement_test": "TC-J-5", "execution_status": "Inconclusive", "check_count": 1},
    ]
    deferred = [{"requirement_test": "TC-J-6"}]
    out = bridge.outcome_of(bridge.collect(db, "t", ex["id"], _run_dir(tmp_path, "run", recs, deferred)))
    stored = [r["status"] for r in bridge.results(db, "t", ex["id"])]
    t = out["tally"]
    assert t["selected"] == 7 == len(stored)
    assert t["executed"] == sum(s in bridge.EXECUTED for s in stored) == 3
    assert (t["passed"], t["failed"], t["requires_review"], t["blocked"], t["not_automated"]) == (1, 1, 1, 1, 1)
    assert t["not_run"] == 2 and t["deferred"] == 1 and t["assertions_verified"] == 1
    assert t["passed"] + t["failed"] + t["requires_review"] + t["blocked"] + t["not_automated"] + t["not_run"] == 7
    rows = bridge.ledger(db, "t", bridge.get_execution(db, "t", ex["id"]))
    assert [r["test_case_id"] for r in rows] == ids and {r["stage"] for r in rows} >= {"Verified", "Executed", "Deferred"}


def test_j_the_ui_tally_names_deferred_retryable_and_verified_counts():
    src = Path("frontend/requirements.js").read_text(encoding="utf-8")
    assert "deferred ${t.deferred}" in src and "retryable ${t.retryable}" in src
    assert "assertions verified ${t.assertions_verified" in src


# ------------------------------------------------------------------ L: historical records

def test_l_records_written_before_phase_2_still_read_and_reconcile(db):
    ex = _plan(db, ["TC-L-1", "TC-L-2"])["execution"]
    old_rows = [("TC-L-1", "Passed", {"status": "Passed", "reason": "", "evidence": ["shot.png"], "checks": 4,
                                     "requirement_coverage": {"status": "complete", "conditions": []}}),
                ("TC-L-2", "Not automated", {"status": "Not automated", "evidence": [],
                                             "reason": "Not automated: the AI could not plan (HTTP 429)"})]
    with db:
        for cid, status, data in old_rows:
            db.execute("INSERT INTO req_results (tenant_id, execution_id, test_case_id, status, at, data) VALUES "
                       "(?,?,?,?,?,?)", ("t", ex["id"], cid, status, "2026-11-01T00:00:00+00:00",
                                         json.dumps({**data, "test_case_id": cid, "execution_id": ex["id"]})))
    old = bridge.get_execution(db, "t", ex["id"])
    old.update(status="finished", counts={"Passed": 1, "Not automated": 1})  # (no 'reconciliation' field)
    bridge.save_execution(db, "t", old)
    ex = bridge._historical_counts(db, "t", bridge.get_execution(db, "t", ex["id"]))
    out = bridge.outcome_of(ex)
    assert out["tally"]["deferred"] == 0 and out["tally"]["passed"] == 1 and out["tally"]["blocked"] == 1
    rows = {r["test_case_id"]: r for r in bridge.ledger(db, "t", ex)}
    assert rows["TC-L-1"]["stage"] == "Verified" and rows["TC-L-1"]["evidence"] == ["shot.png"]
    assert rows["TC-L-2"]["status"] == "Blocked"  # (the historical 429 'Not automated' is read as provider-blocked)


def test_l_requirement_handoff_format_is_unchanged_for_web_runs(tmp_path, monkeypatch):
    item = {"id": "rq_tc_qpl_2_1", "text": "Log in.", "tc": "TC-QPL-2-1", "requirement": "QPL-2",
            "expectations": ["the products page opens"], "criteria": ["QPL-2#AC-1"], "title": "Login"}
    monkeypatch.setenv(rt.ENV, json.dumps([item]))
    monkeypatch.delenv(rt.ENV + "_FILE", raising=False)
    loaded = rt.load()
    assert loaded[0]["tc"] == "TC-QPL-2-1" and loaded[0]["expectations"] == ["the products page opens"]


# ------------------------------------------------------------------ security: no credential in Phase 2 artefacts

def test_no_credential_reaches_handoffs_ledgers_or_results(db, tmp_path, monkeypatch):
    target = {"type": "web", "url": "https://shop.test", "test_username": "qa-user", "test_password": SECRET_PASSWORD,
              "api_key": SECRET_KEY}
    planned = _plan(db, ["TC-S-1", "TC-S-2"], target)
    ex = planned["execution"]
    kept, _left, deferred = rt.budget_suite([{"requirement_test": "TC-S-1"}, {"requirement_test": "TC-S-2"}], 1)
    run = _run_dir(tmp_path, "run", [{"requirement_test": "TC-S-1", "execution_status": "Passed", "check_count": 1}],
                   deferred)
    bridge.collect(db, "t", ex["id"], run)
    handoff = rt.android_handoff([{"tc": t["tc"], "text": t["text"], "title": t["title"],
                                   "expectations": t["expectations"]} for t in planned["requirement_tests"]])
    artefacts = [json.dumps(bridge.ledger(db, "t", bridge.get_execution(db, "t", ex["id"]))),
                 json.dumps(bridge.results(db, "t", ex["id"])), json.dumps(bridge.get_execution(db, "t", ex["id"])),
                 (run / rt.DEFERRED_FILE).read_text(), json.dumps(handoff), json.dumps(planned["requirement_tests"])]
    for text in artefacts:
        assert SECRET_PASSWORD not in text and SECRET_KEY not in text


# ------------------------------------------------------------------ M: approved assertions on Android, iOS and REST
# (deterministic audit, no AI call: requirement_tests.audit_declared)

def test_m_an_expected_result_counts_only_with_an_executed_passing_assertion_about_it():
    exp = ["The cart badge reads 1", "The order total is $29.99"]
    good = rt.audit_declared(exp, [{"text": "assert_text accessibility_id=cartBadge '1'", "proves": [1], "passed": True},
                                   {"text": "assert_text css=#total '$29.99'", "proves": [2], "passed": True}], "ios")
    assert good["status"] == "complete" and all(c["assertions"] for c in good["conditions"])
    assert "typed verification" in good["mapping_source"]
    unrelated = rt.audit_declared(exp, [{"text": "assert_visible accessibility_id=appLogo", "proves": [1, 2],
                                         "passed": True}], "ios")
    assert unrelated["status"] == "partial" and unrelated["conditions"][0]["rejected"][0].startswith(
        "assert_visible accessibility_id=appLogo")  # (a claim about something else is shown, never counted)
    failed = rt.audit_declared(exp[:1], [{"text": "cartBadge 1", "proves": [1], "passed": False}], "ios")
    assert failed["status"] == "partial" and "no executed, passing assertion" in failed["conditions"][0]["missing"]
    # (Phase 6: the EXECUTED assertions are verified, not the planner's declaration - an undeclared assertion that
    # really checks the value counts; one that does not check it never does)
    undeclared = rt.audit_declared(exp[:1], [{"text": "assert_text accessibility_id=cartBadge '1'", "proves": [],
                                              "passed": True}], "ios")
    assert undeclared["status"] == "complete"
    vague = rt.audit_declared(exp[:1], [{"text": "assert_visible accessibility_id=cartBadge", "proves": [1],
                                         "passed": True}], "ios")
    assert vague["status"] == "partial"  # (the badge is there, but its value 1 was never checked)
    assert rt.audit_declared([], [], "ios") is None  # (nothing approved to audit)


def test_m_rest_passes_only_when_every_approved_result_is_proven(db, tmp_path):
    from backend import api_testing
    exp = {"TC-R-1": ["An unknown pet id returns 404"],
           "TC-R-2": ["Sold pets are listed", "Each listed pet has a name"]}
    results = [
        {"case": "TC-R-1", "name": "missing pet", "status": "Passed", "method": "GET", "path": "/pet/{id}",
         "checks": [{"check": "status in [404]", "ok": True, "proves": [1]}]},
        {"case": "TC-R-2", "name": "sold pets", "status": "Passed", "method": "GET", "path": "/pet/findByStatus",
         "checks": [{"check": "status in [200]", "ok": True, "proves": []},
                    {"check": "[0].status eq \"sold\"", "ok": True, "proves": [1]}]}]
    recs = api_testing.to_run_cases(results, {}, ["TC-R-1", "TC-R-2"], exp)
    assert recs[0]["requirement_coverage"]["status"] == "complete"
    assert recs[1]["requirement_coverage"]["status"] == "partial"  # ("has a name" was never checked)
    ex = _plan(db, ["TC-R-1", "TC-R-2"], {"type": "api", "url": "https://api.test"})["execution"]
    bridge.collect(db, "t", ex["id"], _run_dir(tmp_path, "api", recs))
    res = {r["test_case_id"]: r for r in bridge.results(db, "t", ex["id"])}
    assert res["TC-R-1"]["status"] == "Passed" and res["TC-R-2"]["status"] == "Requires review"
    assert "Each listed pet has a name" in res["TC-R-2"]["reason"]
    rows = {r["test_case_id"]: r for r in bridge.ledger(db, "t", bridge.get_execution(db, "t", ex["id"]))}
    assert rows["TC-R-1"]["assertion_verification"] == "complete"
    assert "typed verification" in rows["TC-R-1"]["assertion_audit"]


def test_m_rest_planner_is_given_numbered_expected_results_and_records_proves():
    from backend import api_testing
    seen = []

    def ask(prompt, shape, **k):
        seen.append(prompt)
        return [api_testing._Plan(case="TC-R-1", tests=[{"name": "missing", "path": "/pets", "expect_status": [404],
                                                         "status_proves": [1]}])]
    ops = [{"method": "GET", "path": "/pets", "summary": "", "params": [], "responses": {"200": {}}}]
    planned, _ = api_testing.tests_for_cases(
        [{"id": "TC-R-1", "expectations": ["An unknown pet returns 404"]}], ops, ask=ask)
    assert '"expected": {"1": "An unknown pet returns 404"}' in seen[0] and "proves" in seen[0]
    assert planned[0].status_proves == [1]


def test_m_ios_passes_only_when_every_approved_result_is_proven(tmp_path):
    from backend import ios
    from tests.test_ios import Driver

    def ask(prompt, shape, **k):
        assert '"expected": {"1": "The cart badge reads 1", "2": "The total is $29.99"}' in prompt
        return [ios.IosCase(case="TC-I-1", steps=[
            ios.IosStep(action="tap", target="addToCart"),
            ios.IosStep(action="assert_text", target="cartBadge", value="1", proves=[1])])]
    case = {"id": "TC-I-1", "title": "add", "expectations": ["The cart badge reads 1", "The total is $29.99"]}
    plan = ios.plan_cases([case], [{"type": "Button", "name": "addToCart", "label": "Add", "value": ""},
                                   {"type": "Text", "name": "cartBadge", "label": "1", "value": ""}], ask=ask)[0]
    rec = ios.IosRun(Driver(), tmp_path, "com.example.shop").run_case(plan)
    assert rec["execution_status"] == "Passed" and rec["requirement_coverage"]["status"] == "partial"
    assert bridge._result_status(rec) == "Passed"  # (the run's own verdict) ...
    plan.steps.append(ios.IosStep(action="assert_text", by="css", target="#total", value="$29.99", proves=[2]))
    rec = ios.IosRun(Driver(), tmp_path, "com.example.shop").run_case(plan)
    assert rec["requirement_coverage"]["status"] == "complete"


def test_m_ios_partial_proof_becomes_requires_review_in_the_execution(db, tmp_path):
    ex = _plan(db, ["TC-I-1"], {"type": "ios", "url": ""})["execution"]
    rec = {"requirement_test": "TC-I-1", "tc_id": "TC-I-1", "execution_status": "Passed", "check_count": 1,
           "approved_expectations": ["a", "b"],
           "requirement_coverage": rt.audit_declared(["The badge reads 1", "The total is 9"],
                                                     [{"text": "badge 1", "proves": [1], "passed": True}], "ios")}
    bridge.collect(db, "t", ex["id"], _run_dir(tmp_path, "ios", [rec]))
    assert bridge.results(db, "t", ex["id"])[0]["status"] == "Requires review"


def _android_proof_session(tmp_path, proves, expected="The Products list is visible"):
    tests = _android_tests(1, words=4)
    tests[0]["expectations"] = [expected]
    session = _android_session(tmp_path, tests)

    def ask(prompt, shape):
        assert json.dumps({"1": expected}) in prompt
        steps = [{"action": "tap", "element": "E2"}, {"action": "assert_visible", "element": "E1", "proves": proves}]
        return TypeAdapter(shape).validate_python({"journeys": [dict(JOURNEY, case="T1", steps=steps)]})
    session.yours_first(ask, "")
    return session


def _android_replayed(tmp_path, session, name, replay="passed"):
    flow = next(f for f in session.flows if "[TC-QPL-9-1]" in f["flow"]["title"])
    run = tmp_path / name
    run.mkdir()
    (run / "android_interaction.json").write_text(json.dumps({"flows": [
        dict(flow, title=flow["flow"]["title"], meta=dict(flow["meta"], discovery_replay=replay))], "tried": []}))
    return flow, bridge._android_results(run)["TC-QPL-9-1"]


def test_m_android_journey_proof_is_audited_against_the_replay(tmp_path):
    flow, rec = _android_replayed(tmp_path, _android_proof_session(tmp_path / "a", [1]), "passed_run")
    assert flow["meta"]["approved_expectations"] == ["The Products list is visible"]
    assert flow["meta"]["assertions"] == [{"text": "assert_visible 'Products'", "proves": [1], "kind": "visible",
                                           "op": "assert_visible", "target": "Products", "value": ""}]
    assert rec["execution_status"] == "Passed" and rec["requirement_coverage"]["status"] == "complete"
    _, rec = _android_replayed(tmp_path, _android_proof_session(tmp_path / "b", [1]), "failed_run",
                               replay="failed twice: Products not shown")
    assert rec["requirement_coverage"]["status"] == "partial"  # (its assertion did not hold on replay)
    _, rec = _android_replayed(tmp_path, _android_proof_session(tmp_path / "c", [1], "The item badge reads 1"),
                               "unrelated_run")
    cond = rec["requirement_coverage"]["conditions"][0]
    assert rec["requirement_coverage"]["status"] == "partial" and cond["rejected"][0].startswith(
        "assert_visible 'Products'")


def test_m_android_an_unrelated_check_is_never_a_pass(db, tmp_path):
    session = _android_proof_session(tmp_path, [1], "The order number 4471 is shown")
    flow = next(f for f in session.flows if "[TC-QPL-9-1]" in f["flow"]["title"])
    run = tmp_path / "android_run"
    run.mkdir()
    (run / "android_interaction.json").write_text(json.dumps({"flows": [
        dict(flow, title=flow["flow"]["title"], meta=dict(flow["meta"], discovery_replay="passed"))], "tried": []}))
    ex = _plan(db, ["TC-QPL-9-1"], {"type": "android", "url": ""})["execution"]
    bridge.collect(db, "t", ex["id"], run)
    r = bridge.results(db, "t", ex["id"])[0]
    cov = r["requirement_coverage"]
    assert r["status"] == "Requires review" and cov["status"] == "partial"
    assert "does not establish a value" in json.dumps(cov["conditions"][0]["rejected"])  # (declared, rejected: why)


# ------------------------------------------------------------------ N: the iOS screens summary is never a cut JSON text

def test_n_ios_screens_are_bounded_by_whole_screens_and_the_rest_are_named():
    from backend import ios
    screens = [{"id": f"S{i}", "path": [], "controls": [{"type": "Button", "name": f"control{i}_{j}" * 6,
                                                         "label": "x" * 40, "value": ""} for j in range(60)]}
               for i in range(40)]
    text = ios._screens_text(screens)
    body, _, note = text.partition("\n(also discovered")
    kept = json.loads(body)  # (valid JSON: the old [:30000] slice could cut it mid-string)
    assert 0 < len(kept) < 40 and len(body) <= 30000
    assert f"{40 - len(kept)} more screen(s)" in note and "S39" in note
