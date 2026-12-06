# Qpilot feature gap audit and roadmap

**Baseline:** `dev/scalable-execution` at `ee7a90e`, 5 December 2026. `final` is at `1912223`. Full regression at this commit: 3029 passed, 0 failed, 48 skipped (see `STATUS.md`).

**Method:** every capability in the "Advanced Universal Testing Engine" request was searched in `backend/`, `frontend/`, `tests/`, `.github/workflows/` and `docs/`. The search used keywords, followed by reading the module that matched. No code was changed for this audit.

**Status meanings.** "Verified" means verified on a **local fixture, by automated tests**. It never means verified on a live site, a real device or a real AI.

| Status | Meaning |
|---|---|
| **VERIFIED** | Implemented and covered by passing automated tests. Real-browser tests on local fixtures where the feature is web. |
| **IMPLEMENTED** | Implemented, but not verified the way it would really run: only unit tests or fake drivers, or real execution needs a device, a live service or an opt-in. |
| **PARTIAL** | Some of the capability exists. The missing part is named. |
| **MISSING** | No implementation found. |
| **BLOCKED** | Needs something external this environment does not have: a device, macOS, a hosted service, a paid account. |
| **N/A** | Not applicable to this product. |

Where `docs/ECOMMERCE_CAPABILITY_AUDIT.md` already classifies a shop feature with evidence, this document refers to it rather than repeating it.

---

## 1. Confirmed defects and policy conflicts found by this audit

Each item below conflicts with the request's own rules. They are small, isolated fixes.

| # | Finding | Evidence | Why it matters | Proposed fix |
|---|---|---|---|---|
| D1 | **Performance numbers are mislabelled.** The value reported as `largest_contentful_paint_ms` is the median page **load time**, not LCP. | `backend/portfolio_capture.py` `_performance()`: `"largest_contentful_paint_ms": statistics.median(times)` | The rule is to distinguish real metrics. A report would show an LCP that was never measured. | Measure LCP and CLS with `PerformanceObserver` during discovery. Report LCP and CLS as **unknown** when not measured; never derive them from load time. |
| D2 | **Run-time Jira issue creation has no human approval.** When `JIRA_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN` and `JIRA_PROJECT` are set, the `integrations` agent creates Bugs at the end of every run. | `backend/integrations.py` `create_jira_issues()`, called from `integrations_agent()` | The rule says Jira writes need explicit enabling **and** human approval. The approval-gated path already exists in `backend/atlassian/writeback.py`, which needs `QPILOT_JIRA_WRITEBACK=1`, a separate write token and a named approver. | Turn the run-time path into **proposals** stored for the existing write-back approval queue. It sends nothing itself. The existing `.env` keys keep working, but only as "propose". This changes behaviour, so it needs your approval (see Q2). |
| D3 | **Visual auto-approve exists.** `VISUAL_AUTO_APPROVE=true` accepts every new look of a finished run. | `backend/visual.py` docstring, `keep_new_looks()` | The rule says never accept visual changes automatically as the new baseline. It is off by default and documented as being for CI after an intended redesign. | Keep it off. Either remove it, or require a reviewer name and record it in the audit log. Your choice (Q3). |
| D4 | **The P1 proposal in `docs/ORCHESTRATION_DESIGN.md` is unsafe as written.** It runs `change_detection`, `visual_check` and `test_design` in parallel. | `agents/test_design.py` reads `state["changes"]` (incremental mode). Every agent returns the **cumulative** `log` list (for example `visual.py` `return {"visual": …, "log": log + [msg]}`). | `test_design` must wait for `change_detection`. Two parallel branches writing `log` at the same step raise a LangGraph update conflict. Without a merge rule, the log would be duplicated. | Corrected design in §4 P1. |

The 238 ruff S and 328 Bandit findings from the previous pass were reviewed again: no new confirmed issue. The accepted `shell=True` finding is discussed in §3.17.

---

## 2. Feature gap matrix

### 2.1 Universal engine and orchestration (request §3, §4, §18)

| Capability | Status | Evidence | Limits / gap |
|---|---|---|---|
| No site-specific code in the engine | VERIFIED | Discovery (`agents/discovery.py`), `features.py` `page_type` / `page_features`, `order_journey.py` (generic) | Fixtures live only in `tests/`. |
| Discover before designing | VERIFIED | `graph.py` `build_graph`: setup → discovery → … → test_design | |
| Central orchestrator (LangGraph) | VERIFIED | `graph.py` `build_graph`, `_traced`; checkpoint resume `main.py --resume` | Sequential stages. |
| Parallel discovery | VERIFIED | `swarm.py`, `swarm_queue.py` (SQLite frontier), `queue_backend.py` (Redis optional) | Redis path skipped here (no server). |
| Parallel execution | VERIFIED | `agents/executor.py` (pytest-xdist workers); `profiles.py` `test_workers` | Cart and order tests are serialised in `xdist_group("cart")` (`script_generator.CART_GROUP`). |
| Parallel independent **agent stages** (P1) | MISSING | — | Design in §4. |
| Streaming design → script → execution (P2) | MISSING | — | Design in §4. |
| Account-isolated parallel workflows (P3) | PARTIAL | `config.test_accounts` (`TEST_ACCOUNTS`) is used for **roles** (`discovery` role pass, `roles.py`). `data_lifecycle.py` gives per-worker synthetic records. | No account lease or worker → account allocation. Design in §4. |
| Test dependency graph (P4) | PARTIAL | `atlassian/prerequisites.py`: edges from Jira links, preconditions, AI or manual; `cycles()` (DFS), `closure()`; `bridge.collect` marks dependants **Blocked**, naming the failed prerequisite | Requirement cases only. Autonomous and hybrid cases have no `depends_on`. No selective rerun of a chain. Design in §4. |
| Live agent activity is real | VERIFIED | `agent_registry.py` → `runs/<run>/agents.json`; `GET /api/runs/{id}/agents`; Studio "agents" view | |
| Cancellation, time limits | VERIFIED | `runctl.py`; `POST /api/runs/{id}/stop`; `RUN_TIME_LIMIT_MIN` | |
| Pause for a person (login help) | VERIFIED | `access_help.py`; `GET /api/runs/{id}/pause`, `POST /api/runs/{id}/help` | A general pause and resume of a running suite is MISSING. Resume is per stage (checkpoint). |
| Crash recovery and checkpoints | VERIFIED | `runs/<run>/checkpoint.sqlite` (LangGraph); `swarm_supervisor.py`; durable queue leases | Stage granularity, not per test. |
| Duplicate execution prevention | VERIFIED | `swarm_queue.py` idempotency keys; `redis_queue.py` | |
| Selective reruns | VERIFIED | `recheck.py` (`POST /api/runs/{run}/recheck`); `reuse_tests` / `reuse_from_run` in `RunRequest` | Not dependency-aware. |
| Execution profiles and hard caps | VERIFIED | `profiles.py` (`KEYS`, `PROFILES`, `HARD`); `GET` preview in `server.py` | |
| Approved-case preservation, evidence retrieval, gap continuation, model-aware context, typed assertions, cross-worker budget | VERIFIED (mocked AI) | Phases 1–8, `docs/SCALABLE_EXECUTION.md` | Real AI not verified. |
| Separate reporting of discovered, tested, deferred, blocked, skipped | VERIFIED | `metrics.py` (cross-checked totals), `coverage.py` | |
| Browser and temporary-artifact cleanup | VERIFIED | conftest browser teardown; `finalization.py`; `lifecycle_cleanup` | |
| Memory and CPU limits per run | PARTIAL | Worker count caps (`QPILOT_HARD_TEST_WORKERS`) | No memory or CPU measurement or limit. |

