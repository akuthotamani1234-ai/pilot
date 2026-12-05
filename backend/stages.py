"""Dependency-aware parallel agent stages (P1, corrected design of FEATURE_GAP_AUDIT.md §4). Opt-in:
QPILOT_STAGE_PARALLEL=1; off (the default) the graph is exactly the sequential one.

The real data dependencies of the web graph:

    setup → discovery ─┬─ change_detection → test_design → review_gate → script_generator → execution → … → report
                       └─ visual_check ─────────────────────────────────────────────────────────── (join) ┘

  - test_design reads change_detection's `changes`, so those two ALWAYS run one after the other.
  - visual_check reads only discovery's pages and writes only `visual` (+ visual.json): it starts as soon as discovery
    finished and is joined before the report, which shows it.

Why not a LangGraph fan-out: LangGraph runs parallel branches in lock-step supersteps, so test_design would wait for
the slower visual branch and nothing would be gained. The visual check therefore runs as a supervised background stage:

  input       a deep copy of the state when discovery finished (later stages cannot change what it reads)
  output      merged at the join with explicit rules: `visual` from the stage, `log` through merge_log (each entry
              once, in a fixed place: the stage's own lines right before the report's) - no duplicated cumulative log
  live view   agents.json shows it running at the same time as the main stages (its real state, nothing simulated)
  browsers    the test executor does not start beside it: it waits (at most the join time limit) until the stage
              finished, then uses every browser - the combined number never exceeds TEST_WORKERS, and execution
              never runs with fewer browsers for its whole length because a short stage overran by a moment
              (measured: a 0.3 s overrun cost one of three browsers for a 35 s suite). The run time is then
              discovery + max(visual check, change detection .. script generation) + execution: never longer than
              the sequential order
  AI budget   the stage makes no AI request; any that a future stage made would go through the same shared,
              cross-process reservation (llm/coordination.py)
  failure     an exception, a stop or the join time limit (QPILOT_STAGE_JOIN_TIMEOUT_S) is recorded and reported; the
              run goes on, never waits forever
  resume      a resumed run has no background thread: the join runs the stage then, in sequence
"""
from __future__ import annotations

import copy
import os
import threading
import time
from collections.abc import Callable

ENV = "QPILOT_STAGE_PARALLEL"
BACKGROUND = ("visual_check",)
_LOCK = threading.Lock()
_RUNS: dict[tuple[str, str], dict] = {}  # (run_dir, stage) -> {"thread", "out", "error", "started", "finished"}


def enabled() -> bool:
    return os.environ.get(ENV) == "1"


def join_timeout_s() -> float:
    try:
        return max(1.0, float(os.environ.get("QPILOT_STAGE_JOIN_TIMEOUT_S") or 1800))
    except ValueError:
        return 1800.0


def merge_log(current: list | None, update: list | None) -> list:
    """The log after a stage returned its (cumulative) log: entries the stage added are appended once. A stage that
    started from an older copy (a parallel one) adds only what it wrote itself; nothing is ever dropped."""
    current, update = list(current or []), list(update or [])
    if update[:len(current)] == current:
        return update
    k = 0
    while k < min(len(current), len(update)) and current[k] == update[k]:
        k += 1
    return current + [x for x in update[k:] if x not in current[k:]] if k else current + update


def start(name: str, agent: Callable, state: dict) -> None:
    """Run `agent` on a snapshot of `state` in its own thread (one per run and stage)."""
    snapshot = copy.deepcopy(dict(state))
    snapshot["log"] = []  # (its own lines only: merged at the join)
    key = (str(state.get("run_dir") or ""), name)
    slot = {"out": None, "error": "", "started": time.monotonic(), "finished": None}

    def work() -> None:
        try:
            slot["out"] = agent(snapshot)
        except BaseException as error:  # (a crash of this stage never takes the run with it)
            slot["error"] = f"{type(error).__name__}: {str(error)[:300]}"
        finally:
            slot["finished"] = time.monotonic()

    slot["thread"] = threading.Thread(target=work, name=f"qpilot-stage-{name}", daemon=True)
    with _LOCK:
        _RUNS[key] = slot
    slot["thread"].start()


def running(run_dir: str | None) -> int:
    """Background stages of this run still running (the executor counts their browser)."""
    with _LOCK:
        return sum(1 for (rd, _n), s in _RUNS.items() if rd == str(run_dir or "") and s["finished"] is None)


def wait_all(run_dir: str | None, timeout_s: float | None = None) -> float:
    """Wait until this run's background stages finished (at most `timeout_s`, default the join limit); the seconds
    waited. A stage still running then is left to the join, which records it."""
    with _LOCK:
        threads = [s["thread"] for (rd, _n), s in _RUNS.items() if rd == str(run_dir or "") and s["finished"] is None]
    t0 = time.monotonic()
    deadline = t0 + (join_timeout_s() if timeout_s is None else timeout_s)
    for t in threads:
        t.join(max(0.0, deadline - time.monotonic()))
    return round(time.monotonic() - t0, 2)


def join(name: str, agent: Callable, state: dict, done_key: str = "visual") -> dict:
    """The stage's output merged into `state` (a new dict). Without a background thread (flag off, a resumed run)
    the stage runs here, in sequence."""
    key = (str(state.get("run_dir") or ""), name)
    with _LOCK:
        slot = _RUNS.pop(key, None)
    if slot is None:
        if done_key in state or "changes" not in state:
            return dict(state)  # (already done, or the run never reached the fan-out: as the sequential graph)
        out = agent(state) or {}  # (a resumed run: the thread did not survive the restart - run it now)
        return {**state, **{k: v for k, v in out.items() if k != "log"},
                "log": merge_log(state.get("log"), out.get("log"))}
    slot["thread"].join(join_timeout_s())
    waited = round(time.monotonic() - slot["started"], 1)
    if slot["thread"].is_alive():
        note = (f"{name}: still running after {join_timeout_s():g} s (QPILOT_STAGE_JOIN_TIMEOUT_S) - not waited for; "
                "its result is not in this report.")
        return {**state, "log": merge_log(state.get("log"), list(state.get("log") or []) + [note]),
                "stage_errors": {**(state.get("stage_errors") or {}), name: "timed out"}}
    if slot["error"]:
        note = f"{name}: failed in the background ({slot['error']}) - the run went on without it."
        return {**state, "log": list(state.get("log") or []) + [note],
                "stage_errors": {**(state.get("stage_errors") or {}), name: slot["error"]}}
    out = slot["out"] or {}
    merged = {**state, **{k: v for k, v in out.items() if k != "log"}}
    merged["log"] = list(state.get("log") or []) + [x for x in out.get("log") or []
                                                    if x not in (state.get("log") or [])]
    merged["stage_overlap_s"] = {**(state.get("stage_overlap_s") or {}), name: waited}
    return merged
