# Dependency-aware agent orchestration: current state and proposal

**Status: proposal, awaiting approval. Nothing in this document is implemented** beyond what "Current architecture" describes.

**Correction (5 December 2026):** P1 below is unsafe as written. `test_design` reads `change_detection`'s output, and parallel branches need a merge rule for `log`. The corrected design is in [FEATURE_GAP_AUDIT.md §4](FEATURE_GAP_AUDIT.md).

## Current architecture (verified in the source, 3 December 2026)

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

## Proposal (needs your approval before any work starts)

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
