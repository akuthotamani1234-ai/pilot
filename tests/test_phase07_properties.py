from types import SimpleNamespace

import pytest

from backend.qa_contracts import parse_contract, protected
from backend.qa_web import BrowserContractAdapter
from backend.web_objectives import relationship_flows


def test_properties_and_missing_result_metadata():
    candidates = dict(choices=[], filters=[], radios=[], pages=[dict(root="nav", n=2)],
                      lines=[["#qty", "#unit", "#subtotal"]],
                      sorts=[dict(selector="#sort", values=["price,asc", "price,desc"], items=None)])
    data = {}
    flows = relationship_flows(candidates, data)
    assert data["unknown"] and len(flows) == 3
    assert all(s["action"] != "assert_order" for f in flows for s in f["steps"])
    candidates["sorts"][0]["items"] = "a span"
    flows = relationship_flows(candidates, {})
    value = dict(advanced_web=True, test_environment=True, flows=flows, approved_web_ids=[f["id"] for f in flows])
    assert len(parse_contract(value).flows) == 4
    assert protected("sort")
    flows[-1]["steps"][-1]["value"] = "arbitrary"
    with pytest.raises(ValueError):
        parse_contract(value)


@pytest.mark.parametrize("labels,actual", [
    ([], None), (["$1", "$1"], None), (["$1", "€2"], None),
    (["$2", "$10"], "ascending"), (["$20", "$3"], "descending"),
    (["$2", "$10", "$3"], "unordered")])
def test_order_needs_numeric_witnesses(labels, actual):
    adapter = SimpleNamespace(surface=SimpleNamespace(locator=lambda q: SimpleNamespace(all_inner_texts=lambda: labels)))
    step = SimpleNamespace(action="assert_order", locator=SimpleNamespace(value="span"))
    assert BrowserContractAdapter.observe_property(adapter, step) == actual


def test_native_state_includes_control_changes():
    from backend.android_dynamic import stable_fingerprint
    def key(**fields):
        return stable_fingerprint(dict(elements=[dict(resource_id="control", **fields)]))
    for field in ("checked", "selected", "enabled", "expanded"):
        assert key(**{field: True}) != key(**{field: False})


def test_linked_filters_require_positive_negative_and_restoration_checks():
    candidates = dict(choices=[], radios=[], filters=[dict(id="matches", term="Alpha", isList=True)],
                      memberships=[dict(field="#choice", body="#matches", attribute="data-brand", value="a")])
    flows = relationship_flows(candidates, {})
    assert len(flows) == 2
    parse_contract(dict(advanced_web=True, test_environment=True, flows=flows, approved_web_ids=[f["id"] for f in flows]))
    for flow in flows:
        steps = flow["steps"]
        excluded = next(i for i, s in enumerate(steps) if s["action"] == "assert_count")
        assert steps[excluded]["value"] == "0" and ":not(" in steps[excluded]["locator"]["value"]
        assert steps[excluded + 1]["action"] == "assert_visible"
        assert steps[-1]["action"] == "assert_same"
