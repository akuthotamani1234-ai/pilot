from backend.qa_web import run_contracts
from tests.travel_site import TravelSite
from tests.qa_contract_fixture import ContractFixture


def step(action, selector, value=None):
    return dict(action=action, locator={"strategy": "css", "value": selector}, value=value)


def run(root, url, steps):
    flow = dict(id="workflow", title="Verify the approved sequence", approved=True, steps=steps)
    contract = dict(advanced_web=True, test_environment=True, approved_web_ids=["workflow"], flows=[flow])
    row, = run_contracts(root, url, contract)["results"]
    assert row["outcome"] == "passed", row
    assert all(item["comparison"] == "passed" for item in row["contract_evidence"])


def test_boundary_and_negative_validity(tmp_path):
    site = TravelSite().start()
    try:
        steps = [step("capture_number", "#unit", "fare"), step("check", "#oneway"),
                 step("assert_checked", "#oneway", "true"), step("assert_enabled", "#return", "false")]
        for number in (0, 1, 9, 10):
            steps += [step("fill", "#passengers", str(number)),
                      step("assert_valid", "#passengers", str(1 <= number <= 9).lower())]
        steps += [step("fill", "#passengers", "2"), step("assert_number", "#total", "fare * 2")]
        run(tmp_path, site.url, steps)
    finally:
        site.stop()


def test_collection_filter(tmp_path):
    site = TravelSite().start()
    try:
        run(tmp_path, site.url + "/search?from=LHR&to=JFK",
            [step("check", "input[name=nonstop]"), step("assert_checked", "input[name=nonstop]", "true"),
             step("assert_items", ".flight .stops", "Non-stop")])
    finally:
        site.stop()


def test_cross_page_total(tmp_path):
    with ContractFixture(tmp_path / "state.sqlite", demo_links=True) as site:
        run(tmp_path, site.url + "/catalog", [
            step("assert_count", "a[href='/mug']", "1"), step("tap", "a[href='/mug']"),
            step("assert_url", "html", "/mug"), step("capture_number", "p", "price"),
            step("tap", "a[href='/hybrid']"), step("assert_url", "html", "/hybrid"),
            step("assert_number", "#total", "price * 2")])


def test_missing_prior_reference_and_empty_allowlist():
    from backend.qa_contracts import parse_contract
    import pytest

    flow = dict(id="total", title="Verify total", approved=True,
                steps=[step("assert_number", "#total", "missing * 2")])
    with pytest.raises(ValueError):
        parse_contract(dict(advanced_web=True, approved_web_ids=["total"], flows=[flow], test_environment=True))
    with pytest.raises(ValueError):
        parse_contract(dict(strict_web=True, test_environment=True))


def test_unrelated_item_fails(tmp_path):
    from backend.approved_web import classify
    from backend.qa_contracts import Flow

    flow = Flow(id="results", title="Only matching results", approved=True,
                steps=[step("assert_items", ".item", "selected")])
    evidence = dict(case_id="contract_results", assertion_id="results:1", expected="selected",
                    actual="unrelated", type="assert_items", timestamp_ns=1, state="postcondition",
                    comparison="mismatch")
    assert classify({"outcome": "failed", "contract_evidence": [evidence]}, flow) == "failed"


def test_observation_is_not_verification(tmp_path):
    from backend.approved_web import reconcile, pending_row
    from backend.agents.reporter import decide_verdict, fill_case_results
    case = dict(id="contract_empty", contract_id="empty", tests=["test_contract_empty"],
                files=["qa_contracts.json"], page="contract", manifest_digest="m", required_assertions=["empty:1"])
    row = pending_row(case, "passed", "")
    assert reconcile([case], [row])[0]["outcome"] == "inconclusive"
    fill_case_results([case], [row], [], tmp_path)
    assert not case["business_verified"]
    assert decide_verdict(dict(test_cases=[case], results=[row],
                               app_map=[dict(url="https://example.org/", status=200)]))[0] == "Insufficient Evidence"


def test_typed_capture_scope():
    import pytest
    from backend.qa_contracts import parse_contract
    for op, assertion in (("capture_number", "assert_same"), ("capture_text", "assert_number")):
        flow = dict(id="typed", title="Reject incorrect type", approved=True,
                    steps=[step(op, "p", "ref"), step(assertion, "h1", "ref")])
        with pytest.raises(ValueError):
            parse_contract(dict(advanced_web=True, test_environment=True, approved_web_ids=["typed"], flows=[flow]))


def test_same_route_state_evidence(tmp_path):
    import json
    site = TravelSite().start()
    try:
        run(tmp_path, site.url, [step("check", "#oneway"), step("assert_enabled", "#return", "false")])
        data = json.loads((tmp_path / "model-contract_workflow.json").read_text())
        assert len(data["pages"]) == 1 and len(data["states"]) >= 2
        assert data["transitions"] and data["workflows"][0]["source"] == "verified"
    finally:
        site.stop()
