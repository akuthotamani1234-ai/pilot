# Scalable execution - phases 1 to 8 (development branch `dev/scalable-execution`)

This document describes what the `dev/scalable-execution` branch adds to Qpilot, how it fits the existing
architecture, how it was validated, and what still needs live validation. The frozen demonstration branch `final`
(`1912223`) does not contain any of it.

Every result below comes from the test suite of this repository, run in a Linux container without `.env` with 4
parallel workers. "Simulated" means recording adapters or fakes; "real browser" means headless Chromium against a
local fixture site. No paid AI inference, real device, live Jira or Confluence, or live third-party site was used.

## Commits

| Phase | Commit | Subject |
|---|---|---|
| 1 | `b270198` | Execution-scoped AI selection through planners and workers (made before this programme) |
| 2 | `bf37010`, `6366506` | Every selected approved case and assertion preserved; per-case ledger |
| 3 | `98419e5` | Evidence inventory, adaptive retrieval, bounded batches, rotation |
| 4 | `e299df0` | Coverage model, gap analysis, bounded coverage-driven continuation |
| 5 | `8b293c3` | Execution profiles through one resolver |
| 6 | `220b37b` | Model-aware context, truncation detection, typed assertion verification |
| 7 | `bd37b05` | Cross-process AI request coordination, budget reservations, honest usage |
| 8 | (the commit adding this file) | Integrated validation, documentation |

## Architecture

No new testing engine, provider layer, requirement connector or reporting system was created. Each phase extends an
existing module.

```mermaid
flowchart LR
  input[Application input] --> profile[profiles.resolve<br/>Phase 5]
  profile --> route[llm.request_scope<br/>provider + model, Phase 1]
  route --> discovery[Discovery agents<br/>web / Android / iOS / REST]
  discovery --> inventory[evidence.py items<br/>stable ids, states, roles, Phase 3]
  inventory --> retrieval[select / batches<br/>relevance, paths, rotation]
  retrieval --> design[test_design / android / ios / api planners]
  design --> scripts[script_generator]
  scripts --> exec[executor / IosRun / Android replay / api_testing.run]
  exec --> verify[audit_assertions + audit_typed<br/>Phase 6]
  verify --> gaps[coverage.py gaps<br/>Phase 4]
  gaps -->|budget, rounds left| continuation[coverage_continuation] --> scripts
  gaps --> report[reporter + bridge ledger + cost.json]
  subgraph every AI call
    coord[llm.coordination<br/>credential slot, budget reservation, Phase 7]
  end
  design -.-> coord
  verify -.-> coord
```

### Evidence retrieval (Phase 3) - `backend/evidence.py`

- **Items.** One item per page, screen or API operation, in a given state. The same URL in another state is another
  item. Each carries its role, functional group, words, the links it leads to, a compact payload and a fingerprint.
- **select().** Picks, in order:
  1. relevance to the query (shared words, rarer words weighing more);
  2. the navigation path from the start to each hit (catalog → product → cart → checkout);
  3. fair cover of the functional groups.

  Evidence not yet analysed comes first. Every item left out comes back with a reason: budget, role (recorded as
  blocked) or duplicate (recorded as skipped).
- **batches().** Puts every distinct item in exactly one bounded batch. Batch composition is stable, so a resumed run
  reuses what it finished; the history decides which batches go first.
- **Ledger.** `run_dir/evidence_ledger.json` gives every discovered id a status: analysed, pending, skipped or blocked.
  An item is marked analysed only after a validated answer.
- **History.** `inventory/evidence/<key>.json` is kept per application, tenant, role and privacy mode, and holds only
  ids, fingerprints, a context hash, a status and a time. Consecutive runs rotate through a large application.
- **Planners.**
  - Web no longer sends `pages[:40]`.
  - REST no longer sends `ops[:150]`.
  - Android plans over retrieved screens, not `screens[:8]`.
  - iOS sends whole screens, never a JSON text cut mid-string.

### Coverage and continuation (Phase 4) - `backend/coverage.py`

- **Coverage model.** Every metric has an explicit denominator:
  - pages and features (from the registry);
  - test cases;
  - approved cases and their assertions;
  - evidence analysis.
- **Gaps.** Only gaps the run's records can show:
  - untested controls and features;
  - optional cases cut by the budget;
  - deferred approved cases;
  - approved expected results without a proving assertion;
  - evidence not analysed;
  - pages not reached;
  - blocked functionality.

  They are written to `coverage_gaps.json` and shown in the report section "Coverage gaps". An unknown scope is stated,
  never counted as covered.
