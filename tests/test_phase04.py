from itertools import combinations, product

import pytest

from backend.qa_contracts import parse_contract
from backend.web_objectives import covering_rows, relationship_flows, scenario_info


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_every_eligible_pair_is_observed(n):
    domains = [("0", "1")] * n
    rows = list(covering_rows(domains))
    assert rows == list(covering_rows(domains))
    assert len(rows) == len(set(rows))
    for positions in combinations(range(n), min(2, n)):
        assert {tuple(r[i] for i in positions) for r in rows} == set(product(*[domains[i] for i in positions]))
    if n >= 3:
        assert len(rows) < 2**n


def test_no_radio_inference_across_forms():
    candidates = dict(filters=[], choices=[], radios=[
        dict(group="choice", form=0, id="a", checked=True),
        dict(group="choice", form=1, id="b", checked=False)])
    assert not relationship_flows(candidates, {})
    candidates["radios"][1]["form"] = 0
    flow, = relationship_flows(candidates, {})
    assert flow["steps"][-1]["value"] == "false"
    assert scenario_info(flow)["preconditions"]


def test_filter_has_witness_exclusion_and_recovery():
    flow, = relationship_flows(dict(filters=[dict(id="t",term="example")], radios=[], choices=[]), {})
    parse_contract(dict(test_environment=True, advanced_web=True, approved_web_ids=[flow["id"]], flows=[flow]))
    steps = flow["steps"]
    assert [s["action"] for s in steps[:4]] == ["assert_value", "assert_visible", "assert_visible", "capture_text"]
    assert steps[6]["action"] == "assert_count" and steps[6]["value"] == "0"
    assert steps[7]["action"] == "assert_visible" and steps[7]["value"] == "true"
    assert steps[-1]["action"] == "assert_same"
