"""Coverage-driven testing: what a run covered, what it did not (the gaps), and a BOUNDED continuation that tests more.

A passing suite is not proof that the application was tested. This module puts the run's own records side by side,
each metric with its explicit denominator, and lists the gaps it can show from evidence:

  pages / features     registry.counts (discovered -> inspected -> test generated -> tested -> verified) and the
                       pages discovery did not reach (crawl limits)
  evidence analysis    the evidence ledger (backend/evidence.py): page states / screens / operations analysed, pending,
                       skipped, blocked
  test cases           designed, left out by the case budget (optional ones), deferred (approved ones over the budget),
                       executed, passed
  requirements         approved cases and their approved assertions: verified (complete coverage) / partial / unverified
  gaps                 observed functionality with no test, optional cases not run, approved cases deferred,
                       approved expected results without a proving assertion, evidence not analysed, routes not
                       reached, blocked (protected) functionality - each with its reason. Nothing is invented: a gap is
                       only what the run's records show; an unknown scope is said, never counted as covered.

Continuation (graph node coverage_continuation, OFF unless QPILOT_CONTINUATION_ROUNDS > 0): after the tests ran and
failures were analysed, a round takes the optional cases the case budget left out - built-in, rule-based ones only
(no AI code, nothing protected or blocked), those about functionality no test covers first - up to
QPILOT_CONTINUATION_CASES, and sends them through the SAME script generator (into their own files) and executor
(which runs only tests without a result). It stops on: the round limit, no candidate left, no progress (the previous
round executed nothing), a stop request, or the time budget (QPILOT_CONTINUATION_TIME_S). Every stop is recorded.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .safety import is_link

GAPS_FILE = "coverage_gaps.json"


def _results(state) -> list[dict]:
    return [r for r in state.get("results") or [] if isinstance(r, dict)]


def _executed_files_tests(state) -> set[tuple[str, str]]:
    return {(r.get("file"), r.get("test")) for r in _results(state) if r.get("outcome") in ("passed", "failed")}


def _case_results(case: dict, pairs) -> list[tuple[str, str]]:
    """The (file, test) results of a case, matched as the report and the Jira bridge match them (excel.name_matches):
    the same name, the same function with pytest parameters (test_link[...]), or a name ending in * (test_data_*)."""
    from .excel import name_matches
    files, names = set(case.get("files") or []), set(case.get("tests") or [])
    return [(f, t) for f, t in pairs if f in files and name_matches(str(t or ""), names)]


def _case_ran(case: dict, ran: set) -> bool:
    return bool(_case_results(case, ran))


def model(state: dict) -> dict:
    """The coverage of this run with explicit denominators, and its gaps. Read-only: the run's own records."""
    from . import registry
    run_dir = Path(state.get("run_dir") or ".")
    reg = registry.load(run_dir) if state.get("run_dir") else None
    crawl = state.get("crawl") or {}
    cases = [c for c in state.get("test_cases") or [] if isinstance(c, dict)]
    ran = _executed_files_tests(state)
    executed = [c for c in cases if _case_ran(c, ran)]
    passed = {(r.get("file"), r.get("test")) for r in _results(state) if r.get("outcome") == "passed"}
    approved = [c for c in cases if c.get("requirement_test")]
    gaps = []

    out = {"scope": {"known": not (crawl.get("limit_reached") or crawl.get("time_limit_reached")
                                   or int(crawl.get("not_visited_count") or 0)),
                     "note": "Coverage is of what discovery reached. Pages it did not reach are listed as gaps, never "
                             "counted as covered; a fully passing suite does not mean the application was fully tested."}}
    if reg:
        counts = registry.counts(reg, crawl)
        out["pages"], out["features"] = counts["pages"], counts["features"]
        out["denominator"] = counts["denominator"]
        for f in reg["features"].values():
            if f.get("status") == "blocked":
                gaps.append({"type": "blocked_functionality", "target": f.get("name"), "where": f.get("page") or "",
                             "reason": (f.get("why") or "protected: it could pay, delete or change data")[:200]})
            elif not f.get("tests") and f.get("level") in ("control", "feature"):
                gaps.append({"type": f"untested_{f['level']}", "target": f.get("name"), "where": f.get("page") or "",
                             "reason": (f.get("why") or "observed, but no test case covers it")[:200]})
    if int(crawl.get("not_visited_count") or 0):
        gaps.append({"type": "route_not_visited", "target": f"{crawl['not_visited_count']} page(s)", "where": "",
                     "reason": "discovery stopped before reaching them (page / time limit)"})
    out["cases"] = {"designed": len(cases), "executed": len(executed),
                    "passed": sum(1 for c in executed if set(_case_results(c, ran)) <= passed),
                    "optional_left_out": len(state.get("deferred_optional") or []),
                    "denominator": "the test cases this run designed (executed = a test of the case gave a result)"}
    for c in state.get("deferred_optional") or []:
        gaps.append({"type": "optional_case_not_run", "target": c.get("title") or c.get("id"),
                     "where": c.get("page") or "", "reason": "left out by the test-case budget (MAX_TEST_CASES)"})
    from .requirement_tests import read_deferred
    for tc, why in (read_deferred(run_dir) if state.get("run_dir") else {}).items():
        gaps.append({"type": "approved_case_deferred", "target": tc, "where": "", "reason": why[:200]})
    verified = partial = unverified = 0
    for c in approved:
        cov = c.get("requirement_coverage") or {}
        if cov.get("status") == "complete":
            verified += 1
        elif cov.get("status") == "partial":
            partial += 1
            for row in cov.get("conditions") or []:
                if not row.get("assertions"):
                    gaps.append({"type": "approved_expectation_not_asserted", "target": c["requirement_test"],
                                 "where": row.get("expectation", "")[:200],
                                 "reason": row.get("missing") or "no executed assertion proves it"})
        else:
            unverified += 1
    out["requirements"] = {"approved_cases": len(approved), "assertions_verified": verified,
                           "assertions_partial": partial, "assertions_unverified": unverified,
                           "denominator": "the approved requirement cases selected for this run"}
    ledger_path = run_dir / "evidence_ledger.json"
    if state.get("run_dir") and ledger_path.is_file() and not is_link(ledger_path):
        try:
            scopes = json.loads(ledger_path.read_text(encoding="utf-8")).get("scopes", {})
        except (OSError, ValueError):
            scopes = {}
        out["evidence"] = {}
        for name, s in scopes.items():
            st = [v.get("status") for v in (s.get("items") or {}).values()]
            out["evidence"][name] = {k: st.count(k) for k in ("analysed", "pending", "skipped", "blocked")} | {
                "total": len(st), "stop_reason": s.get("stop_reason", "")}
            if st.count("pending"):
                gaps.append({"type": "evidence_not_analysed", "target": f"{st.count('pending')} item(s)",
                             "where": name, "reason": s.get("stop_reason") or "not yet analysed (later runs continue)"})
    rounds = int(state.get("continuation_round") or 0)
    out["continuation"] = {"rounds": rounds, "log": state.get("continuation_log") or [],
                           "stop_reason": state.get("continuation_stop") or (
                               f"the round limit ({rounds_allowed()}) was reached" if rounds and rounds >= rounds_allowed()
                               else "")}
    out["gaps"] = gaps
    out["gap_counts"] = {}
    for g in gaps:
        out["gap_counts"][g["type"]] = out["gap_counts"].get(g["type"], 0) + 1
    return out