- **Continuation.** A graph node, off unless `QPILOT_CONTINUATION_ROUNDS > 0`:
  - It takes only budget-cut, rule-based, safe optional cases. Untested functionality goes first.
  - It writes them into their own `test_c<N>_*` files, so no existing or healed file is touched.
  - It runs them through the executor's pending-only path.
  - It stops on the round limit, no candidate left, no progress, a stop request or the time budget. Each stop is
    recorded.

### Execution profiles (Phase 5) - `backend/profiles.py`

- **Profiles.** Quick, Standard (the installation's current defaults), Thorough, Large application and Custom.
- **One resolver** produces the requested limits, the effective limits after the hard caps (`HARD_PAGE_CAP`, the AI
  budget ceiling, `QPILOT_HARD_*`) and the reason for each limit.
- **Same values everywhere.** The Studio and Jira previews call `POST /api/profiles/resolve`. The run gets the same
  values: pages and depth on the worker's command line, the rest in its environment. The worker records what it really
  loaded in `effective_config.json`.
- **No profile, no change.** A run without a profile behaves as before.

### Model-aware context and assertion verification (Phase 6)

- **Model limits.** `backend/llm/capabilities.py` gives each model's context, output size and vision support. Values
  come from published limits for the families Qpilot prices, from the context an Ollama model really runs with, or
  from conservative defaults. Each value says where it comes from.
- **Evidence budget.** `evidence_budget()` is the model's room after instructions and mandatory approved content,
  capped so a large context never pulls in irrelevant evidence.
- **Truncation.** An answer the provider cut at its output limit raises `truncated` and is never parsed.
- **Vision.** Images for a model that cannot read them are refused before sending.
- **Typed assertion verification** (`requirement_tests.audit_typed`):
  - Each expected result becomes typed claims: quoted text, amounts and counts, status codes, not shown, shown,
    refused.
  - Each executed assertion keeps its kind, comparison and value.
  - A claim is proven only by a passing assertion of the right kind, comparison and value. A check on "total" without
    29.99 proves nothing, and `[404, 400]` is not "exactly 404".
  - The planner's `proves` is only a hint. A mismatch is recorded as rejected, with the reason.
  - Prose-only expectations get an independent check by the run's own AI (REST and iOS, within privacy and budget;
    its pick is re-checked), or they stay unverified.
  - The web verifier's mapping is checked by the same typed rules. Anything unproven becomes Requires review.

### AI coordination (Phase 7) - `backend/llm/coordination.py`

- **Shared coordinator.** A SQLite file with WAL, shared by the worker processes of one installation.
- **Credential ids are opaque:** the provider plus a one-way hash of the key.
- **Per-credential request limit.**
- **The run's budget is admitted by reservation**, in the same transaction, so simultaneous workers cannot together
  exceed it.
- **Release** records measured or estimated usage, status, retries and rate-limit events.
- **Expired reservations** of a crashed worker give their slot back, but **their estimate stays charged** to the run's
  budget and the key's cap (3 Dec 2026). The worker may have crashed after the provider answered and billed, so the
  conservative upper estimate (input plus every reserved output token) is kept. If the worker was only slow and
  releases later, the usage the provider reported replaces the estimate. `usage()` reports it as
  `expired_estimate_usd` (`test_phase7_ai_coordination.py::test_d2_…`).
- **Accounting scope = the coordinator file.** It lives at `RUNS_DIR/.ai_coordination.sqlite` (or
  `QPILOT_AI_COORD_DB`). Pointing `RUNS_DIR` at another folder starts a **new, empty ledger**: the key's cumulative
  spend (`QPILOT_AI_CREDENTIAL_BUDGET_USD`) counts from zero there. To keep one cap across several installations or
  data folders on the same computer, set `QPILOT_AI_COORD_DB` to the same local file in each (not a network share:
  SQLite locking is not reliable there). It survives restarts (it is a file), and it is never
  the provider's invoice.
- **Readiness probes** go through it too.
- **Pricing** is known, local or unknown. An unknown price is said not to be estimated.
- **Cost report.** `cost.json` shows the usage basis and the coordinator's view, and states it is not the provider's
  invoice.

## Validation (latest full regression per phase)

| After | Full suite | Phase acceptance tests |
|---|---|---|
| Phase 2 | 2,848 passed, 0 failed, 48 skipped | 59 |
| Phase 3 | 2,874 passed, 0 failed, 48 skipped | 26 |
| Phase 4 | 2,885 passed, 0 failed, 48 skipped | 10 (2 whole-pipeline, real browser) |
| Phase 5 | 2,898 passed, 0 failed, 48 skipped | 13 (2 in a real browser) |
| Phase 6 | 2,929 passed, 0 failed, 48 skipped | 31 |
| Phase 7 | 2,939 passed, 0 failed, 48 skipped | 10 (4 with real separate processes) |
| Phase 8 | 2,945 passed, 0 failed, 48 skipped | 6 (1 whole-pipeline, real browser; 5 provider matrix) |