### 2.2 Website testing (request §5)

| Capability | Status | Evidence | Limits / gap |
|---|---|---|---|
| Chromium | VERIFIED | `templates/conftest.py` `pw.chromium.launch` | The only engine used by test execution. |
| Firefox, WebKit | PARTIAL | `compatibility_portfolio_drill.py` (`ENGINES`) opens DemoStore pages in all three; CI `multi-browser-portfolios.yml` (`workflow_dispatch`) | **Generated tests always run on Chromium.** No browser setting. Firefox and WebKit are not installed in this container. |
| Chrome / Edge channels | MISSING | — | Needs `channel=` at launch; Chrome and Edge are not installable here (BLOCKED to verify). |
| Browser selection in the Studio; per-browser results | MISSING | No field in `RunRequest`; no UI control | |
| Desktop and phone viewports | VERIFIED | `discovery.py` phone pass at 390×844 (`set_viewport_size`); `visual.py` desktop 1366 and phone 390×844 | |
| Tablet, laptop, custom, landscape | MISSING | — | Only two fixed sizes. |
| Horizontal overflow, cut-off and covered controls at phone width | VERIFIED | `discovery.py` (JS around line 1708: `scrollWidth`, controls outside the screen or covered) | Recorded during discovery; reported as observations. |
| Overlap and layout changes | VERIFIED | `visual.py` `compare_layout` (missing, added, moved, overlap, height) | Relative to an approved baseline only. |
| Accessibility: missing alt, unlabeled inputs, unnamed image buttons | PARTIAL | `portfolio_capture._a11y_page`, `portfolio_gates.evaluate_a11y` | Static signals from the discovery inventory. |
| Keyboard navigation, focus order, visible focus, keyboard traps, contrast, heading order, ARIA validity, accessible error messages, WCAG rule engine | MISSING | — | No axe-core or equivalent. Choice needed (Q4). |
| Visual regression: baselines, diff image, threshold, dynamic-content exclusion, human approval | VERIFIED | `visual.py` (`compare_pictures`, `VISUAL_PIXEL_PERCENT`, carousel / ad / cookie exclusion, `approve()`); `main.py --approve-visual`; Studio "Approve the new look" | See D3. |
| Visual: per-browser baselines, region masking set by the user | MISSING | — | Baselines are per site and viewport only. |
| Page load time, HTTP status, failed requests | VERIFIED | `discovery.py` (`requestfailed`, status ≥ 400, load time) | |
| Navigation Timing, LCP, CLS, interaction latency | MISSING | See D1 | |
| Performance thresholds | PARTIAL | `portfolio_gates.evaluate_performance` (budgets) | Fed by the mislabelled values (D1). |
| API response times | VERIFIED | `api_testing.py` (`max_ms` per test); `api_inventory.py` records observed calls | |
| Lab vs real-user monitoring | N/A | Qpilot measures in the lab only; RUM is not in scope. | Reports must say "lab". |
| Load and stress testing | N/A (by policy) | — | Not done against external sites. |
| Broken links, HTTP errors, JS console errors, uncaught exceptions | VERIFIED | `script_generator` `all_links_script`, `site_script`; conftest `console_errors`, `pageerror` | |
| Network fault injection (dependency unavailable, stubs, fixed clock) | IMPLEMENTED | `browser_controls.py`, `env_controls.py`, `dependency_fault.py` (staging only, never production) | Unit tests only. |
| Offline mode, slow-network simulation, interrupted requests, retry and recovery checks | MISSING | — | |
| Tabs and pop-ups | VERIFIED | conftest and `self_healing.py` handle `popup` / new pages | |
| Browser dialogs (alert, confirm, prompt) | PARTIAL | `observe.py` records alert text; `android_web.py` handles alerts | No generated test asserts on a dialog. |
| File upload | PARTIAL | `surface_coverage.py` records upload inputs; `script_generator` mentions uploads | Coverage evidence only; no upload journey. |
| File download | VERIFIED | `surface_coverage.py`, `script_generator` (`expect_download`); `tests/admin_portal.py` | |
| Drag and drop | MISSING | 1 mention in `script_generator` | |
| Hover | PARTIAL | `navigation.py` (hover menus) | |
| Iframes, shadow DOM | VERIFIED | `discovery._frame_inventory`; `tests/test_frames_shadow.py` | |
| Date pickers | PARTIAL | `page_inventory.py`, `testdata.py` (date values) | No date-picker widget driver. |
| Dynamic dropdowns, autocomplete | VERIFIED | Previous F3/F4 work: `script_generator` custom dropdowns, type-then-pick | |
| Infinite scroll, lazy loading | PARTIAL | `observe.autoscroll`, `surface_coverage.py` | Discovered; no dedicated assertion. |
| Pagination | VERIFIED | `features._page_links` | |
| SPAs, dynamic components | VERIFIED | `observe.py` observe → act → verify; route changes | |
| Unsupported controls reported, not failed | VERIFIED | Outcome classes (Skipped: unsupported / Blocked) | |

### 2.3 Authentication and accounts (request §6)

| Capability | Status | Evidence | Limits / gap |
|---|---|---|---|
| Login with proof, invalid credentials (one attempt), required fields | VERIFIED | `auth.py` `log_in` (outcomes success / invalid / locked / mfa / captcha / sso …); `script_generator._login_wrong_test` | |
| CAPTCHA, MFA and SSO never bypassed | VERIFIED | `auth.py` outcomes `captcha`, `mfa_required`, `sso_redirect` | |
| TOTP from an authorized test secret | IMPLEMENTED | `auth.totp` (RFC 6238); `TEST_TOTP_SECRET` | Unit tests. |
| E-mail and SMS OTP | PARTIAL | `auth.wait_for_person` (a person types it) | No controlled mailbox fixture. |
| Registration | IMPLEMENTED | `discovery._create_account` (only with allow sign-up) | Off by default. |
| Logout; protected page after logout | PARTIAL | Requirement cases only (`requirement_tests.requires_session_exit`) | Built-in tests never log out. No "protected page after logout" check. |
| Session persistence | VERIFIED | `_journey_test('login')` | |
| Session expiry | PARTIAL | `failure_analysis.py` classifies an expired session | No test that waits for, or forces, expiry. |
| Remember me | MISSING | — | |
| Lockout policy | PARTIAL | `auth.py` detects "locked" (Android app too) | No policy test. Repeated attempts are forbidden on public sites; local fixture only. |
| Password reset, forgot password, e-mail verification | MISSING (protected) | `actions.PASSWORD` protects it | Needs a controlled mailbox fixture. |
| Role-based permissions | VERIFIED | `roles.py` `role_cases` (each role opens the pages of the others); discovery role pass | |
| Profile and settings update persisted | IMPLEMENTED | `forms.py` `_check_crud` (staging) | |
| Address management | PARTIAL | `features.page_type` "addresses"; input-only form journeys | |
| 3 held-out authentication cases | Preserved | Unchanged | |

### 2.4 E-commerce (request §7)

The existing statuses in `docs/ECOMMERCE_CAPABILITY_AUDIT.md` stand: search, filters, sorting, pagination, options, wishlist, cart, coupon, checkout, guest checkout, abandonment, sandbox payment success and decline, duplicate order (form), order lifecycle, cancellation and refund. Only the items still open are listed here.

