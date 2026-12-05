"""P4 dependency-aware execution for every strategy, and the W13 dependency graph data (backend/dependencies.py).

  plan        explicit depends_on (owner / AI / requirement chain) + the login rule; cycles reported, never followed
  run time    real Chromium, the real generated-suite conftest, two xdist workers on the synthetic bank
              (tests/bank_site.py): prerequisites first, a dependant waits for one still running, cross-test data
              (pytest.qa_share / qa_shared); a planted broken sign-in blocks its dependants instead of failing them
  classify    Blocked vs Failed after the run; a dependant that passed stays Passed
  rerun       a selective re-check also re-runs the failed prerequisite first
  view        the graph with each case's REAL stored outcome (requirement executions and the engine's run)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backend import dependencies as dep
from backend.atlassian import bridge
from backend.excel import case_result
from tests.bank_site import EMAIL, PASSWORD, BankSite

ROOT = Path(__file__).resolve().parent.parent

TESTS = '''import re

import pytest
from playwright.sync_api import expect


def _sign_in(page):
    page.goto(BASE + "login")
    page.fill("#email", EMAIL)
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")
    expect(page.locator("h1")).to_have_text("Accounts")


@pytest.mark.guest
def test_sign_in(page):
    _sign_in(page)
    expect(page.locator("td.balance").first).to_be_visible()


@pytest.mark.guest
def test_transfer(page):
    _sign_in(page)
    page.goto(BASE + "transfer")
    page.fill("#amount", "25.00")
    page.fill("#memo", "p4 check")
    page.click("button[type=submit]")
    tid = page.locator(".tid").inner_text()
    assert re.fullmatch(r"T-[0-9]+", tid), tid
    pytest.qa_share("transfer_id", tid)


@pytest.mark.guest
def test_statement(page):
    tid = pytest.qa_shared("transfer_id")
    assert tid, "the transfer reference was not handed over by the prerequisite"
    _sign_in(page)
    page.goto(BASE + "statement")
    expect(page.locator("tbody")).to_contain_text(tid)


@pytest.mark.guest
def test_rates(page):
    page.goto(BASE)
    expect(page.locator("main")).to_contain_text("Savings rate")
'''

CASES = [{"id": "tc_signin", "title": "Sign in", "files": ["test_bank.py"], "tests": ["test_sign_in"]},
         {"id": "tc_transfer", "title": "Transfer money", "files": ["test_bank.py"], "tests": ["test_transfer"],
          "depends_on": ["tc_signin"]},
         {"id": "tc_statement", "title": "Statement lists the transfer", "files": ["test_bank.py"],
          "tests": ["test_statement"], "depends_on": ["tc_transfer"]},
         {"id": "tc_rates", "title": "Public rates", "files": ["test_bank.py"], "tests": ["test_rates"]}]


# ----------------------------------------------------------------------------------------------- the plan
def test_declared_prerequisites_and_the_login_rule_make_the_edges():
    cases = [{"id": "j_login", "journey": "login", "guest": True},
             {"id": "j_cart", "guest": False, "depends_on": ["j_product", "unknown", "j_cart"]},
             {"id": "j_product", "guest": False}, {"id": "visitor", "guest": True}]
    p = dep.plan(cases)
    got = {(e["case_id"], e["requires_id"], e["origin"]) for e in p["edges"]}
    assert got == {("j_cart", "j_product", "declared"), ("j_cart", "j_login", "login"),
                   ("j_product", "j_login", "login")}  # (never an unknown case, never itself, never the visitor)
    assert p["levels"] == {"j_login": 0, "j_cart": 2, "j_product": 1, "visitor": 0}
    assert p["gating"] == {"j_cart": ["j_product"]}  # (the inferred login edge only orders: it never skips)


def test_no_login_journey_means_no_login_edge():
    assert dep.edges_of([{"id": "a", "guest": False}, {"id": "b", "guest": False}]) == []


def test_a_cycle_is_reported_and_not_followed():
    p = dep.plan([{"id": "a", "depends_on": ["b"]}, {"id": "b", "depends_on": ["a"]}, {"id": "c", "depends_on": ["a"]}])
    assert p["cycles"] and set(p["cycles"][0]) == {"a", "b"}
    assert p["requires"] == {"c": ["a"]} and p["levels"] == {"a": 0, "b": 0, "c": 1}


def test_requirement_cases_depend_by_their_requirement_case_id():
    cases = [{"id": "rq_tc_1", "tc_id": "TC-111", "requirement_test": "TC-1"},
             {"id": "rq_tc_2", "tc_id": "TC-222", "requirement_test": "TC-2", "depends_on": ["TC-1"]}]
    assert [(e["case_id"], e["requires_id"]) for e in dep.edges_of(cases)] == [("TC-222", "TC-111")]


# ----------------------------------------------------------------------------------------------- classify
def test_blocked_versus_failed_and_a_passing_dependant_stays_passed():
    p = dep.plan([{"id": "a"}, {"id": "b", "depends_on": ["a"]}, {"id": "c", "depends_on": ["b"]},
                  {"id": "d", "depends_on": ["a"]}, {"id": "e"}])
    cases = [{"id": "a", "execution_status": "Failed"}, {"id": "b", "execution_status": "Failed"},
             {"id": "c", "execution_status": "Not run"}, {"id": "d", "execution_status": "Passed"},
             {"id": "e", "execution_status": "Failed"}]
    changed = dep.classify(cases, p)
    by = {c["id"]: c for c in cases}
    assert by["a"]["execution_status"] == "Failed" and by["e"]["execution_status"] == "Failed"
    assert by["b"]["execution_status"] == "Blocked" and by["b"]["own_status"] == "Failed" and by["b"]["blocked_by"] == "a"
    assert by["c"]["execution_status"] == "Blocked" and by["c"]["blocked_by"] == "a"  # (the root cause, deepest first)
    assert "its prerequisite a did not pass" in by["b"]["actual_result"]
    assert by["d"]["execution_status"] == "Passed" and "blocked_by" not in by["d"]
    assert {x["case"] for x in changed} == {"b", "c"}


# ----------------------------------------------------------------------------------------------- run time
def _suite(tmp_path: Path, site: BankSite, cases=CASES) -> dict:
    tests = tmp_path / "generated_tests"
    tests.mkdir()
    shutil.copy(ROOT / "backend" / "templates" / "conftest.py", tests / "conftest.py")
    shutil.copy(ROOT / "backend" / "templates" / "pytest.ini", tests / "pytest.ini")
    code = TESTS.replace("BASE", repr(site.url)).replace("EMAIL", repr(EMAIL)).replace("PASSWORD", repr(PASSWORD))
    (tests / "test_bank.py").write_text(code)
    dep.write_plan(tmp_path, cases)
    results = tmp_path / "results.jsonl"
    env = {**{k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_XDIST", "PYTEST_CURRENT"))},
           "QA_RESULTS_FILE": str(results), "QA_RUN_DIR": str(tmp_path), "QA_BASE_URL": site.url,
           "QA_TARGET_LOCAL": "1", "QA_ALLOWED_HOSTS": "127.0.0.1", "QA_LIVE_FRAMES": "false", "QA_TRACES": "false",
           "QA_SCREENSHOT_DIR": str(tmp_path / "shots"), "PYTHONPATH": "", "QA_DEPENDENCY_WAIT_S": "90"}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", "2", "."],
                       cwd=tests, env=env, capture_output=True, text=True, timeout=600, check=False)
    rows = [json.loads(ln) for f in sorted(tmp_path.glob("results*.jsonl"))
            for ln in f.read_text().splitlines() if ln.strip()]
    assert rows, r.stdout[-2000:] + r.stderr[-2000:]
    return {row["test"]: row for row in rows}


def _statuses(got: dict) -> list[dict]:
    rows = list(got.values())
    cases = [dict(c) for c in CASES]
    for c in cases:
        c["execution_status"], c["actual_result"] = case_result(c, rows)
    return cases


@pytest.mark.slow
def test_prerequisites_run_first_and_hand_their_data_to_the_dependants(tmp_path):
    with BankSite() as site:
        got = _suite(tmp_path, site)
        transfers = list(site.transfers)
    assert {t: r["outcome"] for t, r in got.items()} == {
        "test_sign_in": "passed", "test_transfer": "passed", "test_statement": "passed", "test_rates": "passed"}
    assert len(transfers) == 1  # (the statement found the reference the transfer shared: it ran after it)
    shared = [json.loads(ln) for f in tmp_path.glob("shared.*.jsonl") for ln in f.read_text().splitlines()]
    assert shared == [{"cases": ["tc_transfer"], "test": "test_bank.py::test_transfer", "key": "transfer_id",
                       "value": transfers[0]["id"]}]


@pytest.mark.slow
def test_a_broken_sign_in_blocks_its_dependants_instead_of_failing_them(tmp_path):
    with BankSite(bugs=["login"]) as site:
        got = _suite(tmp_path, site)
        assert site.transfers == []  # (nothing built on the broken sign-in was attempted)
    assert got["test_sign_in"]["outcome"] == "failed"
    assert got["test_rates"]["outcome"] == "passed"  # (independent: unaffected)
    for name, by in (("test_transfer", "tc_signin"), ("test_statement", "tc_transfer")):
        assert got[name]["outcome"] == "skipped" and got[name]["error"].startswith(f"Blocked by prerequisite {by}")
    cases = _statuses(got)
    dep.classify(cases, dep.read_plan(tmp_path))
    by = {c["id"]: c for c in cases}
    assert by["tc_signin"]["execution_status"] == "Failed"
    assert by["tc_transfer"]["execution_status"] == by["tc_statement"]["execution_status"] == "Blocked"
    assert by["tc_statement"]["blocked_by"] == "tc_signin"  # (the root cause is named, not the blocked middle step)
    assert by["tc_rates"]["execution_status"] == "Passed"
    # selective re-run of the statement re-runs the failed sign-in (and the blocked transfer) first
    nodes, added = dep.with_failed_prerequisites(["test_bank.py::test_statement"], tmp_path, list(got.values()))
    assert added == ["test_bank.py::test_sign_in", "test_bank.py::test_transfer"]
    assert nodes[-1] == "test_bank.py::test_statement"
    view = dep.run_view(tmp_path)
    assert view["available"] and not view["results_recorded"]  # (no test_cases.json yet: nothing invented)
    (tmp_path / "test_cases.json").write_text(json.dumps(cases))
    view = dep.run_view(tmp_path)
    assert {n["id"]: n["outcome"] for n in view["nodes"]} == {
        "tc_signin": "Failed", "tc_transfer": "Blocked", "tc_statement": "Blocked"}
    assert view["counts"] == {"Failed": 1, "Blocked": 2}


def test_a_run_without_prerequisites_writes_no_plan_and_shows_no_graph(tmp_path):
    assert dep.write_plan(tmp_path, [{"id": "a"}, {"id": "b"}])["edges"] == []
    assert not (tmp_path / dep.PLAN_FILE).exists() and dep.run_view(tmp_path)["available"] is False
    assert dep.with_failed_prerequisites(["x::test_a"], tmp_path, []) == (["x::test_a"], [])


# ----------------------------------------------------------------------------------------------- requirement view
@pytest.fixture
def db(tmp_path, monkeypatch):
    from tests.test_prerequisites import CART, CHECKOUT, LOGGED_IN, LOGIN
    monkeypatch.setattr(bridge, "refresh", lambda *a, **k: None)
    d = bridge.connect(tmp_path / "req.db")
    for c in (CART, LOGIN, CHECKOUT, LOGGED_IN):
        bridge._save(d, "t", dict(c), "test")
    yield d
    d.close()


def test_the_view_shows_each_cases_real_outcome_in_the_execution(db, tmp_path):
    from tests.test_prerequisites import _run
    bridge.plan_dependencies(db, "t")
    before = bridge.dependency_view(db, "t")
    assert before["execution"] is None and {n["outcome"] for n in before["nodes"]} == {"No execution yet"}
    planned = bridge.plan(db, "t", ["TC-B-1"], "requirements", {"url": "https://shop.example/"})
    ex = planned["execution"]
    assert [t["depends_on"] for t in planned["requirement_tests"] if t["tc"] == "TC-B-1"] == [["TC-A-1"]]
    bridge.collect(db, "t", ex["id"], _run(tmp_path, {"TC-A-1": "Failed", "TC-B-1": "Failed"}))
    view = bridge.dependency_view(db, "t", ex["id"])
    nodes = {n["id"]: n for n in view["nodes"]}
    assert nodes["TC-A-1"]["outcome"] == "Failed" and nodes["TC-A-1"]["level"] == 0
    assert nodes["TC-B-1"]["outcome"] == "Blocked" and nodes["TC-B-1"]["blocked_by"] == "TC-A-1"
    assert nodes["TC-B-1"]["own_status"] == "Failed" and nodes["TC-B-1"]["level"] == 1
    assert view["edges"] == [dict(view["edges"][0], case_id="TC-B-1", requires_id="TC-A-1",
                                  prerequisite_outcome="Failed")]
    assert view["counts"] == {"Failed": 1, "Blocked": 1} and view["execution"]["id"] == ex["id"]


def test_the_view_api_reads_the_workspace_and_refuses_unknown_executions(api):
    c, h = api.client, api.H
    empty = c.get("/api/requirements/dependencies/view", headers=h)
    assert empty.status_code == 200, empty.text
    assert empty.json()["nodes"] == [] and empty.json()["engine"] is None and empty.json()["execution"] is None
    assert c.get("/api/requirements/dependencies/view?execution=nope", headers=h).status_code == 404
    assert c.get("/api/requirements/dependencies/view?execution=a%20b", headers=h).status_code == 400
