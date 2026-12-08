# Qpilot Intelligence and Autonomous Execution Audit

Branch `dev/demoblaze-rca`. This audit was done by reading the code and its evidence. It does not include any AI run,
paid call or full regression. It is written for approval: **nothing in the roadmap (Part F) is implemented.**
Part H records the owner's amendments of 2026-12-07 and the amended implementation order; it supersedes the order
in Part F. **Phase 1 of Part H is implemented (status, measured baselines and deviations: Part I).** Phases 2 to 6
are not started.

The DemoBlaze evidence is the user's execution review report, summarized below. The run archive itself stays private
on the owner's machine, so per-run artifacts (`crawl.json`, `test_cases.json`, results) were not available here.
Where a claim depends on them it is marked **"evidence needed"**.

DemoBlaze report summary:
- 71 cases, 92 tests, 374 assertions;
- 13 failures, all attributed to the engine (setup, locator, timing or expected result), none to the application;
- abandonment and guest checkout stopped at the protected modal;
- the input-matrix aggregate was empty;
- healing produced 0 proven repairs;
- AI cost was about $0.17.

**Guiding finding.** Qpilot has broad, well-tested *components*. Its weakness on real applications is how they are
*integrated*:
- several components produce knowledge that no later stage consumes;
- several decisions are still made from labels and titles rather than from observed state;
- the repository already has a known-truth accuracy scorer and four benchmark sites, but CI never runs them.

Thousands of passing unit tests mostly prove that components keep their contracts. They do not prove recall,
correctness or false-defect rates on real applications. Part E makes those measurable.

Status key:
- **I**: implemented and integrated;
- **P**: partially implemented;
- **X**: built but incorrectly integrated (its output is not consumed where it matters);
- **M**: missing.

"Default" means enabled in a run started from the Studio without options.

### Verification status of this branch (Stage 1 / Stage 2)

| Check | Status |
|---|---|
| Impacted-test run on the RCA commit 3bc054c (136 files, Test Impact Analysis selection) | **Not completed**: stopped by the 2-hour background limit at about 98% (7 failures, names not printed). Superseded by the targeted run below on the working tree, which covers the same files |
| Targeted suite: the 279-file selection for this branch's changes (link rewrite, Windows compatibility, `.env` isolation, RCA fixes) joined with the 136-file impacted selection above = 344 test files, one run | Done once, not repeated: **2505 passed, 17 failed, 9 skipped** (2 h 50 min, 4 workers). 11 failures were introduced by this branch and are fixed (below); 6 are pre-existing baseline defects (KB-1, KB-2) |
| The 11 introduced failures (10 link-helper name errors in template-extraction tests, 1 `server.py` module launcher) | Fixed; the 11 test IDs re-run: **11 passed**. Cause: tests extract template functions by name and did not include the new `_is_link` / `is_link` helper; `server.py` gained a relative import that fails when run as `__main__`. No assertion was weakened |
| The 6 remaining end-to-end failures | **Pre-existing, not regressions.** Re-run of the same 6 test IDs on a clean worktree at 3bc054c (3 workers): all 6 failed with the same messages as on this branch (6 failed in 2634 s; the `test_accuracy.py` clean-website test fails on case TC-1A523F6D, "'Search' changes the list", as on this branch). Branch results are those of the targeted run (not re-run). Focused reproductions on both trees give identical results (KB-1: `observe.diff` returns `effect=list` with `list_changed=False` for an address-only change; KB-2: the generated user name is blocked by the browser and no request is sent). The code involved (`observe.diff`, `_check_learned`, `_login_wrong_test`, `_sign_in`), the fixtures and the 6 tests are byte-identical between 3bc054c and this branch. **See KB-1, KB-2** |
| Individual fix checks already done on Linux | Passed: link and junction tests 5 passed + 1 skipped (Windows only); pool 6; budget barrier 12; deep exploration 3; `.env` isolation + `.env` tests 19; report / PDF 16; automation reuse + RCA tests 42; profile-caps test 13 |
| Static gates | Passed after the last fix: ruff clean (backend, tests); bandit 29 = baseline (classified in H8); secret scan of the diff clean (one match is the fake placeholder `sk-phase7-raw-key-never-stored-123` on an unchanged line of an existing test); `runs/.requirements.sqlite` SHA-256 40f2e9576f70...; `docs/evidence` unchanged; `final` at 1912223 |
| Windows-only behaviour | **PENDING** on the owner's laptop (Part G) |

### Known baseline defects (reproduced on 3bc054c; not fixed in this branch)

**KB-1. A list control whose action only changes the address is expected to change the listed items** (**resolved in Phase 2**: both halves fixed; the 5 tests pass unweakened - see the implementation tracker) (5 failing tests: `test_classic_shop.py` clean shop and planted bug, `test_accuracy.py` clean website and planted bugs, `test_order_journey.py` clean shop). One root cause, two halves:

- Observation (`backend/observe.py`, `diff()`, the `effect = "list"` branch): an action is classified as a list effect when the items changed **or** when only the query string changed (`same_page_new_query`). Choosing "Per page: 50" on a 5-item "Special Offers" page (`?limit=50`) and pressing "Search" with an empty query (`?q=`) change the address while the listed item identities stay exactly the same.
- Assertion (`backend/agents/script_generator.py`, `_check_learned`, the `effect == 'list'` branch, added in 3bc054c): the replay requires the set of listed item names to differ from the set before the action (`names != set(listed_before)`). For the two actions above that can never be true, so the check fails deterministically ("The listing did not change ... Both sets are equal"). Before 3bc054c a list effect fell through to the text branch, which accepted a changed address.
- Evidence: the recorded case (`spec`: `#limit`, `select`, value `50`, `effect: list`, `pager: false`, `revealed: []`) and its two equal sets in the failure; DOM, item selector, locator scope and timing are the same before and after; the check waits 0.8 s + settle + up to 5 s and the sets are equal at every poll, so this is not a timing or contention failure.
- Roadmap: **R2** (observation records what actually changed: item identities, ordering, count and address separately, and never calls an address-only change a list change) and **R6** (the oracle is chosen from that evidence: identity change, order change, count change or "same items, different page size", with no assertion stronger than the observation). Acceptance: on the classic and accuracy fixtures, 0 list checks asserted against an address-only change; all five tests pass without any test weakened.

**KB-2. The banking wrong-password test never reaches the server** (`test_bank_w13.py::test_the_clean_bank_passes_and_records_its_prerequisites`, case "Login with a wrong password is rejected", verdict Inconclusive).

- Test data: the generated step types `agentic-qa-test` into `#email`, which is `type="email" required`. The browser's own constraint validation blocks the submit, so no request is sent and the bank never answers "Invalid e-mail or password." The form simply stays visible.
- Focused reproduction (same result on 3bc054c and this branch): `agentic-qa-test` -> no POST sent, the e-mail field reports itself invalid, no server message; `unknown.user@example.test` -> POST sent, the bank answers "Invalid e-mail or password."
- Browser-side validation and server-side authentication rejection are different outcomes: the first proves only that the field rejects a malformed address, the second that the server refuses wrong credentials. The case's purpose is the second.
- Assertion: before 3bc054c the step passed when the form was still visible, so it passed without evidence of a server rejection. Since 3bc054c it requires a new rejection message and otherwise reports Inconclusive, which is the honest verdict; the test expecting a clean bank with no inconclusive results is therefore right to fail until the data is fixed.
- Roadmap: **test data generation** (capability 11: the user value must satisfy the field's declared type, e.g. a syntactically valid address on a reserved test domain), **semantic validation** (R5 / H3: a step whose value cannot pass the field's own constraints is rejected before execution) and **R6** (the oracle distinguishes "blocked by the browser" from "refused by the server", and only the latter satisfies this case). Acceptance: the case reaches the server and passes on the clean bank, and a planted "accepts any password" bug fails it.

These defects are reported, not hidden: they are in the baseline and stay open until their roadmap items land.

---

## A. The pipeline from user input to report (`backend/graph.py:150-229`)

```
user input  (Studio chat / Jira execution / MCP / CLI main.py)
  -> server.py:3770-3900 builds the worker env: profile (profiles.py) + Thorough + auth mode + options + requirements
setup         agents/setup_agent.py:307         target URL, or clone + start a local project
discovery     agents/discovery.py:2203          crawl, login, frontier, observe.py (control effects), swarm,
                                                page_inventory / features / api_inventory / network_checks,
                                                run_rules.apply_discovery            -> app_map, crawl.json,
                                                registry.json, discovery_graph.json, capabilities.json, api_inventory
change_detection  agents/change_detection.py:205   diff against the site's baseline     -> changes
visual_check  visual.py (optional; background stage when stages.enabled())
test_design   agents/test_design.py:2768         built-in cases, learned cases, journeys, AI cases,
                                                requirement / my tests, dependencies.plan, oracle_bind
                                                                                     -> test_cases.json, dependencies.json
review_gate   review.py:126                      human approval when REVIEW=on
script_generator agents/script_generator.py:4036  templates + ORDER_HELPERS + AI flows (grounded, validated)
                                                                                     -> generated_tests/*.py
execution     agents/executor.py:756            pytest + xdist loadgroup, templates/conftest.py
                                                (sandbox, login, guards, account pool, results) -> results*.json
failure_analysis agents/failure_analysis.py:761 fixed rules (150 classify) then AI; oracle_bind decisions
self_healing  agents/self_healing.py:327         locator repair, AI repair, evidence repair (healing_policy)
                                                -> execution (rerun_only) or on
coverage_continuation coverage.py:183            off unless QPILOT_CONTINUATION_ROUNDS > 0 -> script_generator
report        agents/reporter.py:1103            report.html / xlsx / summary.json, inventory.merge,
                                                run_rules.apply_report, apply_run.write_applied
save_baseline / integrations
```

**Produced but not consumed by a later stage** (verified by import search; drills and tests excluded):

| Output | Written by | Read by | Consequence |
|---|---|---|---|
| `discovery_graph.json` (pages, features, navigation edges) | `discovery_graph.write_graph` from `discovery.py` and `apply_run.py:436` | `discovery_report` (display) only | No design, generation, execution or coverage decision uses the graph. |
| Application feature inventory (`inventory.merge`, `QPILOT_INVENTORY_DIR`) | reporter | server UI only | The next run's discovery and test design do not read what earlier runs learned about the application. |
| `capabilities.json` (candidate ranking, `explore_score.py`) | discovery | `apply_run` | Recorded; does not steer exploration order. |
| Run-rule outputs: journeys, sessions, mutation score, agent evaluation, quality trends (`run_rules.py:285-371`) | discovery / execution / analysis / report hooks | report sections | Decision records only. They are correctly labelled "a trend does not replace the verdict", but they do not feed planning. |
| `oracle.py` decisions | `apply_run` (after the run), `oracle_bind` | failure analysis (decision for a result) | Assertions are not chosen from oracles at generation time. |
| `accuracy.py` known-truth scoring | `tests/accuracy_benchmark.py` | nothing in CI | The one existing recall / false-alarm measurement is never a gate. |
| `merge.py` (multi-run coverage) | CLI `--merge` | nothing in the pipeline | Fine as a CLI tool; listed for completeness. |

About 150 `backend/*_drill.py` modules (hosted CI, DR, SSO, paging, independent review ...) are rehearsals with their
own tests. They are outside the autonomous pipeline and are not counted as capabilities below.

## A2. Proposed execution architecture (after the roadmap; same graph, same agents)

