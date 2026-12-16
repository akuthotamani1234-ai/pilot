"""Check the Android evidence boundary without claiming a device was operated."""
from types import SimpleNamespace

import pytest

from backend.android_features import approved_text_outcome, feature_matrix
from backend.qa_contracts import parse_contract
from backend.qa_runtime import AndroidContractAdapter, ContractRuntime


def fixture_contract():
    return dict(test_environment=True, flows=[dict(id="persist", title="Open and validate stored outcome",
        approved=True, steps=[
            dict(action="tap", locator=dict(strategy="accessibility_id", value="Open details")),
            dict(action="assert_text", locator=dict(strategy="resource_id", value="test:id/result"), value="Private expected value"),
            dict(action="relaunch"),
            dict(action="assert_text", locator=dict(strategy="resource_id", value="test:id/result"), value="Private expected value")])])


def adapter_with_text(actual):
    adapter = object.__new__(AndroidContractAdapter)
    adapter.stop_path = None
    adapter.active = "native"
    adapter.test_mode = False
    adapter.permissions = SimpleNamespace(before_step=lambda *_: None)
    adapter.guard = lambda: None
    adapter.find = lambda *_, **kw: object()
    adapter.identity = lambda _: "Open details"
    adapter.enabled = lambda _: True
    adapter.tap = lambda *_, **kw: None
    adapter.relaunch = lambda: None
    adapter.input_sensitive = lambda _: False
    adapter.text = lambda _: actual
    return adapter


def test_native_text_receipts_prove_both_comparisons_without_storing_values():
    runtime = ContractRuntime(adapter_with_text("Private expected value"), fixture_contract())
    runtime._flow("persist")
    assert runtime.checks == 2
    assert [item["assertion_id"] for item in runtime.evidence] == ["persist:2", "persist:4"]
    assert "Private expected value" not in str(runtime.evidence)
    result = dict(outcome="passed", checks=runtime.checks, contract_evidence=runtime.evidence)
    assert approved_text_outcome(runtime.contract.flows[0], result) == "passed"


def test_native_wrong_text_never_records_pass(monkeypatch):
    runtime = ContractRuntime(adapter_with_text("Sensitive unexpected value"), fixture_contract())
    monkeypatch.setattr(runtime, "_budget", lambda: None)
    runtime.deadline = 0
    with pytest.raises(AssertionError):
        runtime._flow("persist")
    receipt, = runtime.evidence
    assert receipt["comparison"] == "mismatch" and receipt["observed"]
    assert runtime.checks == 0 and "Sensitive unexpected value" not in str(receipt)


def test_native_coverage_requires_all_receipts_not_a_check_counter():
    flow, = parse_contract(fixture_contract()).flows
    evidence = [dict(kind="native_text_assertion", action="assert_text", contract_id=flow.id,
                     assertion_id=f"persist:{i}", observed=True, comparison="passed", timestamp_ns=1)
                for i in (2, 4)]
    assert approved_text_outcome(flow, dict(outcome="passed", checks=2)) == "inconclusive"
    for rows in (evidence[:1], evidence + evidence[:1], list(reversed(evidence))):
        assert approved_text_outcome(flow, dict(outcome="passed", checks=2, contract_evidence=rows)) == "inconclusive"
    assert approved_text_outcome(flow, dict(outcome="passed", checks=2, contract_evidence=evidence)) == "passed"
    assert approved_text_outcome(flow, dict(outcome="blocked", checks=2, contract_evidence=evidence)) == "blocked"


def test_legacy_ui_contract_and_replay_do_not_get_independent_outcome_credit():
    state = dict(config=dict(qa_contract=fixture_contract()),
                 test_cases=[dict(id="native", contract_id="persist", title="Stored outcome"),
                             dict(id="replay", auto_flow_id="persist", title="Observed replay")],
                 results=[dict(id="native", outcome="passed", checks=2),
                          dict(id="replay", outcome="passed", checks=2)])
    matrix = feature_matrix(state)
    assert matrix["functional_checks"]["passed"] == 2  # Legacy configured-check metric
    assert matrix["approved_text_outcomes"]["configured"] == 1
    assert matrix["approved_text_outcomes"]["inconclusive"] == 1
    assert matrix["approved_text_outcomes"]["passed"] == 0
