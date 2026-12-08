# Qpilot — Project Status

## Intelligence roadmap Phase 2: state-aware discovery and resource-safe execution • 8 December 2026

- **KB-1 closed.** An address-only change (`?limit=50`, `?q=`) is observed as `address`, never as a list change; the
  learned-case check asserts only the kind of list change observed (other items / another order / another count).
  The 5 baseline end-to-end failures (`test_classic_shop.py` x2, `test_accuracy.py` x2, `test_order_journey.py`) pass,
  no test changed (one run: 60 passed).
- **Component support** box in every report and `component_matrix.json`: each kind found with its support level, and
  what was not tested and why; virtualized lists read "partially supported: N of M items seen".
- **Resource groups (R4):** generated tests, including the AI's journeys, are grouped by what their own code changes;
  read-only tests stay parallel. Parallel = serial on the demo fixture: 10 rounds, 0 verdict differences.
- **Seven-site benchmark (deterministic):** gates held on all 7 sites against the Phase 1 baselines; false defects
  1 -> 0 on demo and on classic; big (9), modal (2) and crm (4) false defects and the modal / crm planted bugs
  (0 caught) are unchanged and are Phase 3 targets.
- **S3:** result files are opened without following links (Linux race test passes; Windows pending).
- **Default change:** the command line opens 3 items per listing by default, like the Studio (was: every item).
  `--sample 0` or `SWARM_SAMPLE=0` keeps the old behaviour.
- Details, evidence and limitations: `docs/architecture/QPILOT_IMPLEMENTATION_TRACKER.md`.

## Intelligence roadmap Phase 1: accuracy and reporting foundation • 7 December 2026

**Where it ran.** Branch `dev/demoblaze-rca` (from `db9508c`), the Linux cloud checkout, local fixtures, no AI
(`LLM_PROVIDER=none`), no internet sites, no paid call. **Windows was not run** (checklist: the audit, Part G step 3).
`final` is unchanged at `1912223`; nothing was merged or deployed. Phases 2 to 6 are not started. Detail, before / after
behaviour and deviations: [docs/architecture/QPILOT_INTELLIGENCE_AUDIT.md](docs/architecture/QPILOT_INTELLIGENCE_AUDIT.md),
Part I.

| Item | What it does now |
|---|---|
| R0-a | Items opened per listing (`SWARM_SAMPLE`) is a profile key: previewed in the Studio, editable in Custom, sent with the run, recorded in the effective configuration |
| R0-b | Coverage counts what sampling left out ("35 / 68 pages, +33 left by sampling"); every page is in exactly one bucket; a "Limits of this run" block in every report |
| R0-c / H7 / B-fx | Accuracy benchmark over 7 sites (2 new: a single-page modal shop and a CRM app), deterministic / recorded / approved-live modes, per-gate regression check, nightly CI job; baselines in `tests/benchmarks/baselines.json` |
| R0-d | Remote cleanup is chosen only by explicit configuration, never by recognising a site's address |
| R1-g | No fixture or practice-site name in engine code (guard test) |
| H9 | `scripts/tia.py`: the tests a change can affect; comment / docstring edits select nothing; 21.9% of the suite on average over the last 20 commits, no known failure missed |
| S1 / S2 | One http/https-only URL helper; tenancy SQL through `psql` variables; setup commands as argument lists (shell only for Windows `.cmd`). Bandit 29 -> 9 (all classified) |