def write(state: dict) -> dict:
    m = model(state)
    if state.get("run_dir"):
        path = Path(state["run_dir"]) / GAPS_FILE
        if not is_link(path) and not is_link(path.parent):
            path.write_text(json.dumps(m, indent=1, default=str), encoding="utf-8")
    return m


# ---------------------------------------------------------------- bounded continuation

def rounds_allowed() -> int:
    return max(0, int(os.environ.get("QPILOT_CONTINUATION_ROUNDS") or 0))


def due(state: dict) -> bool:
    """A continuation round may be considered (the node itself decides whether one really runs)."""
    return (rounds_allowed() > 0 and not state.get("contract_only") and state.get("target_type", "web") == "web"
            and int(state.get("continuation_round") or 0) < rounds_allowed() and not state.get("continuation_stop"))


def candidates(state: dict) -> list[dict]:
    """Optional cases left out by the budget that may run now: built-in, rule-based, nothing protected / blocked /
    AI-written. Functionality no executed test covers first (pages no executed case touched), then discovery order."""
    tested_pages = set()
    ran = _executed_files_tests(state)
    for c in state.get("test_cases") or []:
        if _case_ran(c, ran):
            tested_pages.update(c.get("pages") or [s.strip() for s in str(c.get("page", "")).split(",") if s.strip()])
    out = []
    for n, c in enumerate(state.get("deferred_optional") or []):
        if c.get("ai") or c.get("my_test") or c.get("requirement_test") or c.get("blocked") or c.get("unsupported"):
            continue
        if c.get("kind") in ("blocked", "unsupported", "mine", "crud", "cleanup", "role"):
            continue  # (protected / data-changing / needs other accounts: never taken on by continuation)
        if c.get("kind") == "form" and (c.get("spec") or {}).get("mode") != "guard":
            continue  # (a form that is really sent changes data: only the write-guarded ones, which send nothing)
        pages = c.get("pages") or [s.strip() for s in str(c.get("page", "")).split(",") if s.strip()]
        out.append((0 if not set(pages) & tested_pages else 1, n, c))
    return [c for _r, _n, c in sorted(out, key=lambda x: (x[0], x[1]))]


