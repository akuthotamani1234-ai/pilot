"""Unit tests for the read-only search-finds-item composer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.web_search_workflows import compose_search
from backend.qa_contracts import parse_contract


def _flow():
    return compose_search("input#search_product", "button#submit_search", "Blue Top", {})


def test_emits_readonly_search_flow():
    flow = _flow()
    assert flow is not None
    assert flow["basis"] == "Observed product search"
    actions = [s["action"] for s in flow["steps"]]
    assert actions == ["fill", "tap", "assert_query_filter"]
    assert flow["steps"][0]["value"] == "Blue Top" and flow["steps"][2]["value"] == "Blue Top"
    assert flow["steps"][1]["purpose"] == "test_form"
    assert flow["id"].startswith("searchcheck_")


def test_flow_parses_into_a_contract():
    flow = _flow()
    contract = parse_contract({"test_environment": True, "advanced_web": True,
                               "flows": [flow], "approved_web_ids": [flow["id"]]})
    assert contract.flows[0].basis == "Observed product search"
    assert contract.flows[0].workflow is False


def test_rejects_missing_controls_or_term():
    assert compose_search(None, "button#s", "Blue Top", {}) is None
    assert compose_search("input#q", None, "Blue Top", {}) is None
    assert compose_search("input#q", "button#s", "", {}) is None
    assert compose_search("input#q", "button#s", "x" * 61, {}) is None


def test_rejects_protected_or_quoted():
    assert compose_search("input#q", "button#s", "checkout", {}) is None
    assert compose_search('input#q"', "button#s", "Blue Top", {}) is None


def test_distinct_terms_distinct_ids():
    a = compose_search("input#q", "button#s", "Blue Top", {})
    b = compose_search("input#q", "button#s", "Men Tshirt", {})
    assert a["id"] != b["id"]