| Capability | Status | Evidence | Gap |
|---|---|---|---|
| Product comparison | MISSING | — | No compare journey. |
| Reviews and ratings | PARTIAL | Generic tabs only | No assertions. |
| Variant-specific price (price changes with the option) | MISSING | `_choose_options` picks an option but does not compare prices | |
| Maximum quantity | PARTIAL | `site_feature_cases` tries 2 and −1 | No "above the maximum" check. |
| Wishlist persistence after logout and login, across sessions | MISSING | — | |
| Cart persistence (guest → login, across sessions) | MISSING | — | |
| Expired coupon, minimum purchase, multiple promotions, free shipping, coupon removal | MISSING | Only the owner-declared `TEST_COUPON` and an invalid code | Needs declared rules (no guessing). |
| Payment cancellation, timeout, retry, redirect, cash on delivery | MISSING | — | Fixture-only work (OrderShop sandbox). |
| Duplicate payment / order for JS- or API-driven checkout | MISSING | Form resubmission only (`order_journey`) | Fixture variant needed. |
| Partial cancellation, partial refund, exchange | MISSING | Full cancel and return only | |
| Inventory: stock decreases after an order, is restored after cancel or return; variant stock | MISSING | — | Fixture-only (authorized test environment). |

### 2.5 REST API (request §8)

| Capability | Status | Evidence | Gap |
|---|---|---|---|
| OpenAPI 3 / Swagger 2 import (`$ref` resolved) | VERIFIED | `api_testing.load_spec`, `operations`, `_ref`; `tests/test_api_testing.py` | |
| Discovery of calls made by the web app | VERIFIED | `api_inventory.py` | |
| GET / HEAD / OPTIONS; POST / PUT / PATCH with allowed writes; DELETE with explicit permission | VERIFIED | `api_testing.run` (`allow`) | |
| Status, JSON assertions (eq, contains, gte, all_eq …), response-schema validation | VERIFIED | `run_check`, `schema_problems` | Own schema subset, not a full JSON Schema validator. |
| Header verification | PARTIAL | Content type recorded | No header assertions. |
| Auth, dynamic tokens, request chains (`{{name}}`) | VERIFIED | `run(auth=…)`, `_fill` | |
| Authorization negatives (no token → 401/403) | PARTIAL | `explore_tests(authed=…)` | Not systematic. |
| Pagination, filtering, sorting | PARTIAL | `all_eq` filter rule | |
| Required fields, boundaries, negative inputs | PARTIAL | `explore_tests` from documented schemas | |
| Response time | VERIFIED | `max_ms` | |
| Idempotency | MISSING | — | Repeat PUT / DELETE; `Idempotency-Key` on POST (fixture). |
| Webhooks (controlled receiver) | MISSING | — | |
| Contract testing against the spec | PARTIAL | Documented status and schema checks | No spec diff between versions (`schema_diff.py` is for DB schemas). |
| UI ↔ API data consistency | MISSING | — | |
| Requirement traceability | VERIFIED | `ApiTest.proves`, `tests_for_cases`, `to_run_cases` | |

### 2.6 Android and iOS (request §9)

No real device or emulator in this environment. Every Android and iOS row is verified with **fake drivers** (`tests/android_fake_app.py`, `android_fake_site.py`, `ios_fake_app.py`) unless stated otherwise.

| Capability | Status | Evidence | Gap |
|---|---|---|---|
| Native Android (Appium UiAutomator2) | IMPLEMENTED | `android.py`, `android_interact.py`, `android_pipeline.py`; `test_android_device.py` is opt-in `BLOWAI_ANDROID_E2E=1` | Real device BLOCKED here. |
| Hybrid Android / WebView | IMPLEMENTED | `qa_runtime.py` WebView detection; `tests/test_hybrid_android.py` | |
| Android Chrome | IMPLEMENTED | `android_web.py` | |
| Native and hybrid iOS (XCUITest) | IMPLEMENTED | `ios.py` (environment check refuses with what is missing: macOS, Xcode, simulator, Appium xcuitest); `tests/test_ios*.py` | Needs macOS: BLOCKED. |
| Permissions, keyboard, scrolling, gestures, orientation, background / foreground, deep links, screenshots, evidence | IMPLEMENTED | `android_permissions.py`, `android_scroll.py`, `android_interact.py` (rotate, background, hide_keyboard), `android_checks.py` (deep links, cold start), `android_evidence.py` | |
| Network interruption on device | MISSING | No `set_network_connection` / airplane-mode use | |
| Device-specific layouts | PARTIAL | `device_matrix.py` | |

### 2.7 Requirements, Jira and Confluence (request §10)

| Capability | Status | Evidence | Gap |
|---|---|---|---|
| Connection, project discovery, import, incremental sync | VERIFIED (mock Atlassian) | `atlassian/client.py`, `sync.py`, `connection_status.py`; `tests/atlassian_mock.py` | Live Jira was validated in earlier sessions (QPL-3, `docs/JIRA_EXECUTION_VERIFICATION_2026-11-28.md`); not in this phase. |
| Acceptance criteria, Confluence linking, version history | VERIFIED | `atlassian/models.py`, `confluence.py` | |
| Conflict, ambiguity and missing-requirement detection | VERIFIED | `atlassian/analysis.py` | |
| Coverage, impact (changed since last run) | VERIFIED | `bridge.coverage`, `bridge.impacted`; `RunScope.impacted` | |
| Test generation, human approval, approved-case preservation | VERIFIED (mocked AI) | `requirement_tests.py`, `approvals.py`, hybrid reservation | |
| Requirement → test → result traceability, evidence mapping | VERIFIED | Studio "traceability" view; `bridge.collect` | |
| Defect records: title, steps, expected, actual, severity, environment, evidence, requirement links | VERIFIED | `atlassian/defects.py` (one defect per case and failure signature: **duplicate detection**; lifecycle open / resolved / reopened / dismissed) | |
| Jira defect write-back with approval | VERIFIED (mock) | `atlassian/writeback.py` (off by default, 4 conditions, idempotent markers, audit) | |
| Run-time Jira issue creation | Conflict | See D2 | |
| Priority suggestion | PARTIAL | Severity only | |
| Linking to an existing Jira issue (search before proposing) | PARTIAL | Marker search for its own writes | No similarity search across existing bugs. |

### 2.8 Test intelligence (request §11)

| Capability | Status | Evidence | Gap |
|---|---|---|---|
| Positive and negative cases | VERIFIED | `test_design._variants`, `forms.py` `_check_wrong`, `testdata.py` (accept / reject / either) | |
| Boundary values | PARTIAL | `testdata.py` (lengths, numbers); `atlassian/analysis.py` | Not labelled as a technique. |
| Equivalence partitioning, state transitions, decision tables | MISSING | — | Order statuses (`workflow_context.statuses`) could feed a state-transition generator. |
| Risk-based prioritisation | PARTIAL | `observe.action_risk`, reporter risk; `quality_trends.py` raises the priority of repeated failures | |
| Duplicate test detection | PARTIAL | Dedup by name and selector in test design | No semantic duplicate detection. |
| Regression selection | VERIFIED | `bridge.impacted`; incremental mode (`settings.incremental`) | Not by code commit. |
| Flaky detection | VERIFIED | `TEST_RETRIES`, `metrics.py` (`flaky` verdict) | |
| Failure clustering and root cause | PARTIAL | `failure_analysis.py` classification; `run_rules.py` | No clustering across tests. |
| Assertion strength | VERIFIED | `assert_strength.py` (strong / weak / none; a pass with no checks is inconclusive) | |
| Self-healing never weakens checks | VERIFIED | `self_healing.py`, `healing_policy.py` (locator-only, AST check) | |
| AI conclusions with confidence and evidence | VERIFIED | `failure_analysis.py` (confidence); `oracle.py` (AI suggestion is a proposal until accepted) | |

