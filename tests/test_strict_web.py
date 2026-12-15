"""Focused strict web checks using the existing quote fixture and real Chromium."""

import pytest

from backend.qa_contracts import parse_contract
from backend.qa_web import run_contracts
from tests.qa_contract_fixture import ContractFixture


def quote_flow(identifier="quote", *, expected="Quote checked", isolated=True):
    def step(action, selector, value=None):
        result = {"action": action, "locator": {"strategy": "css", "value": selector}}
        if value is not None:
            result["value"] = value
        return result

    return {
        "id": identifier, "title": f"Verify quote transition ({identifier})",
        "approved": True, "isolated": isolated,
        "steps": [
            step("assert_text", "#webConfirm", "Check quote"),
            step("assert_text", "#message", "Quote ready"),
            step("tap", "#webConfirm"),
            step("assert_text", "#message", expected),
        ],
    }


def strict_contract(*flows):
    return {"strict_web": True, "test_environment": True, "flows": list(flows)}


def test_strict_contract_requires_an_independent_transition():
    for flow in (quote_flow(expected="Quote ready"), quote_flow()):
        if flow["steps"][-1]["value"] != "Quote ready":
            flow["steps"].pop()
        with pytest.raises(ValueError, match="exact text"):
            parse_contract(strict_contract(flow))


def test_strict_browser_batch_and_resume(tmp_path):
    contract = strict_contract(quote_flow(), quote_flow("second"), quote_flow("shared", isolated=False))
    with ContractFixture(tmp_path / "state.sqlite") as fixture:
        snapshots = []
        for workers in (1, 2):
            root = tmp_path / str(workers)
            root.mkdir()
            result = run_contracts(root, fixture.url + "/hybrid", contract, workers=workers)
            rows = result["results"]
            snapshots.append([(row["id"], row["outcome"]) for row in rows])
            assert len(rows) == 3
            assert rows[0]["outcome"] == rows[1]["outcome"] == "passed", rows
            assert rows[2]["outcome"] == "blocked"
            assert [record["observed"] for record in rows[0]["contract_evidence"]] == [
                "Check quote", "Quote ready", "Quote checked",
            ]
            resumed = run_contracts(root, fixture.url + "/hybrid", contract,
                                    completed={row["nodeid"] for row in rows})
            assert resumed["results"] == []
        assert snapshots[0] == snapshots[1]


def test_strict_outcome_waits_for_replacement_and_reports_mismatch(tmp_path, monkeypatch):
    from playwright.sync_api import BrowserContext

    new_page = BrowserContext.new_page

    def delayed_page(context):
        page = new_page(context)
        page.add_init_script("""document.addEventListener('DOMContentLoaded', () => {
            const button = document.querySelector('#webConfirm');
            const message = document.querySelector('#message');
            button.addEventListener('click', event => {
                event.stopImmediatePropagation();
                setTimeout(() => {
                    const replacement = message.cloneNode();
                    replacement.textContent = 'Quote checked';
                    message.replaceWith(replacement);
                }, 250);
            }, {capture: true});
        });""")
        return page

    monkeypatch.setattr(BrowserContext, "new_page", delayed_page)
    with ContractFixture(tmp_path / "state.sqlite") as fixture:
        for expected, outcome in (("Quote checked", "passed"), ("Different quote outcome", "failed")):
            root = tmp_path / outcome
            root.mkdir()
            row = run_contracts(root, fixture.url + "/hybrid",
                                strict_contract(quote_flow(expected=expected)))["results"][0]
            assert row["outcome"] == outcome, row
            assert row["contract_evidence"][-1]["observed"] == "Quote checked"
            assert row["contract_evidence"][-1]["expected"] == expected


def test_strict_interruption_preserves_completed_cases_and_does_not_replay_started_case(tmp_path):
    from backend.finalization import ingest_results

    contract = strict_contract(quote_flow("done"), quote_flow("started"), quote_flow("pending"))
    with ContractFixture(tmp_path / "state.sqlite") as fixture:
        url = fixture.url + "/hybrid"
        first = run_contracts(tmp_path, url, strict_contract(quote_flow("done")))["results"][0]
        assert first["outcome"] == "passed", first
        completed = {row["nodeid"] for row in ingest_results({"run_dir": tmp_path})}
        (tmp_path / "strict-started-contract_started").touch()
        stop = tmp_path / "STOP"
        stop.touch()
        stopped = run_contracts(tmp_path, url, contract, completed=completed)["results"]
        assert {row["id"]: row["outcome"] for row in stopped} == {
            "contract_started": "blocked", "contract_pending": "not_run",
        }
        stop.unlink()
        completed = {row["nodeid"] for row in ingest_results({"run_dir": tmp_path})}
        resumed = run_contracts(tmp_path, url, contract, completed=completed)["results"]
        assert [(row["id"], row["outcome"]) for row in resumed] == [("contract_pending", "passed")]
        assert len(ingest_results({"run_dir": tmp_path})) == 3


def test_initialization_stop_can_resume(tmp_path, monkeypatch):
    from backend import payment_nav
    original = payment_nav.open_falling_back

    def stop_during_open(*args, **kwargs):
        response = original(*args, **kwargs)
        (tmp_path / "STOP").write_text("stop")
        return response

    with ContractFixture(tmp_path / "state.sqlite") as fixture:
        url = fixture.url + "/hybrid"
        contract = strict_contract(quote_flow())
        monkeypatch.setattr(payment_nav, "open_falling_back", stop_during_open)
        row, = run_contracts(tmp_path, url, contract)["results"]
        assert row["outcome"] == "not_run"
        assert not (tmp_path / "strict-started-contract_quote").exists()
        (tmp_path / "STOP").unlink()
        monkeypatch.setattr(payment_nav, "open_falling_back", original)
        row, = run_contracts(tmp_path, url, contract)["results"]
        assert row["outcome"] == "passed"
        assert (tmp_path / "strict-started-contract_quote").exists()


@pytest.mark.parametrize("instructions,ids", [("", None), (" ", []), ("", ["other"]), ("Different", ["quote"])])
def test_strict_scope_refuses_missing_or_unrelated_approval(instructions, ids):
    from backend.server import RunRequest, _launch_run
    from fastapi import HTTPException

    request = RunRequest(source="http://127.0.0.1:9876/hybrid", authorized=True, strict_scope=True,
                         approved_flow_ids=ids, my_tests=instructions, llm_provider="none",
                         qa_contract=strict_contract(quote_flow()))
    with pytest.raises(HTTPException) as error:
        _launch_run(request, None)
    assert error.value.status_code == 400 and "Invalid QA contract" in error.value.detail
