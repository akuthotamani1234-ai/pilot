"""Test-case prerequisites for every strategy (P4): autonomous, requirement-based and hybrid web runs.

One DAG utility for all of them - the requirement engine's own (`atlassian/prerequisites.py`: `cycles`, `closure`,
`all_requirements_of`) - applied to the cases a run designed:

  edges        a case's explicit `depends_on` (case ids: written by the owner, the AI's design or a requirement
               case's prerequisite chain), plus ONE structural rule: a case that needs the signed-in test account
               (guest False) depends on the run's login journey, when the run designed one. Nothing about a
               particular website is assumed.
  cycles       found by DFS and never followed (reported, both cases run on their own)
  levels       topological levels: prerequisites are ordered first (the conftest sorts the items by level)
  plan file    `dependencies.json` in the run folder: case -> its test functions and its prerequisites' tests;
               the generated suite's conftest reads it: prerequisites are ordered first, and a dependant whose
               DECLARED prerequisite failed is skipped as "Blocked by prerequisite ..." (after a bounded wait for a
               prerequisite still running on another worker). The inferred login edge never skips a test: a login
               journey can fail for one broken page behind the login while the other logged-in tests still work, so
               those run and are only reclassified when they did not pass.
  classify     after the run: a case that did not pass while a prerequisite it needs failed or was blocked is
               Blocked (own status kept as `own_status`), never reported as a failure of what it tests; a dependant
               that PASSED stays Passed (each test still does its own prerequisite steps, so it is independent)
  rerun        `with_failed_prerequisites`: re-checking a case also re-runs its failed prerequisites first

Approval boundaries are unchanged: only the cases the run designed (for requirement runs: the approved ones) appear.
"""
from __future__ import annotations

import json
from pathlib import Path

from .atlassian.prerequisites import all_requirements_of, cycles
from .safety import is_link

PLAN_FILE = "dependencies.json"
NOT_PASSING = ("Failed", "Blocked")


def case_key(c: dict) -> str:
    return str(c.get("tc_id") or c.get("id") or "")


def _needs_account(c: dict) -> bool:
    return c.get("guest") is False and c.get("journey") != "login"


def edges_of(cases: list[dict]) -> list[dict]:
    """Prerequisite edges between the run's own cases (never to a case the run did not design)."""
    keys = {case_key(c) for c in cases}
    alias = {}  # (a depends_on may name the design id or the stable TC id)
    for c in cases:
        for k in (c.get("id"), c.get("tc_id"), c.get("requirement_test")):
            if k:
                alias[str(k)] = case_key(c)
    login = [case_key(c) for c in cases if c.get("journey") == "login" and case_key(c)]
    out, seen = [], set()

    def add(case: str, requires: str, origin: str, reason: str) -> None:
        if requires and case and requires != case and requires in keys and (case, requires) not in seen:
            seen.add((case, requires))
            out.append({"case_id": case, "requires_id": requires, "origin": origin, "reason": reason})

    for c in cases:
        me = case_key(c)
        for d in c.get("depends_on") or []:
            add(me, alias.get(str(d), ""), "declared", "declared by the test case")
        if login and _needs_account(c):
            add(me, login[0], "login", "uses the signed-in test account: the login journey must work first")
    return out


def levels(all_edges: list[dict], nodes: list[str]) -> dict[str, int]:
    """Topological level of each case (0 = no prerequisite); edges inside a cycle are not followed."""
    in_cycle = {n for cyc in cycles(all_edges) for n in cyc}
    req: dict[str, list[str]] = {}
    for e in all_edges:
        if not (e["case_id"] in in_cycle and e["requires_id"] in in_cycle):
            req.setdefault(e["case_id"], []).append(e["requires_id"])
    memo: dict[str, int] = {}

    def lvl(n: str, path: frozenset = frozenset()) -> int:
        if n in memo:
            return memo[n]
        if n in path:  # (defensive: never loops)
            return 0
        memo[n] = 1 + max((lvl(r, path | {n}) for r in req.get(n, [])), default=-1)
        return memo[n]

    return {n: lvl(n) for n in nodes}


def plan(cases: list[dict]) -> dict:
    """{edges, cycles, levels, requires: {case: [direct prerequisites]}, tests: {case: {files, tests}}}."""
    all_edges = edges_of(cases)
    cyc = cycles(all_edges)
    in_cycle = {n for c in cyc for n in c}
    kept = [e for e in all_edges if not (e["case_id"] in in_cycle and e["requires_id"] in in_cycle)]
    requires: dict[str, list[str]] = {}
    for e in kept:
        requires.setdefault(e["case_id"], []).append(e["requires_id"])
    gating: dict[str, list[str]] = {}  # (declared prerequisites only: these skip a dependant at run time)
    for e in kept:
        if e["origin"] == "declared":
            gating.setdefault(e["case_id"], []).append(e["requires_id"])
    nodes = [case_key(c) for c in cases if case_key(c)]
    return {"edges": all_edges, "cycles": cyc, "levels": levels(kept, nodes), "requires": requires, "gating": gating,
            "tests": {case_key(c): _where(c) for c in cases if case_key(c)}}