### 2.9 Test data and environments (request §12)

| Capability | Status | Evidence | Gap |
|---|---|---|---|
| test / staging / production modes with gates | VERIFIED | `RunRequest.environment`, `production_confirmed`, `writes_confirmed`, `allow_actions` | |
| Named environments with per-environment base URLs | PARTIAL | Saved targets (J3) | No dev / QA / staging profile set per application. |
| Test accounts and roles | VERIFIED | `TEST_ACCOUNTS`; per-run account fields, never saved | |
| Synthetic data, isolation, cleanup of own records only | VERIFIED | `data_lifecycle.py` (tagged with the run id; refuses production data) | |
| Secrets kept out of Git, logs, screenshots, scripts | VERIFIED | `.gitignore`; `safety.clean_env`, redaction; `api_testing.redact`; `auth.py` (password never logged or screenshotted) | |
| Test data templates | PARTIAL | `testdata.py` field-aware values | No user-defined templates. |

### 2.10 AI providers and budget (request §13)

| Capability | Status | Evidence | Gap |
|---|---|---|---|
| OpenAI, Gemini, Anthropic, Ollama (local), Hugging Face | IMPLEMENTED | `llm/__init__.py`; `server.PROVIDERS` | Real calls not verified in this phase (no paid credits). |
| MCP server | IMPLEMENTED | `mcp_server.py`, `mcp_api.py` | `mcp` package not installed here: 5 tests skipped. |
| Request-scoped provider and model | VERIFIED | `RunRequest.llm_provider` / `llm_model`; `_worker_ai_settings` | |
| Capabilities, context windows, rate limits, retries, cost estimate, crash recovery, persistence | VERIFIED (mocked) | `llm/capabilities.py`, `llm/coordination.py`, `cost.py` | Costs are estimates from list prices. |
| Credential-level budget | VERIFIED (simulated) | `QPILOT_AI_CREDENTIAL_BUDGET_USD` | Scope: one `RUNS_DIR`. |
| Per-run budget without a restart | VERIFIED | `RunRequest.llm_budget_usd`; profile `custom_limits.llm_budget_usd`; the run's own process gets `LLM_BUDGET_USD` | **Capped** by the installation's `LLM_BUDGET_USD` (`config.resolved_budget`). Going above it needs a restart; this is a deliberate ceiling. |
| Per-run worker count, self-healing rounds, run timeout | VERIFIED | `profiles.KEYS` (`test_workers`, `max_heal_rounds`, `run_time_limit_min`) via the custom profile | |
| Per-run max tokens | MISSING | — | |
| Per-run test retries | MISSING | `TEST_RETRIES` is installation-wide | |
| Cost estimate **before** the run | MISSING | The profile preview shows the budget only | |
| Live spending, budget exhausted, deferred and blocked cases | PARTIAL | Studio `costNow` / `costCalls`; final report cost section; deferred and blocked counts | No "remaining" figure or warning threshold during the run. |

### 2.11 Enterprise and CI/CD (request §14)

| Capability | Status | Evidence | Gap |
|---|---|---|---|
| GitHub Actions | VERIFIED (files exist) | `.github/workflows/qpilot.yml` (`main.py --exit-code`), `ci.yml`, Android and multi-browser workflows | Not run from here. |
| GitLab CI, Jenkins | MISSING | — | Template files only (no infrastructure). |
| Webhook-triggered runs | VERIFIED | `POST /api/hooks/run` (`WEBHOOK_TOKEN`) | |
| Scheduled runs | VERIFIED | `POST /api/schedules`, `list_schedules` | |
| Pull request and commit-based selection | PARTIAL | `repo_fix.py`, `repo_publication.py` (reviewed proposals as a PR) | No selection by changed files. |
| Release gate | VERIFIED | `main.py --exit-code` (verdict "Not Ready" fails the job) | |
| JUnit XML, JSON, HTML, Excel | VERIFIED | `executor.py` `--junitxml`; `results.json`; `report.html`; `excel.py` | |
| PDF report | MISSING | — | Playwright `page.pdf()` of `report.html`: no new dependency. |
| Slack | VERIFIED (mock) | `integrations.send_slack` | |
| Microsoft Teams, e-mail | MISSING | — | |
| RBAC, audit log, OIDC SSO, tenants | IMPLEMENTED | `rbac.py` (deny by default), `audit_store.py`, `dashboard_auth.py` (bearer or OIDC), `studio_oidc_callback.py`, `tenancy_store.py`, Postgres tenancy | `rbac.py` says it is an offline helper. Hosted IdP: BLOCKED. |
| Multi-user workspaces | PARTIAL | Requirements workspaces are tenant-scoped (`requirements_api.py`) | The web run Studio is a single local user (`local_only` middleware). |

### 2.12 Studio UI (request §15)

| Section | Status | Evidence | Gap |
|---|---|---|---|
| New run, application type, strategy, provider, model, environment, test account, profile, budget (via the custom profile) | VERIFIED | `frontend/chat.js`, `chat.html`, `workflow.js`; Jira Studio `requirements.html` | |
| Browser selection | MISSING | | |
| Android device selection | VERIFIED | `android-workspace.js` | |
| Requirements, Jira / Confluence, review, approval, traceability, write-back, audit, reports, history | VERIFIED | `requirements.html` views: overview, import, confluence, analysis, builder, reviews, execution, traceability, writeback, audit, reports, history, agents, integrations, explorer | |
| Live execution, live browser frames, agent activity (real events) | VERIFIED | `execution.js`; `GET /api/runs/{id}/live`, `/events`, `/agents` | |
| Dependency visualisation | PARTIAL | Prerequisite graph API (`bridge` graph with cycles) | No graph view (3 mentions in `requirements.js`). |
| Run comparison | PARTIAL | "Compared with the last run" (`chat.js`, change detection) | Only the previous run. |
| Budget: estimate, remaining, warnings | PARTIAL | See §2.10 | |
| Security and privacy settings | VERIFIED | `privacy.py`, privacy panel in `chat.html` | |
| UI quality checks (alignment, console errors) | PARTIAL | `tests/test_frontend_ux.py`, `test_results_layout.py`, previous smoke runs | No full visual audit in this phase. |

### 2.13 Security and privacy (request §17)