There are no new agents and no new LLM calls. The change is one shared, deterministic **application model** that
discovery writes and every later stage reads, plus a bounded route back to discovery.

```
user input -> server.py: profile resolves EVERY limit, product sampling included (R0-a); "Limits of this run" recorded
setup
discovery  -- writes the APPLICATION MODEL (discovery_graph v2, R1):
              states   (page + in-page state: modal open, cart non-empty, list filtered, signed in / visitor)
              actions  (control -> effect -> next state, from observe.py diffs; re-read after test-account
                        actions, R2)
              surfaces, locators with uniqueness evidence per state (R5), observed API calls per action (R6)
           -- reads the per-application knowledge from earlier runs (R10)
test_design -- plans from the model: workflows = paths through states (R1); every case declares
               requires_state / leaves_state (R3); risk order from changes + history + gaps (R7)
script_generator -- locators chosen by score and checked against the state's snapshot before the run (R5);
                    assertions chosen from typed oracles, UI + API (R6); resource groups from the actions (R4)
execution  -- xdist groups by resource (R4); state setup from declared states (R3)
failure_analysis / self_healing -- unchanged rules; heal against the state snapshot (R5)
coverage   -- denominators include sampled-out items (R0-b); state coverage; a gap that needs evidence
              routes back to a TARGETED discovery round, bounded (R9)
report     -- one "Limits of this run" block; honest coverage; input matrix filled (R8)
nightly    -- accuracy benchmark gates (R0-c): recall, correctness, false defects, healing, time, cost
```

## B. The 30 capabilities

For each capability:
- **Where:** exact source locations;
- **Status / Default:** the status key above, and whether it is on in a default run;
- **DemoBlaze:** whether it was used there;
- **In -> Out:** its data contract;
- **Up/Down:** upstream and downstream integration;
- **Tests / real-world:** test coverage and real-world evidence;
- **Gaps:** root causes and limitations;
- **Improve -> accept:** the improvement and its measurable acceptance criterion.

### 1. Application inspection
- **Where:**
  - `agents/discovery.py:2203 discovery_agent`;
  - `page_inventory.py`;
  - `observe.py:135 snapshot`;
  - `features.py` (`page_type`);
  - frames: `discovery.py:1326-1341`;
  - consent: `observe.py:85`;
  - `vision.py:126` (optional AI look).
- **Status / Default:** I / default.
- **DemoBlaze:** used: pages, forms and controls were inspected.
- **In -> Out:** URL + auth -> `app_map[]`, one per page or URL pattern: `{url, slug, page_type, features, forms, buttons,
  links, itemLinks, auth, error}`.
- **Up/Down:**
  - feeds design, generation and the report;
  - the vision output feeds failure analysis and the report.
- **Tests / real-world:**
  - tests: `test_deep_exploration.py`, `test_observe.py`, `test_classic_shop.py`, `test_accuracy.py`;
  - real-world: OrangeHRM, SauceDemo and DemoBlaze runs.
- **Gaps:**
  - a page is one URL pattern, so in-page states (a modal, a filtered list, a non-empty cart) are not separate
    inspected surfaces;
  - Shadow DOM, canvas and virtualised lists are read only as far as the DOM snapshot reaches.
- **Improve -> accept:** state-aware inspection (roadmap R2) -> known-truth recall of surfaces at 0.95 or more on the
  benchmark sites, including modal surfaces.

### 2. Feature discovery
- **Where:**
  - `features.py`;
  - `test_design.py:203 features`, `233 feature_cases`;
  - `observe.py` control effects;
  - `registry.py` (feature registry: verified / tested / needs login).
- **Status / Default:** I (label-based) / default.
- **DemoBlaze:** used; the RCA tightened "verified" in `registry.py`.
- **In -> Out:** `app_map` -> `features[]` per page and `registry.json`.
- **Up/Down:** design (`feature_cases`), coverage (`coverage.py:57 model`), report.
- **Tests / real-world:**
  - tests: `test_accuracy.py`;
  - real-world: `accuracy.py` features found / tested / verified against `demo_store_truth.json` (24 features) and
    `classic_shop_truth.json` (20);
  - no truth file for a modal or SPA shop.
- **Gaps:**
  - features are recognised by control-label word lists (`actions.py`, `CHECKOUT_CTL` / `PLACE_CTL` in
    `order_journey.py`);
  - recall drops on unfamiliar wording or icon-only controls;
  - pages a sample left are never inspected (Part C2 / D2).
- **Improve -> accept:** feature recall gate per benchmark site (Part E). Recognition also from observed effects
  (R2), not only labels -> feature recall at 0.9 or more on every benchmark site, including the new modal-shop
  fixture.

### 3. Semantic intelligence
- **Where:**
  - `features.py:69 page_type` (URL words + feature counts);
  - `ai_grounding.py` (headings, messages, tag/id agreement);
  - `form_rules.py`, `testdata.py:59 field_kind`;
  - `forms.py` (labels);
  - optional AI designer in test_design.
- **Status / Default:** P.
  - Default: deterministic part on; AI part only with a provider.
- **DemoBlaze:** used: field kinds and page types. AI was used (about $0.17).
- **In -> Out:** controls, labels, URL -> page type, field kinds, control intent (`navigates / list / message / panel /
  picture`).
- **Up/Down:** design, test data, generation.
- **Tests / real-world:** `test_form_rules*`, `test_testdata*`; OrangeHRM field-label fixes (F1-F4).
- **Gaps:**
  - meaning comes from regex word lists;
  - there is no element-role model that combines ARIA role, accessible name, position and observed effect into one
    typed intent with a confidence.
- **Improve -> accept:** one deterministic `intent(control) -> {kind, confidence, evidence}` built from ARIA + effect +
  label (R2) -> intent accuracy at 0.9 or more against a hand-labelled control set from the benchmark sites.