def _where(c: dict) -> dict:
    """The test functions that implement a case (the same lookup the results use: excel.case_hits)."""
    from .excel import _case_files, _case_names
    try:
        files, names = _case_files(c), sorted(_case_names(c))
    except (KeyError, TypeError):
        files, names = [], []
    return {"files": [str(f) for f in files], "tests": [str(t) for t in names], "title": str(c.get("title") or "")[:160]}


def write_plan(run_dir: Path, cases: list[dict]) -> dict:
    """The plan file the generated suite reads; left alone when the run folder or the file is a link."""
    from .finalization import path_unless_linked
    p = plan(cases)
    out = path_unless_linked(Path(run_dir), PLAN_FILE)
    if out is not None and p["edges"]:
        out.write_text(json.dumps(p, indent=1), encoding="utf-8")
    return p


def read_plan(run_dir: Path) -> dict:
    path = Path(run_dir) / PLAN_FILE
    if is_link(path) or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def classify(cases: list[dict], p: dict) -> list[dict]:
    """Blocked vs Failed: a case that did not pass while a prerequisite it needs failed (or was itself blocked) is
    Blocked, naming that prerequisite. Changes the cases in place; returns what was reclassified."""
    status = {case_key(c): c.get("execution_status") for c in cases}
    requires = p.get("requires") or {}
    changed = []
    for c in sorted(cases, key=lambda c: (p.get("levels") or {}).get(case_key(c), 0)):  # (chains: deepest first)
        me = case_key(c)
        if c.get("execution_status") in ("Passed", "Flaky", "Requires review"):
            continue
        failed = [r for r in all_requirements_of(me, requires) if status.get(r) in NOT_PASSING]
        if not failed:
            continue
        own = c.get("execution_status")
        c.update(own_status=own, execution_status="Blocked", blocked_by=failed[0],
                 actual_result=(f"Blocked: its prerequisite {failed[0]} did not pass ({status.get(failed[0])}) - the "
                                "state this test starts from could not be established; not a failure of what it "
                                "tests" + (f" (its own result: {own})" if own and own != "Blocked" else "")))
        status[me] = "Blocked"
        changed.append({"case": me, "blocked_by": c["blocked_by"], "own_status": own})
    return changed


def with_failed_prerequisites(nodeids: list[str], run_dir: Path, results: list[dict]) -> tuple[list[str], list[str]]:
    """Selective re-run: the chosen tests plus the tests of their prerequisites that did not pass (first)."""
    from .excel import name_matches
    p = read_plan(run_dir)
    if not p:
        return list(nodeids), []
    tests = p.get("tests") or {}
    by_node = {r.get("nodeid"): r for r in results if r.get("nodeid")}

    def cases_of(nodeid: str) -> list[str]:
        file, _, name = nodeid.rpartition("::")
        file = Path(file).name
        return [k for k, t in tests.items() if file in t.get("files", []) and name_matches(name, set(t.get("tests") or []))]

    def nodes_of(case: str) -> list[str]:
        t = tests.get(case) or {}
        return [n for n, r in by_node.items() if r.get("file") in t.get("files", [])
                and name_matches(r.get("test") or "", set(t.get("tests") or []))]

    added: list[str] = []
    for n in nodeids:
        for case in cases_of(n):
            for pre in all_requirements_of(case, p.get("requires") or {}):
                for node in nodes_of(pre):
                    if (by_node[node].get("outcome") not in ("passed",)) and node not in nodeids and node not in added:
                        added.append(node)
    return added + [n for n in nodeids if n not in added], added


def _counts(nodes: list[dict]) -> dict:
    out: dict[str, int] = {}
    for n in nodes:
        out[n["outcome"]] = out.get(n["outcome"], 0) + 1
    return out


def run_view(run_dir: Path) -> dict:
    """The engine-level dependency graph of one run, with each case's REAL outcome from its test_cases.json (written
    by the reporter after the tests ran). Nothing is inferred for display: no plan file -> no graph."""
    run_dir = Path(run_dir)
    p = read_plan(run_dir)
    if not p:
        return {"available": False, "why": "This run declared no prerequisites between its test cases."}
    path = run_dir / "test_cases.json"
    cases = []
    if not is_link(path) and path.is_file():
        try:
            cases = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cases = []
    by_key = {case_key(c): c for c in cases if isinstance(c, dict)}
    linked = {e["case_id"] for e in p.get("edges", [])} | {e["requires_id"] for e in p.get("edges", [])}
    nodes = []
    for key in sorted(linked, key=lambda k: ((p.get("levels") or {}).get(k, 0), k)):
        c = by_key.get(key) or {}
        nodes.append({"id": key, "title": c.get("title") or ((p.get("tests") or {}).get(key) or {}).get("title", ""),
                      "level": (p.get("levels") or {}).get(key, 0),
                      "outcome": c.get("execution_status") or ("Not run yet" if not cases else "Not run"),
                      "own_status": c.get("own_status") or "", "blocked_by": c.get("blocked_by") or "",
                      "reason": str(c.get("actual_result") or c.get("skip_reason") or "")[:400],
                      "evidence": [str(e) for e in (c.get("evidence") or [])][:3],
                      "requirement_test": c.get("requirement_test") or ""})
    return {"available": True, "run": run_dir.name, "edges": p.get("edges", []), "cycles": p.get("cycles", []),
            "nodes": nodes, "counts": _counts(nodes), "results_recorded": bool(cases)}
