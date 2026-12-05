"""W13: the synthetic banking fixture (tests/bank_site.py) through the whole tester, no AI (LLM_PROVIDER=none).

  clean       every designed case that can run passes; the run writes its prerequisite plan (the logged-in cases
              depend on the login journey) and the dependency view shows each case's real outcome
  limit       the planted off-by-one amount limit (exactly 10000.00 refused) fails with its own words (W10)
  found by    this fixture exposed two engine defects, fixed here: a run-tagged test value longer than a box's
  this        maxlength (the box kept 40 characters, the test failed); and the input check ignored the option a page
  fixture     pre-selected ("To: Savings"), choosing an invalid pair
"""
from __future__ import annotations

import json

import pytest

from backend import dependencies as dep
from tests.bank_site import EMAIL, PASSWORD, BankSite

EXPECTED_NOT_PASSED = {"Skipped", "Blocked", "Not run"}  # (no pictures; protected actions; a check with 0 boxes)


def _run(tmp_path, bugs=()):
    from tests.accuracy_benchmark import run_agent
    with BankSite(bugs=bugs) as site:
        run, _ = run_agent(site, tmp_path, {"SWARM_SAMPLE": "0"}, account=(EMAIL, PASSWORD))
        made = list(site.transfers)
    return run, json.loads((run / "test_cases.json").read_text()), made


@pytest.mark.slow
def test_the_clean_bank_passes_and_records_its_prerequisites(tmp_path):
    run, cases, made = _run(tmp_path)
    assert made == []  # (no transfer was sent: the form checks never submit outside staging)
    bad = [(c["tc_id"], c["execution_status"], str(c.get("actual_result"))[:200]) for c in cases
           if c["execution_status"] not in {"Passed"} | EXPECTED_NOT_PASSED]
    assert bad == []
    blocked = [c for c in cases if c["execution_status"] == "Blocked"]
    assert blocked and all("protected action" in str(c.get("actual_result")) for c in blocked)
    login = next(c for c in cases if c.get("journey") == "login")
    plan = dep.read_plan(run)
    assert plan["edges"] and {e["requires_id"] for e in plan["edges"]} == {login["tc_id"]}
    assert all(e["origin"] == "login" for e in plan["edges"]) and plan["gating"] == {}
    view = dep.run_view(run)
    assert view["available"] and view["results_recorded"]
    assert {n["id"] for n in view["nodes"] if n["outcome"] == "Passed"} >= {login["tc_id"]}
    assert not any(n["blocked_by"] for n in view["nodes"])


@pytest.mark.slow
def test_the_off_by_one_amount_limit_is_caught(tmp_path):
    _run_dir, cases, made = _run(tmp_path, bugs=["limit"])
    assert made == []
    failed = [c for c in cases if c["execution_status"] == "Failed"]
    assert len(failed) == 1, [(c["tc_id"], str(c.get("actual_result"))[:200]) for c in failed]
    assert "Boundary value refused: 'Amount' = '10000' is the maximum (10000)" in failed[0]["actual_result"]


def test_a_box_limit_travels_with_the_form_spec():
    from backend.forms import data_forms
    page = {"url": "http://x/transfer", "title": "Transfer",
            "forms": [{"selector": "form", "method": "post", "submit": {"selector": "button", "text": "Review"},
                       "fields": [{"selector": "#memo", "name": "memo", "label": "Memo", "type": "text",
                                   "tag": "input", "maxlength": "40"},
                                  {"selector": "#amount", "name": "amount", "label": "Amount", "type": "number",
                                   "tag": "input", "required": True, "min": "0.01", "max": "10000"}]}],
            "inputs": []}
    boxes = {b["selector"]: b for b in data_forms([page])[0]["boxes"]}
    assert boxes["#memo"]["maxlength"] == 40 and "maxlength" not in boxes["#amount"]


def test_the_input_check_keeps_the_option_the_page_preselected():
    from backend.agents.test_design import _form_fields
    page = {"inputs": [{"selector": "#to", "tag": "select", "name": "to", "label": "To",
                        "options": [{"value": "Checking", "text": "Checking"},
                                    {"value": "Savings", "text": "Savings", "selected": True}]},
                       {"selector": "#from", "tag": "select", "name": "from", "label": "From",
                        "options": [{"value": "Checking", "text": "Checking"}, {"value": "Savings", "text": "Savings"}]}]}
    got = {f["selector"]: f["value"] for f in _form_fields(page, None)}
    assert got == {"#to": "Savings", "#from": "Checking"}