### 4. Application state intelligence
- **Where:**
  - `observe.py:221 fingerprint`, `233 diff`;
  - `observe.py:676 explore` (one action per control, depth 2 via `revealed_by`);
  - re-reads tied to link-text changes (`discovery.py:2315`, `observe.py:249`);
  - `state.py` (the pipeline state, not the application's).
- **Status / Default:** P / default.
- **DemoBlaze:** **used, and it was the root cause.**
  - Add-to-cart answers with an alert and the cart link has no count, so the cart was read only empty;
  - checkout is a modal, so it was never a state.
- **In -> Out:** page + control -> effect diff and state hash. The effect is not stored as a reusable state.
- **Up/Down:** effects feed learned cases (`test_design.py:2619`); states do not reach the graph.
- **Tests / real-world:** `test_observe.py`; the DemoBlaze RCA shows the gap.
- **Gaps:**
  - no persistent application state model (cart empty / non-empty, signed in / visitor, modal open, list filtered);
  - pages are not re-read after actions that change server-side state.
- **Improve -> accept:** R1 + R2 (state model; re-read the pages a test-account action affects) -> on the modal-shop
  fixture, the cart is observed non-empty and the checkout modal is recorded as a state (fixture truth).

### 5. Business workflow discovery
- **Where:**
  - `order_journey.py` (3079 lines: order, inventory, COD, abandonment, guest, discount, after-sales);
  - `workflow_context.py:45-117` (money, order id, statuses);
  - `test_design.py:1202 builtin_journeys`;
  - `journey_map.py` (run rule).
- **Status / Default:** P / default for shops.
- **DemoBlaze:**
  - used;
  - abandonment and guest checkout stopped at the protected modal;
  - the RCA added `_checkout_entry` and the dialog-scoped `_checkout_form`.
- **In -> Out:** `app_map` + control labels -> journey cases with steps.
- **Up/Down:** generation (`ORDER_HELPERS`), report journeys.
- **Tests / real-world:**
  - tests: `test_order_journey*`, `test_shop_*` (W/C/R series), `order_shop.py` with planted bugs;
  - real-world: DemoBlaze.
- **Gaps:**
  - workflows are templates selected by label regexes, not paths found through observed states;
  - non-shop workflows (HR, booking, banking) rely on AI flows.
- **Improve -> accept:** workflows derived as paths in the state model (R1), with templates as the oracle library ->
  workflow completion rate on the benchmark sites (Part E) at 0.9 or more without new label words.

### 6. Application knowledge graph
- **Where:** `discovery_graph.py:14 build_graph`, `77 write_graph`; `surface_coverage.py`; `incremental_map.py`.
- **Status / Default:** **X**. It is written by default, but **nothing consumes it**.
- **DemoBlaze:** written; consumption: none (by code).
- **In -> Out:** `app_map`, `crawl` -> `{nodes: pages / features, edges: navigation}`.
- **Up/Down:** none downstream.
- **Tests / real-world:** `test_discovery_graph.py` (structure only).
- **Gaps:**
  - no state nodes, no action edges, no preconditions;
  - not used by planning, generation, ordering, coverage or the next run.
- **Improve -> accept:** R1 makes the graph v2 the single source that design, dependencies, coverage and
  re-exploration read -> each of those four stages has a unit test that fails if the graph is removed.

### 7. Prerequisite intelligence
- **Where:**
  - `dependencies.py:45 edges_of` (explicit `depends_on` + an inferred login edge), `139 classify`, `162 with_failed_prerequisites`;
  - `script_generator.py:2894 _cart_setup_needed` (a title regex, added by the RCA);
  - `requirement_tests.py:439-450` (cross-surface, session-exit needs).
- **Status / Default:** P / default.
- **DemoBlaze:** used; the RCA had to add a title regex for cart preconditions.
- **In -> Out:** cases -> edges and DAG levels; blocked-by-prerequisite results.
- **Up/Down:** executor ordering, reporter (blocked classification).
- **Tests / real-world:** `test_dependencies_p4.py`.
- **Gaps:** state preconditions (an item in the cart, an existing record) are not declared. They are inferred from
  titles or left to each test.
- **Improve -> accept:** declared `requires_state` / `leaves_state` on every case (R3) -> 0 title-regex precondition
  rules; every journey on the fixtures runs from its declared state.

### 8. Dependency management
- **Where:**
  - `dependencies.py:70 levels`, `90 plan`, `118 write_plan`;
  - `executor.py` ordering;
  - `templates/conftest.py:1985 pytest_collection_modifyitems`.
- **Status / Default:** I for case order and login.
- **DemoBlaze:** used.
- **In -> Out:** cases -> `dependencies.json`; failed prerequisites -> blocked.
- **Up/Down:** executor, reporter.
- **Tests / real-world:** `test_dependencies_p4.py`, `test_concurrency_link.py`.
- **Gaps:** resources (cart, account, record) are not part of the dependency model; see capability 20.
- **Improve -> accept:** see R3 / R4.

### 9. Intelligent test planning
- **Where:**
  - `test_design.py:2768 test_design_agent` (built-in, learned, journeys, AI);
  - `requirement_tests.py:357 budget_suite` (approved cases reserved, never cut);
  - `test_techniques.py`;
  - `objective.py` (instructions steer focus);
  - `profiles.py`;
  - `MAX_TEST_CASES` deferral (`test_design.py:2895-2904`).
- **Status / Default:** I (rule-based + AI).
- **DemoBlaze:** used (71 cases).
- **In -> Out:** `app_map`, changes, objective, requirements -> prioritised `test_cases.json` + deferred list with
  reasons.
- **Up/Down:** review, generation, report reconciliation.
- **Tests / real-world:**
  - tests: `test_phase2*` hybrid suite, `test_objective*`;
  - real-world: OrangeHRM guided runs.
- **Gaps:**
  - planning has no risk model fed by evidence (what changed, what failed before, which states were unobserved);
  - priority is mostly fixed ordering.
- **Improve -> accept:** risk-based ordering from change detection + failure history + coverage gaps (R7) ->
  higher-risk cases run first, measured by the rank of the first planted-bug failure on the benchmark (lower is
  better).

### 10. Test scenario generation
- **Where:**
  - `test_design.py:635 rule_based_cases`, `263 control_cases`, `874 data_cases`, `1008 builtin_checks`, `2619 learned_cases`;
  - AI cases through `ai_grounding.py`;
  - Jira / my tests through `requirement_tests.py`, `my_tests.py`.
- **Status / Default:** I.
- **DemoBlaze:** used. 13 failures were engine-side: some came from expectations about states that were never
  observed.
- **In -> Out:** pages -> cases `{tc_id, title, steps, expected, kind, pages, depends_on, source}`.
- **Tests / real-world:** test_design tests, `test_ai_grounding.py`, `test_web_execution_evidence.py` (RCA, 30 tests).
- **Gaps:**
  - scenario correctness is not measured;
  - AI scenarios are grounded against evidence, but the evidence lacks states (capability 4).
- **Improve -> accept:** scenario-correctness gate (Part E): at most 2% of designed cases contradict the fixture truth.

### 11. Test data generation
- **Where:**
  - `testdata.py:173 values`, `235 valid_value`, `267 real_value` (observed values preferred), `330 observed_values`;
  - `form_rules.py`;
  - `forms.py`.
- **Status / Default:** I / default.
- **DemoBlaze:** used. The input-matrix aggregate was empty, so its reporting is unverified: **evidence needed**.
- **In -> Out:** field box `{label, type, pattern, options}` -> valid and invalid values with kinds.
- **Tests / real-world:** `test_testdata*`, `test_form_rules*`; OrangeHRM F2.
- **Gaps:** the per-field value matrix is not reconciled into the report (the empty aggregate).
- **Improve -> accept:** R8: the input-matrix aggregate is filled from the results -> 0 empty matrices when data
  cases ran.

### 12. Test data isolation
- **Where:**
  - `data_lifecycle.py` (tagged synthetic records: `178 account_tag_for_worker`, `192 plan_for_workers`, `290 ingest_created`, cleanup);
  - fresh visitor / signed-in contexts in `templates/conftest.py`.
- **Status / Default:** P.
- **DemoBlaze:** cart isolation by serialisation for built-in tests only.
- **Gaps:**
  - `data_lifecycle.py:366 admin_portal_delete` and `418 demo_store_cart_delete` are cleanup routines for the
    repository's own fixtures, living in product code;
  - `data_lifecycle.py:480 choose_remote_delete` **selects the admin-portal cleanup by sniffing the target address**
    (`"8768" in source`, or "adminportal" / "admin-portal" in it). That is fixture-specific hard-coding in the
    pipeline, against the "no app-specific rules" principle. A real application on port 8768 would get the fixture's
    delete calls (they only run against the run's own tagged records, but they are the wrong adapter);
  - AI flows are not isolated (capability 20).
- **Improve -> accept:** resource-scoped isolation (R4); fixture-specific cleanup moved behind a plugin interface ->
  no fixture names in `backend/`.

### 13. Account management
- **Where:**
  - `account_pool.py` (`TEST_POOL_ACCOUNTS`);
  - `templates/conftest.py:2147-2230` (leases, `_pid_alive`, groups at 2122);
  - `android_accounts.py`;
  - `AUTO_REGISTER`.
- **Status / Default:** I when a pool is configured; otherwise one account.
- **DemoBlaze:** one account (pool use: **evidence needed**).
- **Tests / real-world:** `test_account_pool_p3.py` (6 tests, including the new Windows liveness test).
- **Gaps:**
  - **Windows defect fixed in this branch:** `_pid_alive` used `os.kill(pid, 0)`, which on Windows terminates the
    process. A crashed worker's lease was never recovered (the Windows log shows the 120 s timeout).
  - AI flows do not get pool groups.
- **Improve -> accept:** R4; Windows verification (Part G).

### 14. Context management
- **Where:**
  - `evidence.py:197 select`, `247 batches`, `291 payloads`, `354 context`;
  - `llm/capabilities.py:62 evidence_budget`;
  - evidence history (`QPILOT_EVIDENCE_HISTORY_DIR`).
- **Status / Default:** I when AI is on.
- **DemoBlaze:** used.
- **Tests / real-world:** `test_phase3*`, `test_phase6*`.
- **Gaps:** context is page evidence; state evidence does not exist yet (capability 4).
- **Improve -> accept:** state evidence included by R1 -> AI flow grounding rejections because of "not observed" fall
  by at least 50% on the modal-shop fixture.

### 15. Locator intelligence
- **Where:**
  - locator construction in `script_generator.py` (templates, `_steady`, `_cart_row` semantic);
  - `navigation.py`;
  - grounding of selectors (`ai_grounding.py`);
  - the RCA removed `nth=0` in favour of `visible=true`.
- **Status / Default:** P.
- **DemoBlaze:** used. Strict-mode violations were classified as locator problems (RCA).
- **Tests / real-world:** `test_web_execution_evidence.py`, `test_script_generator*`.
- **Gaps:**
  - no locator ranking (role + name > test id > label > CSS) recorded with uniqueness evidence;
  - no check against a snapshot before running (capability 17).
- **Improve -> accept:** R5: deterministic locator scoring with a uniqueness check on the recorded state snapshot ->
  at most 1% of failures are locator problems on the benchmark sites.

### 16. Automation script generation
- **Where:**
  - `script_generator.py:4036 script_generator_agent`;
  - `880 template_script`, `1221 checks_script`, `2560 features_script`, `2755 learned_script`, `2775 journeys_script`;
  - AI `2935 _llm_flows` / `3349 _llm_flows_in_batches` / `3397 _merge_flows`;
  - `3312 reuse_validated`.
- **Status / Default:** I.
- **DemoBlaze:** used (92 tests).
- **Tests / real-world:** many generator tests; RCA tests.
- **Gaps:**
  - AI flows are merged into one module without resource groups;
  - deterministic templates cover shops best.
- **Improve -> accept:** see R4 and R5.

### 17. Pre-execution script validation
- **Where:**
  - `script_generator.py:58 validate_script` (AST, fixtures, Playwright API check);
  - grounding;
  - `pytest --collect-only` (`executor.py`);
  - one AI self-repair.
- **Status / Default:** P (static only).
- **DemoBlaze:** used; the failures show what static checks miss.
- **Gaps:** no dry run of locators and expectations against the recorded DOM of the target state.
- **Improve -> accept:** R5: snapshot validation -> at least 80% of locator and expectation defects caught before
  execution on the benchmark (counted from seeded broken scripts).

### 18. Assertion intelligence
- **Where:**
  - `assert_strength.py:39 verification_credit`, `75 counts_as_business_proof`, `119 analyse`;
  - `oracle_bind.py:46 attach_assertion`, `76 decision_for_result`;
  - `workflow_context.py` (money arithmetic);
  - `requirement_tests.py:258 audit_typed`, `560 audit_assertions`;
  - `_expect_new_message` (RCA).
- **Status / Default:** P / default.
- **DemoBlaze:** used (374 assertions).
- **Tests / real-world:** `test_oracle_bind.py`, `test_oracle_provenance.py`, assertion audits L1.
- **Gaps:**
  - assertions are chosen from case text and templates, not from a typed oracle library;
  - correctness is measured only after the run.
- **Improve -> accept:** R6: typed oracles -> assertion correctness (Part E) at 0.98 or more on the fixtures, with
  0 weak-only "verified" features.

### 19. Execution orchestration
- **Where:**
  - `executor.py:756 execution_agent` (pytest + xdist `--dist loadgroup`);
  - `templates/conftest.py` (sandbox, guards, login, results);
  - `runctl.py`, `stages.py`, `scheduling.py`.
- **Status / Default:** I.
- **DemoBlaze:** used.
- **Tests / real-world:** `test_executor*`, `test_phase5*`, `test_live_*`.
- **Gaps:** results reconciliation is strong; there is no state reset between tests beyond fresh contexts.
- **Improve -> accept:** state setup and teardown from declared states (R3).

### 20. Parallel execution intelligence
- **Where:**
  - `CART_GROUP` (`script_generator.py:1217`);
  - `_pool_groups` (`templates/conftest.py:2122`);
  - `swarm.py` (discovery workers);
  - `control_pool.py` (`EXPLORE_WORKERS`).
- **Status / Default:** P.
- **DemoBlaze:** used with 4 workers.
- **Gaps:**
  - **AI flows are not in the cart group.** With one account they can race built-in cart tests;
  - groups come from fixed step ids, not from the resources a test touches.
- **Improve -> accept:** R4: resource groups derived from the test's AST and actions -> 0 cross-test state
  interference on a repeated parallel run (10 runs, same verdicts as serial).

### 21. Runtime adaptation
- **Where:**
  - `templates/conftest.py:1839 _sign_in_again`;
  - consent closing;
  - `_steady` waits;
  - the `Inconclusive:` skip outcome (RCA);
  - `observe.py:283 autoscroll`;
  - pacing after 429/503.
- **Status / Default:** I (bounded).
- **DemoBlaze:** used: the protected modal produced Blocked / Inconclusive.
- **Gaps:** adaptation does not record new evidence for the next stage.
- **Improve -> accept:** runtime observations appended to the state model (R1 + R9).

### 22. Network intelligence
- **Where:**
  - `api_inventory.py` (observed calls during discovery, metadata only);
  - `network_checks.py:65 check_page`, `205 run` (offline / slow profiles, environment-gated);
  - `templates/conftest.py` network sandbox;
  - `api_testing.py` (REST tests from a spec or Jira).
- **Status / Default:**
  - observation: I / default;
  - API checks from observed calls: **M** (`api_testing.py` runs only from a spec or Jira cases);
  - network checks: P (environment-gated).
- **DemoBlaze:** API calls observed (**evidence needed**); not used for assertions.
- **Gaps:** the UI-to-API link (an action's request and response) is not used to assert outcomes. For example,
  add-to-cart could be asserted through its observed API answer.
- **Improve -> accept:** R6: an API-backed oracle for actions whose request was observed -> on the fixtures, every
  add-to-cart / login / submit outcome is checked through UI and API when observed.

### 23. Failure classification
- **Where:**
  - `failure_analysis.py:150 classify` (fixed rules first), then AI;
  - `oracle_bind.py:111 soften_defect_category`;
  - `failure_matrix.py` (drill).
- **Status / Default:** I.
- **DemoBlaze:** used; all 13 failures classified as engine-side and none as an application defect. The RCA corrected
  several rules.
- **Tests / real-world:** `test_failure_analysis*`, RCA tests.
- **Gaps:**
  - the false-defect rate is not measured;
  - classification has no ground truth except on the planted-bug fixtures.
- **Improve -> accept:** false-defect-report gate (Part E): 0 application defects reported on clean benchmark
  sites; planted bugs at least 0.9 recall.

### 24. Self-healing
- **Where:**
  - `self_healing.py:327 self_healing_agent`, `545 evidence_targets`, `645 evidence_repair`;
  - `healing_policy.py:132 review_repair`;
  - `healing_regression.py` (drill).
- **Status / Default:** I (bounded by `MAX_HEAL_ROUNDS`).
- **DemoBlaze:** used; **0 proven repairs**.
- **Gaps:** healing cannot repair a test whose state was never observed; it can only re-locate.
- **Improve -> accept:** proven-repair rate measured on seeded locator breaks (Part E) at 0.8 or more, with 0 repairs
  that turn a real failure into a pass.

### 25. Adaptive re-exploration
- **Where:** `coverage.py:183 coverage_continuation_agent` (off unless `QPILOT_CONTINUATION_ROUNDS`; returns to
  `script_generator` only, `graph.py after_continuation`).
- **Status / Default:** **M** (there is no route back to discovery) / off.
- **DemoBlaze:** not used.
- **Gaps:** gaps such as "checkout entry not identified" cannot trigger a targeted exploration.
- **Improve -> accept:** R9.

### 26. Coverage intelligence
- **Where:**
  - `coverage.py:57 model`;
  - `reporter.py:368 coverage_summary` (three separate coverages);
  - `surface_coverage.py`, `coverage_verify.py`, `vision.py:178 coverage`;
  - `registry.py`.
- **Status / Default:** P.
- **DemoBlaze:** used.
- **Gaps:**
  - **sampling inflates route coverage**: `found = visited + not_visited_count` excludes products the swarm left
    and pages a pattern sample left (Part D2);
  - the coverage of states is not measured.
- **Improve -> accept:** R0-b; state coverage after R1.

### 27. Memory and learning
- **Where:**
  - baselines (`change_detection.py:63 baseline_path`, `279 save_baseline_agent`) - **consumed** (incremental runs, saved-test reuse);
  - evidence history (`evidence.py`) - **consumed**;
  - learned item selector / pager (test_design, RCA) - within the run;
  - feature inventory (`inventory.merge`) - **written, not read by the next run**;
  - healing log.
- **Status / Default:** P.
- **DemoBlaze:** the baseline and reuse are the run's own.
- **Gaps:** the next run does not use what earlier runs learned about states, working locators, flaky tests or
  blocked areas.
- **Improve -> accept:** R10: a per-application knowledge file (graph v2 + working locators + known blocks) read by
  discovery and design -> a second run on the same fixture reaches the same coverage at least 30% faster with the
  same verdicts.

### 28. Safety and security
- **Where:**
  - `safety.py` (`is_link`, which now refuses junctions too, redaction, targets);
  - `templates/conftest.py` sandbox (process, network and file audit events, including `_winapi.CreateJunction` and
    PathLike arguments, added in this branch);
  - protected-action rules (`actions.py`, `order_journey.py` PLACE / pay);
  - `privacy.py`, `rbac.py`, approvals.
- **Status / Default:** I.
- **DemoBlaze:** used: the protected modal was respected.
- **Tests / real-world:**
  - tests: `test_windows_links.py` and hundreds of link-refusal tests;
  - real-world: bandit baseline of 29 medium or higher.
- **Gaps:** TOCTOU between a check and the open is pre-existing (accepted risk until S3, Part H8); Windows verification is pending (Part G).

### 29. Cost and performance optimization
- **Where:**
  - `cost.py` (`record`, `live_limits`, `per_case`, `estimate_range`);
  - `llm/coordination.py` (budget reservations across processes);
  - `profiles.py`;
  - `scheduling.py` phase timing;
  - deterministic built-in cases before AI.
- **Status / Default:** I.
- **DemoBlaze:** used (about $0.17).
- **Gaps:**
  - no cost-per-verified-feature metric;
  - no gate on AI calls replacing deterministic coverage.
- **Improve -> accept:** cost and time gates (Part E).

### 30. Reporting intelligence
- **Where:**
  - `agents/reporter.py:1103 reporter_agent`;
  - `report_clarity.py`, `metrics.py`, `story.py`, `excel.py`, `report_pdf.py`;
  - counts split (RCA): script problems / environment / unattributed timeouts.
- **Status / Default:** I.
- **DemoBlaze:** used; reconciliation 71 / 92 / 374.
- **Gaps:**
  - limits and sampling are not shown in one place;
  - route coverage is inflated by sampling (Part D2);
  - the empty input-matrix aggregate (capability 11).
- **Improve -> accept:** R0-a / R0-b / R8.

## C. Strategies and targets

| Strategy | Entry | What works | Gaps |
|---|---|---|---|
| Autonomous (web) | Studio / CLI, no requirements | Full graph; deterministic first, AI optional | State blindness (capability 4); the graph is unused (6); no re-exploration (25) |
| Requirement-driven | Jira execution, `QA_REQUIREMENTS_ONLY=1`, `requirement_tests.py`, `requirements_api.py` | Approved cases are reserved, never cut; typed assertion audit; traceability | AI mapping to steps is grounded only on page evidence; it depends on the same discovery |
| Hybrid | requirements + autonomous (`budget_suite`) | Approved cases first, then designed cases within `MAX_TEST_CASES`; deferred list | Shares the discovery limits; product sampling can hide pages that requirements name (only Thorough lifts it) |
| API | `api_testing.py` (OpenAPI / Swagger smoke, Jira-mapped `ApiTest`s, chains, schema checks) | Real requests, status and schema assertions | Not driven by `api_inventory` (observed calls); no UI-to-API consistency in autonomous runs |
| Android | `android_graph.py` -> `android_pipeline.py` (own agents) | Bounded discovery, scenarios, serial pytest; CI workflow on an emulator | Separate implementation of the same capabilities; parity not measured |
| iOS | `ios.py` (Appium XCUITest) | Environment checks name exactly what is missing (BLOCKED) | Needs macOS + Xcode: not verifiable in this environment |

## D. Limits and sampling (from the earlier DB3 audit, section C2)

1. **Tests isolated from the owner's `.env`: fixed in this branch.**
   - The test session sets `QPILOT_IGNORE_DOTENV=1`, so `config._load_dotenv` skips the installation's `.env`;
   - test: `tests/test_dotenv_isolation.py`, which also covers a child process.
2. **Product sampling is hidden.**
   - `server.py:3855` sets `SWARM_SAMPLE=3` for every non-Thorough run;
   - it is not a profile key: the preview and `effective_config.json` omit it;
   - the Thorough *profile* without the Thorough tick (Jira, API, MCP) still samples.
3. **Route coverage is inflated by sampling.** `reporter.py:374` computes `found = visited + not_visited_count`.
4. **Quick is bounded on purpose.** Its pattern sample (2) is overridden by the swarm sample (3) through
   `swarm.py:26 sample_limit`.

## E. Permanent testing strategy and quality gates

**Principle:** unit tests protect contracts. Accuracy is proven only by runs against applications whose truth is known,
plus a small set of real-world runs. Every change is verified at the cheapest level that can fail for it.

| Level | What | When | Cost |
|---|---|---|---|
| L0 static | ruff, bandit baseline (29), secret scan, `node --check` | every change | seconds |
| L1 Test Impact Analysis | tests that reference the changed modules' symbols (direct-reference selection; the import closure is too wide: 572 / 593 files). Script: `scratchpad tia.py`, to be committed as `scripts/tia.py` | every change | minutes |
| L2 integration | one pipeline slice per stage on a fixture: discovery -> design -> generation -> execution, stub AI | changes to agents or the conftest template | about 5 to 10 min |
| L3 controlled benchmarks | `tests/accuracy_benchmark.py` on demo, classic, admin and travel, **plus a new modal / SPA shop fixture** (modal login, JS cart without a count, modal checkout, hash routes: the DemoBlaze *shape*, no DemoBlaze names) and the planted-bug variants, scored by `backend/accuracy.py` | nightly, and before any merge to dev/scalable-execution | about 30 to 60 min, no AI |
| L4 real-world validation | a fixed panel of public practice applications run with a capped budget (owner-approved, recorded in `runs/validation/`), compared against hand-written expected outcomes | before a release, and only with approval (paid AI) | bounded by `LLM_BUDGET_USD` |
| Full regression | only with explicit approval | release candidates | about 1 h+ |

**Quality gates** (measured by `accuracy.py` + new counters; thresholds start at today's measured values and only
ratchet up):

| Gate | Measure | Source | Target |
|---|---|---|---|
| Discovery recall | known pages / surfaces / states found | truth manifests (`pages`, `features`, new `states`) | pages 1.0; features 0.9 or more; states 0.9 or more |
| Scenario correctness | designed cases that contradict the truth | truth + case expected results | 2% or less |
| Script validity | generated tests that fail for script reasons on a clean fixture | failure categories | 2% or less |
| Workflow completion | truth workflows that run to their last allowed step | truth `workflows` (new) | 0.9 or more |
| Assertion correctness | assertions that hold on clean and fail on the planted bug | clean vs bugged runs | 0.98 or more |
| False defect reports | application defects reported on the clean site | `false_alarms` in `accuracy.py:212` | 0 |
| Planted-bug recall | planted bugs caught | `bugs` in truth | 0.9 or more |
| Coverage honesty | the route denominator includes sampled-out items; limits listed | report vs crawl.json | exact |
| Self-healing | seeded locator breaks repaired with proof; real failures never healed to a pass | seeded breaks | 0.8 or more / 0 |
| Execution time | wall time per benchmark site | `scheduling.py` phases | no more than 1.2 x baseline |
| AI cost | dollars per verified feature; deterministic share of verified features | `cost.py` | not above baseline; deterministic share not falling |

## F. Prioritized roadmap (for approval; nothing implemented)

Principles:
- deterministic first;
- extend the module that owns a capability, with no new agents;
- no site names in `backend/`;
- protected actions stay blocked;
- each item lists its targeted tests and the gate it must move.

| ID | Item | Files | Depends on | Acceptance | Targeted tests |
|---|---|---|---|---|---|
| **R0-a** | Product sampling becomes a profile key, shown and recorded (audit P0-3) | `profiles.py`, `server.py:3830-3858`, `frontend/chat.js`, `frontend/requirements.js` | none | preview = effective = loaded; Thorough profile without the tick opens every product | `test_phase5_execution_profiles.py`, `test_requirements_ui.py`, `test_deep_exploration.py` |
| **R0-b** | Honest coverage + one "Limits of this run" block (audit P0-4) | `agents/reporter.py:368-415, 1419`, `report_clarity.py` | none | 9 products sampled 3 -> 3 / 9 (+6 left by sampling) | `test_report_c3.py`, `test_report_clarity.py` |
| **R0-c** | Benchmarks become gates: commit `scripts/tia.py`; add a modal / SPA shop fixture + truth (with `states` and `workflows`); a nightly job runs `accuracy_benchmark` and fails on a gate regression | `tests/`, `tests/truth/`, `.github/workflows/ci.yml` (scheduled job), `backend/accuracy.py` (states, workflows, false alarms) | none | the baseline numbers are recorded; the job fails when a gate drops | the benchmark itself |
| **R0-d** | Remove the address-sniffing cleanup choice: adapters only by explicit configuration (`ADMIN_PORTAL_URL`) or a registered plugin; fixture adapters move to `tests/` | `data_lifecycle.py:366-493`, its callers, `tests/admin_portal.py` | none | `grep` finds no fixture names or ports in `backend/` (a test guards it) | `test_admin_portal_lifecycle_drill.py`, `test_cart_lifecycle_link.py`, `test_lifecycle*` |
| **R4** | Serialize / group AI flows by the resources they touch (audit P0-1) | `script_generator.py:2935, 3397, 1217`; `templates/conftest.py:1985, 2122` | none | 10 repeated parallel runs give the same verdicts as serial | `test_web_execution_evidence.py`, `test_account_pool_p3.py`, `test_concurrency_link.py` |
| **R2** | Re-read pages a test-account action affects, without relying on link text (audit P0-2) | `observe.py:249`, `agents/discovery.py:2315` | none | modal fixture: cart observed non-empty; checkout modal recorded | `test_observe.py`, new fixture tests |
| **R1** | State model graph v2 (states + action edges) consumed by design, dependencies, coverage | `discovery_graph.py`, `discovery.py:3799`, `test_design.py`, `dependencies.py`, `coverage.py` | R2 | the four consumers fail their tests without the graph; state recall at least 0.9 on the fixtures | `test_discovery_graph.py`, `test_dependencies_p4.py`, `test_phase4_coverage_continuation.py` |
| **R3** | Declared `requires_state` / `leaves_state`; remove the title-regex preconditions | `test_design.py`, `dependencies.py`, `script_generator.py:2894` | R1 | 0 title-regex precondition rules | `test_dependencies_p4.py`, RCA tests |
| **R5** | Deterministic locator scoring + snapshot validation before execution | `script_generator.py:58`, `ai_grounding.py`, `executor.py` | R1 (snapshots per state) | at least 80% of seeded broken scripts caught before the run | `test_web_execution_evidence.py`, `test_ai_grounding.py` |
| **R6** | Typed oracle library (UI + observed API answers) chosen at generation | `oracle.py`, `oracle_bind.py`, `workflow_context.py`, `api_inventory.py`, `script_generator.py` | R1 | assertion correctness at least 0.98; false defects 0 | `test_oracle_bind.py`, `test_oracle_provenance.py` |
| **R7** | Risk-based planning from changes + failure history + gaps | `test_design.py:2768`, `change_detection.py`, `coverage.py` | R0-c | earlier first planted-bug failure on the benchmark | test_design tests |
| **R8** | Input-matrix aggregate reconciled from the results | `reporter.py`, `testdata.py` | none | no empty matrix when data cases ran | report tests |
| **R9** | Coverage-driven targeted re-exploration (route back to discovery, bounded) | `graph.py:89`, `coverage.py`, `discovery.py` | R1 | a "checkout entry not identified" gap triggers one targeted exploration | `test_phase4_coverage_continuation.py` |
| **R10** | Per-application knowledge reused by the next run | `inventory.py`, `discovery.py`, `test_design.py` | R1 | a second fixture run is at least 30% faster with the same verdicts | inventory tests + benchmark |

Order:
1. R0-a to R0-d (make accuracy measurable, the limits honest and remove fixture hard-coding; small);
2. R4, R2 (small, high impact);
3. R1, R3, R5, R6;
4. R7 to R10.

Each item:
- runs L0 + L1 + L2 for itself;
- the L3 benchmark gates any item that touches discovery, design, generation or verdicts;
- no full regression without approval.

P0-3 and P0-4 of the earlier DB3 audit are R0-a and R0-b here. The earlier P0-1 / P0-2 / P1-1 / P1-2 / P1-3 /
P2-1 / P2-2 / P3-1 map as follows:

| Earlier | Here |
|---|---|
| P0-1 | R4 |
| P0-2 | R2 |
| P1-1 | R1 |
| P1-2 | R3 |
| P1-3 | R4 |
| P2-1 | R5 |
| P2-2 | R6 |
| P3-1 | R9 |

### F2. Expected improvements (targets, to be measured, not promised)

Today's accuracy numbers on the benchmark sites have **not been measured**. Recording them is R0-c's first output.
The baselines below are therefore **PENDING**, and each phase states the direction and how it will be measured.

| Phase | Expected effect | Measured by |
|---|---|---|
| R0-a / R0-b | No hidden sampling; route coverage stops over-stating (DemoBlaze-shaped listing: 3 / 3 becomes 3 / 9 + 6 left by sampling) | report vs crawl.json on the fixtures |
| R0-c | Accuracy becomes visible per change: recall, false defects, planted-bug recall, healing, time, cost | the nightly benchmark |
| R4 | Fewer intermittent cart and account failures under parallel workers | 10 parallel runs = serial verdicts |
| R2 + R1 | Stateful surfaces observed (non-empty cart, modal checkout). On DemoBlaze-shaped sites this is the root cause of most of the 13 engine-side failures and of 0 proven repairs | state recall at least 0.9; script-validity failures 2% or less on the modal-shop fixture |
| R3 | Journeys start from a known state instead of defending against whatever the shared account holds | 0 title-regex precondition rules; journeys pass from their declared states |
| R5 | Locator and expectation defects caught before execution instead of becoming "script problems" | at least 80% of seeded broken scripts caught before the run |
| R6 | Assertions prove business outcomes (UI + API) | assertion correctness at least 0.98; false defects 0 |
| R7 to R10 | Faster useful feedback; second runs faster; gaps closed by targeted exploration | first planted-bug rank; second run at least 30% faster; gap closure |

Real-world validation (L4) is run only with approval. It confirms that the fixture gains carry over to a fixed panel
of public practice applications.

### F3. Existing functionality that must be reused (not rebuilt)

| Need | Reuse |
|---|---|
| State observation | `observe.py` `snapshot` / `fingerprint` / `diff` / `explore`, the `revealed_by` chain |
| Graph | `discovery_graph.py` (extend to v2; keep its writers in `discovery.py` and `apply_run.py`) |
| Dependencies | `dependencies.py` (`edges_of`, `levels`, `plan`, `with_failed_prerequisites`) gains state edges |
| Parallel groups | xdist `loadgroup`, `CART_GROUP`, `_pool_groups`, `account_pool.py` |
| Workflows | `order_journey.py` helpers and `workflow_context.py` as the oracle and step library |
| Oracles | `oracle.py`, `oracle_bind.py`, `assert_strength.py`, `requirement_tests.audit_typed` |
| Grounding | `ai_grounding.grounding_problem`, `evidence.py` selection and batches |
| Validation | `script_generator.validate_script`, `_playwright_api_problem`, collect-only |
| Healing | `self_healing.py` + `healing_policy.review_repair` (AST policy unchanged) |
| Coverage | `coverage.py` `model` / `candidates` / continuation agent; `registry.py` |
| Limits | `profiles.py` resolver (preview = effective = loaded) |
| Accuracy | `backend/accuracy.py`, `tests/accuracy_benchmark.py`, the four truth manifests, planted-bug sites |
| Memory | `inventory.py` (merge -> also read), baselines in `change_detection.py` |
| Cost | `cost.py`, `llm/coordination.py` |

### F4. Targeted verification per phase

| Phase | L0 | L1 (Test Impact Analysis) | L2 integration | L3 benchmark | L4 real world |
|---|---|---|---|---|---|
| R0-a, R0-b | yes | profile, report and requirements-UI tests | one fixture run, report checked | demo + classic | no |
| R0-c | yes | accuracy tests | benchmark dry run | **records the baselines** | no |
| R0-d | yes | lifecycle tests + a guard test (no fixture names in `backend/`) | admin-portal fixture run | no | no |
| R4 | yes | generator, conftest template, account-pool tests | 10 parallel runs vs serial on the order shop | demo + modal shop | no |
| R2, R1 | yes | observe, discovery-graph, dependency, coverage tests | modal-shop discovery | all sites | optional, with approval |
| R3, R5, R6 | yes | test-design, generator, grounding, oracle tests | modal shop and order shop end to end | all sites | one panel run, with approval |
| R7 to R10 | yes | their modules' tests | two consecutive fixture runs | all sites | with approval |

There is no full regression for any phase without explicit approval.

## G. Minimal Windows verification checklist (targeted; no full regression)

Run these on the Windows laptop after `git pull` on `dev/demoblaze-rca`, from the repository folder, in a normal
(non-administrator) PowerShell. They take a few minutes in all.

**0. Refresh the axe file.** An existing checkout keeps its CRLF copy until it is checked out again:
```
Remove-Item backend\vendor\axe-core\axe.min.js
git checkout -- backend/vendor/axe-core/axe.min.js
```

**1. One targeted run** covering every platform-specific fix:
```
.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider tests/test_windows_links.py tests/test_account_pool_p3.py tests/test_phase7_ai_coordination.py tests/test_a11y.py tests/test_reports_notify_w12.py tests/test_dotenv_isolation.py tests/test_deep_exploration.py tests/test_requirements_ui.py tests/test_phase5_execution_profiles.py tests/test_loopback_auth_code_sso_drill.py tests/test_loopback_pkce_sso_drill.py tests/test_automation_reuse.py tests/test_dotenv_link.py tests/test_cart_lifecycle_link.py
```

**2. One sample of the link-refusal tests** (the 368 former WinError 1314 errors), with Developer Mode as it is
today:
```
.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider tests/test_dotenv_link.py tests/test_lifecycle_link.py tests/test_portal_lifecycle_link.py tests/test_truth_link.py
```

What to look for:

| Fix | Expected on Windows |
|---|---|
| Link capability (`tests/conftest.py`) | The pytest header line says whether symbolic links can be created. With Developer Mode off: no WinError 1314 errors; folder-link tests pass (planted as junctions); file-link tests are SKIPPED with "environment restriction: Windows refused to create a symbolic link ..." |
| Junction refusal (`safety.is_link`, template `_is_link`) | `test_windows_links.py::test_a_real_windows_junction_is_refused` PASSES (it is skipped on Linux) |
| Sandbox junction event | `test_windows_links.py` sandbox tests pass |
| Pool liveness (`_pid_alive`) | `test_account_pool_p3.py` 6 passed; `test_a_crashed_workers_lease_is_taken_over_and_written_down` completes in seconds (it was a 120 s timeout) |
| Budget barrier | `test_phase7_ai_coordination.py` 12 passed |
| axe line endings | `test_a11y.py` passes (after step 0) |
| PDF file URL | `test_reports_notify_w12.py` passes |
| `.env` isolation | `test_dotenv_isolation.py`, `test_deep_exploration.py`, `test_requirements_ui.py`, `test_phase5_execution_profiles.py` pass with your real `.env` present |
| Loopback SSO drills | Pass, or fail with the failing step named in the message (send that message back: the cause is still unconfirmed) |

**3. Phase 1 additions** (S1 / S2 have Windows-only branches that Linux cannot exercise):
```
.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider tests/test_s2_setup_commands.py tests/test_s1_safe_url.py tests/test_r0b_coverage_honesty.py tests/test_h9_tia.py tests/test_h7_benchmark_gates.py
```
Expected: all pass. `test_s2_setup_commands.py` covers the Windows `.cmd` / `.bat` branch (the only place a shell is
used); a project whose install command is `npm install` should still install from the Studio's setup step.

A second run with Developer Mode switched the other way is **not** required. It would only show that file-link tests
run instead of skipping. Do it only if step 2 shows an unexpected skip or error.

## H. Amended roadmap (owner review of 2026-12-07; supersedes the order in Part F)

The owner approved the direction of Part F (R0-a to R10) with ten amendments. They are written in below as changes to
existing items or as new items, with the IDs kept stable. **Nothing in this part is implemented.** Implementation starts
only after the amended plan is approved.

**Objective:** a universal autonomous testing platform for any web, API or mobile application, not an e-commerce
engine. DemoBlaze is one piece of evidence, not the target.

### H1. Universal application intelligence (amendment 1)

What exists today:
- discovery classifies surfaces through generic signals (roles, ARIA, forms, tables, dialogs);
- the workflow knowledge is mostly shop-shaped: `order_journey.py`, `workflow_context.py` (cart, totals, orders) and
  the shop strategies;
- the non-shop fixtures are `tests/truth/admin_portal.json` (an admin / HR-style portal) and
  `tests/truth/travel_site.json` (booking).

The weakness: there is no domain-neutral model of a business workflow. When no shop template matches, the system falls
back to page-level cases.

| ID | Change | Acceptance | Verification |
|---|---|---|---|
| **R1-u** (part of R1) | Workflows are inferred from the state graph: entity created -> listed -> viewed -> edited -> removed, request -> approval, search -> select -> book, and so on. The inference uses observed state changes, not domain words. The shop helpers become one *library* of workflow templates, consulted after inference, never instead of it | On the admin-portal, travel and a new CRM-style fixture: at least 0.8 of the truth workflows are found with no template for that domain. Shop fixtures keep their current recall | L3 benchmark; a unit test runs the inference with the shop library unloaded |
| **R1-g** (guard) | A test fails when `backend/` names a fixture, a public practice site or a domain-only term outside the template libraries | 0 hits; the allow-list is the template-library folder only | L1 test |
| **B-fx** (part of R0-c) | Non-shop fixtures: the existing admin portal and travel site, plus one new CRM-style records app (list, detail, edit, role-restricted delete) with truth `states` and `workflows` | Each fixture has truth for pages, features, states, workflows and planted bugs | The benchmark itself |

No application-specific code is added. Domain vocabularies, if any are needed, are data files with tests, never
branches in the engine.

### H2. Advanced component discovery (amendment 2)

This is the current support, from the code. It extends capability 2 (feature discovery). Every row that is not
"supported" must be disclosed in the report's "Limits of this run" block (R0-b).

| Component | Today | Where | Gap |
|---|---|---|---|
| Dynamic modals / dialogs | Supported when they open from a recognised opener; protected modals are recorded and blocked | `discovery.py` openers (around line 469); `observe.py` | A modal opened only by an account action is not re-observed (R2) |
| Iframes | Same-origin frames walked | `discovery.py:600`, `discovery.py:1315` | Cross-origin frames: listed only. Depth of nesting: not measured |
| Shadow DOM | Open shadow roots walked; closed roots reported as unsupported, never guessed | `discovery.py:257-263`, `discovery.py:813-817` | None beyond closed roots (a platform limit) |
| Autocomplete / combobox | Detected (ARIA, `list`, class words); type-then-pick in generated tests | `discovery.py:465-479` | Server-driven suggestions: no wait on the network answer |
| Native and custom dropdowns | Native `select` supported; custom dropdowns detected through openers | `discovery.py`, `script_generator.py` | Option lists are not part of the recorded state |
| Virtualized lists | **Not supported** (no reference in `backend/`) | none | Items outside the rendered window are not seen, so counts are wrong. Must be disclosed |
| Infinite scroll / lazy loading | Auto-scroll until the height stops growing; lazy signals counted | `observe.py:280-291`; `discovery_surface_matrix_drill.py` | Bounded by a fixed number of rounds; the bound is not reported |
| Dynamic tables | HTML and div tables read | `page_inventory.py`; F6 helpers | Sorting and filtering are not modelled as state changes |
| Pagination | "Next" / `rel=next` / pager classes detected | `discovery.py:550-552`; `page_inventory.py:97` | Page 2 onwards is not always walked; not disclosed |
| Tabs | `role=tab`, Bootstrap tabs | `discovery.py:486-530` | Tab panels are not separate states |
| Accordions | `summary`, `aria-expanded` + `aria-controls` | `discovery.py:533`; `page_inventory.py:82` | Same as tabs |
| Icon-only controls | Named through `aria-label` / `title` | `discovery.py`, `page_inventory.py` | Unnamed icon buttons are counted but get no meaningful name |
| Drag and drop | Draggables and drop targets detected; checks generated | `discovery.py:582-585` | Canvas-based drag: not supported |
| SPA transitions | `pushState` / `replaceState` / `hashchange` recorded | `discovery.py:1919-1922` | Routes are recorded, but the state behind a route is not (R1) |

| ID | Change | Acceptance | Verification |
|---|---|---|---|
| **R2-b** (Phase 2, with R2) | A component capability matrix recorded per run (supported / partially supported / unsupported, with counts). Virtualized lists are detected (a scroll container whose child count stays fixed while its content changes). Pagination and lazy-load bounds are recorded. Tab and accordion panels become states for R1 | A fixture page per row of the table. Every row is reported as supported or disclosed; 0 silent omissions; virtualized-list fixture: "partially supported: N of M items seen" | L1 discovery tests; L2 fixture discovery; the existing `discovery_surface_matrix_drill.py` extended |

### H3. Script validation (amendment 3; strengthens R5)

What exists today:
- `script_generator.validate_script` (`script_generator.py:58`) checks syntax, the allowed imports (`ALLOWED_IMPORTS`,
  line 41) and the presence of tests;
- `_playwright_api_problem` (line 125) rejects unsupported Playwright calls;
- the executor runs a collect-only pass (`executor.py:736`);
- `ai_grounding.grounding_problem` rejects text that was never observed.

| Check | Today | R5 adds |
|---|---|---|
| Syntax | yes | none |
| Imports | yes (allow-list) | none |
| Undefined names | no | AST scope check (names used but never bound, attributes of unknown helper modules) |
| Unsupported automation APIs | yes (Playwright) | the same list for the Appium and REST templates |
| Locator ambiguity | no | each locator checked against the recorded DOM snapshot of its state: 0 matches or more than 1 is an error |
| State prerequisites | partly (title-based) | each test's `requires_state` must be reachable in the graph (R3) |
| Assertion validity | partly (`assert_strength.py`) | each assertion must refer to an observed value or a typed oracle (R6); assertions that are always true are rejected |
| Safety policies | yes (protected actions blocked at run time) | the same policy checked statically: a test that would submit a protected action is rejected before it is queued |
| Collect-only | yes | none |

**Rule:** a script that fails a deterministic check is never put in the normal execution queue. It goes to the
"not run: invalid script" list with the reason, and is counted in the report. It is not counted as a failure of the
application, and it is not silently dropped.

**Acceptance:**
- every known deterministic error class has a seeded example;
- at least 0.95 of the seeded examples are caught before execution (the earlier target was 0.8);
- 0 invalid scripts reach the queue;
- false rejections on the clean fixtures are 1% or less.

**Verification:** L1 generator tests, a seeded-error corpus in `tests/`, and the L3 script-validity gate.

### H4. Autonomous API intelligence (amendment 4)

What exists today:
- `api_inventory.py` (`ApiInventory`) records the calls observed during discovery;
- `discovery.py:854 _ui_api_consistency` and `api_contract.page_consistency` compare response bodies with page text;
- `api_testing.py` runs specified (OpenAPI / Jira) API tests.

They are not connected: autonomous runs neither plan nor assert from the observed API.

| ID | Change | Acceptance | Verification |
|---|---|---|---|
| **R6-b** (Phase 3, with R6) | Each UI action edge in the graph carries the requests it caused (method, path pattern, status, response shape) | At least 0.9 of the fixture actions that call an API have their request linked | L2 on the order-shop and CRM fixtures |
| **R6-c** | Generated API scenarios from observed evidence: replay only of **safe, read-only** requests (GET / HEAD) to the same origin with the test account's own session. Schema and status checks; UI-vs-API value checks | Scenarios only for observed endpoints; 0 requests outside the allow-list | L1 policy tests + L2 |
| **R6-d** | UI and API business-state consistency as a typed oracle (for example: the cart count shown equals the API's item count; a record saved in the UI is returned by its list endpoint) | Planted UI/API mismatch bugs caught at 0.9 or more; 0 false mismatches on the clean fixtures | L3 planted bugs |

Hard rules:
- no replay of POST / PUT / PATCH / DELETE without an explicit, recorded owner approval for that endpoint;
- no replay with another user's tokens;
- no calls to other origins;
- protected operations (payment, account deletion, outbound messages) are never sent;
- credentials and tokens are redacted from every stored request.

### H5. Cross-platform intelligence (amendment 5; Phase 5)

Shared contracts. These are data shapes only: each platform keeps its own engine (Playwright for web, Appium for
Android and iOS, `api_testing.py` for REST).

| Contract | Web | REST API | Native Android | Hybrid Android | iOS |
|---|---|---|---|---|---|
| Discovery inventory | `discovery.py` | OpenAPI + `api_inventory` | `android_graph.py` | `android_web.py` | `ios.py` (planner) |
| Semantic understanding | P | P (spec) | P | P | P |
| State graph | P (v1 graph, R1 makes v2) | M | P (screen graph) | P | M |
| Prerequisites | P (title-based) | P (chains) | P | P | M |
| Workflow planning | P (shop templates) | P (chains) | P | P | P (planner) |
| Script validation | P (H3) | P | P | P | P |
| Execution | I | I | I | I | I on macOS only (not verifiable here) |
| Assertions | I (typed audit) | I | I (typed audit) | I | I (typed audit) |
| Coverage | I | P | P | P | P |
| Adaptive re-exploration | M (R9) | M | M | M | M |

The cells are from the module audit in Parts B and C. A parity measurement replaces them in X2.

| ID | Change | Acceptance |
|---|---|---|
| **X1** | One versioned schema for inventory, state graph, scenario, validation result, assertion and coverage, written by every platform's existing pipeline through adapters | Every platform's run writes files valid against the schema (schema tests); no engine rewritten |
| **X2** | Parity report generated from the schema files: each cell above becomes measured | The table is produced by a script, not written by hand |
| **X3** | R1 / R3 / R5 / R9 consumers read the shared graph, so mobile benefits without a second implementation | Android fixture: the same consumers' tests pass on the Android graph |

The iOS verification needs macOS and Xcode. It stays **pending** on the owner's hardware.

### H6. Safe memory and learning (amendment 6; strengthens R10)

The knowledge file is keyed by:
- application identity (origin + a fingerprint of the stable structure);
- the application version when it can be detected (build headers, asset hashes, an explicit version input);
- the workspace and the tenant.

Rules:
- knowledge from another tenant or workspace is never read (a test proves it);
- a version or fingerprint change invalidates the affected entries;
- a locator that fails twice in fresh runs is marked stale and is not used to heal;
- stored knowledge is redacted (no credentials, tokens or personal data), with the same redaction as reports;
- **historical results are never reported as current results.** Knowledge only orders and speeds up work. Every
  verdict in a report comes from execution evidence of that run.

**Acceptance:**
- a second run on the same fixture is at least 30% faster with identical verdicts;
- after a planted version change, 0 stale entries are used without re-verification;
- the cross-tenant read test fails closed;
- 0 secrets are in the knowledge files (secret-scan test).

### H7. Accuracy benchmarks (amendment 7; strengthens R0-c)

Three modes, chosen per run and written in the result:

| Mode | How | When | Cost |
|---|---|---|---|
| Deterministic | `LLM_PROVIDER=none` (what `tests/accuracy_benchmark.py` does today) | every night; every engine change | none |
| Recorded AI | A new opt-in replay provider: answers are read from recorded files keyed by a prompt hash. A missing recording is an error, never a live call. The recordings come only from an approved live run | nightly, after recordings exist | none |
| Approved live AI | A real provider, with `LLM_BUDGET_USD` capped and an owner approval recorded in `runs/validation/` | only with approval | capped |

Fixtures:
- e-commerce: demo store, classic shop, big store, the order-lifecycle shop and the new modal / SPA shop;
- other domains: admin portal, travel site and the new CRM-style app.

Measures (each one per site and per mode):

| Measure | Source |
|---|---|
| Feature recall | truth `features` |
| State recall | truth `states` (new) |
| Scenario correctness | truth expected results |
| Script validity | H3 corpus and run failure categories |
| Workflow completion | truth `workflows` (new) |
| Assertion correctness | clean vs planted runs |
| False defects | `accuracy.py` false alarms |
| Planted-bug recall | truth `bugs` |
| Healing accuracy | seeded locator breaks; real failures healed to pass must be 0 |
| Coverage honesty | report vs `crawl.json` |
| Execution time | phase timings |
| AI cost | `cost.py` |

**Baselines first.** The deterministic baselines are recorded and committed before any Phase 2 change. The
recorded-AI baselines are recorded once recordings exist. A live baseline is taken only with approval.

### H8. Security (amendment 8)

The 29 Bandit findings (medium and high; `bandit -r backend -ll`, vendor excluded) are classified here. None are new
in this branch.

| Rule | Count | Where | What it is | Classification |
|---|---|---|---|---|
| B602 shell=True | 2 (high) | `agents/setup_agent.py:119, 257` | Runs the project's own install and start commands, given by the owner or detected from the project (for example `npm install`, which is `npm.cmd` on Windows) | **Accepted risk, with controls:** the commands come from the owner's own project, never from a web page or AI output. Remediation S2: parse into an argument list where possible, and keep a shell only for the Windows `.cmd` case |
| B310 urlopen | 17 | `oidc_jwt.py:85, 93`; `studio_oidc_callback.py:341`; `data_lifecycle.py:397, 458`; the drills (`loopback_*_sso_drill.py`, `ops_soak_drill.py`, `android_appium_product_matrix_drill.py`, `demo_store_cart_lifecycle_drill.py`) | Fixed `http(s)` URLs: a configured identity provider, loopback fixtures, a configured admin portal | **Accepted risk:** the schemes are http/https only. S1: one shared helper that refuses other schemes, so the rule is enforced in one place. `data_lifecycle.py` goes away with R0-d |
| B608 SQL strings | 9 | `pg_tenancy.py:29, 57, 90, 99`; `postgres_drill.py:87, 105, 154`; `forms.py:500-501` | `pg_tenancy` builds SQL for `psql` with quote-doubling. `forms.py` is a false positive: a Playwright template string, not SQL | **Remediate (S1)** for `pg_tenancy`: use `psql -v` variables (`:'name'`) instead of interpolation; quote-doubling is correct but fragile. `postgres_drill` is test tooling with constant values: accepted. `forms.py`: false positive, documented |
| B102 exec | 1 | `workflow_context.py:171` | Runs the module's own constant source, which is also shipped into generated tests | **Accepted risk:** constant source, no outside input; unit-tested |
| Total | 29 | | | Baseline stays 29 until S1 / S2 lower it; the gate fails on any new finding |

**Known TOCTOU limitation.**
- The link checks (`safety.is_link`, `finalization.path_unless_linked` and the template `_is_link`) test a path, then
  open it.
- A local process that swaps the file for a link between the check and the open defeats the check.
- **Risk:** it needs a local attacker with write access to the run folder. That attacker can already change the run's
  files, so it is low on a single-user machine and higher on a shared host.
- **Plan S3:** on POSIX, open with `O_NOFOLLOW` (and `openat` relative to a directory handle where possible), then check
  the opened file. On Windows, open with `FILE_FLAG_OPEN_REPARSE_POINT` and refuse a reparse point after the open.
- Until S3 is done, it is an **accepted risk**, documented here and in capability 28.

**Preserved and unchanged:** protected-action blocking, the privacy and redaction controls, the human approvals (Jira
writes, visual baselines, destructive actions), the `.env` handling and the healing AST policy.

| ID | Change | Acceptance |
|---|---|---|
| S1 | One safe-URL helper; `pg_tenancy` through `psql` variables | Bandit 29 -> 10 or fewer (17 urlopen calls go through one helper; 4 tenancy queries use variables); tenancy tests pass |
| S2 | Setup commands as argument lists (shell only for `.cmd` on Windows) | B602 2 -> 0 on POSIX code paths; setup tests pass |
| S3 | No-follow opens (POSIX) and reparse-point refusal after the open (Windows) | A race test (swap between check and open) is refused on Linux; Windows: pending, on the owner's laptop |

S1 and S2 run in Phase 1 (they are small). S3 runs in Phase 2.

### H9. Optimized testing strategy (amendment 9)

L0 to L4 are retained (Part E). Test Impact Analysis (L1) is strengthened. It is committed as `scripts/tia.py` in
Phase 1.

| Dependency kind | Today (scratch script) | Amended |
|---|---|---|
| Direct symbol references | yes | yes |
| Indirect (A uses B, B changed) | no | Transitive closure over the symbol-reference graph, with a depth limit, so it does not become the import closure (572 / 593 files) |
| Templates (`backend/templates/*`, generated-code strings) | no | A map from template to the tests that render or run it |
| Configuration (`config.py`, `profiles.py`, env keys) | no | Changed keys -> the tests that read them (by key name) |
| Dynamic imports (`importlib`, string module names) | no | Scanned as references |
| Shared contracts (JSON schemas, truth files, report shapes) | no | A schema change selects every reader and writer |
| Duplicate runs | no | Results are cached by (commit tree hash + selection hash + environment class). An unchanged commit is not tested twice; a cached pass is reported as cached, with its date |

**Policy:**
- a normal change gets L0 + L1, plus L2 for agents or the template, plus L3 for discovery, design, generation or
  verdict changes;
- broader verification needs a written reason;
- there is no full regression after each item, and no full regression without approval.

**Acceptance:**
- on the last 20 commits, the selection includes every test that failed in the full runs of those commits (no missed
  failure);
- the selection is at most 35% of the suite on average.

### H10. Acceptance and traceability (amendment 10)

Every capability maps to an item, or to a documented deferral.

| # | Capability | Items | Phase | Gate / verification |
|---|---|---|---|---|
| 1 | Application inspection | R2, R2-b | 2 | discovery recall; component matrix |
| 2 | Feature discovery | R2-b, R1-u | 2, 3 | feature recall |
| 3 | Semantic intelligence | R1-u, R1-g | 3 | workflow recall without templates; guard test |
| 4 | Application state intelligence | R2, R1 | 2, 3 | state recall at least 0.9 |
| 5 | Business workflow discovery | R1-u | 3 | workflow completion at least 0.9 |
| 6 | Application knowledge graph | R1, X1 | 3, 5 | the four consumers depend on it (tests) |
| 7 | Prerequisite intelligence | R3 | 3 | 0 title-regex rules |
| 8 | Dependency management | R3, R1 | 3 | dependency tests on graph edges |
| 9 | Intelligent test planning | R7 | 4 | first planted-bug rank |
| 10 | Test scenario generation | R1-u, R3, R6 | 3 | scenario correctness: 2% or less contradict the truth |
| 11 | Test data generation | R8 | 4 | no empty matrix when data cases ran |
| 12 | Test data isolation | R4, R0-d | 1, 2 | parallel = serial verdicts; guard test |
| 13 | Account management | R4 | 2 | 10 parallel runs = serial |
| 14 | Context management | **Deferred**: implemented (Phase 6 of earlier work). State evidence arrives with R1 and needs no new item | 3 | grounding rejections fall (measured with R1) |
| 15 | Locator intelligence | R5 | 3 | locator ambiguity caught before the run |
| 16 | Automation script generation | R5, R6 | 3 | script validity: 2% or less |
| 17 | Pre-execution script validation | R5 (H3) | 3 | at least 0.95 of the seeded errors caught; 0 invalid in the queue |
| 18 | Assertion intelligence | R6, R6-d | 3 | assertion correctness at least 0.98 |
| 19 | Execution orchestration | R4 | 2 | parallel = serial |
| 20 | Parallel execution intelligence | R4 | 2 | parallel = serial |
| 21 | Runtime adaptation | R9, R1 | 4 | runtime observations appear in the graph |
| 22 | Network intelligence | R6-b, R6-c | 3 | at least 0.9 of API-calling actions linked; 0 disallowed requests |
| 23 | Failure classification | R5, R0-c | 1, 3 | false defects 0; invalid scripts never classified as application defects |
| 24 | Self-healing | R5, H6 | 3, 4 | healing accuracy at least 0.8; 0 real failures healed |
| 25 | Adaptive re-exploration | R9, X3 | 4, 5 | a gap triggers one targeted exploration |
| 26 | Coverage intelligence | R0-b, R9 | 1, 4 | coverage honesty exact |
| 27 | Memory and learning | R10 (H6) | 4 | 30% faster; 0 stale entries used; tenant isolation |
| 28 | Safety and security | S1, S2, S3 | 1, 2 | Bandit trend; race test |
| 29 | Cost and performance optimization | R0-c (cost and time gates), H9 | 1 | cost per verified feature not above baseline |
| 30 | Reporting intelligence | R0-b, R2-b, R8 | 1, 2, 4 | the limits block is complete; matrix reconciled |

**Gaps without an item (documented deferrals):**
- iOS execution verification needs macOS and Xcode (owner hardware);
- canvas-based drag and drop;
- closed shadow roots (a platform limit, disclosed);
- cross-origin iframe content (a browser limit; listed and disclosed).

**Must be preserved in every phase** (each phase's L1 selection includes their tests):
- the existing UI and Studio flows;
- autonomous, requirement-driven and hybrid modes;
- the Jira and Confluence integration;
- API testing;
- Android and iOS.

### H11. Implementation order (amended)

| Phase | Items | Exit criterion |
|---|---|---|
| 1. Accuracy and reporting foundation | R0-a, R0-b, R0-c (with H7 modes, B-fx fixtures, the TIA of H9), R0-d, R1-g, S1, S2 | Deterministic baselines committed; sampling visible; honest coverage; guard tests green |
| 2. Execution reliability and state-aware discovery | R4, R2, R2-b, S3 | Parallel = serial; state recall measured; component matrix in every report; KB-1 observation half closed (no address-only change recorded as a list change) |
| 3. Core application intelligence | R1 (with R1-u), R3, R5 (H3), R6 (with R6-b to R6-d) | Gates in Part E met on all fixtures, deterministic mode; KB-1 and KB-2 closed (the 6 baseline end-to-end tests pass unweakened) |
| 4. Adaptive intelligence | R7, R8, R9, R10 (H6) | Second-run speed-up; re-exploration closes a gap; no stale knowledge used |
| 5. Cross-platform intelligence parity | X1, X2, X3 | A generated parity report; Android consumers on the shared graph |
| 6. Controlled benchmarks and approved real-world validation | recorded-AI baselines; one approved live panel (L4) | Live results within the agreed distance of the recorded ones; cost within the cap |

Each item:
- runs L0 + L1 (and L2 / L3 as in H9);
- needs no full regression unless approved;
- adds no application-specific code;
- makes no paid AI call outside Phase 6 approvals.

## I. Phase 1 implementation status (accuracy and reporting foundation)

Approved by the owner on 2026-12-07 ("Start Phase 1 only"), started from `db9508c`. Phases 2 to 6 are **not** started.
Everything below ran in the Linux cloud checkout, without AI (`LLM_PROVIDER=none`) and without internet sites.

| Item | Status | What changed (before -> after) | Proof |
|---|---|---|---|
| R0-a sampling as a profile key | Done | Before: `SWARM_SAMPLE=3` was a hidden default in `server.py`, not in any profile, preview or report. After: `product_sample` is a profile key (quick 2, standard 3, thorough 0, large 3, custom = your value), resolved by the one resolver, shown in the Studio preview (custom profile: an "Items opened per listing" field), sent with the run and recorded in `effective_config.json` | `tests/test_phase5_execution_profiles.py` (incl. the Studio browser check) |
| R0-b honest coverage | Done | Before: a listing of 9 items sampled to 3 read "3 / 3 pages". After: discovered = visited + not reached + left out by sampling ("3 / 10 (+7 left by sampling)"); the pages are partitioned into verified / tested not verified / inspected not tested / blocked / could not open / not reached / sampled out, and the partition must add up; one "Limits of this run" block lists each limit, its loaded value, whether it was reached and what it left out; `summary.json` carries `run_limits` and `pages_sampled_out` | `tests/test_r0b_coverage_honesty.py`; a real benchmark run of the demo store: 68 pages found, 33 left out by sampling, "24 listed item(s) left by sampling" |
| R0-c / H7 accuracy benchmark | Done (deterministic); recorded-AI and live pending approval | `accuracy.py` measures state recall, workflow completion, script validity, coverage honesty and hash-route pages; `gates()` and `compare()` give one verdict per gate; `tests/accuracy_benchmark.py --site all --ai deterministic|recorded|live`, `--gate`. Replay provider `backend/llm/replay.py`: a missing recording is an error, never a live call; recording needs an approval id | `tests/test_h7_benchmark_gates.py`, `tests/test_h7_replay.py`; baselines in `tests/benchmarks/baselines.json` (below) |
| B-fx fixtures | Done | New: `tests/modal_shop.py` (single-page shop: hash routes, modal log-in / contact / order, JS cart without a count, alert after "Add to cart"; bugs M1-M6) and `tests/crm_app.py` (contacts app as an agent: search, status filter, sort, pagination, notes, 403 for delete and user admin; bugs C1-C6), with truth manifests; `states` and `workflows` added to every existing truth file | fixture tests over plain HTTP, bugs off and on |
| R0-d cleanup selection | Done | Before: `data_lifecycle.choose_remote_delete` picked a fixture's delete adapter by sniffing the site address. After: only an explicit `QPILOT_CLEANUP_ADAPTER` (+ `QPILOT_CLEANUP_URL`) or the legacy `ADMIN_PORTAL_URL` selects a remote adapter; the fixture adapters moved to `tests/lifecycle_adapters.py` | `tests/test_r0d_cleanup_adapter_selection.py` + the lifecycle tests |
| R1-g no fixture names in the engine | Done, with a documented exception | Engine comments name no fixture or practice site; a guard test fails on any new one and ratchets the shop-only words outside the template library | `tests/test_r1g_engine_names_no_fixture.py` |
| H9 Test Impact Analysis | Done | `scripts/tia.py`: symbol, indirect (depth-limited), template, configuration-key, contract and documentation rules; comment- and docstring-only edits select nothing (the code shapes are compared); results cached by tree + diff + selection + environment class | `tests/test_h9_tia.py`; last 20 commits: average selection 21.9% of the suite (limit 35%), all 4 known failure cases selected, none missed |
| S1 safe URLs and SQL variables | Done | 15 `urlopen` calls go through `backend/safe_url.py` (http / https only); the 4 `pg_tenancy` queries use `psql -v` variables (`:'name'`) instead of interpolated text | `tests/test_s1_safe_url.py`, `tests/test_pg_tenancy.py`; on a real throwaway Postgres 16 an injection string was stored literally and a cross-tenant overwrite was refused |
| S2 setup commands | Done | Setup commands run as argument lists on POSIX (`/bin/sh -c` only for the owner's own shell syntax); `shell=True` only for `.cmd` / `.bat` / shell syntax on Windows | `tests/test_s2_setup_commands.py` + setup, OIDC and SSO tests (285 passed) |

**Deviations (disclosed).**
- R1-g: the ~155 drill modules (`backend/*_drill.py`) and the ops helpers still name their fixtures. They are test
  harness kept in `backend/`; the guard excludes them structurally. Shop words outside the template library are a
  ratchet (they may only go down) until R1-u in Phase 3.
- The order-lifecycle shop is not in the accuracy benchmark: it has no truth manifest yet.
- Healing accuracy is not measured (`None`): it needs seeded locator breaks (Phase 3).
- Recorded-AI and live baselines are not taken: they need an approved live run (Phase 6).
- The CI accuracy job does not judge run time (`--skip execution_seconds`): the baseline was measured on other hardware.
- KB-1 and KB-2 are unchanged and stay assigned to Phases 2 and 3.

### I1. Measured deterministic baselines (`tests/benchmarks/baselines.json`)

One serial, hermetic run of every site, clean and with its planted bugs (`--site all --ai deterministic`, 59 min, no
AI, $0). These are the numbers Phase 2 must not lower.

**Hermetic harness (found while measuring).** The first measurement ran `main.py` from the repository folder, so it
loaded the installation's own `.env` (about 70 settings: sampling, actions per page, environment, allowed actions,
cleanup address ...). CI has no such file, so it could never reproduce those numbers. The harness now ignores the
installation's `.env` (`QPILOT_IGNORE_DOTENV=1`, as the test suite already does) and writes items per listing
explicitly as the Standard profile's 3; a test fails if it ever reads the owner's settings again. The hermetic run gave
the same numbers on six sites; on the CRM app one pagination false alarm was hit by two workers instead of one
(3 -> 4 false defects), which is run-to-run variation, recorded in the baselines file.

| Site | Feature recall | Verified | Correctness | Page recall | State recall | Workflows | False defects (clean) | Planted bugs caught | False passes | Script-invalid rate | Coverage honest | Time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| demo store | 1.00 | 0.83 | 0.96 | 1.00 | 0.67 | 1.00 | 1 | 6 / 6 | 0 | 0.00 | yes | 258 |
| classic shop | 0.95 | 1.00 | 0.90 | 1.00 | 1.00 | 1.00 | 1 | 3 / 3 | 0 | 0.00 | yes | 381 |
| big store (2,000 products) | 0.75 | 1.00 | 0.38 | 1.00 | 0.50 | 1.00 | 9 | 3 / 3 | 0 | 0.12 | yes | 618 |
| modal / single-page shop (new) | 0.92 | 0.67 | 0.58 | 1.00 | 1.00 | 0.33 | 2 | 0 / 6 | 3 | 0.08 | yes | 94 |
| admin portal | 0.96 | 0.96 | 1.00 | 1.00 | 1.00 | 1.00 | 0 | 7 / 7 | 0 | 0.00 | yes | 138 |
| travel site | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0 | 6 / 6 | 0 | 0.00 | yes | 128 |
| CRM app (new) | 1.00 | 0.73 | 0.36 | 1.00 | 1.00 | 0.67 | 4 | 0 / 6 | 4 | 0.00 | yes | 105 |

What the weak numbers are (read from the kept runs; all are engine behaviour, none is hidden):
- **Demo store**: its one false defect is TC-1A523F6D ("'Search' changes the list"), i.e. **KB-1**, unchanged.
- **Big store**: the first clean-site measurement ever made (its own test only checks the planted bugs). **Pre-existing,
  not caused by Phase 1:** the same hermetic run on `db9508c` (before Phase 1) gives the same 3 / 8 correct and the
  same 9 false defects, case for case. They are: "Add to cart" not found on a product reached by search (3), the category next-page control not found (3), a
  quantity journey over 180 s (1), and the checkout / guest checkout journeys finding no order button (2).
- **Modal shop**: the log-in opener does not reveal the user field (2 false defects); the category filter passes
  because only "the list changed" is checked (M1 false pass, the KB-1 family); a wrong password that logs in and a
  contact form sent without an e-mail are not caught (M5, M6 false passes); the cart is never filled, so price, total
  and Delete (M2-M4) are never tested.
- **CRM app**: search is tried with a status word the search does not cover, a created contact is looked for on the
  wrong page of a paginated list (twice), a phone field is expected to refuse the text "phone" (4 false defects); C1, C2, C3 and C5 pass
  when they should fail; the empty-name and note bugs are not tested.

**Scorer correction found while measuring.** A planted bug used to count as caught when *any* case of its feature
failed. On the modal shop that credited M5 to an unrelated failure that also happens on the clean site. A bug now
counts as caught only by a failure that says what that bug does (its truth `signature`). On the five older sites this
changes no number; on the modal shop and the CRM app it removes catches that were not real.

### I2. Security and quality gates after Phase 1

| Gate | Result |
|---|---|
| Bandit (`-r backend -ll`, vendor excluded) | **29 -> 9**, all classified: B602 x2 (`setup_agent._spawn`, the Windows `.cmd` branch only; accepted, S2); B310 x1 (`safe_url.safe_urlopen`, the one checked helper); B608 x3 (`postgres_drill`, constant test tooling; accepted); B608 x2 (`forms.py`, a Playwright template string, false positive); B102 x1 (`workflow_context`, constant own source; accepted) |
| ruff | clean |
| Secret scan of the Phase 1 diff and new files | no keys or tokens (the fixtures' own test-account passwords only) |
| Requirements store `runs/.requirements.sqlite` | unchanged (SHA-256 `40f2e957...`) |
| `docs/evidence` | unchanged |
| `final` | unchanged at `1912223` |
| TIA acceptance (H9) | 21.9% of the suite on average over the last 20 commits (limit 35%); 4 / 4 known failure cases selected, 0 missed |

**Testing done (no full regression).** TIA selects 245 test files at depth 1 (41%) for the whole Phase 1 diff, because
Phase 1 changes shared engine code (discovery, the script templates, the AI layer, the server, the swarm, the reporter).
A targeted subset was run instead: 246 browser-free files' tests (245 passed, 3 skipped; the one failure was the R1-g
guard catching a new shop word in a comment, fixed) + 244 browser tests of the changed engine paths (all passed) +
77 Studio UI tests (all passed, including the new items-per-listing check) + the S2 / setup / OIDC / SSO set (285
passed) + the 7-site benchmark twice. **Not run:** the rest of the TIA selection and every `slow`-marked test other
than the benchmark itself.

**Remaining limitations.**
- A run started from the command line without `SWARM_SAMPLE` still opens every listed item (`config.py` default 0);
  the Studio, its preview, the API and the benchmark use the Standard profile's 3. The report always shows the value
  the run really loaded. Unifying the command-line default changes command-line behaviour, so it is left for approval.
- Windows: S2's `.cmd` branch and the junction checks run only there (Part G, step 3).
- The CRM false-defect count varies by one between identical runs (one pagination false alarm per worker that meets it).

## J. Phase 2 and later: implementation tracker

From Phase 2 on, status, files, evidence, commits and limitations per item are kept in one place:
[QPILOT_IMPLEMENTATION_TRACKER.md](QPILOT_IMPLEMENTATION_TRACKER.md). Phase 2 summary: R2 (typed list-change
observation, address-only changes never a list change, re-read of pages an account action affects), the list half
of R6 (the check asserts only the observed kind of change), R2-b (component capability matrix in every report), R4
(resource groups from each generated test's AST; parallel = serial measurement pending), S3 (no-follow opens; Linux
race test), and one sampling default for the command line, Studio, Jira and MCP. KB-1 is closed; KB-2 stays in Phase 3.
