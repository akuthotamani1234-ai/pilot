"""Phase 6 acceptance: the selected model's real limits, and approved assertions verified by what EXECUTED.

Recording adapters only: no AI provider is called; HTTP answers of providers are local fakes.

  A  a large-context model's planning prompt carries more relevant evidence (within the cap)
  B  a small-context model gets the site in more, smaller batches
  C  an unknown model is treated conservatively, and says so
  D  images for a model that cannot read them are refused explicitly (never sent)
  E  a truncated or malformed answer never succeeds
  F  approved test cases and their expected results are never cut to fit a small context
  G  an assertion that only shares words with the expected result proves nothing
  H  a wrong number, text, status code or comparison is rejected
  I  a valid executed assertion proves its expected result
  J  self-healing cannot remove or weaken an approved assertion
  K  the verifier uses the run's own selected provider and model
  L  rules-only runs make no AI call for verification
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from backend import llm, requirement_tests as rt
from backend.agents import test_design as td
from backend.llm import capabilities as cap


def _scope(provider, model, **extra):
    return llm.request_scope(replace(llm.settings, llm_provider=provider, llm_model=model, **extra))


def _pages(n):
    return [{"slug": f"article_{i}", "url": f"http://shop.test/article_{i}", "title": f"Article {i}", "auth": False,
             "headings": [f"Article {i} about news and offers"], "buttons": [{"text": f"Read more {i}", "selector": f"#b{i}"}],
             "inputs": [], "forms": [], "links": []} for i in range(n)]


# ------------------------------------------------------------------ A / B / C / F

def test_a_c_capabilities_and_evidence_budgets_follow_the_selected_model(monkeypatch):
    monkeypatch.delenv("QPILOT_EVIDENCE_BUDGET", raising=False)
    with _scope("openai", "gpt-4.1-mini"):
        big = cap.capabilities()
        big_budget = cap.evidence_budget()
    with _scope("ollama", "llama3.2", ollama_num_ctx=4096):
        small = cap.capabilities()
        small_budget = cap.evidence_budget()
    with _scope("openai", "some-new-model"):
        unknown = cap.capabilities()
    assert big["context_tokens"] > small["context_tokens"] and big_budget > small_budget
    assert big_budget <= 120_000  # (a big context is not a reason to send irrelevant evidence)
    assert small["context_tokens"] == 4096 and "OLLAMA_NUM_CTX" in small["source"]
    assert unknown["context_tokens"] == 8192 and unknown["source"].startswith("unknown model")
    with _scope("none", ""):
        assert cap.capabilities()["context_tokens"] == 0


def test_a_b_a_small_model_gets_more_smaller_batches_a_large_one_more_evidence(monkeypatch, tmp_path):
    monkeypatch.delenv("QPILOT_EVIDENCE_BUDGET", raising=False)
    monkeypatch.setenv("QPILOT_EVIDENCE_MAX_BATCHES", "100")
    monkeypatch.setattr(td, "llm_enabled", lambda: True)
    pages = _pages(120)
    prompts = {"large": [], "small": []}
    for size, scope in (("large", ("openai", "gpt-4.1-mini", {})), ("small", ("ollama", "llama3.2",
                                                                              {"ollama_num_ctx": 4096}))):
        monkeypatch.setattr(td, "ask_structured", lambda p, *a, _s=size, **k: prompts[_s].append(p) or [])
        run = tmp_path / size
        run.mkdir()
        with _scope(scope[0], scope[1], **scope[2]):
            try:
                td.ai_flows(pages, run_dir=run)
            except td.LLMError:
                pass
    assert len(prompts["small"]) > len(prompts["large"]) >= 1  # (B: more, smaller batches)
    assert max(map(len, prompts["large"])) > max(map(len, prompts["small"]))  # (A: more evidence per call)
    seen = lambda ps: {p["slug"] for p in pages if any(f'"page": "{p["slug"]}"' in x for x in ps)}  # noqa: E731
    assert seen(prompts["small"]) == seen(prompts["large"]) == {p["slug"] for p in pages}  # (nothing lost)


def test_f_approved_cases_are_never_cut_to_fit_a_small_context(monkeypatch, tmp_path):
    monkeypatch.delenv("QPILOT_EVIDENCE_BUDGET", raising=False)
    monkeypatch.setattr(td, "llm_enabled", lambda: True)
    seen = []
    monkeypatch.setattr(td, "ask_structured", lambda p, *a, **k: seen.append(p) or [])
    long_case = "Open the gift card page and check the balance. " * 40 + "Expected: FINAL-ASSERTION the balance is $42.50."
    tests = [{"id": "rq_tc_g_1", "tc": "TC-G-1", "text": long_case}]
    with _scope("ollama", "llama3.2", ollama_num_ctx=2048):
        td.my_test_cases(_pages(30), tests, start=1, run_dir=tmp_path)
    assert seen and long_case in seen[0]  # (whole, with its last expected result)


# ------------------------------------------------------------------ D / E

def test_d_images_for_a_model_that_cannot_read_them_are_refused(monkeypatch):
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "_ask_once", lambda *a, **k: pytest.fail("an image request must not be sent"))
    with _scope("ollama", "llama3.2", vision="auto"):
        with pytest.raises(llm.LLMError) as err:
            llm.ask_llm("what is on the screen?", images=[b"\x89PNG..."])
    assert "cannot read images" in str(err.value) and llm.ai_failure(err.value)["category"] == "unsupported_model"


@pytest.mark.parametrize("provider,payload", [
    ("openai", {"choices": [{"message": {"content": '[{"title": "x"'}, "finish_reason": "length"}], "usage": {}}),
    ("anthropic", {"content": [{"text": '[{"title"'}], "stop_reason": "max_tokens", "usage": {}}),
    ("gemini", {"candidates": [{"content": {"parts": [{"text": "[{"}]}, "finishReason": "MAX_TOKENS"}]}),
    ("ollama", {"message": {"content": "[{"}, "done_reason": "length"}),
])
def test_e_a_truncated_answer_never_succeeds(monkeypatch, provider, payload):
    class Answer:
        status_code, text = 200, ""

        def json(self):
            return payload

        def raise_for_status(self):
            return None
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: Answer())
    from backend import privacy
    monkeypatch.setattr(privacy, "local_ai_request", lambda *a, **k: Answer(), raising=False)
    monkeypatch.setattr(privacy, "guard_provider", lambda *a, **k: None)
    keys = {"openai_api_key": "k", "anthropic_api_key": "k", "gemini_api_key": "k"}
    with _scope(provider, "m", **keys):
        with pytest.raises(llm.LLMError) as err:
            llm._ask_once("plan", "", 0)
    assert "truncated" in str(err.value) and llm.ai_failure(err.value)["category"] == "invalid_ai_output"


def test_e_a_malformed_answer_never_succeeds(monkeypatch):
    monkeypatch.setattr(llm, "ask_llm", lambda *a, **k: '{"broken": ')
    from pydantic import BaseModel

    class Shape(BaseModel):
        title: str
    with pytest.raises(llm.LLMError):
        llm.ask_structured("x", Shape)


# ------------------------------------------------------------------ G / H / I: typed verification

A = lambda kind, value, op="contains", target="", ok=True: {  # noqa: E731
    "text": f"{kind} {target} {value}", "kind": kind, "value": value, "op": op, "target": target, "passed": ok}


@pytest.mark.parametrize("expected,assertion,proven", [
    # G: shares words, proves nothing
    ("The order total is $29.99", A("text", "Total", target="orderTotal"), False),
    ("The order total is $29.99", A("visible", "", target="Order total"), False),
    # H: wrong values / comparisons
    ("The order total is $29.99", A("text", "$19.99", target="orderTotal"), False),
    ("The order total is $29.99", A("value", 29.99, op="ne", target="total"), False),
    ("The message says 'Thank you for your order'", A("text", "Thank you", target="msg"), False),
    ("An unknown pet returns 404", A("status", [200]), False),
    ("An unknown pet returns 404", A("status", [404, 400]), False),
    ("The deleted item is no longer shown", A("visible", "", target="deleted item"), False),
    ("The order total is $29.99", A("text", "$29.99", target="orderTotal", ok=False), False),
    # I: valid executed assertions
    ("The order total is $29.99", A("text", "$29.99", target="orderTotal"), True),
    ("The order total is $29.99", A("value", 29.99, op="eq", target="total"), True),
    ("The message says 'Thank you for your order'", A("text", "Thank you for your order!", target="msg"), True),
    ("An unknown pet returns 404", A("status", [404]), True),
    ("The deleted item is no longer shown", A("not_visible", "", target="deleted item"), True),
    ("The cart lists 3 items", A("value", 3, op="len_eq", target="items"), True),
    ("At least 2 results are listed", A("value", 2, op="gte", target="results"), True),
    ("A guest is refused the admin page", A("status", [403]), True),
])
def test_g_h_i_typed_verification(expected, assertion, proven):
    out = rt.audit_typed([expected], [assertion], "rest")
    assert (out["status"] == "complete") is proven, out["conditions"][0]


def test_g_the_planners_declaration_is_never_trusted_alone():
    out = rt.audit_typed(["The order total is $29.99"], [dict(A("text", "Total"), proves=[1])], "ios")
    row = out["conditions"][0]
    assert out["status"] == "partial" and "does not check the value 29.99" in row["rejected"][0]


def test_h_the_web_verifiers_mapping_is_checked_by_type():
    why = rt.typed_check("The order total is $29.99", ['expect(page.locator("#total")).to_be_visible()',
                                                       'expect(page.locator("#total")).to_have_text("$29.99")'])
    assert why[0].startswith("it does not check the value 29.99") and why[1] == ""


# ------------------------------------------------------------------ J: self-healing

def test_j_healing_cannot_weaken_or_remove_an_approved_assertion():
    from backend.agents.self_healing import _safe_repair
    old = ('from playwright.sync_api import expect\n\n\ndef test_total(page):\n    page.goto("https://shop.test/")\n'
           '    expect(page.locator("#total")).to_have_text("$29.99")\n\n\nQA_EXPECTS_test_total = ["total $29.99"]\n')
    assert _safe_repair(old, old.replace('to_have_text("$29.99")', "to_be_visible()"))  # (weaker)
    assert _safe_repair(old, old.replace('"$29.99")', '"$19.99")'))  # (another value)
    assert _safe_repair(old, old.replace('    expect(page.locator("#total")).to_have_text("$29.99")\n', ""))
    assert _safe_repair(old, old.replace('QA_EXPECTS_test_total = ["total $29.99"]\n', ""))
    assert _safe_repair(old, old.replace('"#total"', '"[data-test=total]"')) is None  # (how it is found may change)


# ------------------------------------------------------------------ K / L

def test_k_the_verifier_uses_the_runs_own_provider_and_model(tmp_path):
    from backend import ios
    from tests.test_ios import Driver
    used = []

    def recording_ai(prompt, shape, **k):
        cfg = llm.current_config()
        used.append((cfg.llm_provider, cfg.llm_model))
        return shape(proving=["1"])
    plan = ios.IosCase(case="TC-K-1", steps=[ios.IosStep(action="assert_visible", target="cartBadge")])
    plan._expectations = ["The shopper is welcomed warmly"]  # (prose only: needs the independent check)
    with _scope("anthropic", "claude-recording", anthropic_api_key="k"):
        rec = ios.IosRun(Driver(), tmp_path, "com.shop", ask=recording_ai).run_case(plan)
    assert used == [("anthropic", "claude-recording")]
    assert rec["requirement_coverage"]["conditions"][0]["missing"]  # (its pick is about something else: unproven)


def test_l_rules_only_makes_no_ai_call_for_verification(monkeypatch, tmp_path):
    from backend import api_testing
    monkeypatch.setattr(llm, "ask_structured", lambda *a, **k: pytest.fail("rules only: no AI call"))
    out = api_testing.to_run_cases(
        [{"case": "TC-L-1", "name": "x", "status": "Passed", "method": "GET", "path": "/", "checks": [
            {"check": "status in [200]", "ok": True, "kind": "status", "value": [200]}]}],
        {}, ["TC-L-1"], {"TC-L-1": ["The shopper is welcomed warmly"]}, ask=None)
    cov = out[0]["requirement_coverage"]
    assert cov["status"] == "partial" and "no independent check was available" in cov["conditions"][0]["missing"]
    src = (__import__("pathlib").Path(__file__).resolve().parent.parent / "backend" / "requirements_api.py").read_text()
    assert "ask=ask_structured if llm_enabled() else None" in src
    assert json.dumps(cov)  # (serialisable for the run's records)