| Area | Status | Evidence |
|---|---|---|
| Credentials never stored or logged; per-run only | VERIFIED | `RunRequest` (api_key and passwords per run); `safety.clean_env`; `secret_store.py` (DPAPI on Windows, chmod 600 elsewhere) |
| SSRF: metadata always blocked; private networks blocked for public targets | VERIFIED | `safety.py` `_is_private_ip`, `_is_metadata_address`; `target_check.py` |
| CSRF / DNS rebinding on the Studio | VERIFIED | `server.local_only`: host allowlist, plus the `X-Agentic-QA` header on every write |
| Path traversal, link files | VERIFIED | `finalization.private_file`, `_path_is_linked` checks |
| SQL injection | VERIFIED | Parameterised SQLite; `pg_tenancy` literal fix (previous pass) |
| Prompt injection | VERIFIED | `llm/prompts/untrusted.txt` added to every request; oracle proposals need acceptance |
| Payment, delete and logout gates | VERIFIED | `actions.py` `blocked_reason`; conftest `_payment_target` |
| Generated script execution | VERIFIED | Generated pytest runs in the run folder with a cleaned environment |
| Setup agent shell | Fixed defect + accepted risk | **Fixed (final pass):** a GitHub source (`RunRequest.source`, CLI) could carry shell syntax into `git clone` (the branch was unquoted, the owner inside double quotes: `github.com/a/b/tree/x;cmd`, `github.com/a$(cmd)/b`). Owner, repository and branch now accept only GitHub's character sets and git runs as an argument list without a shell (`tests/test_run_always_reports.py`). **Accepted risk:** `agents/setup_agent.py` `_run` (string commands) and `_start_server` still use `shell=True` for the project's own install / start commands. The commands come from the operator (`START_CMD`, `--start-cmd`) or fixed detected commands (`npm install`, …); the Studio cannot send one (`RunRequest` has no command field). The risk is the project's **own** install scripts, which run unsandboxed (docstring: "Only use repos you trust"). Proposal: container sandbox (§5, needs approval). |

---

## 3. Local fixtures (request §20)

| Requested fixture | Existing | Proposal |
|---|---|---|
| E-commerce | `order_shop.py` (full lifecycle, planted bugs), `classic_shop.py`, `demo_store.py`, `big_store.py` (2,000 products) | Extend OrderShop for payment cancel / timeout, stock, partial refund, JS checkout. |
| HR management | Live OrangeHRM acceptance (opt-in); `admin_portal.py` (admin controls) | Extend AdminPortal with records, roles and statuses. |
| Banking-style (synthetic) | None | New small fixture: accounts, transfer arithmetic, statements (planted calculation bug). |
| SaaS dashboard | `admin_portal.py` | Extend. |
| Authentication | Login in every shop fixture | Extend DemoStore: logout, session expiry, remember me, lockout, reset with a local mailbox. |
| REST API | `tests/test_api_testing.py` local server | Add idempotency and a webhook receiver. |
| Responsive, accessibility | None dedicated | One fixture with planted overflow, focus traps, contrast and label defects. |
| Multi-role | DemoStore roles | Reuse. |
| Payment sandbox simulation | OrderShop sandbox | Reuse. |
| Non-shop domain | `travel_site.py` (flight booking) | Reuse. |

---

## 4. Design review of P1–P4 (needs your approval before implementation)

### P1 — Dependency-aware parallel agent stages

**Correction to the earlier proposal (D4).** The true data dependencies of the web graph are:

```
setup → discovery ─┬─ change_detection → test_design → review_gate → script_generator → execution → …
                   └─ visual_check ──────────────────────────────────────┘ (join before report)
```

- `test_design` needs `changes` (incremental mode), so it must follow `change_detection`.
- `visual_check` writes only `visual`. It can run in parallel with change detection and test design, and must join before `report` (the report shows it), not before scripts.

