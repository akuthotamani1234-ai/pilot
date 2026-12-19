"""Unit tests for the read-only category/brand count composer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.web_category_workflows import compose_category_count
from backend.qa_contracts import parse_contract


def _flow():
    return compose_category_count("/brand_products/Polo", 6, {})


def test_emits_readonly_count_flow():
    flow = _flow()
    assert flow is not None
    assert flow["basis"] == "Observed category count"
    actions = [s["action"] for s in flow["steps"]]
    assert actions == ["tap", "assert_category_count"]
    assert flow["steps"][0]["locator"]["value"] == 'a[href="/brand_products/Polo"]'
    assert flow["steps"][1]["value"] == "6"
    assert flow["id"].startswith("categorycount_")


def test_flow_parses_into_a_contract():
    flow = _flow()
    contract = parse_contract({"test_environment": True, "advanced_web": True,
                               "flows": [flow], "approved_web_ids": [flow["id"]]})
    assert contract.flows[0].basis == "Observed category count"
    assert contract.flows[0].workflow is False


def test_rejects_bad_href_or_count():
    assert compose_category_count("https://evil.test/brand_products/Polo", 6, {}) is None  # external
    assert compose_category_count("/product_details/1", 6, {}) is None   # not a collection
    assert compose_category_count("/brand_products/Polo", 0, {}) is None  # zero
    assert compose_category_count("/brand_products/Polo", 999, {}) is None  # too many (pagination risk)
    assert compose_category_count("/brand_products/Polo", "6", {}) is None  # non-int


def test_distinct_categories_distinct_ids():
    a = compose_category_count("/brand_products/Polo", 6, {})
    b = compose_category_count("/brand_products/Madame", 5, {})
    assert a["id"] != b["id"]
