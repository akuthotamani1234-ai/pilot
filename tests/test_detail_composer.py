"""Unit tests for the read-only listing-vs-detail price composer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.web_detail_workflows import compose_detail
from backend.qa_contracts import parse_contract


def _flow():
    return compose_detail("Blue Top", "Rs. 500", "/product_details/1", {})


def test_emits_readonly_detail_flow():
    flow = _flow()
    assert flow is not None
    assert flow["basis"] == "Observed product detail"
    actions = [s["action"] for s in flow["steps"]]
    assert actions == ["tap", "assert_detail_name", "assert_detail_price"]
    # The only interaction is a navigation tap onto the internal product link.
    assert flow["steps"][0]["locator"]["value"] == 'a[href="/product_details/1"]'
    assert flow["steps"][1]["value"] == "Blue Top"
    assert flow["steps"][2]["value"] == "Rs. 500"
    assert flow["id"].startswith("detailcheck_")


def test_flow_parses_into_a_contract():
    flow = _flow()
    contract = parse_contract({"test_environment": True, "advanced_web": True,
                               "flows": [flow], "approved_web_ids": [flow["id"]]})
    assert contract.flows[0].basis == "Observed product detail"
    assert contract.flows[0].workflow is False


def test_rejects_external_or_non_product_href():
    assert compose_detail("X", "Rs. 1", "https://evil.test/product_details/1", {}) is None
    assert compose_detail("X", "Rs. 1", "/account/settings", {}) is None
    assert compose_detail("X", "Rs. 1", "/view_cart", {}) is None


def test_rejects_protected_or_unreadable_price():
    assert compose_detail("Checkout", "Rs. 1", "/product_details/1", {}) is None   # protected name
    assert compose_detail("X", "no number here", "/product_details/1", {}) is None  # unreadable price
    assert compose_detail("X", "Rs. 1 of 2", "/product_details/1", {}) is None      # ambiguous price
    assert compose_detail("", "Rs. 1", "/product_details/1", {}) is None            # no name


def test_distinct_products_distinct_ids():
    a = compose_detail("Blue Top", "Rs. 500", "/product_details/1", {})
    b = compose_detail("Men Tshirt", "Rs. 400", "/product_details/2", {})
    assert a["id"] != b["id"]
