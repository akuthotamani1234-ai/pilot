# Dependency-aware agent orchestration: state, measurements, decision on streaming

**Status (5 December 2026).** P4, P1 and P3 below are **implemented** on `dev/scalable-execution` (P1 and P3 opt-in) and
verified locally (Linux container, real Chromium, local fixtures, no AI). **P2 (streaming) is not implemented**: the
measurements and the recommendation are in [Measurements for P2](#measurements-for-p2-streaming); it waits for your
decision. The corrected designs are in [FEATURE_GAP_AUDIT.md §4](FEATURE_GAP_AUDIT.md), the validation in §8.

Runs never create Jira issues: application defects found by a run become **proposals** in the write-back approval
queue (`atlassian/writeback.py`), sent only after a named person approves and write-back is enabled.

## Implemented

| | What | Where | Off / fallback |
|---|---|---|---|
| P4 | Prerequisites for every strategy: declared `depends_on` + the login rule, cycles reported, prerequisite-first order, bounded cross-worker wait, Blocked (not Failed) when a declared prerequisite failed, post-run reclassification, `pytest.qa_share` / `qa_shared`, selective rerun with failed prerequisites, Studio › Dependencies | `backend/dependencies.py`, `templates/conftest.py`, `agents/reporter.py`, `recheck.py`, `atlassian/bridge.py` (`dependency_view`), `requirements_api.py` | No prerequisite: no plan file, today's behaviour |
| P1 | The visual check in a supervised background thread from change detection to the report; change detection → test design stay in order; execution waits for a stage still running, then uses every browser; crash / time-out recorded; resume runs it at the join | `backend/stages.py`, `graph.py`, `agents/executor.py` | `QPILOT_STAGE_PARALLEL` unset: the sequential graph, unchanged |
| P3 | Leased test accounts for cart / order tests: SQLite lease, recovery of a dead worker's or an expired lease, own context / cookies / cart per account, wait when short of accounts, never two tests on one account, redacted summary | `templates/conftest.py`, `backend/account_pool.py`, `safety.py` | `TEST_POOL_ACCOUNTS` unset: the serial `cart` group |

## Architecture before P1-P4 (verified in the source, 3 December 2026)

**Lead orchestration.** `backend/graph.py` `build_graph` is a LangGraph state machine. The agents run in a fixed order with conditional edges:

`setup` → `discovery` → `change_detection` → `visual_check` → `test_design` → (`review_gate`) → `script_generator` → `execution` → `failure_analysis` → (`self_healing` → `execution`) / `coverage_continuation` → `report` → `save_baseline` → `integrations`

| Role asked for | Existing implementation | Notes |
|---|---|---|
| Lead orchestration | `graph.py`, `runctl.py` (stop / time limit), `setup_agent.py` (Supervisor) | One process per run; the checkpointer allows resuming. |
| Planning | `setup_agent.py`, `objective.py` (owner instructions), `profiles.py` | |
| Website exploration | `agents/discovery.py`, `swarm.py` (parallel explorer browsers on a shared SQLite frontier) | Parallel. |
| Component mapping | `discovery.py` inventory, `features.py`, `registry.py`, `discovery_graph.py` | |
| Requirement analysis | `atlassian/analysis.py`, `requirement_tests.py`, `atlassian/bridge.py` | Studio side, before the run. |
| Test generation | `agents/test_design.py`, `agents/script_generator.py`, `order_journey.py` | |
| Functional execution | `agents/executor.py` (pytest-xdist workers, one browser each) | Parallel. Cart and order tests run one after another in the `cart` xdist group. |
| Assertion verification | `templates/conftest.py` (executed-check counting, required results), `coverage_verify.py`, `requirement_tests.py` | Executed asserts only. A pass with zero checks is reported as inconclusive. |
| Self-healing | `agents/self_healing.py` | Locators only. Any repair that changes checks is rejected. |
| Failure analysis | `agents/failure_analysis.py` | |
| Coverage analysis | `coverage.py`, `graph.py` `coverage_continuation` | Gap-driven continuation. |
| Report synthesis | `agents/reporter.py` | |

**Live state.** `agent_registry.py` writes `agents.json` with each agent's real state (waiting, running, completed, failed or skipped). Nothing in it is simulated.

**Budgets and rate limits.**
- `llm/coordination.py` shares the request slots of each credential across processes.
- Each run has its own budget, enforced by reservation.
- New: `QPILOT_AI_CREDENTIAL_BUDGET_USD` caps one key's total spend across runs.

**Dependent steps.** A dependent business flow, such as add to cart → checkout → order → history, runs inside one test function in one browser session. It carries a `WorkflowContext` (`workflow_context.py`), so its sequence is guaranteed by construction. Workflows that touch the cart or orders are serialised in one xdist group, so they cannot corrupt each other's cart.

## Limits of the current design

1. **Agents run one after another.** Visual check, change detection and test design could overlap. Script generation could start for the first designed cases while the rest are still being designed. Today the whole stage waits.
2. **Workflows that touch the cart or orders are serialised per run.** With one test account, that is correct: one cart cannot be shared safely. Running them in parallel needs one isolated account and session per worker.
3. **Agents share state only through the graph state** (`QAState`) and the run folder. There is no message bus. That is enough for a pipeline, but not for agents negotiating work.

## Original proposal (3 December; superseded by the corrected designs and the table above)

**P1. Concurrent independent stages.** Run `change_detection`, `visual_check` and `test_design` as parallel branches of the LangGraph graph after `discovery`, joining before `script_generator`. LangGraph supports fan-out and fan-in natively.
- **Benefit:** shorter runs.
- **Risk:** low. The three agents read discovery's output and write different keys.
- **Change:** `graph.py` edges, plus a join node. The agent code is unchanged.

**P2. Streaming script generation.** Let `script_generator` start writing scripts for requirement cases as soon as they are designed. The AI's own exploratory cases follow.
- **Risk:** medium. It needs a work queue between the two agents. The existing durable queue (`swarm_queue.sqlite`) can be reused.

**P3. Account-isolated parallel workflows.** When the owner provides several test accounts (`TEST_ACCOUNTS`, already parsed by the server), give each xdist worker its own account and storage state. Workflows that touch the cart or orders can then run in parallel, one per account.
- **Risk:** medium. Without enough accounts, the system falls back to today's serial group.

**P4. Dependency declarations between test cases.** Today a prerequisite, such as logging in or a precondition, is inlined into the dependent case (`atlassian/bridge.py` `_with_prerequisites`). The proposal adds an explicit `depends_on` on cases, so that a failed prerequisite marks its dependants as "Blocked by prerequisite" instead of running them.
- **Risk:** low.

**Not proposed: a new agent framework.** The existing agents and graph cover every role above. Adding duplicate "planner" or "coordinator" agents would add no capability.

## What stays as it is

- Safety gates: protected actions, payment-page guards and the per-mode checkout rules.
- Budget coordination: per credential, per run, and now per key in total.
- Cancellation (`runctl.py`) and the live events and agent registry.
- One test-design engine for every strategy (6 December, C12): the opt-in checks a run switches on in the Studio
  (`backend/run_options.py`) only add autonomous journeys; a requirement-only run still designs only the approved
  cases, and hybrid keeps them first and unchanged (`tests/test_strategies_c12.py`).
- Repository execution is **not sandboxed**: a GitHub or folder source runs the project's own install / start
  commands in a shell with the user's rights (see SECURITY.md). A container sandbox stays deferred.

## Measurements for P2 (streaming)

**What was measured, where.** One Linux container (4 CPUs, 16 GB), the synthetic bank fixture (`tests/bank_site.py`,
6 pages, 30 generated tests, 3 browser workers), full runs of `main.py` with **no AI** (`LLM_PROVIDER=none`), four runs
per mode. Figures are local-fixture lab numbers: they do not predict a live site, a real AI provider or another machine.

| Phase (seconds) | Sequential (2 runs) | P1 parallel (2 runs) |
|---|---|---|
| discovery | 21.3 / 21.7 | 21.9 / 21.6 |
| visual check | 0.50 / 0.51 | 0.50 / 0.64 (in the background) |
| test design | 0.10 / 0.10 | 0.13 / 0.14 |
| script generation | 0.21 / 0.21 | 0.20 / 0.33 |
| execution | 34.2 / 33.4 | 33.7 / 31.6 |
| failure analysis | 0.02 / 0.02 | 0.02 / 0.02 |
| report | 0.28 / 0.25 | 0.29 / 0.23 |
| **wall time (whole process)** | **58.1 / 57.6** | **55.7 / 57.6** |
| CPU user + system | 41.1 / 41.1 | 43.1 / 41.8 |
| largest single process peak RSS | 184 / 185 MB | 182 / 185 MB |

- **Sequential vs parallel:** equal within run-to-run noise here, because the visual check takes 0.5 s on 6 pages. P1
  pays off when the visual check is long (many pages) and the stages beside it are long (AI design). The same
  fixture gives identical cases, outcomes, check counts, Blocked set and visual counts in both modes (test).
- **Found by measuring:** the first P1 version took one of three browsers from the **whole** execution because the
  visual check overran script generation by 0.3 s (execution 36.1 / 38.9 s instead of 34.3 s). Execution now waits for
  the background stage and keeps every browser.
- **Mocked AI latency** (`ask_llm` → local fake Ollama endpoint with an injected delay; the full client path: redaction,
  coordination, provider slot, cost ledger): client overhead 13-18 ms per call; 8 calls on 4 threads take 4.1 s at a
  1 s delay (8.1 s one after another): `LLM_MAX_IN_FLIGHT=2` caps concurrent calls per provider. **This says nothing
  about a real model's latency, which was not measured** (no paid API).
- **Not measured:** queue wait of the Studio's run queue (no enqueue timestamp is recorded today); memory summed over all
  browser processes (`ru_maxrss` is the largest single process); real-AI design and script-generation time.

**Recommendation: do not implement P2 now.** Script generation is 0.2-0.3 s and test design 0.1 s of a 58 s run
(<1 %) without AI; discovery (~37 %) and execution (~58 %) dominate, and both are already parallel. Streaming
generation into execution would replace the single pytest session that the sandbox, xdist groups, P3 leases and P4
ordering rely on (high risk) for a gain that only exists when AI design is slow. Next steps instead:
1. record an enqueue timestamp so queue wait can be measured;
2. with your approval and a small budget, one real-AI run with `phase_timings.jsonl` to measure design and generation
   with a real model;
3. implement P2 only if design + generation is then at least ~20 % of a run; otherwise raise `LLM_MAX_IN_FLIGHT`
   within the provider's limits and tune discovery.
