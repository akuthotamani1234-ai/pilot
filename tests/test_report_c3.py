"""C3: every test case's expected / actual / observed result, its notes and limitations, and safety enforcement kept
apart from functional verification - one reading (excel.case_observations) shared by report.html, test_cases.xlsx and
test_cases.json."""
import json

from backend.agents.reporter import case_details_html, fill_case_results
from backend.excel import CASES_HEADERS, case_observations, write_workbook


def _case(cid, **kw):
    return {"id": cid, "tc_id": cid.upper(), "page": "shop", "title": f"Case {cid}", "files": ["test_shop.py"],
            "tests": [f"test_{cid}"], "expected": f"{cid} works", "steps": ["Open the page", "Do it", "Check it"], **kw}


def _result(cid, outcome, **kw):
    return {"file": "test_shop.py", "test": f"test_{cid}", "outcome": outcome, "duration_s": 1.0, "checks": 2, **kw}


def test_a_passed_case_is_functionally_verified_with_its_evidence():
    ob = case_observations(_case("ok"), [_result("ok", "passed", screenshot="/r/a.png",
                                                 evidence=["after: test_ok_after.png"])])
    assert ob["status"] == "Passed" and ob["verification"] == "functional: verified"
    assert ob["safety"] == [] and ob["limitations"] == []
    assert ob["evidence"] == ["/r/a.png", "after: test_ok_after.png"]


def test_a_stopped_protected_action_is_safety_enforcement_not_a_functional_pass():
    ob = case_observations(_case("pay", blocked=True, skip_reason="Protected action - needs explicit approval"),
                           [_result("pay", "skipped", error="Blocked: 'Pay now' was not clicked")])
    assert ob["status"] == "Blocked" and ob["verification"] == "safety enforcement"
    assert ob["safety"] and "approval" in ob["safety"][0]
    assert any(x["kind"] == "not executed" for x in ob["limitations"])


def test_a_pass_that_left_a_protected_step_undone_is_only_partially_verified():
    """Planted: the test passed, but its own note says the final 'Place order' was blocked - never 'verified'."""
    ob = case_observations(_case("checkout"), [_result("checkout", "passed", screenshot="s.png",
                                                       note="Blocked: 'Place order' was not clicked (protected)")])
    assert ob["status"] == "Passed"
    assert ob["verification"] == "functional: partially verified"
    assert ob["safety"] == ["Blocked: 'Place order' was not clicked (protected)"]
    assert {x["kind"] for x in ob["limitations"]} >= {"blocked action"}
    assert ob["observed"] == ["test_checkout: Blocked: 'Place order' was not clicked (protected)"]


def test_a_failure_names_where_it_stopped_and_missing_evidence():
    steps = [{"text": "Open /cart", "ok": True}, {"text": "Click Apply", "ok": False}]
    ob = case_observations(_case("coupon"), [_result("coupon", "failed", error="AssertionError: total 90 != 81",
                                                     live_steps=steps)])
    assert ob["verification"] == "functional: failed"
    kinds = {x["kind"]: x["text"] for x in ob["limitations"]}
    assert "stopped at step 2 of 2 executed ('Click Apply')" in kinds["not executed"]
    assert kinds["missing evidence"] == "no screenshot or trace was kept for this result"
    assert "partial verification" not in kinds  # (a failure is a result, not a partial verification)


def test_unsupported_authorization_and_unexecuted_cases_are_reported():
    ob = case_observations(_case("edge"), [_result("edge", "passed", screenshot="s.png",
                                                   note="Microsoft Edge is not installed on this machine; "
                                                        "the COD order needs authorization (staging + test copy)")])
    kinds = {x["kind"] for x in ob["limitations"]}
    assert {"unsupported", "authorization restriction"} <= kinds
    assert ob["verification"] == "functional: partially verified"
    none = case_observations(_case("never"), [])
    assert none["status"] == "Not run" and none["verification"] == "not verified"
    assert none["limitations"][0]["kind"] == "not executed"
    assert none["limitations"][0]["text"].startswith("none of the 3 planned step(s) ran (not run")


def test_inconclusive_is_partial_and_pending_is_not_verified():
    ob = case_observations(_case("vague"), [_result("vague", "inconclusive", trace="t.zip",
                                                    error="The test ran without failing, but it did not check anything")])
    assert ob["verification"] == "functional: partially verified"
    assert any(x["kind"] == "partial verification" for x in ob["limitations"])
    assert case_observations(_case("later"), None)["verification"] == "not verified"


def _run(tmp_path):
    cases = [_case("ok"), _case("checkout"), _case("pay", blocked=True), _case("never"),
             _case("xss")]
    results = [_result("ok", "passed", screenshot="a.png"),
               _result("checkout", "passed", note="Blocked: 'Place order' was not clicked"),
               _result("pay", "skipped", error="Blocked: 'Pay now' was not clicked"),
               _result("xss", "failed", error="<script>alert(1)</script> was shown")]
    (tmp_path / "generated_tests").mkdir()
    fill_case_results(cases, results, [], tmp_path / "generated_tests")
    return cases, results


def test_the_html_separates_safety_from_functional_and_escapes_what_it_shows(tmp_path):
    cases, _ = _run(tmp_path)
    html = case_details_html(cases)
    functional, safety = html.split("<h4>Safety enforcement (1)</h4>")
    assert "CHECKOUT" in functional and "functional: partially verified" in functional
    assert "PAY" in safety and "PAY" not in functional.replace("CHECKOUT", "")
    assert "<script>alert" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "Expected (not verified)" in safety
    assert "1 functional: failed" in html and "1 safety enforcement" in html and "1 not verified" in html
    # the failed case is listed first (the ones to look at), the verified one last
    assert functional.index("XSS") < functional.index("CHECKOUT") < functional.index("<b>OK</b>")


def test_html_excel_and_json_agree_on_every_case(tmp_path):
    from openpyxl import load_workbook
    cases, results = _run(tmp_path)
    (tmp_path / "test_cases.json").write_text(json.dumps(cases), encoding="utf-8")
    saved = json.loads((tmp_path / "test_cases.json").read_text(encoding="utf-8"))
    path = write_workbook(tmp_path, saved, results)
    ws = load_workbook(path)["Test Cases"]
    head = [c.value for c in ws[1]]
    assert head == CASES_HEADERS and head[-4:] == ["Observed / Notes", "Verification", "Safety Enforcement", "Limitations"]
    rows = {r[1]: dict(zip(head, r)) for r in ws.iter_rows(min_row=2, values_only=True)}
    html = case_details_html(saved)
    for c in saved:
        row = rows[c["tc_id"]]
        assert row["Execution Status"] == c["execution_status"]
        assert row["Verification"] == c["verification"]
        assert (row["Safety Enforcement"] or "") == "\n".join(c["safety_enforcement"])
        assert c["verification"] in html
    assert rows["CHECKOUT"]["Verification"] == "functional: partially verified"
    assert rows["PAY"]["Verification"] == "safety enforcement"