def coverage_continuation_agent(state: dict) -> dict:
    """One bounded round: pick the next cases, finalize them, hand them to the script generator. Or stop, saying why."""
    from . import runctl
    log = list(state.get("continuation_log") or [])
    rnd = int(state.get("continuation_round") or 0)
    started = state.get("continuation_started") or time.time()
    budget_s = float(os.environ.get("QPILOT_CONTINUATION_TIME_S") or 1200)

    def stop(reason):
        print(f"  [coverage] continuation stopped: {reason}", flush=True)
        write({**state, "continuation_stop": reason})
        return {"continuation_added": [], "continuation_stop": reason, "continuation_log": log,
                "log": state.get("log", []) + [f"Coverage continuation stopped: {reason}."]}

    if rnd and log:
        last = log[-1]
        ran = _executed_files_tests(state)
        executed = sum(1 for c in state.get("test_cases") or []
                       if c.get("continuation_round") == rnd and _case_ran(c, ran))
        last["executed"] = executed
        if not executed:
            return stop("no progress: the previous round executed none of its cases")
    if rnd >= rounds_allowed():
        return stop(f"the round limit ({rounds_allowed()}) was reached")
    if runctl.stopping():
        return stop("a stop was requested")
    if time.time() - started > budget_s:
        return stop(f"the continuation time budget ({int(budget_s)} s) ended")
    pool = candidates(state)
    if not pool:
        return stop("no optional case left that continuation may run (nothing protected or AI-written is taken)")
    take = pool[:max(1, int(os.environ.get("QPILOT_CONTINUATION_CASES") or 25))]
    from .agents.test_design import finalize_cases
    existing = {c.get("tc_id") for c in state.get("test_cases") or []}
    fresh = finalize_cases([dict(c, continuation_round=rnd + 1) for c in take], state)
    for c in fresh:
        while c["tc_id"] in existing:
            c["tc_id"] += "c"
        existing.add(c["tc_id"])
    picked = {id(c) for c in take}
    left = [c for c in state.get("deferred_optional") or [] if id(c) not in picked]
    log.append({"round": rnd + 1, "added": len(fresh), "cases": [c["tc_id"] for c in fresh],
                "candidates_left": len(pool) - len(take)})
    print(f"  [coverage] continuation round {rnd + 1}: {len(fresh)} more case(s) for untested functionality "
          f"({len(pool) - len(take)} still waiting)", flush=True)
    return {"test_cases": list(state.get("test_cases") or []) + fresh, "deferred_optional": left,
            "continuation_round": rnd + 1, "continuation_added": [c["tc_id"] for c in fresh],
            "continuation_log": log, "continuation_started": started,
            "log": state.get("log", []) + [f"Coverage continuation round {rnd + 1}: {len(fresh)} more test case(s)."]}