**Measured baselines (deterministic).** Planted bugs caught: demo 6/6, classic 3/3, big 3/3, admin 7/7, travel 6/6,
**modal 0/6, CRM 0/6**. False defects on the clean site: demo 1 (KB-1), classic 1, **big 9**, modal 2, admin 0,
travel 0, CRM 4. Measured hermetically (the installation's `.env` is ignored), so CI can reproduce them. The weak sites are the new single-page and CRM shapes and the 2,000-product store; their causes are
listed in the audit, Part I1. KB-1 and KB-2 are unchanged (Phases 2 and 3).

## Completion items C1–C12 • 6 December 2026

**Where it ran.** The same Linux cloud checkout of `dev/scalable-execution`, 4 CPUs, local fixtures, no AI (rules only or
a deterministic stub). **macOS, Windows, Safari, Microsoft Edge, real phones, paid AI, live Jira and live sites were not
used or verified.** No payment, merge into `final` or deploy was made; `final` is unchanged at `1912223`. Per item:
[docs/FEATURE_GAP_AUDIT.md](docs/FEATURE_GAP_AUDIT.md) §8 (*Completion items C1–C12*); live plans:
[docs/LIVE_VALIDATION_PLANS.md](docs/LIVE_VALIDATION_PLANS.md) §15.

| Item | Commit | What changed | Verification level |
|---|---|---|---|
| C1 | `ae615fd` | Interaction latency waits for the browser's report of the last interaction; missing = *not collected* | real Chromium |
| C2 | `ebe5d6f` | Studio controls for every opt-in check (web, API, Android, iOS) with validation, capability, effective configuration; tokens as password fields | Studio in real Chromium, 1440 / 390 px |
| C3 | `d015409` | Report: every test case expected / observed, limitations, evidence; safety enforcement apart from functional verification; same in JSON and Excel | unit tests + a Studio run |
| C4 | `890e45a` | Drag onto invalid targets refused; before / after screenshots | real Chromium, planted defects |
| C5 | `890e45a` | Visual baselines per engine / channel / device / width × height / DPR | Chromium + installed Chrome; **Edge blocked (not installed)**; iPhone = WebKit profile |
| C6–C9 | `890e45a` | Inventory, COD limits, comparison limit, promotion math from declared rules (`TEST_SHOP_RULES`) | OrderShop fixture |
| C10 | `890e45a` | API: required headers, 406 / 415, expired token, roles, cross-account, error schema | mock API |
| C11 | `890e45a` | Android network: start-up cut, session recovery, offline action; Android Chrome profile; iOS unsupported (stated) | **simulated** (mocked adb); iOS **unsupported** |
| C12 | `6beddae` | Opt-in checks under each strategy: requirement-only adds nothing unapproved | stub AI |

**Fixed on the way.** C2 had made two launch paths read `options` from target objects that older callers build without
it (an Android and an API launch); they now treat it as optional (`d015409`). The Studio check showed an option's help
text touching its field; spaced (in the documentation commit of this pass).
**Defect found by the full regression.** The first full run (on `606cd76`: 3324 passed, **4 failed**, 48 skipped)
failed 4 of the new C6 inventory tests: the inventory journey met a product another journey had left in the test
account's cart, skipped that check with a note and read a planted out-of-stock defect as Passed. Fixed in
`6691776`: where visitors may shop, the journey runs in a new visitor browser with its own empty cart
(`tests/test_shop_c6c9.py`: 21 passed after the fix). No test was changed. The full regression was then run again
on the final commit.

**Studio end to end (C15).** On the OrderShop fixture through the real chat page (rules only): the options panel at
1440 and 390 px (no overlap, no horizontal scroll), order checks disabled until Staging + test copy + test mode, a wrong
JSON value blocks the start, the effective configuration shows the chosen values; the run (Configure → Explore →
Design → Execute → Analyze → Report) finished in 291 s and used them (network checks on 5 pages, the performance
budget); its report lists 37 cases: 34 functional verified, 2 not verified (nothing to check / no test), 1 safety
enforcement. The Jira execution center shows the API, Android and iOS options; a planted role token is never shown
back (*set* only). No console error, no failed request.

**Security.** Bandit: the same 29 reviewed medium / high findings, no new one. Secret scan of the new commits: only a
test fixture token. **Accepted risk, now documented** (README §8, SECURITY.md, ORCHESTRATION_DESIGN.md): a GitHub or
folder source runs the project's own install / start commands unsandboxed. Tokens typed in the Studio are sent to the
local server for validation and with the run, never stored in the browser or written unredacted.

**Not done / deferred.** P2 streaming, hosted SSO, cloud device farms, a container sandbox. Not verified: Edge,
Safari, real Android / iOS devices, live APIs and shops.

## Remaining functional gaps R1–R10 • 6 December 2026

**Where it ran.** The same Linux cloud checkout of `dev/scalable-execution`, 4 CPUs, local fixtures, no AI. **macOS,
Windows, Safari, real phones, paid AI, live Jira and live sites were not used or verified.** No payment, merge into
`final` or deploy was made; `final` is unchanged at `1912223`. Details per item: [docs/FEATURE_GAP_AUDIT.md](docs/FEATURE_GAP_AUDIT.md)
§8 (*Remaining gaps R1–R10*) and §9; live plans: [docs/LIVE_VALIDATION_PLANS.md](docs/LIVE_VALIDATION_PLANS.md) §14.

| Item | Commit | What changed |
|---|---|---|
| R1 | `8d0cddb` | Interaction latency (INP-style lab number from the tests' own clicks, Event Timing); `inp_ms` budget. Not real-user INP |
| R2 | `7630200` | Drag and drop: the item lands in the drop area and does not vanish; a sortable list reorders with every item exactly once |
| R3 | `cb846b3` | Visual baselines per browser (`VISUAL_BROWSERS`) and areas a person masks (`VISUAL_MASK`); a baseline change still needs approval |
| R4 | `8c87bce` | Opt-in (`TEST_STOCK_ORDER`, sandbox orders only): an order lowers the stated stock by its quantity; cancelling restores it |
| R5 | `8c87bce` | Cash on delivery: exactly its stated fee, no card needed; with `TEST_COD_ORDERS` the order must not read Paid and is cancelled |
| R6 | `8c87bce` | Product comparison: name and price match the product page, listed once, removed on Remove |
| R7 | `8c87bce` | A priced option changes the shown price and the cart line; a visitor's cart is kept after signing in |
| R8 | `8c87bce`, `32732f1` | Only declared promotion rules (`TEST_PROMO_RULES`): expired code, minimum purchase, one coupon, free shipping from |
| R9 | `8c87bce` | API: documented headers, 401 / 403 matrix (`API_AUTH_MATRIX`, `API_LIMITED_TOKEN` redacted), page vs its own JSON API, OpenAPI version diff |
| R10 | `8c87bce` | Android (`ANDROID_NETWORK_CHECK`): Wi-Fi / data off and back, crash / closed / still offline are findings, network always restored. **Mocked adb only, not verified on a device** |

**Defect found by the regression.** The first full run (on `8c87bce`) failed one existing test: the generated conftest's
`_qa_order_settings` called a new helper that is not there when the function runs on its own. Fixed in `32732f1`
(the parsing moved inside the function, same result); no test was changed.

**Security.** Bandit: no new medium or high findings (the same 29 as the reviewed set). The secret scan of the new
commits is clean (only placeholders and test fixture values). `.env` is not tracked or changed; `docs/evidence` and
`runs/.requirements.sqlite` (SHA-256 `40f2e957…59897`) are unchanged.

**Studio UI (local Chromium, isolated data).** No UI code changed. The Studio home, dashboard and Jira Overview,
Dependencies and Reports views load at 1440 px and 390 px with HTTP 200, no console errors, no failed requests and no
horizontal scroll. A generated run report with the new journeys opens without errors.

**Regression.** 586 test files in 10 shards (`pytest -n 4`): **3233 passed, 0 failed, 48 skipped** (baseline 3180 / 48;
the 48 skips are the same tests for the same reasons). Shards 0–6 ran on `8c87bce`; shards 7–9 (with the test that
had failed) ran on `32732f1`, and the 11 files that run parts of the generated conftest plus the shop suites were run
again on `32732f1` (**160 passed, 0 failed**). A shard cut off by the runner's time limit was re-run from the start. These are mocked and
local-fixture tests: none is live, paid-AI, real-device or real-payment evidence.

**Not done / deferred.** P2 streaming, hosted SSO, cloud device farms, a container sandbox redesign. (Per-case notes
in the run report page: added later by C3.)

## Feature-gap programme: Wave 0, Wave 1 (W1–W13), Wave 2 (P4, P1, P3) • 5 December 2026

**Where it ran.** A Linux cloud checkout of `dev/scalable-execution`, 4 CPUs. **macOS, Windows, Safari, real devices,
paid AI, live Jira and live sites were not used or verified.** No payment, merge into `final` or deploy was made.
`final` is unchanged at `1912223`. Each phase, its commit and what is still missing are listed in
[docs/FEATURE_GAP_AUDIT.md](docs/FEATURE_GAP_AUDIT.md) §8–§9.

**Wave 0 (defects).**

| Phase | Commit | What changed |
|---|---|---|
| D1 | `66cf701` | Real LCP and CLS, plus Navigation Timing; load time is no longer called LCP |
| D2 / D3 | `07baedf` | A Jira defect from a run is a proposal that a person must approve; a visual baseline change waits for a person and is recorded |

**Wave 1 (functional).**

| Phase | Commit | What changed |
|---|---|---|
| W1 | `5902efc` | Generated tests run in the chosen browser and screen size; browsers are compared |
| W2 | `a9f0160` | Laptop and landscape sizes; page layout checked at extra screen sizes |
| W3 | `4c6e63f` | Accessibility with pinned axe-core, plus keyboard and focus checks |
| W4 | `4bb4c87` | Performance budgets, slow resources and failed requests |
| W5 | `c242e48` | Opt-in network checks: offline, slow, interrupted, recovery |
| W6 | `922f93c` | Upload accept-list and confirm-dialog Cancel checks |
| W7 | `29e30f3` | Opt-in authentication checks (`AUTH_CHECKS`) |
| W8 | `3dbda4b` | Shop: payment cancel, interrupted and duplicate orders, stock, personalization, wishlist persistence, partial return and exchange |
| W9 | `2128b8a` | API: idempotency, request dependencies, dynamic values, webhooks |
| W10 | `0b6556a` | Test-design techniques named per case: boundary value, equivalence class, decision table, state transition |
| W11 | `4d57412` | Per-run AI token and retry caps, a pre-run cost range, the live remaining budget (mocked AI only) |
| W12 | `148e0b3` | PDF report; opt-in Teams and e-mail notifications (tested against local mock servers, nothing sent); GitLab CI and Jenkins templates (not run) |
| W13 | `4628fcf`, `48d50a1` | Synthetic banking fixture; Studio dependency graph of recorded outcomes. The fixture exposed 2 engine defects, both fixed: a test value longer than a box's `maxlength`, and an option the page pre-selected being ignored |

**Wave 2 (orchestration).**

| Phase | Commit | Status |
|---|---|---|
| P4 | `5ebb7c9` | Prerequisite-aware execution for every strategy: a case whose prerequisite failed is Blocked, not Failed |
| P3 | `5ebb7c9` | Opt-in pool of test accounts (`TEST_POOL_ACCOUNTS`); each parallel worker leases its own account |
| P1 | `a3f1bab` | Opt-in (`QPILOT_STAGE_PARALLEL=1`): the visual check runs beside the main stages. Execution first waits for it, so it never loses a browser. Measured: parallel matches sequential results; no speed gain on the fixture (the visual check takes about 0.5 s) |
| P2 | — | **Deferred**, as approved. Measured first: [docs/ORCHESTRATION_DESIGN.md](docs/ORCHESTRATION_DESIGN.md) |

**Security.** A GitHub link given as the test source could run shell commands during `git clone`, from the Studio or the
command line. Fixed in `aae8f8c`: strict owner, repository and branch names, and `git` runs without a shell, with a
regression test. **Accepted risk:** a project's own install and start commands still run through a shell; test only
repositories you trust. Bandit reports the same 29 medium/high findings as the earlier reviewed set. The secret scan of
the new commits is clean.

**Studio UI (local Chromium, no AI, isolated data).** The 3 Studio pages and all 17 Jira workspace views load with no
console errors, failed requests or HTTP errors. The run-setup form works at desktop and phone width. A full run from the
Studio on the local demo site reached a ready report; its 3 failed checks are that site's planted defects.

**Regression.** The full suite (580 test files) ran on commit `77091de`, in 10 shards (`pytest -n 4`): **3180 passed,
0 failed, 48 skipped**. The earlier baseline was 3029 passed and 48 skipped. Each file ran in exactly one shard. A shard
cut off by the runner's time limit was re-run from the start, and its partial output was not counted. An earlier run on
`e7116bd` was discarded because code changed after it started. The 48 skips are the same tests, for the same reasons, as
in the baseline (see the next section). A separate run of the W6–W9 test files on the same commit gave **158 passed, 0 failed, 1 skipped** (the opt-in live public API test); it
is not added to the totals. These are mocked and local-fixture tests: none is live, paid-AI, real-device or real-payment
evidence.

**Not done.** Drag and drop; visual baselines per browser; stock decrease after an order; cash on delivery and product
comparison; coupon rules; API header and 401/403 checks; network interruption on a device. **Deferred:** P2 streaming,
hosted SSO, cloud device farms, a container sandbox.

## Development branch `dev/scalable-execution` • 3 December 2026

Phases 1-8 of the scalable-execution programme are on `dev/scalable-execution` (not on `final`). They add:

- approved-case preservation;
- evidence retrieval beyond fixed prefixes;
- coverage gaps with bounded continuation;
- execution profiles;
- model-aware context;
- typed verification of approved assertions;
- cross-process AI coordination.

Every phase passed the full suite. Verification here is local and simulated: no paid AI, device, live Jira or live
site was used. [Architecture, validation, release blockers and the live validation plan](docs/SCALABLE_EXECUTION.md)

## Remaining e-commerce gaps, cleanup and security (cloud, local fixtures) • 3 December 2026, second pass

**Where it ran.** A Linux cloud checkout of `dev/scalable-execution`. **macOS and Windows were not verified.** No paid AI request, live website, live Jira or Confluence call, real payment, merge or deploy was made. `final` is unchanged at `1912223`.

**Added** (details in [docs/ECOMMERCE_CAPABILITY_AUDIT.md](docs/ECOMMERCE_CAPABILITY_AUDIT.md)):

- **Required product options.** Every "Add to cart" chooses a valid, available value first: selects, radios, swatches, checkboxes. It never picks a disabled or "out of stock" option, and never types into a free-text custom field. Each outcome is reported for what it is:

  | Outcome | Meaning |
  |---|---|
  | Skipped: prerequisite | an option is required but none is offered |
  | Passed (note) | the shop's own expected validation message |
  | Failed | a real defect |
  | Skipped | the product is unavailable |
  | Skipped: unsupported | the option control is not supported |
  | Blocked | the action is protected |

  The 8 false "Nothing changed after clicking 'Add to cart'" failures on OrderShop are gone, because a size is now chosen first.
- **Shop journeys**, generated from what the crawler found, with no site-specific code. They run only on test / staging environments, and each removes only what it added.
  - **Empty cart:** run as a visitor. It is generated only when a visitor can see the product list.
  - **Checkout abandonment:** the cart is kept and no order is created.
  - **Wishlist:** price, count, no duplicates, move to cart, remove.
  - **Product discount:** the struck-through price must agree everywhere it is shown, and a stated "-N%" must match it. No unstated pricing rule is assumed.
  - **Guest checkout:** empty required boxes must be refused. A sandbox order is placed only when authorized.
  - **Duplicate-order prevention:** opt-in `TEST_DUPLICATE_SUBMIT=1`, together with `TEST_PAYMENT=1`, on a shop you own. It resubmits the same checkout form once in the browser.
- **AI budget:** the estimate of a crashed worker's expired reservation **stays charged** until its real usage is known. The ledger's scope is the `RUNS_DIR` (or `QPILOT_AI_COORD_DB`) file: same machine and same file only. Costs are estimates from list prices, never your provider's bill.
- **Security fixes:**
  - `pg_tenancy` cut a long source *after* escaping it, so a quote could be left open in the SQL. It now cuts the text first, then escapes it.
  - The server refused no source starting with `-`, which could pass an option to `git`. Such a source is now refused.
- **Cleanup:** removed two unused functions, `approvals.export_json` and `portfolio_capture.source_is_https`. No dependency was removed: all are used.

**Evidence.** The kinds are kept separate. Never combine them.

| Kind | What | Result |
|---|---|---|
| Real browser, local fixture (no AI) | `main.py` on OrderShop, clean | every shop journey passed; 0 failed cases |
| Real browser, planted defects | 14 new defects (options, wishlist ×4, empty cart, abandonment ×2, validation, discount ×2, duplicate order, add ignored) | **14 of 14 caught.** 3 needed a fix first (see the audit) |
| Real browser, older fixtures | DemoStore, ClassicShop accuracy suites | 4 false results from the new journeys were found by the full regression and fixed (see the audit) |
| Mocked / deterministic AI | autonomous, requirement-based and hybrid strategy routing on a recorded OrderShop map | autonomous: every shop journey. Requirement-based: only the approved case. Hybrid: the approved case first, no unapproved case added |
| Static security | ruff `S` rules, Bandit 1.9.4 (isolated environment) | 1 SQL-literal bug and 1 option injection fixed; the rest classified in the audit |
| Paid AI, live site, real payment | none | NOT RUN |

**Regression.** Full suite (563 test files), run on this branch's code in 10 resumable shards (`pytest -n 4`) because container restarts twice ended a single full run at 51–56%: **3029 passed, 0 failed, 48 skipped**. The first full run had found 8 failures; they are fixed (table above) and their files were re-run before this pass. Every skip needs something this cloud container does not have: Redis, Postgres or MinIO servers (17); a real Android device or emulator, or opt-in advanced browser/emulator UI runs (11); opt-in live OrangeHRM, `QPILOT_LIVE=1` (7); the optional `mcp` package (5); local immutable evidence, which is not in the source tree (3); Windows only, DPAPI and the npm entrypoint (3); opt-in live public API, `QPILOT_LIVE_API=1` (1); opt-in live Jira, `QPILOT_LIVE_JIRA=1` (1). These are mocked and local-fixture tests only; none is live, paid-AI or real-payment evidence.

**Limitations.**
- **Real AI** was not used for any strategy. Requirement-based and hybrid AI paths were tested with a deterministic stub only.
- **Payment cancellation** on the provider's page is not implemented. Neither is wishlist persistence across sessions or devices.
- **Script-only checkouts:** duplicate-order prevention is tested only where the order is sent by a form.
- **Protected actions:** on a shop where removing a cart line is protected (no `CONFIRM_WRITES` / `ALLOW_ACTIONS`), the empty cart and abandonment journeys are **Blocked**, never forced.
- **Payment safety gates** are unchanged.

**Pull and start on a Mac** (not verified here):
```bash
cd ~/pilot-scalable && git fetch origin && git switch dev/scalable-execution && git pull --ff-only
python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m playwright install chromium
RUNS_DIR=~/qpilot-dev/runs BASELINE_DIR=~/qpilot-dev/baseline WORKSPACE_DIR=~/qpilot-dev/ws UI_PORT=8001 .venv/bin/python -m backend.server
```

**Pull and start on Windows** (not verified here; PowerShell):
```powershell
cd $HOME\pilot-scalable; git fetch origin; git switch dev/scalable-execution; git pull --ff-only
py -3.13 -m venv .venv; .venv\Scripts\python.exe -m pip install -r requirements-dev.txt; .venv\Scripts\python.exe -m playwright install chromium
$env:RUNS_DIR="$HOME\qpilot-dev\runs"; $env:UI_PORT="8001"; .venv\Scripts\python.exe -m backend.server
```

The **$5 OpenAI plan** in the section below still applies unchanged. It is not run and needs your approval.

## E-commerce order lifecycle and AI credit readiness (cloud, local fixtures) • 3 December 2026

**Where it ran.** A Linux cloud checkout of `dev/scalable-execution`. **macOS and Windows were not verified.** No paid AI request, live website, live Jira or Confluence, push, merge or deploy was made. `final` is unchanged at `1912223`.

**Shop test failures (6 failed + 22 errors) were environmental.** Playwright could not find its browser (`Executable doesn't exist`). With the browser path set, the same tests gave 123 passed and 0 failed. No product defect was involved.

**Added** (details in [docs/ECOMMERCE_CAPABILITY_AUDIT.md](docs/ECOMMERCE_CAPABILITY_AUDIT.md)):

- **`backend/workflow_context.py`:** structured cross-page context:
  - Decimal money in common formats;
  - labelled amounts, order number and statuses;
  - every compare and arithmetic check recorded.
- **`backend/order_journey.py`:** a generic order journey:
  - list → product → cart → coupon → checkout (one or several steps) → sandbox payment, declined then successful;
  - confirmation → history → details → tracking → invoice → cancel or return of its own order → refund.
  - It is generated from discovery with no site-specific code. It places an order only with staging, `ALLOW_ACTIONS=pay`, `TEST_PAYMENT=1` and a declared sandbox; otherwise it stops at the order button.
- **Safety:**
  - return and refund controls are protected actions;
  - cancel and return are allowed only on the order the test itself placed, and only in demo or sandbox mode.
- **Settings:** `TEST_COUPON`, `TEST_TAX_RATE` and `TEST_TAX_ON_SHIPPING`. In the Studio, staging advanced settings now hold the payment sandbox, test coupon and tax rate.
- **AI budget:** `QPILOT_AI_CREDENTIAL_BUDGET_USD` caps one key's total spend across every run (per installation).
- **Proposals awaiting approval, not implemented:** [docs/ORCHESTRATION_DESIGN.md](docs/ORCHESTRATION_DESIGN.md).

**Evidence.** The three kinds are kept separate. Never combine them.

| Kind | What | Result |
|---|---|---|
| Real browser, local fixture (no AI) | `main.py` on `tests/order_shop.py`, full lifecycle with sandbox cards | cancel path and return path passed; no order placed when not authorized |
| Real browser, planted defects | cart total, tax, order ID, history, status, refund, total, refund after return | 8 of 8 defects caught (each run failed with the exact wrong value) |
| Mocked / stubbed | AI provider errors and credit exhaustion, per-key cap, shared ledger, strategy routing | focused suites: 244 passed |
| Real browser, strategies (no AI) | hybrid and requirement-based runs on OrderShop | hybrid: the order journey **passed** (one order, cancelled, refund 146.90 = total). Requirement-based: no order journey by design, and its approved case was **Blocked: no AI** (correct without a provider) |
| Local simulation (no network) | key cap across separate processes (a Studio restart) on one ledger file, cap $3.00 | $2.90 spent; a new process was refused $0.20, admitted $0.10, then refused everything: it stopped at exactly $3.00 |
| Paid AI or live site | none | NOT RUN |

**A defect introduced and fixed.** The first full regression run gave 2,983 passed, **3 failed** and 48 skipped.
- **What failed:** `test_classic_shop::test_a_clean_shop_gives_no_false_failures` and two `test_accuracy.py` tests. On the existing DemoStore and ClassicShop fixtures, the new order journey read a cart line's price as −1 or 141.
- **Cause:** a number written just before a price (a quantity, an item number) took the price's `$` as its own trailing currency sign.
- **Fix:** `$`, `£`, `¥` and `₹` followed by a digit now belong to the next amount, while a trailing `€` or currency code still belongs to the number before it. Cart lines also read the "Price" column when there is one.
- **Proof:** regression cases were added to `tests/test_order_journey.py`, and the 3 tests pass again (6 of 6 in those files).

**Regression.**
- Full suite from a clean worktree of the final code (no `.env` or `.private`, 4 workers): **2,991 passed, 0 failed, 0 errors, 48 skipped** (42 min). The skips are environmental: opt-in live tests, real Android devices, Redis / Postgres / MinIO not running, the `mcp` package, Windows-only tests (DPAPI, npm), and local evidence that is not in the repository.
- ruff: clean.
- `node --check`: all Studio scripts pass.
- Dashboard: both `tsc` projects pass and `vite build` succeeds.
- Studio smoke test on port 8001 with its own runs folder: the new fields render, with 0 console errors.

**Known limitations found in this validation.**
- ~~**Existing per-product "Add to cart" check** did not choose a **required** option (8 false failures on OrderShop).~~ **Resolved** in the second pass: every add chooses a valid available option first (see the section above).
- **Timing of the planted-defect matrix:** it ran before the price-parser fix. After the fix, the same scenarios ran as automated tests in the full regression (clean lifecycle, return, not authorized, the parametrized defects, multi-step checkout) and passed.
- **Requirement-based order flows** need an AI to write the test from the approved case. That path was tested with fake AI responses only, never with a real model.
- **The AI cost cap uses estimated list prices,** not your provider's bill. It is per installation (the ledger lives in `RUNS_DIR`). A reservation whose worker crashed expires, gives its slot back and **stays charged** at its upper estimate (second pass).

**Controlled $5 OpenAI session** (not yet run; needs your approval):

1. **Provider:** in Settings or `.env`, set the provider to `openai` and the model to `gpt-4o-mini`. Enter the key only in the Studio settings, never in chat.
2. **Cap on the key:** `QPILOT_AI_CREDENTIAL_BUDGET_USD=3.00`. This hard-stops all three runs together at $3.00 and keeps $2.00 in reserve on the account.
3. **Per-run ceiling:** set `LLM_BUDGET_USD` before each run and restart the Studio, because it is read when the Studio starts.

   | Strategy | Studio choice | `LLM_BUDGET_USD` |
   |---|---|---|
   | Autonomous | Quick profile | `0.50` |
   | Requirement-based | Jira execution, approved cases only | `1.00` |
   | Hybrid | Jira execution, hybrid | `1.50` |

4. **Target:** staging only, on a site you are authorized to test. Leave the payment sandbox at "none" unless it is a real sandbox you control.
5. **Afterwards:** check each run's cost report (`runs/<run>/cost.json`, live calls in `llm_usage.jsonl`) and the report's cost section. Provider prices are estimates from public list prices, so check the OpenAI usage page too.

**Windows (not verified here):** double-click `ui.bat`, or in PowerShell:
```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m playwright install chromium
$env:RUNS_DIR="$HOME\qpilot-dev\runs"; $env:UI_PORT="8001"; .venv\Scripts\python.exe -m backend.server
```

## Post-implementation validation (cloud) • 3 December 2026

**Where it ran.** This validation ran in a Linux cloud checkout of `dev/scalable-execution`, not on the owner's Mac. The Mac checkout, the stable Studio on port 8000, Appium, ADB, the Android emulator and Xcode were not reachable from it. `final` is unchanged at `1912223`. No paid AI request, external live application test, Jira or Confluence call, merge or deploy was made.

**Verified:**

- **Full regression** (pytest, 4 workers, `.env` aside): 2,947 passed, 0 failed, 48 skipped. This ran on the tree with the first three fixes below.
- **Push gate:** the commit carrying this section was pushed only after a fresh full regression on that exact commit, in a clean checkout with no local `.env` or `.private`, passed.
- **Static checks:**
  - ruff: clean;
  - `node --check`: all 13 Studio scripts pass;
  - dashboard: both `tsc` projects pass and `vite build` succeeds.
- **Development Studio:**
  - runs on port 8001 with its own data folders: runs, baseline, workspace, inventory, evidence history, AI coordination, approvals, requirements, credentials and privacy;
  - all 3 web pages and all 16 Jira views load with 0 console errors, 0 page errors and 0 failed requests.
- **Controlled Studio run** against the local DemoShop (real Chromium, rules only, Custom profile, no external site):
  - 0 console errors, 0 page errors and 0 failed requests;
  - 12 cases designed, 8 executed, 5 passed;
  - 15 live worker screens;
  - cost report says "no AI cost".
- **Readiness reporting:**
  - privacy defaults to local mode (Rules or Ollama only);
  - Android readiness says Appium is not running;
  - GitHub and project-folder inputs are recognised without any network request.
- **Historical Jira evidence** (read only):
  - `docs/evidence/` and `runs/.requirements.sqlite` were SHA-256 identical before and after;
  - the evidence confirms 13 requirements and 24 → 30 approved cases (the 30 approved in an isolated backup);
  - the 27 eligible / 3 held-out split and 184 passing assertions for `EX-80540a9859` are recorded only in this file and `docs/REQUIREMENTS_INTELLIGENCE.md`;
  - the receipts are not in this repository, and this checkout's requirements store is empty;
  - the 184 vs 186 question can be settled only on the installation that ran it, with `scripts/verify_jira_receipts.py`.

**Fixed in this validation** (each with a regression test):

| Bug | Fix | Test |
|---|---|---|
| Live Execution requested each worker's screen before the worker had saved one, giving 8 "404 Not Found" console errors per run. | `frontend/execution.js` requests only recorded frames. | Studio browser run: 0 errors. |
| A rules-only run's cost report said pricing "unknown" with "Estimated from public list prices." | It now says `none`, with "no AI cost". | `test_phase7_ai_coordination.py::test_l_…` |
| Coverage counted parametrized tests (`test_link[…]`) and prefix names (`test_data_*`) as not executed: 5/12 instead of 8/12. | `backend/coverage.py` now matches cases with the report's `excel.name_matches`. | `test_phase4_…::test_parametrized_and_pattern_…` |
| A folder path that does not exist was sent on as the website `https:///…`. | `/api/check` and the Studio now say the folder was not found. | `tests/test_check_source_folder.py` |

**Test-isolation fix.** On a fresh clone, `test_strategy_type_matrix.py::test_simultaneous_api_launches_…` failed. It read the machine's own `.private/privacy.json` (it passed only where an old local cloud policy existed). The test now uses an isolated policy, and the full suite is run from a clean checkout of the commit.

**Remaining limitations and blockers:**

- **No live validation yet.** Web live sites, REST, Android (native, hybrid, Chrome), iOS (native, hybrid), live Jira and Confluence are all unvalidated. Each needs the plan in [docs/LIVE_VALIDATION_PLANS.md](docs/LIVE_VALIDATION_PLANS.md) and the owner's approval.
- **No Confluence space** is connected.
- **Provider keys:** no AI provider key is in `.env`; the earlier OpenAI project had exhausted credits.
- **Release blockers** in [docs/SCALABLE_EXECUTION.md](docs/SCALABLE_EXECUTION.md) still apply.

### Validating on the Mac

1. **Check out the branch.** In `~/pilot-scalable`, keeping `~/pilot` and `final` as they are:
   ```bash
   git fetch origin
   git switch dev/scalable-execution
   git pull --ff-only
   ```
2. **Install and test:**
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements-dev.txt
   .venv/bin/python -m playwright install chromium
   ```
   Then run `.venv/bin/python -m pytest -q -n 4` with `.env` moved aside.
3. **Start the development Studio** on port 8001 with its own data, leaving port 8000 untouched:
   ```bash
   RUNS_DIR=~/qpilot-dev/runs BASELINE_DIR=~/qpilot-dev/baseline WORKSPACE_DIR=~/qpilot-dev/ws UI_PORT=8001 .venv/bin/python -m backend.server
   ```
   Approvals, privacy and requirements stores live in this checkout's own `runs/` and `artifacts/` folders, separate from `~/pilot`.
4. **Settle 184 vs 186.** Against the stable installation, which only reads a temporary copy:
   ```bash
   python3 scripts/verify_jira_receipts.py EX-80540a9859 --root ~/pilot
   ```
5. **Mobile prerequisites** (only for the approved mobile plans):
   - Android SDK with `adb` and an AVD;
   - Appium 2 with the `uiautomator2` driver at `127.0.0.1:4723`; check `GET /api/android/environment` until it shows `ok: true`;
   - Xcode with an iOS Simulator runtime and the `xcuitest` driver;
   - see [docs/IOS_SETUP.md](docs/IOS_SETUP.md).
6. **Keys:**
   - AI provider and `JIRA_READ_API_TOKEN` go in the Studio's settings or `.env`, never in chat or the repository;
   - set `LLM_BUDGET_USD` before any AI run.

## Current verification • 30 November 2026

The configured Jira Cloud project contains 13 requirements and 30 approved cases. Execution `EX-80540a9859` replayed validated Chromium automation for 27 eligible cases and recorded 184 passing assertions and zero failures. Twelve requirements had complete approved-case coverage. The three authentication-control cases remain held for an authorized environment with a defined policy. The current workspace has no connected Confluence space. [Requirement execution scope and limitations](docs/REQUIREMENTS_INTELLIGENCE.md#verified-execution-scope-on-30-november-2026)

The 28 November implementation audit reported 2,748 passed and 41 skipped on Python 3.13.15. That count applies to the revision tested on that date. [Historical audit](docs/REQUIREMENTS_AUDIT_2026-11-28.md)

## Earlier implementation milestones

The following entries record the implementation and verification available at the dates shown.

| Area | State | Where |
|---|---|---|
| Jira / Confluence import and analysis | built; tested against a mock Jira; live run on the owner's Jira not done here (no token) | `backend/atlassian/`, `requirements_api.py` |
| Jira -> test cases -> run (Phase 4, web) | built and run live: approved ideas -> test cases -> `POST /api/requirements/executions` -> the existing engine (as "your own tests") | `atlassian/bridge.py`, `requirements_api.py:1062` |
| AI before a run | Jira executions AND Studio runs with your own tests refuse to start without a ready AI (privacy local-only + cloud `LLM_PROVIDER`, `LLM_PROVIDER=none`, Ollama not running, "no AI" chosen); never a rules fallback for them | `execution_preflight.py`, `server._has_owner_tests` |
| Outcomes and traceability per requirement | built: every case gets an outcome; `GET /api/requirements/traceability`, coverage, reports. The `TraceLink` model in `atlassian/models.py` is not what stores it (bridge tables do) | `atlassian/bridge.py` |
| Target application from Jira / Confluence (Phase 2) | built: saved project target, previous executions, Jira application custom fields, story text, Confluence pages naming the requirement; classified web / API / OpenAPI / APK / Android package / iOS bundle / repository with its engine; asks when not found; several -> choose. Mock Jira only (no live token) | `atlassian/workflow.py`, `jira.special_fields` |
| Checkout, payment sandbox, order lifecycle (Phase 5) | checkout forms on authorized sites; order placing with "Demo shop"; paying only in a declared provider sandbox (Stripe / Braintree / Adyen / Razorpay / PayPal / COD) with official test instruments; card guard against real card numbers; bounded waits for later order statuses; paying cases without a sandbox recorded Blocked. Live: BLOCKED (no sandbox application) | `payment_sandbox.py`, `templates/conftest.py` |
| Tests on pages exploring never saw | rewritten from the real page they failed on (evidence repair, up to 3 rounds); no pass without the result the case quotes | `agents/self_healing.py` |
| Web (Playwright), native Android (Appium) | built, live-verified | |
| Hybrid Android WebView (Phase 4) | built: automatic native / WebView context per step, exact WebView limitation, ChromeDriver folder / opt-in download; Jira executions run on Android through the existing engine with per-case results. Live: BLOCKED (no device / hybrid test build here) | `qa_runtime.py`, `android.py`, `requirements_api._launch_android`, `bridge._android_results` |
| Prerequisites across stories (Phase 1) | built and run live: graph from Jira links, declared preconditions, optional AI, manual; added to runs; Blocked naming the failed prerequisite; cycles reported | `atlassian/prerequisites.py`, `/api/requirements/dependencies` |
| REST API tests (Phase 3) | built and run live (Petstore): OpenAPI import, real requests, status / schema / JSON / time checks, chains, method permissions, redacted evidence; Jira cases -> AI-planned API tests; autonomous / hybrid add spec-derived schema, business-rule, negative, boundary, auth and validation tests (live autonomous execution: 10 tests, 7 passed, 3 failed on real Petstore problems) | `api_testing.py`, `requirements_api._launch_api` |
| Bot protection, CAPTCHA, SSO / MFA (Phase 6) | built: recognised (vendor), durable pause, resume with an authorized person's session (own-domain cookies only), Blocked with the blocker otherwise; headless logins pause too. Verified with a real browser against a local bot-check site; real protected / SSO / MFA app: BLOCKED | `access_help.py`, `/api/runs/{job}/pause`, `/api/runs/{job}/help` |
| Feature inventory and requirement accountability (Phase 9) | built: inventory across runs per application (coverage class, why, linked requirements by evidence, discovery limits); per-requirement accountability with requirement / automation / execution coverage and pass rate kept apart | `inventory.py`, `bridge.accountability`, `/api/inventory`, `/api/requirements/accountability` |
| Large executions (Phase 8) | built: batches (chains kept, priority first) run one after another, results per batch, checkpoint / interrupted / resume / cancel, cost summed; tested with the engine launch replaced (no thousand-case live project here) | `atlassian/scheduler.py`, `/executions/{id}/resume` |
| iOS native / hybrid (Phase 7) | built: XCUITest config / capabilities, environment check naming what is missing; discovery of the app from launch (screens, transitions, WebViews inspected in their own context, nothing risky tapped); requirement-based (Jira cases planned over every discovered screen), autonomous (scenarios from discovery + validated AI scenarios) and hybrid; device screen as the live frame. Tested with a stateful fake XCUITest app (a real defect fails). Live: BLOCKED (no Mac / Xcode / simulator here) - see docs/IOS_SETUP.md | `ios.py`, `requirements_api.run_ios` |
| Strategies x application types | requirement-based / hybrid / autonomous routed to the right engine for web, Android, iOS and API with the chosen AI (12 combinations tested); Android requirement-based runs only the selected cases; autonomous executions are judged by the scenarios they really ran. Live: web and API; Android / iOS BLOCKED | `requirements_api._launch_for`, `tests/test_strategy_type_matrix.py` |
| Stabilization (26 Nov) | a pass needs the quoted expected result checked at runtime; expect() on a read value repaired (TC-QPL-4-1); selector recovery exact and same-kind only; heals cannot change what is checked; inconclusive Jira cases are Requires review; UI views draw only their newest answer (root cause of the load-sensitive UI failures); test isolation of the run registry | `templates/conftest.py`, `script_generator.py`, `ai_grounding.py`, `self_healing.py`, `requirements.js` |
| Validated automation reuse (27 Nov) | a Jira case that passed keeps its executable test, plan, selectors, expected results, versions, application / environment and evidence; requirement-based and hybrid executions reuse it while all still match, revalidate it, and regenerate only stale ones. Live: requirement-based 3 of 3 passes with reuse (1 of 3 with fresh AI code); hybrid repeat BLOCKED (AI account without credits). Generated tests now start from the saved login's web storage (an earlier test's cart leaked) | `atlassian/automations.py`, `script_generator.reuse_validated`, `templates/conftest.py`, docs/LIVE_RUN_ANALYSIS_2026-11.md |
| Connection and workflow status (28 Nov) | a saved token is not a connection: only Atlassian's real answer (bound to site, account and a hash of the token) turns a connection Connected; Not connected / Not verified / Connection failed / Unable to verify, Jira and Confluence apart; workflow stages pending / running / done / failed / blocked / attention from backend state, import refused (412/424) without a working connection; an execution is Running only while its job runs in this Studio process (a restart -> Interrupted / Partially Completed); state words Queued, Running, Passed, Failed, Blocked, Cancelled, Timed Out, Partially Completed; live view shows run id, start time and tests finished / passed / failed from the run's own results; the page refreshes itself every 10 s. Mock Jira + real SauceDemo runs; owner's Jira not verified (no token) | `atlassian/connection_status.py`, `atlassian/workflow.stage_status`, `GET /api/requirements/connections/status`, `bridge.execution_state`, `server._test_progress`, `requirements.js` |
| Live evidence on real enterprise apps / the owner's Jira | BLOCKED: needs the owner's Jira token, accounts, devices, payment sandbox | - |

Which code a running Studio has: `GET /api/version` and the Jira header ("build <branch> <commit>").

**Test suite health (28 Nov, commit `dc33f6d` -> `040e2ff` after the author fix):** full suite without `.env`, 4 parallel
workers: **2724 passed, 1 failed, 48 skipped**. The failure was a 5 s wait in one parametrization of
`test_workspace_import_modes_in_chromium` (Connect now checks Atlassian before the card redraws; under 4 workers it
took longer); it passed 3 of 3 alone and the wait is now 20 s (`2c11393`, UI + status suites 35 passed). Before:
27 Nov, `8f0f840`: 2715 passed, 0 failed, 48 skipped. Skips (none is a failure hidden as a skip): opt-in live tests (`QPILOT_LIVE`, `QPILOT_LIVE_JIRA`,
`QPILOT_LIVE_API`, real Android device / emulator UI runs), services not present here (Redis, Postgres, MinIO), the
optional `mcp` package, Windows-only tests (DPAPI, npm entrypoint) and local immutable evidence not shipped with the
source. The run before it (`4b690a4`: 1 failed) found that clearing the current test after its body suppressed its
final event - fixed in `8f0f840`.

## Requirements Intelligence (Jira Cloud + Confluence Cloud) — Phases 0–4 (web) + Milestones 1–3

**Jira workspace, guided workflow (24 Nov 2026):** renamed "Jira" in the UI, 15-item sidebar, step indicator with
Back / Next and a server-side draft, New Test, target detection (found / several / not found / unreachable with its
cause), saved targets with a protected test account, Live Execution that opens by itself and scrolls stably,
Reports per run, specific scenarios, Blocked for failed prerequisites. See docs/REQUIREMENTS_INTELLIGENCE.md
"The guided Jira workflow".

**Phase 4 (requirements → execution, websites):** accepted ideas become versioned test cases (Test Case Builder:
generate, edit, approve, stale detection); the Execution Center runs them through the existing Qpilot run
(requirement-based, hybrid or autonomous; selected / requirements / all approved / failed / impacted / regression /
epic scopes; cancel); results per case with evidence; traceability matrix with CSV export; executed coverage kept
apart from planned. One real end-to-end run (mock Jira QPL-2, local SauceDemo-like site, OpenAI): TC-QPL-2-1 Passed
with real assertions, TC-QPL-2-2 Not automated.

**Phase 5 (defects and controlled write-back):** defect records from real failures (deduplicated, triaged,
resolved / reopened, dismissible with a reason), Jira write-back proposals (results comment, Bug linked to the
story) with the exact request previewed, named-reviewer approval, idempotency markers and audit. Writes are OFF
(`QPILOT_JIRA_WRITEBACK`, workspace switch and a separate write token all required); tested against the mock only.
**Phase 8:** live SauceDemo acceptance passed (runs 5 and 6: both QPL-2 test cases Passed with real assertions, after
four fixes found by earlier live runs). **Not done (at that date):** Android requirement runs (built 26 Nov); live Jira acceptance (no read token
provided); no real Jira write has been made.

**Milestone 4 (prepared, not run live):** opt-in live read-only acceptance test for the QPL project
(`tests/test_live_jira_acceptance.py`), rehearsed against the mock. It waits for the Atlassian token to be configured
(environment Network secret, or `.env` on your own computer). **No live Jira evidence yet.**

**Milestone 3 (Studio workspace, part A):** `/requirements` with Overview, Integrations (connection cards, write-only
token, test, disconnect), Import wizard (connect → project → types & filters → preview with selection → import with
progress / cancel / retry → analyze), Requirements explorer with detail drawer (criteria and citations, analysis,
versions, links), Review center (accept / edit / reject, signed reviewer, evidence), Confluence explorer and Sync
history with audit. Phase 4–5 actions are shown as labelled "not available yet" notes. 9 browser tests against the real
server and a mock site, plus 4 API tests. **Mock only; no live Atlassian evidence.** Verified (no `.env`, 24 Nov): non-slow
suite 2424 passed, 1 failed, 32 skipped. The failure is the known timing test
(`test_busy_server_lessons`, also failing ~1 in 6 on the previous `final`; 3/3 passed when re-run alone); the extra
skips are the known test-order pollution from `test_trace_redact_link.py` (reproduced on demand; they pass when it
does not run first). Requirements tests: 265 passed three times in a row; lint clean.

**Milestone 2 (backend):** import modes - incremental (new / changed keys, affected requirements, resume, cancel),
full (any work-item type, missing kept), targeted (keys or work-item links, optional sub-tasks / parent / linked items
and linked pages, own scope that never disturbs the project's), filters (epic, sprint, status, priority, assignee,
labels, dates, summary words, Jira-validated JQL that cannot escape its project), preview (new / updated / unchanged,
estimated total, nothing stored), results and history (criteria found, needs analysis, duration, last success); and
the Studio API `/api/requirements/*` (25 routes) with login, roles, tenant isolation, write-only tokens with platform-specific local storage
(`.env` only for the local tenant), background imports with cancel, explorer, versions, analysis, signed reviews,
coverage, overview and audit. 48 tests (`tests/test_requirements_api.py`), mock only. Verified (no `.env`, 24 Nov):
non-slow suite **2415 passed, 0 failed, 29 skipped** (the known test-order skip); lint clean. **No Studio screens yet
(Milestone 3); no test generation or runs from requirements (Phase 4); no live Atlassian evidence.**

**Milestone 1 (audit findings fixed):** headingless `AC1:` / `AC-1` criteria, heading and field-name variants, notes and
references never criteria; configurable work-item types (Story, Task, custom) with discovery and counts, and a warning
when an import finds nothing; a separate read token (`JIRA_READ_API_TOKEN`) so reading never enables the older defect
creation, and a client that refuses every write; requirement suggestions decided through `/api/approvals` update the
stored analysis, are signed by the logged-in reviewer (not a shared token, not a body field), stay in their tenant,
and cannot be created or forged through the API; every Atlassian secret name redacted; a read-only command line
(`python -m backend.atlassian`). 84 tests (`tests/test_atlassian_milestone1.py`) against the local mock. Verified
(no `.env`, 24 Nov): affected files 275 passed / 1 skipped; non-slow suite **2367 passed, 0 failed, 29 skipped**; lint
clean. (The 29th skip and one occasional timing failure also happen on the previous `final`: test-order effects, not
Milestone 1.) **Still no
requirements API or Studio screen (Milestones 2–3), no test generation from requirements (Phase 4), no traceability
or write-back (Phase 5), and no live Atlassian evidence.**

**Phase 3:** requirement analysis (`backend/atlassian/analysis.py`): criteria copied by rules with source, version
and quote; ambiguous / incomplete / duplicate / contradictory / missing criteria; story ↔ page conflicts with both
quotes; positive / negative / boundary / security ideas marked explicit or inferred, reviewed in the existing
approval queue (`requirement_suggestion`); AI only when the privacy settings allow it, with its ideas grounded;
per-criterion coverage; stale detection; audit and history. 22 tests (`tests/test_atlassian_analysis.py`) with mock
data and a **stub AI: no live AI or Atlassian evidence**. **Phase 2:** read-only Confluence Cloud spaces and pages (sections with heading paths, lists, tables, tasks, code;
Confluence's own version numbers; malformed and very large pages handled), linked-page walks with depth / page limits
(circular, inaccessible and deleted pages handled), and story ↔ page links from Jira remote links, descriptions and
page mentions (`backend/atlassian/confluence.py`, `sync.py`), with 24 tests against a local mock site
(`tests/test_atlassian_confluence.py`). **Mock only; no live Confluence evidence. No AI used.** **Phase 1:** a read-only Jira Cloud connector and an incremental, resumable, tenant-scoped, audited story sync
(`backend/atlassian/client.py`, `jira.py`, `store.py`, `sync.py`), with 26 tests against a local mock Jira
(`tests/test_atlassian_jira_sync.py`). **Mock only; no live Jira evidence.** **Phase 0:** design, data contracts and schema tests: `docs/REQUIREMENTS_INTELLIGENCE.md`, `backend/atlassian/models.py`,
`tests/test_atlassian_models.py` (24 passed). Nothing is wired into a test run yet; there is **no live Atlassian evidence**. The existing opt-in Jira defect creation is unchanged; every new Jira write will need
approval. Baseline: the full suite at `4754f7f` had **2241 passed, 5 failed**; all five pre-existing failures are now
fixed (root causes and fixes in the design document): `tests/test_classic_shop.py` 9 passed, `tests/test_end_to_end.py`
4 passed, the deep test 3/3 on repeat, non-slow suite 2284 passed / 28 skipped, lint clean (no `.env`, 23 Nov).

## Shared MCP settings and Qpilot branding

MCP setup now reuses Standard account, provider/model/key, exploration and approved-flow controls. Studio keeps
private prepared configurations in memory for 15 minutes; the assistant receives an opaque reference and starts
the exact reviewed settings through `start_prepared_test`. Android startup prepares installed local Appium and
the selected emulator. Preparing, connecting and refreshing do not start automation. Current privacy and explicit
permission remain required; editing settings revokes the reference and successful repeat starts return the same job.

Public labels, generated report/launcher/package names, GitHub fix-branch and Jira labels, and current examples use
Qpilot. Legacy clients/contracts and installed-tool paths remain compatible. Demo source labels are updated for
future builds; existing APK binaries and recorded run evidence retain their original identity.

Validation: the current offline suite is **1,107 passed, 6 skipped** on Linux (16 Nov 2026, 7m 30s). An earlier Windows run passed **1,015** tests. **76 final affected checks passed**, including
desktop/mobile MCP settings and generated integration names. Ruff and changed JavaScript syntax checks passed.
The 14 November documentation review found zero broken local file links. Browser fixtures
cover shared configuration, private-input omission, invalidation and responsive layouts. These checks do not claim
a fresh arbitrary-APK run, physical-device Inspector attachment or paid-provider/third-party-host acceptance.
Connection and privacy behavior is in the Studio and `README.md`.

## Android coverage workspace

Implemented full discovered-scenario mode, screen-scoped control coverage, durable masked Android action events,
pending-only continuation, reviewed AI drafts, attached read-only API/SQLite checks, and known-truth case selection.
Operation and limits are in the Android engine and `STATUS.md`.

Validation: ruff passed; 119 affected offline regressions passed; 39 MCP integration checks passed; 18 continuation,
workspace and mock Appium protocol checks passed. The browser checks cover desktop/mobile flow configuration,
coverage filtering, AI review and backend-check attachment. PR CI runs the full offline suite before merge.
Merged zero-limit/Thorough follow-up: 51 checks passed, including protected-action rules; 10 coverage-policy checks
passed, including zero as unlimited pages and positive caps with explicit reasons.

These checks do not establish exhaustive coverage of arbitrary APKs. A full physical-device/APK acceptance run and
an actual Inspector attachment are separate verification; real app defects and blocked scenarios remain visible.

## Product readiness

| Area | Status | Notes |
| --- | --- | --- |
| Web Playwright pipeline | Implemented | Offline non-slow suite green; **Thorough** raises per-run budgets only when explicit (finite; not every component) |
| Android Appium pipeline | Implemented | Offline + live emulator demos recorded |
| Studio UI | Implemented | Characterization tests; Windows `ui.bat` primary; MCP Android settings parity + incomplete-run delete |
| Optional LLM providers | Implemented | Rules-only (`LLM_PROVIDER=none`) fails closed with clear error |
| Optional MCP bridge | Implemented | Install `requirements-mcp.txt`; offline suite green; **12 tools** register via `build_server()`; `BridgeError` → `ToolError` so clients see actionable text |
| Release gates / reports | Implemented | Counts from run files only |
| Web apply-fixes (GitHub) | Implemented | Prepare scans repo; UI shows scan summary + next-steps checklist |

## Verification

| Evidence | Result |
| --- | --- |
| Offline pytest `-n 3 -m "not slow"` (Linux, 2026-11-16) | **1,107 passed**, 6 skipped, 7m 30s |
| Offline pytest `-m "not slow"` (Windows, 2026-11-14) | **1,015 passed**; earlier shared MCP/branding checkpoint |
| Earlier offline checkpoint (Linux) | **816 passed**, 2 skipped, 65 slow deselected; historical |
| Ruff | Clean |
| MCP + LLM + privacy offline | **60 passed** (`test_mcp_integration`, `test_llm_provider_errors`, `test_privacy_workflow`) |
| `LLM_PROVIDER=none` | Fails closed with explicit rules-fallback message |
| Live Android ecommerce (Sauce MDA) | Recorded in earlier local runs; those write-ups are not part of the product |
| Live MCP AI client (stdio → Android) | **Verified** on 12 Nov 2026, run `android_20261112_105018_1e0c72` |
| Live cloud LLM / third-party IDE MCP host | Not claimed (Cursor/Claude Desktop config is local) |
| Windows Job Object / DPAPI | Production target; unit-covered |

## Setup and launch

`setup\install.bat`, also called by `ui.bat` and `run.bat`, installs Python 3.13 or 3.14, the pinned packages, Playwright Chromium, and `.env`. It does not download the Android JDK, SDK, or Appium. On a PC where those tools are already installed, **Start Android test** starts local Appium and the selected emulator. Refreshing device status only checks them.

## Open by design / not claimed

- Crawl and interaction budgets bound coverage; Thorough raises floors but stays finite
- Destructive / pay / logout actions stay blocked unless explicitly allowed on staging
- Closed shadow DOM and cross-origin frames cannot be fully inventoried
- Live paid providers and third-party MCP clients require local install + user consent
- Accuracy % unpublished without a labeled live matrix
- Scripted/observed controls are not business-verified oracles

## Where to look next

- Architecture & contribution rules: `ARCHITECTURE.md`, `CONTRIBUTING.md`
- Release notes: `CHANGELOG.md`
- Install and run: `README.md`, `DEPLOYMENT.md`
