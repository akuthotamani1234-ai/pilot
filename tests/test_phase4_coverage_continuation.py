"""Phase 4 acceptance: a passing suite is not called complete coverage, and a bounded continuation tests more.

Two tests run the WHOLE pipeline (main.py: discovery -> design -> scripts -> sandboxed execution -> failure analysis ->
coverage continuation -> report) against the local DemoShop with a small test-case budget - REAL browser execution of
a local fixture, no AI. The others drive backend/coverage.py and the graph routing with controlled run records.

  A  the suite ran, but observed functionality stayed untested: the report and coverage_gaps.json say so
  B  with budget (continuation rounds) the continuation reaches that functionality: its cases are generated into their
     own files and really executed
  C  without budget the gap stays visible
  D  protected / blocked / data-changing / AI-written cases are never taken by continuation
  E  no new candidate, or no progress: the continuation terminates
  F  a stop request ends it
  G  approved cases are never continuation work and keep their priority
  H  the coverage figures reconcile with the records
  I  a missing approved assertion is never counted as verified
  J  it runs through the existing orchestration (graph routing, script generator, executor)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend import coverage

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ A / B / C: the whole pipeline, local DemoShop

def _main(tmp_path, **env_extra):
    from tests.demo_app import PASSWORD, USER, DemoApp
    app = DemoApp().start()
    env = os.environ.copy()
    env.update({"LLM_PROVIDER": "none", "HEADLESS": "true", "SLOW_MO_MS": "0", "TEST_WORKERS": "2",
                "RUNS_DIR": str(tmp_path / "runs"), "BASELINE_DIR": str(tmp_path / "baseline"),
                "WORKSPACE_DIR": str(tmp_path / "ws"), "TEST_USERNAME": USER, "TEST_PASSWORD": PASSWORD,
                "AUTO_REGISTER": "false", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "MAX_TEST_CASES": "12",
                **env_extra})
    try:
        r = subprocess.run([sys.executable, "main.py", app.url, "--no-open", "--max-pages", "25"], check=False,
                           cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=1200)
    finally:
        app.stop()
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
    run = sorted((tmp_path / "runs").iterdir(), key=lambda p: p.name)[-1]
    return run, r.stdout


@pytest.mark.slow
def test_a_c_without_continuation_the_gap_stays_visible(tmp_path):
    run, _out = _main(tmp_path)
    gaps = json.loads((run / coverage.GAPS_FILE).read_text(encoding="utf-8"))
    assert gaps["gap_counts"].get("optional_case_not_run", 0) > 0  # (designed, left out by the budget: said)
    assert not list((run / "generated_tests").glob("test_c1_*.py")) and gaps["continuation"]["rounds"] == 0
    report = (run / "report.html").read_text(encoding="utf-8")
    assert "Coverage gaps - what this run did not cover" in report
    assert "Designed cases left out by the case budget" in report


@pytest.mark.slow
def test_b_j_with_budget_continuation_reaches_and_executes_the_untested_functionality(tmp_path):
    run, out = _main(tmp_path, QPILOT_CONTINUATION_ROUNDS="1", QPILOT_CONTINUATION_CASES="5")
    assert "continuation round 1" in out
    files = list((run / "generated_tests").glob("test_c1_*.py"))
    assert files  # (its own files: the earlier scripts were not rewritten)
    cases = json.loads((run / "test_cases.json").read_text(encoding="utf-8"))
    added = [c for c in cases if c.get("continuation_round") == 1]
    assert 0 < len(added) <= 5 and all(any(f.startswith("test_c1_") for f in c["files"]) for c in added)
    results = json.loads((run / "results.json").read_text(encoding="utf-8"))
    ran = {(r["file"], r["test"]) for r in results if r.get("outcome") in ("passed", "failed")}
    assert any((f, t) in ran for c in added for f in c["files"] for t in c["tests"])  # (really executed)
    gaps = json.loads((run / coverage.GAPS_FILE).read_text(encoding="utf-8"))
    assert gaps["continuation"]["rounds"] == 1
    assert gaps["continuation"]["stop_reason"]  # (round limit reached, or nothing left: said)
    assert len({(r["file"], r["test"]) for r in results}) == len(results)  # (no duplicate results)


# ------------------------------------------------------------------ D-I: the model and the continuation decisions

def _state(tmp_path, **kw):
    case = lambda i, **x: {"id": f"c{i}", "tc_id": f"TC-{i}", "kind": "check", "title": f"check {i}",  # noqa: E731
                           "page": f"p{i}", "pages": [f"p{i}"], "files": ["test_checks.py"],
                           "tests": [f"test_c{i}"], **x}
    base = {"run_dir": str(tmp_path), "target_type": "web", "test_cases": [case(1), case(2)],
            "results": [{"file": "test_checks.py", "test": "test_c1", "outcome": "passed"},
                        {"file": "test_checks.py", "test": "test_c2", "outcome": "failed"}],
            "deferred_optional": [case(3), case(4, page="p1", pages=["p1"]),
                                  case(5, blocked=True), case(6, ai=True, kind="flow"),
                                  case(7, kind="crud"), case(8, kind="form", spec={"mode": "send"}),
                                  case(9, kind="form", spec={"mode": "guard"}),
                                  case(10, requirement_test="TC-REQ-1")], "log": []}
    base.update(kw)
    return base


def test_d_g_only_safe_rule_based_optional_cases_are_continuation_work(tmp_path):
    picked = [c["id"] for c in coverage.candidates(_state(tmp_path))]
    assert picked == ["c3", "c9", "c4"]  # (untested pages first: p3, p9 before p1 which a test already covered)
    assert not {"c5", "c6", "c7", "c8", "c10"} & set(picked)  # (blocked, AI, data-changing, sent form, approved)


def test_e_no_candidate_left_terminates(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_CONTINUATION_ROUNDS", "3")
    out = coverage.coverage_continuation_agent(_state(tmp_path, deferred_optional=[]))
    assert out["continuation_added"] == [] and "no optional case left" in out["continuation_stop"]
    from backend.graph import after_continuation
    assert after_continuation(out) == "report"


def test_e_no_progress_terminates(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_CONTINUATION_ROUNDS", "3")
    st = _state(tmp_path)
    first = coverage.coverage_continuation_agent(st)
    assert first["continuation_added"] and first["continuation_round"] == 1
    st.update(first)  # (its cases were added, but nothing of them executed - e.g. no script could be written)
    second = coverage.coverage_continuation_agent(st)
    assert second["continuation_added"] == [] and "no progress" in second["continuation_stop"]


def test_e_the_round_limit_terminates(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_CONTINUATION_ROUNDS", "1")
    st = _state(tmp_path, continuation_round=1, continuation_log=[])
    out = coverage.coverage_continuation_agent(st)
    assert "round limit" in out["continuation_stop"]
    assert not coverage.due({**st, **out})


def test_f_a_stop_request_ends_continuation(tmp_path, monkeypatch):
    from backend import runctl
    monkeypatch.setenv("QPILOT_CONTINUATION_ROUNDS", "3")
    monkeypatch.setattr(runctl, "stopping", lambda: True)
    out = coverage.coverage_continuation_agent(_state(tmp_path))
    assert out["continuation_added"] == [] and out["continuation_stop"] == "a stop was requested"


def test_h_i_figures_reconcile_and_a_missing_assertion_is_not_verified(tmp_path):
    st = _state(tmp_path)
    st["test_cases"].append({"id": "r1", "tc_id": "TC-R-1", "requirement_test": "TC-R-1", "files": ["test_flows_ai.py"],
                             "tests": ["test_ai_flow_1"], "requirement_coverage": {
                                 "status": "partial", "conditions": [
                                     {"expectation": "the total is $9", "assertions": []}]}})
    st["results"].append({"file": "test_flows_ai.py", "test": "test_ai_flow_1", "outcome": "passed"})
    m = coverage.write(st)
    assert m["cases"]["designed"] == 3 and m["cases"]["executed"] == 3 and m["cases"]["passed"] == 2
    assert m["cases"]["optional_left_out"] == len(st["deferred_optional"])
    assert m["requirements"] == {"approved_cases": 1, "assertions_verified": 0, "assertions_partial": 1,
                                 "assertions_unverified": 0,
                                 "denominator": "the approved requirement cases selected for this run"}
    assert m["gap_counts"]["approved_expectation_not_asserted"] == 1
    assert sum(m["gap_counts"].values()) == len(m["gaps"])
    assert json.loads((tmp_path / coverage.GAPS_FILE).read_text()) == json.loads(json.dumps(m, default=str))


def test_j_the_graph_routes_through_continuation_only_when_enabled(monkeypatch):
    from backend.graph import _after_tests, build_graph
    assert _after_tests({"target_type": "web"}) == "report"  # (off by default: existing runs unchanged)
    monkeypatch.setenv("QPILOT_CONTINUATION_ROUNDS", "2")
    assert _after_tests({"target_type": "web"}) == "coverage_continuation"
    assert _after_tests({"target_type": "web", "contract_only": True}) == "report"
    nodes = set(build_graph().get_graph().nodes)
    assert "coverage_continuation" in nodes and "script_generator" in nodes  # (one graph, no second engine)


def test_j_continuation_scripts_never_rewrite_existing_files(tmp_path):
    from backend.agents import script_generator as sg
    out = tmp_path / "generated_tests"
    out.mkdir()
    (out / "test_flows_ai.py").write_text("# the AI's code, healed\n")
    page = {"slug": "home", "url": "http://shop.test/", "title": "Shop", "auth": False, "inputs": [], "buttons": [],
            "links": [], "forms": [], "headings": ["Shop"]}
    state = {"run_dir": str(tmp_path), "app_map": [page], "continuation_round": 1, "continuation_added": ["TC-9"],
             "test_cases": [{"id": "site_x", "tc_id": "TC-9", "kind": "small", "files": [], "tests": []}],
             "scripts": [str(out / "test_flows_ai.py")], "log": [], "url": "http://shop.test/", "site_key": "shop"}
    res = sg.script_generator_agent(state)
    assert (out / "test_flows_ai.py").read_text() == "# the AI's code, healed\n"
    assert res["continuation_added"] == [] and str(out / "test_flows_ai.py") in res["scripts"]
    assert all(Path(p).name == "test_flows_ai.py" or Path(p).name.startswith("test_c1_") for p in res["scripts"])


def test_parametrized_and_pattern_tests_count_as_their_case_executed(tmp_path):
    """A case's tests may run as pytest parameters (test_link[...]) or be named by a prefix (test_data_*): their
    results belong to the case (matched as the report matches them), so it counts as executed - and as passed only
    when every one of them passed."""
    st = {"run_dir": str(tmp_path), "crawl": {}, "test_cases": [
        {"id": "links", "files": ["test_all_links.py"], "tests": ["test_link", "test_section_link"]},
        {"id": "inputs", "files": ["test_inputs.py"], "tests": ["test_data_*"]},
        {"id": "no_files", "files": [], "tests": ["test_data_*"]},
        {"id": "pages", "files": ["test_site.py"], "tests": ["test_page_loads"]},
        {"id": "blocked", "files": [], "tests": []},
        {"id": "other_file", "files": ["test_other.py"], "tests": ["test_link"]}],
        "results": [
            {"file": "test_all_links.py", "test": "test_link[home_1a2b]", "outcome": "passed"},
            {"file": "test_all_links.py", "test": "test_link[about_3c4d]", "outcome": "passed"},
            {"file": "test_inputs.py", "test": "test_data_email[x]", "outcome": "passed"},
            {"file": "test_inputs.py", "test": "test_data_name", "outcome": "failed"},
            {"file": "test_site.py", "test": "test_page_loads[home]", "outcome": "passed"},
            {"file": "test_site.py", "test": "test_page_loads_slowly", "outcome": "failed"}]}
    m = coverage.model(st)
    assert m["cases"]["executed"] == 3  # links, inputs, pages - not blocked, not no_files, not another file's test_link
    assert m["cases"]["passed"] == 2  # inputs had a failed result; test_page_loads_slowly is not test_page_loads
