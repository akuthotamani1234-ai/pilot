"""Unit tests for the read-only no-match-search composer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.web_empty_search_workflows import compose_empty_search, NONSENSE_TERM
from backend.qa_contracts import parse_contract


def _flow():
    return compose_empty_search("input#search_product", "button#submit_search", 34, {})


def test_emits_readonly_empty_search_flow():
    flow = _flow()
    assert flow is not None
    assert flow["basis"] == "Observed empty search"
    actions = [s["action"] for s in flow["steps"]]
    assert actions == ["fill", "tap", "assert_empty_search"]
    assert flow["steps"][0]["value"] == NONSENSE_TERM
    assert flow["steps"][1]["purpose"] == "test_form"
    assert flow["steps"][2]["value"] == "34"
    assert flow["id"].startswith("emptysearch_")


def test_flow_parses_into_a_contract():
    flow = _flow()
    contract = parse_contract({"test_environment": True, "advanced_web": True,
                               "flows": [flow], "approved_web_ids": [flow["id"]]})
    assert contract.flows[0].basis == "Observed empty search"
    assert contract.flows[0].workflow is False


def test_rejects_missing_controls_or_tiny_catalogue():
    assert compose_empty_search(None, "button#s", 34, {}) is None
    assert compose_empty_search("input#q", None, 34, {}) is None
    assert compose_empty_search("input#q", "button#s", 1, {}) is None   # too small to distinguish
    assert compose_empty_search("input#q", "button#s", "34", {}) is None  # non-int
    assert compose_empty_search('input#q"', "button#s", 34, {}) is None   # quoted selector
