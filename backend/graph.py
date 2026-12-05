"""The Orchestrator ("Quality Manager"): connects all agents with LangGraph.

  setup ─▶ discovery ─▶ change_detection ─▶ visual_check ─▶ test_design ─▶ script_generator ─▶ execution
    │          │                                                                    │              ▲    │
    │          │                                                                    │              │    ▼
    │          │                                                                    │      self_healing ◀─ failure_analysis
    │          │                                                                    │      (broken scripts,     │
    │          │                                                                    │       max N rounds)       │
    └──────────┴──── (setup failed / site down / no scripts) ───────────────────────┴──────────────────────▶ report
                                                                                                              │
                                                                     save_baseline ─▶ integrations ─▶ END
(visual_check: optional, VISUAL_CHECK; integrations: Slack / Jira, only when set in .env)
"""
import os
import time
from pathlib import Path

from langgraph.graph import END, START, StateGraph

from . import stages
from .agents.change_detection import change_detection_agent, save_baseline_agent
from .agents.discovery import discovery_agent
from .agents.executor import execution_agent
from .agents.failure_analysis import failure_analysis_agent, healable
from .agents.reporter import reporter_agent
from .agents.script_generator import script_generator_agent
from .agents.self_healing import self_healing_agent
from .agents.setup_agent import setup_agent
from .agents.test_design import test_design_agent
from .concurrent_contract import discover_with_contract
from .config import settings
from .coverage import coverage_continuation_agent
from .integrations import integrations_agent
from .page_status import page_testable
from .review import review_gate_agent
from .state import QAState
from .visual import visual_check_agent

# ---------------------------------------------------------------- routing decisions

def after_setup(state: QAState) -> str:
    if state.get("setup_error"):
        return "report"
    return "test_design" if state.get("contract_only") else "discovery"


def after_discovery(state: QAState) -> str:
    ok = [p for p in state.get("app_map", []) if page_testable(p)]
    return "change_detection" if ok else "failure_analysis"


def after_scripts(state: QAState) -> str:
    has_cases = state.get("scripts") or state.get("contract_only") or state.get("discovery_contract")
    return "execution" if has_cases else "failure_analysis"


def after_test_design(state: QAState) -> str:
    return "script_generator" if state.get("contract_only") else "review_gate"


def after_analysis(state: QAState) -> str:
    """Broken SCRIPTS (not website bugs) and rounds left? -> try to heal them."""
    if state.get("contract_only"):
        return "report"
    from .agents.self_healing import EVIDENCE_TRIES, evidence_targets
    from .llm import llm_enabled
    rnd = state.get("heal_round", 0)
    # the owner's / Jira tests rewritten from the real page: one more page each round, at most EVIDENCE_TRIES rounds
    evidence = rnd < EVIDENCE_TRIES and llm_enabled() and bool(evidence_targets(state))
    if rnd >= settings.max_heal_rounds and not evidence:
        return _after_tests(state)
    skip = set(state.get("unhealable", []))
    broken = rnd < settings.max_heal_rounds and any(
        healable(f) and f.get("nodeid") not in skip for f in state.get("failures", []))
    return "self_healing" if broken or evidence else _after_tests(state)


def after_healing(state: QAState) -> str:
    return "execution" if state.get("rerun_only") else _after_tests(state)


def _after_tests(state: QAState) -> str:
    """The tests ran and were analysed: a bounded coverage-continuation round may test more (backend/coverage.py,
    off unless QPILOT_CONTINUATION_ROUNDS > 0), else the report."""
    from .coverage import due
    return "coverage_continuation" if due(state) else "report"


def after_continuation(state: QAState) -> str:
    """A round added cases -> they go through the same script generator and executor; otherwise the report."""
    return "script_generator" if state.get("continuation_added") else "report"


def after_report(state: QAState) -> str:
    """A contract-only run reports its approved flows without changing site baselines or integrations."""
    return END if state.get("contract_only") else "save_baseline"


# ---------------------------------------------------------------- live progress (for the web UI)

CURRENT = {"stage": ""}  # the agent running right now (main.py names it when a run crashes or is stopped)


def _traced(name, agent, stages=(), background=False):
    """Remember the running agent, and print '::stage::<name>::start/done' around it when QA_EVENTS=1 (the web UI
    reads these). Every agent of the run is registered in runs/<run>/agents.json with its real state. A background
    stage (P1) does not take over CURRENT: that names the main stage."""
    events = os.environ.get("QA_EVENTS") == "1"

    def run(state: QAState) -> QAState:
        if not background:
            CURRENT["stage"] = name
        if events:
            print(f"::stage::{name}::start", flush=True)
        from . import agent_registry
        from .scheduling import record_phase
        run_dir = state.get("run_dir")
        if run_dir:
            try:
                if not agent_registry.snapshot(run_dir).get("agents"):
                    agent_registry.register(run_dir, list(stages) or [name])
                agent_registry.update(run_dir, name, "running")
            except OSError:
                pass
        started, status, out = time.monotonic(), "interrupted", None
        try:
            out = agent(state)
            status = "completed"
        finally:
            if run_dir:
                record_phase(Path(run_dir), name, started, status)
                try:
                    agent_registry.update(run_dir, name, "completed" if status == "completed" else "failed",
                                          agent_registry.detail_for(name, out) if out is not None else "stopped")
                except OSError:
                    pass
        if events:
            print(f"::stage::{name}::done", flush=True)
        return out
    return run