### The 48 skipped tests

| Count | Tests | Why skipped |
|---|---|---|
| 7 | `test_live_orangehrm.py` | Live OrangeHRM; needs `QPILOT_LIVE=1` |
| 1 | `test_live_jira_acceptance.py` | Live Jira; needs `QPILOT_LIVE_JIRA=1` |
| 1 | `test_api_testing.py` | Live public API; needs `QPILOT_LIVE_API=1` |
| 6 | `test_android_device.py` | Need a real Android device |
| 1 | `test_android_ui.py` | Needs an emulator UI run |
| 3 | `test_qa_native_device.py` | Opt-in native Android device tests |
| 1 | `test_qa_ui.py` | Opt-in browser and emulator UI verification |
| 5 | `test_mcp_integration.py`, `test_qpilot_branding.py` | The `mcp` package is not installed |
| 17 | `test_postgres_*`, `test_redis_*`, `test_minio_*`, `test_multi_*`, `test_pg_tenancy.py`, `test_swarm_redis_default.py` | Postgres, Redis and MinIO are not running in this environment |
| 3 | `test_qpilot_integrity.py` | Local immutable evidence is not part of the source |
| 3 | `test_android_service.py`, `test_safety.py` | Windows-only |

Problems found during this programme and fixed:

- **Phase 2:** a date-bomb test.
- **Phase 4:** the Execution Center's address-wipe race, plus a `TypeError` when there was no draft.
- **Phase 5:**
  - a Studio preview scope bug;
  - the profile budget bypassing the installation's AI ceiling;
  - Standard overriding `.env`.
- **Phase 6:** a helper name collision.
- **Phase 7:** the readiness probe bypassing accounting.

Two earlier fixture failures were reproduced on the unchanged baseline before they were fixed.

## Release blockers and verification status

| Area | Status |
|---|---|
| Semantic assertion verification (REST, iOS, Android) | Implemented and locally verified (typed). Prose-only expectations rely on an independent AI check that has not been run live. |
| Approved-case preservation | Implemented and locally verified |
| Provider independence | Implemented and simulated (recording adapters for 5 providers). Live inference not run. |
| Evidence retrieval beyond fixed prefixes | Implemented and locally verified |
| Coverage-driven continuation | Implemented and locally verified (real browser, local fixture) |
| Budget and concurrency coordination | Implemented and locally verified (real processes, fake providers) |
| Security and credential protection | Implemented and locally verified (no key or password in run folders, ledgers or coordination records) |
| Full regression | Passed at every phase (table above) |
| Historical Jira compatibility | Locally verified with fixtures. The real QPL data was not available here. |
| Live browser (SauceDemo, OrangeHRM, Demoblaze) | Requires authorization and a live run |
| Live REST | Requires authorization (opt-in `QPILOT_LIVE_API`) |
| Native and hybrid Android | Simulated (fake device). Blocked by environment: no device or emulator. |
| Native and hybrid iOS | Simulated (fake driver). Blocked by environment: no Mac, Xcode or simulator. |
| Live Confluence | Requires an authorized connection |
| Live AI inference | Requires approval and funded credentials |
| Interrupted batch recovery | Partially implemented by design. Audited results are kept; unaudited cases rerun. |

## Live validation plan (needs approval)

1. Start the Studio from this branch on a separate port, with isolated `RUNS_DIR`, `BASELINE_DIR` and inventory
   folders.
2. Run SauceDemo (`standard_user` / `secret_sauce`) with the Standard and Thorough profiles and an approved AI
   provider. Check `effective_config.json`, `coverage_gaps.json`, `evidence_ledger.json`, the typed coverage of each
   Jira case, and `cost.json`.
3. Run requirement-based testing on an isolated copy of the QPL workspace: 30 approved cases, 27 eligible. Compare
   with the 30 November replay, which recorded 184 passing assertions in this repository's `STATUS.md` (the brief for
   this programme says 186). Keep the three authentication-control cases held.
4. Run the REST live test (`QPILOT_LIVE_API=1`) against an approved specification.
5. Android: run on an emulator or device with a test build. iOS: run on a Mac with Xcode and a signed test build.
6. Compare models with identical frozen evidence (Protocol A), then from the same starting state (Protocol B). Use
   paid inference only with approval.
