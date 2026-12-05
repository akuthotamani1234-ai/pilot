"""P1 dependency-aware parallel agent stages (backend/stages.py, graph.py; QPILOT_STAGE_PARALLEL=1).

  shape       flag off: today's sequential graph exactly; flag on: visual_check leaves the main path, and
              change_detection -> test_design stay in order (test_design reads `changes`)
  merge       the log reducer keeps every entry once, in a fixed place
  overlap     the background stage runs while the main stages do; its result is joined before the report
  isolation   a crash or a time-out of the stage is recorded; the run goes on
  resume      a resumed run without the thread runs the stage at the join; a run that never fanned out is unchanged
  browsers    the executor uses one browser fewer while the stage runs
  equivalence the same fixture run sequentially and in parallel gives the same cases, outcomes, checks and safety
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urlsplit

import pytest

from backend import stages


@pytest.fixture(autouse=True)
def _clean_slots():
    stages._RUNS.clear()
    yield
    stages._RUNS.clear()


def _edges(graph) -> set[tuple[str, str]]:
    return {(e.source, e.target) for e in graph.get_graph().edges}


def test_flag_off_keeps_the_sequential_graph(monkeypatch):
    from backend.graph import build_graph
    monkeypatch.delenv(stages.ENV, raising=False)
    edges = _edges(build_graph())
    assert {("change_detection", "visual_check"), ("visual_check", "test_design")} <= edges


def test_flag_on_takes_visual_off_the_path_but_never_runs_test_design_beside_change_detection(monkeypatch):
    from backend.graph import build_graph
    monkeypatch.setenv(stages.ENV, "1")
    g = build_graph()
    edges = _edges(g)
    assert ("change_detection", "test_design") in edges
    assert "visual_check" not in g.get_graph().nodes
    assert not any(t == "test_design" and s != "change_detection" and s != "setup" for s, t in edges)


def test_merge_log_keeps_each_entry_once():
    base = ["setup", "discovery"]
    assert stages.merge_log(base, base + ["change"]) == base + ["change"]  # (the normal cumulative return)
    a = stages.merge_log(base, base + ["visual"])
    assert stages.merge_log(a, base + ["change"]) == base + ["visual", "change"]  # (a parallel branch: once each)
    assert stages.merge_log(base, ["other"]) == base + ["other"]  # (nothing dropped)
    assert stages.merge_log(None, None) == []


def _state(tmp_path, **kw):
    return {"run_dir": str(tmp_path), "log": ["setup", "discovery"], "changes": {"first_run": True}, **kw}


def test_the_stage_overlaps_the_main_stages_and_is_joined_before_the_report(tmp_path):
    seen = {}

    def visual(state):
        seen["log_in"] = list(state["log"])
        seen["pages"] = state["app_map"]
        time.sleep(0.6)
        return {"visual": {"same": 1}, "log": state["log"] + ["Visual check: 1 page compared."]}
    state = _state(tmp_path, app_map=[{"url": "/a"}])
    t0 = time.monotonic()
    stages.start("visual_check", visual, state)
    assert stages.running(str(tmp_path)) == 1
    state["app_map"].append({"url": "/changed-later"})  # (a later stage cannot change what the stage reads)
    time.sleep(0.3)  # (main stages working meanwhile)
    state["log"] = state["log"] + ["change detection", "test design"]
    merged = stages.join("visual_check", visual, state)
    assert time.monotonic() - t0 < 1.2  # (overlapped: not 0.6 + 0.3 one after the other, plus the join)
    assert seen == {"log_in": [], "pages": [{"url": "/a"}]}
    assert merged["visual"] == {"same": 1}
    assert merged["log"] == ["setup", "discovery", "change detection", "test design", "Visual check: 1 page compared."]
    assert merged["stage_overlap_s"]["visual_check"] >= 0.5 and stages.running(str(tmp_path)) == 0


def test_a_crash_of_the_stage_is_recorded_and_the_run_goes_on(tmp_path):
    def broken(state):
        raise RuntimeError("browser gone")
    stages.start("visual_check", broken, _state(tmp_path))
    merged = stages.join("visual_check", broken, _state(tmp_path))
    assert merged["stage_errors"] == {"visual_check": "RuntimeError: browser gone"}
    assert "failed in the background" in merged["log"][-1] and "visual" not in merged


def test_a_stage_over_its_time_limit_is_not_waited_for(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_STAGE_JOIN_TIMEOUT_S", "1")
    stages.start("visual_check", lambda s: time.sleep(4) or {"visual": {}}, _state(tmp_path))
    t0 = time.monotonic()
    merged = stages.join("visual_check", None, _state(tmp_path))
    assert time.monotonic() - t0 < 2.5
    assert merged["stage_errors"] == {"visual_check": "timed out"} and "not waited for" in merged["log"][-1]


def test_a_resumed_run_runs_the_stage_at_the_join_and_an_early_end_skips_it(tmp_path):
    calls = []

    def visual(state):
        calls.append(1)
        return {"visual": {"new": 2}, "log": state["log"] + ["Visual check: 2 new."]}
    resumed = stages.join("visual_check", visual, _state(tmp_path))  # (no thread survived the restart)
    assert resumed["visual"] == {"new": 2} and resumed["log"][-1] == "Visual check: 2 new." and calls == [1]
    never = stages.join("visual_check", visual, {"run_dir": str(tmp_path), "log": []})  # (no testable page)
    assert "visual" not in never and calls == [1]
    again = stages.join("visual_check", visual, dict(resumed))
    assert again == resumed and calls == [1]


def test_the_executor_counts_the_stages_browser(tmp_path, monkeypatch):
    from backend.agents import executor
    monkeypatch.setattr(executor.settings, "test_workers", 3)
    monkeypatch.setattr(executor.settings, "headless", True)
    monkeypatch.setenv(stages.ENV, "1")
    assert executor._workers(10, True, str(tmp_path)) == 3
    stages.start("visual_check", lambda s: time.sleep(1) or {}, _state(tmp_path))
    assert executor._workers(10, True, str(tmp_path)) == 2
    stages.join("visual_check", None, _state(tmp_path))
    assert executor._workers(10, True, str(tmp_path)) == 3


def test_execution_waits_for_a_short_stage_instead_of_losing_a_browser_for_the_whole_suite(tmp_path):
    stages.start("visual_check", lambda s: time.sleep(0.5) or {"visual": {}}, _state(tmp_path))
    waited = stages.wait_all(str(tmp_path))
    assert 0.3 <= waited < 2 and stages.running(str(tmp_path)) == 0
    stages.start("visual_check", lambda s: time.sleep(3) or {"visual": {}}, _state(tmp_path / "x"))
    assert stages.wait_all(str(tmp_path / "x"), timeout_s=0.2) < 1 and stages.running(str(tmp_path / "x")) == 1


def _summary(run, port):
    cases = json.loads((run / "test_cases.json").read_text())
    results = json.loads((run / "results.json").read_text())

    def name(test):  # (a link test's id holds the fixture's random port and a hash of it: the same link either way)
        return re.sub(r"_[0-9a-f]{6}\]$", "]", test.replace(f"_{port}", "_PORT")) if f"_{port}" in test else test
    return ({c["tc_id"]: c["execution_status"] for c in cases},
            {(r["file"], name(r["test"])): (r["outcome"], r.get("checks")) for r in results},
            sorted(c["tc_id"] for c in cases if c["execution_status"] == "Blocked"),
            json.loads((run / "visual.json").read_text())["counts"])


@pytest.mark.slow
def test_sequential_and_parallel_runs_of_the_same_fixture_agree(tmp_path):
    from tests.accuracy_benchmark import run_agent
    from tests.bank_site import EMAIL, PASSWORD, BankSite
    got, timings, workers = {}, {}, {}
    for mode in ("0", "1"):
        with BankSite() as site:
            run, out = run_agent(site, tmp_path / f"m{mode}", {stages.ENV: mode, "SWARM_SAMPLE": "0"},
                                 account=(EMAIL, PASSWORD))
        got[mode] = _summary(run, urlsplit(site.url).port)
        timings[mode] = [json.loads(ln) for ln in (run / "phase_timings.jsonl").read_text().splitlines()]
        agents = json.loads((run / "agents.json").read_text())["agents"]
        assert {a["stage"]: a["status"] for a in agents}["visual_check"] == "completed"
        workers[mode] = len(list(run.glob("results.gw*.jsonl"))) or 1
    assert got["0"] == got["1"]  # same cases, same outcomes and checks per test, same blocked (safety) set, same looks
    assert [t["phase"] for t in timings["1"]].count("visual_check") == 1
    assert workers["0"] == workers["1"]  # (execution never ran with a browser fewer because of the background stage)