**Design.**
1. Add a reducer for `log` in `QAState`: `Annotated[list, merge_log]`. It appends only the entries that are new to a branch, so the agents' existing `log + [...]` return style keeps working without double entries.
2. Fan out `visual_check` from `discovery`, and join it at `report` with a LangGraph join (`add_edge([a, b], "report")`).
3. Worker limit: visual check uses its own browser, so the combined browsers are capped (`QPILOT_STAGE_PARALLEL=1` to enable; default off = today's sequential graph).

**Benefit:** the visual check (often minutes on large sites) leaves the critical path.
**Risk:** low to medium. The change is confined to `graph.py` and `state.py`. Each agent's code is unchanged.
**Fallback:** the flag off gives exactly today's graph.
**Tests:** graph-shape tests, a log-reducer unit test, and a real fixture run comparing outputs with the flag on and off.

### P2 — Streaming generation and execution

- **Today:** `script_generator` writes every script, then `executor` runs one pytest-xdist session.
- **Design:** a bounded work queue (reuse `swarm_queue.py`: leases, idempotency keys, a durable SQLite in the run folder).
  - Test design emits cases.
  - The script generator validates each script (the existing syntax / AST checks and `assert_strength`) and enqueues it.
  - A pool of executor workers runs ready scripts in batches.
  - Failure analysis consumes results as they arrive.
- **Backpressure:** the queue size cap pauses generation.
- **Resume:** done keys are skipped.
- **Determinism:** each result records the script hash.

**Risk:** **high**. It replaces the single pytest session that the conftest sandbox, xdist groups, budgets and metrics all rely on.
**Recommendation:** do P1, P3 and P4 first. Then decide on P2 with measurements of where run time is actually spent (`scheduling.record_phase` already records it).

### P3 — Account-isolated parallel workflows

- **Today:** one test account, so cart and order tests are serialised (`xdist_group("cart")`). This is correct.
- **Design:**
  - An `AccountPool`: a SQLite lease table in the run folder. It is fed by `TEST_ACCOUNTS`, extended with a `pool` role.
  - Each xdist worker leases one account at session start (`worker_id → account`) and logs in into its own context and `storage_state`.
  - The cart group becomes `cart-<account>`.
  - With N accounts, up to N cart workers run; with one account, today's serial group is used.
  - Leases are released at teardown and expire if a worker crashes.
  - Accounts are never created automatically. Passwords stay redacted (`safety.py` already redacts `TEST_ACCOUNTS`).

**Risk:** medium. It touches the conftest login fixture and the xdist grouping.
**Tests:** a fixture with 3 accounts and 6 cart tests must give no cross-cart contamination, and every lease must be released.

### P4 — Dependency-aware execution for every strategy

- **Today:** requirement cases have a persistent prerequisite graph with cycle detection and Blocked propagation (`atlassian/prerequisites.py`, `bridge.collect`). Prerequisite steps are **inlined** into the dependant, so each test stays isolated.
- **Design:**
  - Reuse `prerequisites.cycles` / `closure` as a general DAG utility.
  - Add an optional `depends_on` to the test cases of the **autonomous** suite. Example: login → product → cart, where a dependant is skipped as "Blocked by prerequisite" when its prerequisite failed in the same run.
  - Apply the existing `collect` rule to all results (`metrics.py`).
  - Selective rerun: `recheck` of a case also reruns its failed prerequisites.
  - Approval boundaries stay: a prerequisite that is not approved is listed as skipped, never run (as `closure` does today).

**Risk:** low.

---

## 5. Prioritised roadmap

**Wave 0 — confirmed defects (isolated).**
- D1: real LCP and CLS.
- D2: run-time Jira writes become proposals (after Q2).
- D3: per your answer to Q3.

**Wave 1 — backward-compatible functional gaps, each its own validated phase and commit.**

| # | Phase | Main files (reused) | Verification |
|---|---|---|---|
| W1 | Browser choice: `BROWSER` = chromium / firefox / webkit / chrome / msedge for generated tests; Studio select; browser shown in results | `templates/conftest.py` launch; `RunRequest`; `chat.js` | Chromium real. Firefox and WebKit only if they can be installed here; otherwise reported as not verified. |
| W2 | Viewports: desktop / laptop / tablet / phone and landscape, plus custom; the existing overflow / cut-off checks per viewport | `discovery.py` phone pass generalised | Planted responsive-defect fixture page |
| W3 | Accessibility: keyboard focus order, visible focus, keyboard trap, heading order, contrast, labels; automated vs manual-review separated | New `a11y_checks.py` (in-page JS) or vendored axe-core (Q4) | Planted a11y fixture |
| W4 | Performance: Navigation Timing, LCP, CLS, slow and failed requests, thresholds; labelled "lab" | `discovery.py`, `portfolio_capture.py` | Fixture with a planted slow resource and layout shift |
| W5 | Network: offline and slow-network (CDP), interrupted request and recovery, on staging or fixtures only | `browser_controls.py`, `env_controls.py` | Fixture |
| W6 | Dialogs, upload journey, drag and drop, hover | `script_generator` | Fixture pages |
| W7 | Auth: logout + protected page after logout, session expiry, remember me, lockout (local fixture only), reset through a local mailbox fixture | `script_generator._journey_test`, `auth.py` | DemoStore extended |
| W8 | E-commerce: payment cancel / timeout / retry, COD, JS / API checkout duplicate check, partial cancel and refund, exchange, stock decrease and restore, variant price, comparison, persistence after re-login | `order_journey.py`, `tests/order_shop.py` | Planted defects on OrderShop |
| W9 | API: idempotency, webhook receiver, header assertions, systematic 401 / 403 checks, boundary inputs from schema, UI↔API consistency | `api_testing.py` | Local API fixture |
| W10 | Test-design techniques labelled: boundary, equivalence class, state transitions (order statuses), decision tables from declared rules | `test_design.py`, `testdata.py` | Unit tests plus fixture |
| W11 | Per-run budget: max tokens, retries, pre-run cost **range** estimate, live remaining and warning in the Studio; backend-enforced | `profiles.KEYS`, `llm/__init__.py`, `cost.py`, `chat.js` | Mocked AI |
| W12 | Reports and CI: PDF via Playwright, Teams webhook and SMTP e-mail (opt-in, no secrets logged), GitLab CI and Jenkinsfile templates | `integrations.py`, `main.py` | Mock servers |
| W13 | New fixtures: banking-style (synthetic), dependency-graph view in the Studio | `tests/`, `requirements.js` | Real browser |

**Wave 2 — architecture, after your approval of §4:** P1 → P4 → P3 → (measure) → P2.

**Proposals only (external infrastructure):**
- container sandbox for the setup agent;
- hosted SSO;
- multi-user web Studio;
- hosted browser and device farms;
- real-device and macOS validation.

---

## 6. Decisions needed from you

| Question | Recommendation |
|---|---|
| **Q1.** Approve the corrected P1 design, P4 and P3 (in that order)? P2 waits for measurements. | Approve P1, P4, P3. |
| **Q2.** D2: make the run-time Jira issue creation propose-only, going through the existing approval queue? This changes behaviour for anyone who set `JIRA_PROJECT`. | Yes. It matches your rule. |
| **Q3.** D3: remove `VISUAL_AUTO_APPROVE`, or keep it with a named approver recorded in the audit log? | Keep, but require a named approver. |
| **Q4.** Accessibility engine: vendor **axe-core** (MPL-2.0, one JS file, an established WCAG rule set), or Qpilot's own smaller checks (no dependency, fewer rules)? | axe-core for the rule checks, plus own keyboard and focus checks. |
| **Q5.** Firefox and WebKit verification: may I try to install them in this container (`playwright install firefox webkit`, about 200 MB from Playwright's CDN)? If the network blocks it, they are reported as not verified. | Yes. |

## 7. What is not claimed

- No live site, real device, macOS, Windows, real AI, live Jira or Confluence, or real payment was used for this audit.
- "VERIFIED" means local automated tests or fixtures.
- Qpilot does not test every application completely. Coverage depends on credentials, authorization, requirements and a suitable test environment, and the reports show discovered, tested, deferred, blocked and skipped separately.

---

## 8. Implementation status (updated as each phase is validated)

### Wave 0

| # | Status | What changed | Verification |
|---|---|---|---|
| D1 | **Done** | `backend/perf_metrics.py`: Navigation Timing, LCP (`largest-contentful-paint`) and CLS (`layout-shift`) read with `PerformanceObserver` on every discovered page (`page["perf"]`). A metric the browser does not expose is listed as unavailable. The tester's own clock is `page_open_ms`, never an LCP. The performance gate adds a CLS budget (0.1) and lists `not_measured`. | Real Chromium: a stable page (LCP measured, CLS 0) and a planted late banner (CLS > 0.1 fails the budget). Pure tests: no substitution, unsupported APIs reported unavailable. Discovery suites (ClassicShop and login) pass with the new capture. |
| D2 | **Done** | `integrations.create_jira_issues` now only **proposes**, through `atlassian/writeback.propose_run_defect`, into the existing approval queue. Evidence stays with the proposal: run, test case, page, failed check, screenshot path and SHA-256, requirement link. Duplicates are still detected through `jira.json` (fingerprint → proposal). | No HTTP request is made with full Jira credentials. Approval needs a named reviewer. Sending is refused without `QPILOT_JIRA_WRITEBACK=1` and a write token, even after approval (`tests/test_jira_propose_only.py`). |
| D3 | **Done** | `VISUAL_AUTO_APPROVE` is ignored, with a warning in the log. `visual.approve` needs an approver and a reason given at that moment: from the signed-in user, or typed in the Studio form or the CLI. Each approval records the time, run, previous pictures (kept in `visual/history/`) and proposed pictures with SHA-256, and the difference evidence. Records go into the page's index entry, `visual/approvals.jsonl` and the audit log. | Approval without a name or a reason is refused. The full record is checked. Auto-approve no longer moves the baseline. |

**Migration notes.**
- **Jira:** installations with `JIRA_PROJECT` set no longer get issues created by runs. Proposals appear under Studio › Jira › Write-back. To send them, set `QPILOT_JIRA_WRITEBACK=1`, connect Jira, switch write-back on for that connection, and store a write token; then approve and send.
- **Visual:** `VISUAL_AUTO_APPROVE=true` in CI no longer changes the baseline. Approve with `main.py --approve-visual RUN --approver NAME --reason TEXT`.

### Wave 1

Verification is local: Linux container, real Chromium (Firefox and WebKit where stated), local fixtures, no AI or a
mocked AI. Nothing here was verified on a live site, a real device, macOS or Windows, or with a real AI provider.

| # | Status | Commit | Verification |
|---|---|---|---|
| W1 | **Done** - generated tests run in the chosen browser (`BROWSER`: chromium / firefox / webkit / chrome / msedge) and screen size; results name the browser | `5902efc` | `tests/test_browsers.py`: Chromium, Firefox and WebKit (Playwright builds) run here. Branded Chrome / Edge and real Safari not verified. |
| W2 | **Done** - laptop and landscape sizes; layout (overflow / cut-off) checked at the extra sizes | `a9f0160` | `tests/test_browsers.py` planted responsive defect (simulated viewports, not devices) |
| W3 | **Done** - pinned axe-core 4.14.1 (SHA-256 checked) + keyboard / focus checks; automated vs manual review separated | `4c6e63f` | `tests/test_a11y.py` on a planted fixture. Passing is not WCAG conformance. |
| W4 | **Done** - lab performance budgets, slow resources, failed requests (on top of D1) | `4bb4c87` | `tests/test_perf_budgets.py` (lab numbers, one local machine) |
| W5 | **Done** - opt-in network checks: offline, slow, interrupted request, recovery | `c242e48` | `tests/test_network_checks.py` (planted `/bad`, clean `/good`) |
| W6 | **Done** - upload accept-list and confirm-dialog Cancel checks | `922f93c` | `tests/test_interactions.py` |
| W7 | **Done** - opt-in auth checks: logout, dropped session (simulated expiry), persistence, remember me, two accounts, reset via a test mailbox | `29e30f3` | `tests/test_auth_checks.py` on `tests/auth_site.py` |
| W8 | **Done** - payment cancel, interrupted / duplicate orders, stock, personalization, wishlist persistence and price (the same product's list price vs its wishlist price, read at run time), partial return and exchange | `3dbda4b` | `tests/test_shop_w8.py`, `tests/test_order_journey.py` planted defects on OrderShop, with clean controls |
| W9 | **Done** - API idempotency, request dependencies, dynamic values, webhooks | `2128b8a` | `tests/test_api_w9.py` |
| W10 | **Done** - test-design techniques named per case: boundary, equivalence, decision table, state transition | `0b6556a` | `tests/test_techniques.py` |
| W11 | **Done** - per-run AI token and retry caps, pre-run cost **range**, live remaining budget (backend-enforced) | `4d57412` | `tests/test_ai_run_caps.py` (mocked AI) |
| W12 | **Done** - PDF report, Teams and e-mail notifications (opt-in), GitLab CI and Jenkins templates | `148e0b3` | `tests/test_reports_notify_w12.py` (local mock servers; nothing sent externally) |
| W13 | **Done** - synthetic banking fixture; Studio › Dependencies graph of real recorded outcomes | this branch (W13 commit) | `tests/test_bank_w13.py` (clean run all passing, planted off-by-one limit caught; the fixture also exposed and fixed two engine defects: a tagged value longer than a box's `maxlength`, and the input check ignoring a page's pre-selected option); the view checked in real Chromium at 1440 and 390 px: empty, data and error states, no console errors |

### Wave 2

| # | Status | Verification |
|---|---|---|
| P4 | **Done** - prerequisites for every strategy (`backend/dependencies.py`, the generated conftest): declared `depends_on` + the login rule, cycles reported, prerequisite-first scheduling, bounded cross-worker wait, Blocked (not Failed) when a declared prerequisite failed, post-run reclassification, cross-test data sharing, selective rerun with failed prerequisites | `tests/test_dependencies_p4.py`: real Chromium, two xdist workers on the bank fixture (clean and planted broken sign-in), the requirement bridge view and API |
| P1 | **Done, opt-in** (`QPILOT_STAGE_PARALLEL=1`) - the visual check runs in a supervised background thread from change detection until the report; change detection → test design stay in order; execution waits (bounded) for a stage still running and then uses every browser, so the run is never longer than sequential (a first version took a browser away from the whole suite for a 0.3 s overrun - measured, fixed); crash and time-out isolated; resume runs it at the join. A LangGraph fan-out was not used: its supersteps run in lock-step, so a slow branch would still hold the others. | `tests/test_stages_p1.py`: graph shape, log merge, overlap, crash, time-out, resume, browser count, and the same bank fixture run sequentially and in parallel giving identical cases, outcomes, check counts, Blocked set and visual counts |
| P3 | **Done, opt-in** (`TEST_POOL_ACCOUNTS`) - leased accounts per cart test (SQLite lease, dead-process and expiry recovery), own context / cookies / cart per account, waits when short of accounts, never two tests on one account, redacted | `tests/test_account_pool_p3.py`: 3 accounts / 6 cart tests in parallel without contamination, a contamination control (shared account is caught), 1 account serialises, crash recovery, no secret in any output |
| P2 | **Measured, not implemented** - see `docs/ORCHESTRATION_DESIGN.md` § Measurements | awaiting your decision |

### Remaining gaps R1–R10

Verification is local as for Wave 1: Linux container, real Chromium where stated, local fixtures, no AI. Nothing
here was verified on a live site, a real phone, Safari, macOS or Windows.

| # | Status | Commit | Verification |
|---|---|---|---|
| R1 | **Done** - INP-style interaction latency (lab) from the tests' own clicks via Event Timing; `inp_ms` budget | `8d0cddb` | real Chromium on a planted slow handler and a fast control; not real-user INP |
| R2 | **Done** - drag and drop: the item lands and does not vanish; sortable lists reorder with every item exactly once | `7630200` | real Chromium on planted drop / reorder defects with clean controls |
| R3 | **Done** - visual baselines per browser (`VISUAL_BROWSERS`), areas a person masks (`VISUAL_MASK`) | `cb846b3` | Chromium, Firefox and WebKit builds here; approval still required |
| R4–R8 | **Done, opt-in where an order is placed** - stock lowered by an order and restored on cancel (`TEST_STOCK_ORDER`), cash on delivery (`TEST_COD_ORDERS`), product comparison, option prices, a visitor's cart after sign-in, declared promotion rules (`TEST_PROMO_RULES`) | `8c87bce` | `tests/test_shop_r4r8.py`: real Chromium on OrderShop, a clean run and planted defects for each rule |
| R9 | **Done** - response headers per spec, 401 / 403 matrix (`API_AUTH_MATRIX`, `API_LIMITED_TOKEN`), page ↔ own API consistency during discovery, OpenAPI version diff (`api_spec_diff.json`) | `8c87bce` | `tests/test_api_r9.py`: a mock API, and real Chromium for the page ↔ API check |
| R10 | **Done, not verified on a device** - Android network interruption (`ANDROID_NETWORK_CHECK`): Wi-Fi / data off and back, crash / closed / still offline are findings, the network always restored as it was | `8c87bce` | `tests/test_android_network_r10.py`: a mocked adb and driver only |

### Completion items C1–C12 (6 December 2026)

Same verification scope as R1–R10: Linux container, local fixtures, no AI or a deterministic stub AI. **Nothing here
was verified on a live site, a real phone, Safari, Microsoft Edge, macOS or Windows.**

| # | Status | Commit | Verification level |
|---|---|---|---|
| C1 | **Done** - interaction latency waits (bounded) for the browser's report of the last interaction; a missing report is *not collected*, never *fast* | `ae615fd` | real Chromium, repeated runs |
| C2 | **Done** - Studio controls for every opt-in check (shop, visual, performance, network, API, Android, iOS): description, default, validation, capability, effective configuration; tokens are password fields sent with the run only and shown as *set / not set*; order checks stay disabled until staging + test copy + test payment | `ebe5d6f` | `tests/test_run_options_c2.py`; Studio in real Chromium at 1440 px and 390 px |
| C3 | **Done** - the HTML report lists every test case: expected, actual, observed notes, limitations (blocked action, authorization restriction, unsupported, not executed, partial verification, missing evidence), evidence; **safety enforcement is a separate table** from functional verification; the same reading in `test_cases.json` and `.xlsx` (4 new columns); the PDF prints the same page | `d015409` | `tests/test_report_c3.py` (planted partial pass, escaping, HTML = Excel = JSON) |
| C4 | **Done** - drag onto an invalid target (locked area, outside every area) must be refused; before / after screenshots kept as evidence | `890e45a` | real Chromium, planted defects |
| C5 | **Done** - visual baselines keyed by engine, channel, device, window width **and height**, DPR; a changed configuration is *config changed*, never compared as a pixel change; Chrome channel and device profiles (`VISUAL_DEVICES`) | `890e45a` | real Chromium and the installed Google Chrome; **Edge: blocked (not installed)**; iPhone = WebKit profile, not Safari |
| C6–C9 | **Done** - inventory (return restock, max quantity per declared rule), COD limits per declared rule, comparison limit, promotion math; undeclared rules are reported as *needs configuration*, never assumed (`TEST_SHOP_RULES`) | `890e45a` | OrderShop fixture with planted bugs |
| C10 | **Done** - required request headers sent, `Accept` → 406 and wrong `Content-Type` → 415, expired token, per-role access (`API_ROLE_ACCESS`, `API_ROLE_TOKENS`), cross-account access (`API_CROSS_ACCOUNT`), error answers against the documented error schema; tokens redacted | `890e45a` | mock REST API only |
| C11 | **Done, simulated** - Android: network cut during app start, session kept after reconnection, an offline action (declared, never a protected one) done once / refused and said / lost silently / duplicated; each run says *emulator verified*, *real-device verified* or *not verified*; web: stale offline message, Android Chrome via a Chromium device profile; iOS: **unsupported** (reasons and alternatives in `ios_network.json`) | `890e45a` | mocked adb / driver only; Android Chrome simulated in Chromium |
| C12 | **Verified** - with every opt-in check switched on, a requirement-only run designs only the approved cases; hybrid keeps them first and unchanged; autonomous adds the opted-in journey only when it is switched on. One test-design engine for every strategy | `6beddae` | `tests/test_strategies_c12.py` (stub AI) |

## 9. Final feature matrix (after Wave 0, Wave 1, Wave 2 and the remaining gaps R1–R10)

Every capability of the original request that §2 listed as MISSING, PARTIAL or in conflict, with its state now.
**Nothing here is live verified**: "Implemented" means implemented and verified locally (Linux container, real
Chromium / Firefox / WebKit builds where stated, local fixtures, no AI or a mocked AI). Live validation plans:
`docs/LIVE_VALIDATION_PLANS.md`. Rows §2 already marked VERIFIED / IMPLEMENTED are unchanged and not repeated.

| Area | Capability | State | Evidence / what is missing |
|---|---|---|---|
| Orchestration | Parallel independent agent stages | Implemented (opt-in) | P1, `tests/test_stages_p1.py` |
| | Strategies with opt-in checks (requirement-only adds nothing unapproved) | Verified (stub AI) | C12 |
| | Streaming design → script → execution | **Deferred** (your decision, 5 Dec) | P2 measurements in `docs/ORCHESTRATION_DESIGN.md` |
| | Account-isolated parallel workflows | Implemented (opt-in) | P3; no Studio field yet (`.env` only); cleanup uses the main account |
| | Test dependency graph, every strategy | Implemented | P4 + W13 view |
| | Memory and CPU per run | Partial | Measured (P2); no per-run limit |
| Web | Firefox, WebKit for generated tests; browser choice in the Studio | Implemented | W1 (Playwright builds; **real Safari not verified**) |
| | Chrome / Edge channels | Partial | Selectable; visual baselines per channel (C5). Chrome verified here; Edge not installed: **Edge blocked / not verified** |
| | Tablet, laptop, landscape, custom sizes | Implemented | W2 (simulated viewports, not devices) |
| | Keyboard, focus, traps, contrast, headings, ARIA (axe-core) | Implemented | W3; passing is not WCAG conformance |
| | Navigation Timing, LCP, CLS, thresholds | Implemented | D1, W4 (lab numbers) |
| | Interaction latency (INP-style, lab) | Implemented | R1: Event Timing of the tests' own clicks, `inp_ms` budget; Chromium and Firefox measured, WebKit says *not measured* |
| | Offline, slow network, interrupted request, recovery | Implemented (opt-in) | W5 |
| | Upload journey, confirm dialog Cancel | Implemented | W6 |
| | Drag and drop | Implemented | R2 + C4: drop area, sortable lists, invalid targets refused, before / after screenshots |
| | Hover, date-picker widgets, infinite scroll assertions | Partial | discovered / handled, no dedicated assertions |
| | Visual: per-browser baselines, user masking | Implemented (opt-in) | R3 + C5: per engine / channel / device / width × height / DPR, `VISUAL_DEVICES`, `VISUAL_MASK`; a new configuration needs approval |
| Auth | Logout + protected page, dropped session, remember me, two accounts, reset via a test mailbox | Implemented (opt-in) | W7 (session expiry is *simulated*) |
| | Lockout policy | Partial | local fixture only by policy; no repeated attempts on real sites |
| | E-mail / SMS OTP | Partial | a person types it; TOTP implemented |
| E-commerce | Payment cancel, simulated time-out and retry, double submit, script-sent duplicate | Implemented (opt-in) | W8 (`TEST_DUPLICATE_SUBMIT`) |
| | Partial return, exchange | Implemented (opt-in) | W8 (`TEST_AFTER_SALES`) |
| | Stock limit in cart, personalization text, wishlist persistence + price | Implemented | W8 |
| | Stock decrease after an order / restore after cancel | Implemented (opt-in) | R4: `TEST_STOCK_ORDER`, sandbox test order on OrderShop |
| | Cash on delivery, product comparison, variant-specific price, guest → login cart persistence | Implemented | R5–R7 (a COD test order only with `TEST_COD_ORDERS`); OrderShop fixture only |
| | Expired coupon, minimum purchase, multiple promotions, free shipping | Implemented (declared rules) | R8: `TEST_PROMO_RULES`; nothing is guessed. Coupon removal not checked |
| REST API | Idempotency, request dependencies, dynamic values, webhooks | Implemented | W9 |
| | Header assertions, systematic 401 / 403, UI ↔ API consistency, spec diff, 406 / 415, expired token, roles, cross-account, error schema | Implemented | R9 + C10: documented headers + JSON content type; `API_AUTH_MATRIX` / `API_LIMITED_TOKEN` (opt-in); `api_spec_diff.json`; `ui_api_mismatch` crawl issues (price / stated stock). Mock APIs and a local page only |
| Mobile | Network interruption on a device | Implemented (opt-in), **not verified on a device** | R10 + C11: start-up cut, session recovery, offline action outcome; mocked adb / driver only. iOS: unsupported (stated) |
| | Real Android device, iOS (macOS) | **Blocked** here | no device / no macOS |
| Requirements | Run-time Jira issue creation | Fixed (D2) | propose-only, human approval |
| | Similarity search across existing bugs | Partial | marker search only |
| Test intelligence | Boundary, equivalence, decision table, state transition | Implemented | W10 |
| | Semantic duplicate detection, failure clustering | Partial | |
| AI budget | Per-run max tokens and retries, pre-run cost range, live remaining | Implemented (mocked AI) | W11; **real provider not verified** |
| CI / reports | PDF, Teams, e-mail, GitLab CI, Jenkins | Implemented (templates / mock servers) | W12; nothing sent externally; pipelines not run |
| | Selection by changed files | Partial | |
| Studio | Browser selection, dependency graph view, budget estimate and remaining | Implemented | W1, W13, W11 |
| | Controls for the opt-in checks, effective configuration | Implemented | C2 (web, API, Android, iOS) |
| Reports | Per-case expected / observed, limitations, safety apart from functional | Implemented | C3 (HTML, PDF, Excel, JSON) |
| | Multi-user web Studio, hosted SSO | **Deferred** | needs approval / infrastructure |
| Security | Setup agent | Fixed defect + accepted risk | §2.13 (GitHub-source injection fixed; project install commands still run in a shell) |
| | Container sandbox for the setup agent; cloud device farms | **Deferred** | needs approval / infrastructure |
