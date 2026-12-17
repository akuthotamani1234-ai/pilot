"""Focused strict web checks using the existing quote fixture and real Chromium."""

import pytest

from backend.qa_contracts import parse_contract
from backend.qa_web import run_contracts
from tests.qa_contract_fixture import ContractFixture


def quote_flow(identifier="quote", *, expected="Quote checked"):
    def step(action, selector, value=None):
        result = {"action": action, "locator": {"strategy": "css", "value": selector}}
        if value is not None:
            result["value"] = value
        return result

    return {
        "id": identifier, "title": f"Verify quote transition ({identifier})",
        "approved": True,
        "steps": [
            step("assert_text", "#webConfirm", "Check quote"),
            step("assert_text", "#message", "Quote ready"),
            step("tap", "#webConfirm"),
            step("assert_text", "#message", expected),
        ],
    }


def approved(*flows):
    return {"approved_web_ids": [f["id"] for f in flows], "test_environment": True, "flows": list(flows)}


@pytest.mark.parametrize("variant, outcome", [("delay", "passed"), ("replace", "passed"), ("broken", "failed")])
def test_transition(tmp_path, variant, outcome):
    with ContractFixture(tmp_path / "state.sqlite", broken=variant == "broken", quote_update=variant) as site:
        row, = run_contracts(tmp_path, site.url + "/hybrid", approved(quote_flow()))["results"]
        assert row["outcome"] == outcome, row
        assert [item["actual"] for item in row["contract_evidence"]] == [
            "Check quote", "Quote ready", "Quote ready" if variant == "broken" else "Quote checked"]


def test_scope(tmp_path):
    from backend.approved_web import freeze
    from backend.qa_contracts import contract_cases
    from backend.qa_web import execute_pipeline_contracts

    contract = parse_contract(approved(quote_flow()))
    cases = contract_cases(contract)
    url = "https://example.test/"
    freeze(contract, url, tmp_path, cases)
    private = tmp_path / ".private"
    private.mkdir()
    expanded = parse_contract(approved(quote_flow(), quote_flow("extra")))
    (private / "qa_contract.json").write_text(expanded.model_dump_json())
    with pytest.raises(ValueError, match="manifest"):
        execute_pipeline_contracts(dict(url=url, run_dir=tmp_path, test_cases=cases, contract_only=True))
    invalid = approved(quote_flow())
    invalid["flows"][0]["steps"].pop()
    with pytest.raises(ValueError):
        parse_contract(invalid)


def test_missing_evidence(tmp_path, monkeypatch):
    from backend.qa_runtime import ContractRuntime
    original = ContractRuntime.execute

    def omit_result(self, identifier):
        original(self, identifier)
        self.evidence.pop()

    monkeypatch.setattr(ContractRuntime, "execute", omit_result)
    with ContractFixture(tmp_path / "state.sqlite") as site:
        row, = run_contracts(tmp_path, site.url + "/hybrid", approved(quote_flow()))["results"]
        assert row["checks"] == 3
        assert row["outcome"] == "inconclusive"


def test_stop_and_resume(tmp_path):
    from backend.finalization import ingest_results
    contract = approved(quote_flow(), quote_flow("pending"))
    with ContractFixture(tmp_path / "state.sqlite") as site:
        url = site.url + "/hybrid"
        stop = tmp_path / "STOP"
        rows = run_contracts(tmp_path, url, contract, on_first_page=stop.touch)["results"]
        assert [r["outcome"] for r in rows] == ["stopped", "not_run"]
        stop.unlink()
        completed = {r["nodeid"] for r in ingest_results({"run_dir": tmp_path})}
        resumed = run_contracts(tmp_path, url, contract, completed=completed)["results"]
        assert [(r["contract_id"], r["outcome"]) for r in resumed] == [("pending", "passed")]
        assert len(ingest_results({"run_dir": tmp_path})) == 2


@pytest.mark.parametrize("outcome,status", [
    ("blocked", "Blocked"), ("not_run", "Not run"), ("inconclusive", "Inconclusive"), ("failed", "Failed"),
])
def test_report_never_credits_nonpassing_cases(tmp_path, outcome, status):
    from backend.agents.reporter import fill_case_results
    from backend.approved_web import pending_row
    case = {"id": "contract_quote", "contract_id": "quote", "manifest_digest": "test",
            "files": ["qa_contracts.json"], "tests": ["test_contract_quote"], "page": "contract"}
    fill_case_results([case], [pending_row(case, outcome, "reason")], [], tmp_path)
    assert case["execution_status"] == status
    assert not case["business_verified"]


@pytest.mark.parametrize("phase,outcome,kind", [
    ("precondition", "blocked", "precondition_mismatch"),
    ("postcondition", "failed", "assertion_mismatch"),
    ("unknown", "inconclusive", "automation"),
])
def test_mismatch_diagnosis_preserves_receipt(phase, outcome, kind):
    from types import SimpleNamespace
    from backend.approved_web import finish

    contract = parse_contract(approved(quote_flow()))
    flow = contract.flows[0]
    evidence = []
    for i, step in enumerate(flow.steps, 1):
        if not step.action.startswith("assert_"):
            continue
        mismatch = i == (4 if phase == "postcondition" else 1)
        evidence.append(dict(assertion_id=f"{flow.id}:{i}", case_id="contract_" + flow.id,
                             type=step.action, timestamp_ns=i, expected=step.value,
                             actual="unexpected" if mismatch else step.value,
                             comparison="mismatch" if mismatch else "passed",
                             state=phase if mismatch else "precondition"))
        if mismatch:
            break
    row = dict(outcome="failed", assertions_started_ns=1, contract_evidence=evidence)
    finish(row, SimpleNamespace(evidence=evidence, contract=contract), flow, [])
    assert (row["outcome"], row["failure_kind"]) == (outcome, kind)
    assert evidence[-1]["comparison"] == "mismatch"
    assert evidence[-1]["actual"] == "[redacted]"
