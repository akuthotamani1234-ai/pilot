import pytest

from backend.web_objectives import compile_objectives, observe
from backend.qa_web import run_contracts
from tests.qa_contract_fixture import ContractFixture


def test_public_form(tmp_path):
    with ContractFixture(tmp_path / "db") as site:
        url = site.url + "/"
        controls = observe(url)
        text = ('Enter "Ana" in "Required name" then verify "Required name" has value "Ana" '
                'then clear "Required name" then verify "Required name" has value ""\n'
                'Verify "total" equals 2 * 10 then verify URL is "/"')
        plan = compile_objectives(url, text, controls)
        result = run_contracts(tmp_path, url, plan["contract"])
        assert [r["outcome"] for r in result["results"]] == ["passed", "passed"], result
        for invalid in ['Click "Submit"', 'Verify "unknown" is visible', 'Delete "user"']:
            with pytest.raises(ValueError):
                compile_objectives(url, invalid, controls)


def test_selection(tmp_path):
    with ContractFixture(tmp_path / "db", demo_links=True) as site:
        url = site.url + "/delivery"
        plan = compile_objectives(url, 'Select "Local delivery" from "Delivery method" then verify "Delivery method" has value "Local delivery"', observe(url))
        row, = run_contracts(tmp_path, url, plan["contract"])["results"]
        assert row["outcome"] == "passed", row


def test_public_detail_discovery(tmp_path):
    from backend.web_objectives import discover_objective
    with ContractFixture(tmp_path / "db", demo_links=True) as site:
        url = site.url + "/catalog"
        plan = discover_objective(url, 'Open "Delivery options" then verify "Delivery method" is enabled')
        assert plan["model"]["pages"] == ["/catalog", "/delivery"]
        row, = run_contracts(tmp_path, url, plan["contract"])["results"]
        assert row["outcome"] == "passed" and row["checks"] == 2


def test_current_page_preview_never_walks_other_documents(tmp_path, monkeypatch):
    from backend import web_objectives

    def refuse_walk(*args, **kwargs):
        pytest.fail("a one-page preview attempted cross-document discovery")

    monkeypatch.setattr(web_objectives, "walk_public_graph", refuse_walk)
    monkeypatch.setattr(web_objectives, "walk_records", refuse_walk)
    monkeypatch.setattr(web_objectives, "observed_tables", lambda *args: [
        dict(columns=["Name"], rows=[["First"], ["Second"]], next="?page=2", controls=[
            dict(kind="search", id="search", label="Search name", name="q", button="button", initial="")])])
    with ContractFixture(tmp_path / "db", demo_links=True) as site:
        plan = web_objectives.autonomous_plan(site.url + "/catalog", planner="local", current_page_only=True)
        assert plan["model"]["pages"] == ["/catalog"]
        assert plan["model"]["navigation_walk"]["termination"] == "single_page_scope"
        assert not any(step["action"] == "assert_url"
                       for flow in (plan["contract"] or {}).get("flows", []) for step in flow["steps"])


def test_url_only_range_and_reporting(tmp_path):
    import json
    from backend.approved_web import freeze
    from backend.qa_contracts import parse_contract
    from backend.web_objectives import autonomous_plan
    from backend.web_state import feature_coverage
    from backend.agents.reporter import property_html
    from backend.excel import write_workbook
    from backend.server import _case_progress
    from openpyxl import load_workbook
    from tests.travel_site import TravelSite

    site = TravelSite().start()
    try:
        plan = autonomous_plan(site.url)
        output = run_contracts(tmp_path, site.url, plan["contract"])
        rows = output["results"]
        row = next(r for r in rows if "Declared range" in r["title"])
        assert row["outcome"] == "passed" and row["checks"] == 6
        assert [e["actual"] for e in row["contract_evidence"] if e["type"] == "assert_valid"] == ["true", "true"]
        assert [e["actual"] for e in row["contract_evidence"] if e["type"] == "assert_range_rejected"] == [
            "rejected", "rejected"]
        cases = output["test_cases"]
        freeze(parse_contract(plan["contract"]), site.url, tmp_path, cases)
        for key, value in output.items():
            (tmp_path / (key + ".json")).write_text(json.dumps(value))
        coverage = feature_coverage(rows, cases)
        assert "Control verified" in coverage.values()
        assert _case_progress(tmp_path, False)["functional_coverage"] == coverage
        sheet = load_workbook(write_workbook(tmp_path, cases, rows))["Functional coverage"]
        assert dict(list(sheet.values)[1:]) == coverage
        assert all(status in property_html(coverage) for status in coverage.values())
    finally:
        site.stop()


def test_discovery_rule_preconditions_and_coverage():
    from backend.web_objectives import property_flows, safe_detail
    from backend.web_state import feature_coverage

    fields = [dict(id="pass", label="Password", type="required"),
              dict(id="passengers", label="Passengers", type="number", min="1", max="4", step="2"),
              dict(id="toggle", label="More", type="reveal", dest="panel")]
    flow, = property_flows(fields)
    assert [s["action"] for s in flow["steps"]] == ["assert_visible", "tap", "assert_visible"]
    base = "https://example.org/"
    for address in ("https://other.example/", base+"checkout", base+"logout", base+"activate"):
        assert not safe_detail(base, address)
    row = dict(outcome="passed", contract_id="one", checks=0, observed_features={"form": "Requirements needed"})
    assert feature_coverage([row]) == {"form": "Requirements needed", "Property one": "Inconclusive"}
    for result, status in [("blocked", "Blocked"), ("not_run", "Not tested"), ("failed", "Inconclusive")]:
        assert feature_coverage([dict(row, outcome=result)])["Property one"] == status
