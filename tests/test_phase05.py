from copy import deepcopy

from backend.approved_web import consistent_pass, reconcile
from backend.web_state import property_ledger


def passed(cid):
    return dict(id="contract_"+cid, contract_id=cid, checks=1, outcome="passed",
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
