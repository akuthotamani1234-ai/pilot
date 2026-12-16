from copy import deepcopy

from backend.approved_web import consistent_pass, reconcile
from backend.web_state import property_ledger


def passed(cid):
    return dict(id="contract_"+cid, contract_id=cid, checks=1, outcome="passed", document_statuses=[200],
                coverage_scope=dict(property_id="options", members=["a","b"]),
                contract_evidence=[dict(case_id="contract_"+cid, assertion_id=cid+":2", timestamp_ns=1,
                    comparison="passed", state="postcondition", type="assert_value", expected="A", actual="A")])


def test_sampled_property_requires_complete_set():
    a, b = passed("a"), passed("b")
    def status(rows):
        return property_ledger(rows)["Property options"]["status"]
    assert status([a]) == "Partially verified"
    assert status([a,b]) == "Fully verified"
    assert status([a,dict(b, outcome="failed")]) == "Failed"
    assert status([a,dict(b, outcome="blocked")]) == "Partially verified"
    assert status([a,a]) == "Inconclusive"


def test_conflicting_evidence_is_not_a_pass():
    original = passed("a")
    case = dict(id="contract_a", contract_id="a", manifest_digest="frozen",
                required_assertions=["a:2"], expected_checks=[["assert_value","A"]])
    assert consistent_pass(original, case)
    for patch in (dict(actual="B"), dict(timestamp_ns=None), dict(type="assert_text"),
                  dict(state="precondition"), dict(expected="B", actual="B")):
        row = deepcopy(original)
        row["contract_evidence"][0].update(patch)
        assert reconcile([case],[row])[0]["outcome"] == "inconclusive"


def test_pair_closure_resumes_only_uncovered_representatives():
    from backend.web_objectives import relationship_flows, measure_pairs
    candidates = dict(choices=[dict(id="a",values=["a","b"],middle="b"),
                               dict(id="b",values=["x","z"],middle="y")], filters=[], radios=[])
    baseline = {}
    relationship_flows(candidates, baseline)
    prior = baseline["combinations"]
    model = {}
    added = relationship_flows(candidates, model, prior=prior)
    assert len(added) == model["closure"]["remaining"] == 2
    assert model["closure"]["verified"] == 4
    prior["rows"].extend(model["combinations"]["rows"])
    assert measure_pairs(model["combinations"], prior["rows"])["remaining"] == 0
    assert relationship_flows(candidates, {}, prior=prior) == []


def test_catalog_closure_retains_verified_cases_from_partial_runs(tmp_path):
    import json

    import pytest

    from backend.approved_web import flow_signature, freeze, reviewed_catalog_scope
    from backend.qa_contracts import contract_cases, parse_contract

    url = "https://example.test/"
    def contract(*identifiers):
        flows = [{"id": cid, "title": "Check " + label, "approved": True, "steps": [
            {"action": "fill", "locator": {"strategy": "css", "value": "#" + label}, "value": "A"},
            {"action": "assert_value", "locator": {"strategy": "css", "value": "#" + label}, "value": "A"}]}
            for cid, label in identifiers]
        return parse_contract({"advanced_web": True, "test_environment": True, "flows": flows,
                               "approved_web_ids": [f["id"] for f in flows]})

    def run(name, planned, outcomes):
        root = tmp_path / name
        root.mkdir()
        cases = contract_cases(planned)
        for case in cases:
            case["tests"] = ["test_" + case["id"]]
        freeze(planned, url, root, cases)
        rows = []
        for flow, outcome in zip(planned.flows, outcomes):
            if outcome is None:
                continue
            row = passed(flow.id)
            row["outcome"] = outcome
            rows.append(row)
        for file, data in (("qa_contracts.json", planned.model_dump()), ("test_cases.json", cases), ("results.json", rows)):
            (root / file).write_text(json.dumps(data))
        return root

    planned = contract(("a", "alpha"), ("b", "beta"), ("c", "gamma"))
    partial = run("partial", planned, ["passed", "failed", None])
    signature = flow_signature(planned.flows[0])
    assert reviewed_catalog_scope([partial], url) == {signature}
    renamed = contract(("new_id", "alpha"))
    assert flow_signature(renamed.flows[0]) == signature
    conflict = run("conflict", renamed, ["failed"])
    assert reviewed_catalog_scope([partial, conflict], url) == set()
    # A later verified attempt closes an earlier unexecuted case. A previous
    # actual failure remains contradictory evidence, even after a pass.
    follow = contract(("b_next", "beta"), ("c_next", "gamma"))
    completed = run("completed", follow, ["passed", "passed"])
    expected = {signature, flow_signature(planned.flows[2])}
    assert reviewed_catalog_scope([partial, completed], url) == expected
    assert reviewed_catalog_scope([completed, partial], url) == expected
    with pytest.raises(ValueError, match="manifest"):
        reviewed_catalog_scope([partial], "https://different.test/")
