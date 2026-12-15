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
