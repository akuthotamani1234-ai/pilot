from backend.adjudication import case_verdict
from backend.agents.test_design import features, scenario_issue, section_search_word
from backend.excel import adjudicate_case
from backend.web_state import property_ledger


def test_cart_journey_with_archived_missing_checks_is_inconclusive():
    case = dict(id="journey_1", journey="product", kind="journey", expected_source="ai",
                files=["test_journeys.py"], tests=["test_journey_1"])
    row = dict(file="test_journeys.py", test="test_journey_1", outcome="passed", checks=9,
               passed_assertions=[{"comparison": "to_be_visible ()"}],
               note="the quantity of the product in the cart could not be read; the total step was not possible")
    actual = adjudicate_case(case, [row])
    assert actual.status == "Inconclusive"
    assert not actual.verified
    assert row["outcome"] == "passed"


def test_documentation_disclosure_cannot_be_a_cart_action():
    url = "https://example.test/manual"
    ctrl = dict(text="Test scenario: Add to cart", role="link", tag="a", kind="collapse", href="#case",
                selector="#case-link")
    page = dict(url=url, buttons=[ctrl])
    case = dict(url=url, element=ctrl["selector"], parts=[{"step": {"id": "add_to_cart"}}])
    assert not features(page)["add"]
    issue = scenario_issue(case, {url: page})
    assert issue
    verdict = case_verdict(case, [dict(outcome="passed", checks=3)], preflight=issue)
    assert verdict.kind == "script_defect"
    assert not verdict.verified


def test_positive_search_rejects_contaminated_name_before_execution():
    url = "https://example.test/items"
    page = dict(url=url, itemLinks=dict(
        cards=["$9\nDressOnline store\nAdd to cart\nDress", "$12\nSilk Dress\nAdd to cart"],
        links=[dict(text="DressOnline store", href=url + "/1")]))
    case = dict(url=url, journey="product", spec=dict(search="#search", word="DressOnline"))
    assert scenario_issue(case, {url: page})
    assert section_search_word(page, [page], "DressOnline") == "Silk"
    case["spec"]["word"] = "Dress"
    assert not scenario_issue(case, {url: page})


def test_exploratory_expectations_do_not_earn_pass_or_defect_credit():
    case = dict(id="flow_1", kind="flow", type="positive", expected_source="ai")
    assert case_verdict(case, [dict(outcome="passed", checks=3)]).kind == "inconclusive"
    assert case_verdict(case, [dict(outcome="failed", error="Expected 'new data'", error_type="AssertionError")]
                        ).kind == "inconclusive"
    assert case_verdict(dict(type="smoke"), [dict(outcome="passed", checks=1)]).kind == "smoke_passed"
    assert case_verdict(dict(type="exploratory"), [dict(outcome="passed", checks=1)]).kind == "interaction_passed"
    assert case_verdict(dict(), [dict(outcome="error", error_type="CollectionError")]).kind == "script_defect"
    assert case_verdict(dict(), [dict(outcome="error", failure_kind="environment")]).kind == "infrastructure_error"


def test_approved_receipts_require_all_assertions_and_scope_for_coverage():
    case = dict(id="contract_x", contract_id="x", manifest_digest="approved", required_assertions=["x:1", "x:2"],
                expected_checks=[["assert_text", "alpha"], ["assert_text", "beta"]])
    row = dict(id=case["id"], contract_id="x", file="qa_contracts.json", outcome="passed",
               document_statuses=[200], checks=2, observed_features={})
    row["contract_evidence"] = [dict(assertion_id=f"x:{i}", case_id=case["id"],
                                    type="assert_text", expected=value, actual=value,
                                    state="postcondition", comparison="passed", timestamp_ns=i)
                                for i, value in enumerate(("alpha", "beta"), 1)]
    assert case_verdict(case, [row]).verified
    control = dict(case, expected_source="Approved option retention")
    assert case_verdict(control, [row]).kind == "control_verified"
    assert not case_verdict(control, [row]).verified
    assert property_ledger([row], [control])["Property x"]["status"] == "Control verified"
    assert not case_verdict(case, [dict(row, contract_id="other")]).verified
    assert not case_verdict(case, [dict(row, file="test_flows_ai.py")]).verified
    assert property_ledger([row], [case])["Property x"]["status"] == "Fully verified"
    assert property_ledger([row])["Property x"]["status"] == "Inconclusive"
    missing = dict(row, checks=1, contract_evidence=row["contract_evidence"][:1])
    assert not case_verdict(case, [missing]).verified
    assert property_ledger([missing], [case])["Property x"]["status"] == "Inconclusive"
    row["outcome"] = "failed"
    row["failure_kind"] = "assertion_mismatch"
    row["contract_evidence"][1].update(actual="other", comparison="mismatch")
    assert case_verdict(case, [row]).kind == "application_defect"
    row["contract_evidence"][1].update(assertion_id="different:2")
    assert case_verdict(case, [row]).kind == "inconclusive"


def test_automatic_locator_repair_cannot_change_data_or_bypass_check():
    from backend.agents.self_healing import _locator_only

    before = "def test_example(page):\n    field = page.locator('#old')\n    field.fill('planned')\n    assert field.input_value() == 'planned'\n"
    assert _locator_only(before, before.replace("#old", "#new"))
    assert not _locator_only(before, before.replace("fill('planned')", "fill('wrong')"))
    assert not _locator_only(before, before.replace("assert field", "if False: assert field"))