# ---------------------------------------------------------------- P1: parallel stages (stages.py)

def _fan_out(agent, background):
    """Start the background stage on discovery's result, then run this (main) stage."""
    def run(state: QAState) -> QAState:
        stages.start("visual_check", background, state)
        return agent(state)
    return run


def _joined(agent):
    """Join the background stage (merge rules in stages.join), then run this stage on the merged state."""
    def run(state: QAState) -> QAState:
        merged = stages.join("visual_check", _traced("visual_check", visual_check_agent), state)
        out = agent(merged) or {}
        extra = {k: merged[k] for k in ("visual", "stage_errors", "stage_overlap_s") if k in merged}
        return {**extra, **out, "log": stages.merge_log(merged.get("log"), out.get("log"))}
    return run


# ---------------------------------------------------------------- graph

def build_graph(checkpointer=None, target_type="web", discovery_only=False):
    """checkpointer: saves the state after every agent (runs/<run>/checkpoint.sqlite), so `main.py --resume` can go on
    after the last finished stage."""
    if target_type == "mobile":
        from .android_graph import build_android_graph
        return build_android_graph(checkpointer=checkpointer)
    if target_type != "web":
        raise ValueError("Unsupported QA target type")
    g = StateGraph(QAState)
    if discovery_only:
        from .discovery_report import discovery_report
        order = ("setup", "discovery", "report")
        for name, agent in (("setup", setup_agent), ("discovery", discovery_agent), ("report", discovery_report)):
            g.add_node(name, _traced(name, agent, order))
        g.add_edge(START, "setup")
        g.add_conditional_edges("setup", after_setup, ["discovery", "report"])
        g.add_edge("discovery", "report")
        g.add_edge("report", END)
        return g.compile(checkpointer=checkpointer)
    nodes = [
        ("setup", setup_agent),
        ("discovery", discover_with_contract if os.getenv("QPILOT_CONCURRENT_CONTRACT") == "1" else discovery_agent),
        ("change_detection", change_detection_agent),
        ("visual_check", visual_check_agent),
        ("test_design", test_design_agent),
        ("review_gate", review_gate_agent),
        ("script_generator", script_generator_agent),
        ("execution", execution_agent),
        ("failure_analysis", failure_analysis_agent),
        ("self_healing", self_healing_agent),
        ("coverage_continuation", coverage_continuation_agent),
        ("report", reporter_agent),
        ("save_baseline", save_baseline_agent),
        ("integrations", integrations_agent),
    ]
    order = tuple(n for n, _a in nodes)
    parallel = stages.enabled()
    for name, agent in nodes:
        if parallel and name == "visual_check":
            continue  # (P1: a background stage - started with change_detection, joined before the report)
        if parallel and name == "change_detection":
            agent = _fan_out(agent, _traced("visual_check", visual_check_agent, order, background=True))
        if parallel and name == "report":
            agent = _joined(agent)
        g.add_node(name, _traced(name, agent, order))

    g.add_edge(START, "setup")
    g.add_conditional_edges("setup", after_setup, ["discovery", "test_design", "report"])
    g.add_conditional_edges("discovery", after_discovery, ["change_detection", "failure_analysis"])
    if parallel:  # test_design reads change_detection's `changes`: never in parallel with it
        g.add_edge("change_detection", "test_design")
    else:
        g.add_edge("change_detection", "visual_check")
        g.add_edge("visual_check", "test_design")
    g.add_conditional_edges("test_design", after_test_design, ["script_generator", "review_gate"])
    g.add_edge("review_gate", "script_generator")
    g.add_conditional_edges("script_generator", after_scripts, ["execution", "failure_analysis"])
    g.add_edge("execution", "failure_analysis")
    g.add_conditional_edges("failure_analysis", after_analysis, ["self_healing", "coverage_continuation", "report"])
    g.add_conditional_edges("self_healing", after_healing, ["execution", "coverage_continuation", "report"])
    g.add_conditional_edges("coverage_continuation", after_continuation, ["script_generator", "report"])
    g.add_conditional_edges("report", after_report, ["save_baseline", END])
    g.add_edge("save_baseline", "integrations")
    g.add_edge("integrations", END)
    return g.compile(checkpointer=checkpointer)
