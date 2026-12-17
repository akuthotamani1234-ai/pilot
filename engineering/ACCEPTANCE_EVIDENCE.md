# Phase 03 acceptance evidence

2026-12-15 · local Studio and Chromium · implementation `255fea68a9e6dc6605cab07eb2498920fa8c4232`

**PASS for the bounded acceptance gates.** No gate failed in the final checks. Phase acceptance remains with the reviewer. The site-wide release verdict is separately **Insufficient Evidence**.

## Live evidence

[Local evidence archive](../runs/phase03/phase03-evidence.zip) · SHA-256 `0007f31d3a713126d841955f5312f16b3d1d08a638c8504a15a69297807bb6ca`. The run directories are ignored by Git. Keep the archive with this checkout for independent review.

* [Expand Testing dropdown](https://practice.expandtesting.com/dropdown) was the unfamiliar UI. Its [practice site](https://practice.expandtesting.com/) invites automation. See [discovery](../runs/phase03/ui-1797358745375461000/discovery.json), [Studio](../runs/phase03/ui-1797358745375461000/studio.png) and [inventory](../runs/phase03/ui-1797358745375461000/inventory.xlsx).
* [Web Scraper phone catalog](https://webscraper.io/test-sites/e-commerce/static/phones/touch) is an authorized [training site](https://webscraper.io/test-sites). The earlier baseline used its laptop category. See [discovery](../runs/phase03/ui-1797358767383626000/discovery.json), [review](../runs/phase03/ui-1797358767383626000/review.png), [final Studio screen](../runs/phase03/ui-1797358767383626000/studio.png), [approved steps](../runs/phase03/webscraper.io_20261215_234947/approved_cases.json), [results](../runs/phase03/webscraper.io_20261215_234947/results.json), [HTML](../runs/phase03/webscraper.io_20261215_234947/report.html), [Excel](../runs/phase03/webscraper.io_20261215_234947/test_cases.xlsx) and [release summary](../runs/phase03/webscraper.io_20261215_234947/summary.json).

| Gate | Final observation |
|---|---|
| A | Studio received the two URLs, public test permissions and exploration settings. No product, application selector, instruction or JSON was supplied. |
| B | Expand Testing yielded four distinct states with three transitions. The catalog yielded three observed states and two transitions, including a scroll observation and detail navigation. |
| C | Qpilot selected Nokia 123. The approved runtime checked catalog identity, destination, name equality and the numeric price 24.99 against the earlier capture. Four checks passed in 3.643 s. The cross-page name is redacted in published evidence. This verifies consistency, not the correct market price. |
| D | Three different dropdowns changed selection on the same /dropdown route. The changed node IDs match the three chosen controls. No independent requirement was available and no business pass was awarded. |
| E | Each preview JSON inventory matched its downloaded HTML and XLSX rows. Final catalog coverage matched raw JSON, Studio case data, HTML and XLSX. Counts below. |
| F | The action traces show three local selections, bounded scrolling and a single approved catalog navigation during execution. No form submission, account action, cart mutation or unrelated case. Public preview restricts HTTP methods, local probes block document navigation, and approved execution uses isolated contexts. Network metadata is sampled, not an independent server-side audit. |
| G | 83 passed in 61.42 s. JavaScript syntax and Git whitespace checks passed. |
| H | Playwright drove the actual local Studio UI through URL submission, public access, discovery, inventory downloads, catalog approval, run and completed 1/1 display. No API stubs or synthetic target sites were used for live gates. |

## Coverage accounting

| Inventory | Explored | Unexplored | Inaccessible | Blocked | Not tested | Requirements needed |
|---|---:|---:|---:|---:|---:|---:|
| Dropdown preview | 3 | 15 | 7 | 0 | 21 | 4 |
| Catalog preview | 0 | 105 | 44 | 0 | 131 | 18 |

The first four columns describe local probe disposition. The last two independently partition the same controls by verification status. Detail navigation and scrolling are page transitions. The isolated catalog execution observed all 149 preview controls plus one additional control. Its [coverage](../runs/phase03/webscraper.io_20261215_234947/functional_coverage.json) contains 131 not tested, 19 requirements needed and one separately verified property. No partial, failed, blocked or inconclusive property was recorded. Model calls, tokens and inference cost were zero.

## Corrections and limits

The first dropdown UI attempt timed out before a preview. Explicit Rules only selection resolved setup. An early walk revisited the same select. The final scheduler prioritizes unseen controls and never redispatches a control during recovery. The initial catalog run showed stale 0/1 progress and an erroneous start-page failure because the contract-only path skipped general crawling. The rerun displayed 1/1 and reported site-wide readiness as unassessed. General crawl page counts exclude the separate discovery graph.

The explorer follows a bounded path, without exhaustive branch backtracking. Same-origin frames and open shadow roots are observable. Closed roots and foreign frames are outside scope. Form fields are observed without submission. Dialog dismissal, ARIA panel controls, menu disclosures, pagination buttons and lazy loading are guarded paths, not all independently exercised in these live runs. Changed state is observational evidence only. No claim is made about every possible UI or an entire application.

Focused command from the isolated checkout:

```sh
../management/.venv/bin/python -m pytest -q --tb=short tests/test_advanced_web.py tests/test_strict_web.py tests/test_approved_web.py tests/test_web_objectives.py tests/test_guided_ui.py tests/test_qa_contracts.py tests/test_phase03.py tests/test_report_clarity.py
```

## Phase 04 · Autonomous functional scenario generation

Phase 03 accepted by the user within the bounds above. Phase 04 implementation `73f6080001cca39e4648acc96bad52ca8b962665` preserves the previous generator and adds eligible radio groups, combinatorial options and table search. Live runs preceded the final preview-only decision row annotation. Evidence under `runs/phase04/` includes Studio screenshots and preview.json in ui-* and approved_cases.json, results.json, model files, test_cases.xlsx and report.html in the corresponding run folders.

| Authorized URL | Studio folder | Execution folder | Assertions | Case seconds |
|---|---|---|---:|---:|
| https://practice.expandtesting.com/dynamic-pagination-table | ui-1797359225318044000 | practice.expandtesting.com_20261215_235710 | 8 | 4.546 |
| https://practice.expandtesting.com/form-validation | ui-1797359246998078000 | practice.expandtesting.com_20261215_235731 | 4 | 4.531 |
| https://www.selenium.dev/selenium/web/web-form.html | ui-1797359265443629000 | www.selenium.dev_20261215_235748 | 6 | 3.849 |
| https://practice.expandtesting.com/dropdown | ui-1797359281833880000 | practice.expandtesting.com_20261215_235806 | 16 | 16.066 |

Seven generated cases passed through real Studio in Chromium. The four behavioral targets were table filter exclusion and restoration, required text validity for A versus empty, native radio exclusivity and reversal, and four combinations across two dropdowns. The table term Mathematics came from a visible cell. No submission or login. Case seconds exclude discovery and setup outside the cases. Zero inference calls/tokens/cost. No site-wide release conclusion.

Focused tests passed 89/89 in 60.26s using the Phase 03 command plus tests/test_phase04.py. Six Phase 04 unit checks passed separately. Numeric endpoint and outside-range partitions were exercised on the existing test fixture. No live numeric-range claim. Live option representatives used first/last eligible values, with all four pairs. The generator excludes unsupported constraints and ambiguous/sensitive targets. Review approves the filter and retention semantics. These relationships do not establish all business rules or application-wide recall.

## Phase 05 · 2026-12-16 · 0f86de563137c480632e05410d95a4f46a0404af

PASS for sampled option retention. In Studio use Rules only, public discovery on https://practice.expandtesting.com/dropdown and prior ID practice.expandtesting.com_20261215_235806. The fixed two-by-three sample lacked (1, LR) and (2, LR). Chromium preview and approval produced practice.expandtesting.com_20261216_004626. Two additional cases checked enabled controls and exact selected values after both selections. Eight checks passed in 6.233 and 4.906 case seconds. Verified pairs rose from 4/6 to 6/6 (+33.33 percentage points). Zero model calls, tokens or USD. Repeat discovery with both IDs generated no contract. See runs/phase05/closure.json, ui-1797362179707862000 and both run folders under runs/phase04. No claim about all country options or backend persistence.

Independent browser observations in runs/phase05/independent.json include filtering 3→1→3, required validity, radio reversal and option combinations. audit.json records 30 altered evidence copies rejected as inconclusive. Regression command from checkout using management venv:
`python -m pytest -q tests/test_phase05.py tests/test_approved_web.py tests/test_strict_web.py tests/test_web_objectives.py tests/test_advanced_web.py tests/test_phase04.py` (41 passed). Phase 05 unit checks also passed after handling locatorless steps and multiple prior IDs.

## Phase 06 · 2026-12-16 · 0c0d02603444c93414b1a193e377c3077b8aa87f

PASS for reviewed independent local controls. Run Studio with TEST_WORKERS=2 and LLM_PROVIDER=none. Use public Rules only discovery on https://practice.expandtesting.com/dropdown, confirm isolation, approve, compare Watch on and off. In runs/phase06 the Studio runs ending 005115 and 005220 showed peak simultaneous assertion intervals of one and two. Both screenshots and previews are in ui-1797362468394297000 and ui-1797362531563201000 respectively. Direct run_contracts with the same isolated flows, workers=1 then 2, took 7.326 and 5.107 seconds. All four runs agreed on order, four case IDs and all 16 expected/actual comparisons. Zero AI calls. This single timing comparison is not a throughput guarantee.

The initial regression exposed STOP overriding interrupted cases. Restored priority for durable blocked receipts. Rerun the Phase 05 command adding tests/test_phase06.py (43 passed). Dispatch fault, resume and stop tests are local regression evidence only.
[Local Phase 05–06 evidence](../runs/phase06/verification-evidence.zip) SHA-256 93fab391c3c1f328dd78dbbd06690e6c22aedef0e77b90592e4286761ced7eac. Ignored by Git.

## Phase 07 · 2026-12-16 · e18d85a6f45d7287983989ac0573622bc669076a

BLOCKED for live acceptance. No configured pilot-engine Atlassian credentials or confirmed issue, linked page and application scope. No live imports, external writes or end-to-end requirement verdict. Phase 08 has not started.

Local regression only (runs/phase07/regression.log) — 303 passed in 9.52 s using `python -m pytest -q --tb=short tests/test_atlassian_*.py tests/test_jira_workflow.py tests/test_requirement_assertion_evidence.py tests/test_requirements_execution.py tests/test_requirements_api.py`. Loopback access required. The incremental import test originally used a fixed update older than the cursor. The edit now follows the first sync and the version-change assertions remain. An edited case retains the earlier receipt in history while losing current pass credit in matrix, summary and criterion reporting.

### Phase 07 live preflight · 2026-12-16 · 5b0ae130621033894293d4f3bc1491a6b109373d

Read-only SQLite checks found zero connections in each default Studio store (pilot-engine, pilot, management). No local Studio credentials file or Jira/Confluence environment configuration was available. QPL availability remains unknown. No Atlassian calls, source edits or simulated imports.

With the management virtual environment, invoke backend.web_objectives.autonomous_plan("https://practicesoftwaretesting.com/") without interaction budget. The live Chromium run recorded 3 states, 2 transitions and 79 candidate features in 15.551 seconds. The review list was empty. No contracts approved or executed, no requirement credit. Local summary in runs/phase07/toolshop.json. Blocked before live import, review, execution, trace and revision invalidation. Use a linked source with accessible revisions or an authorized owner update for the revision check.

### Phase 07 independent work · 2026-12-16 · 1ceb2f3546c5958319e9be881c4d763e7e51aaf8

The baseline at a1962bb had one early observation pass plus a scroll retry. In backend/web_objectives.py, discover_objective(AUTO) used autonomous_plan with no interaction permission. CANDIDATES required ID-bound selects outside forms, constrained fields, linked search tables, radio groups or an identifiable priced record. Toolshop's accessible sort select had no ID and sat in a GET wrapper. Category and brand inputs were checkboxes. The document shell became available before those controls. A separate guarded Chromium observation returned net::ERR_FAILED for the product request, so neither price cells nor a detail link were established. No inference about the cause of that network failure. The 79 entries in ApplicationModel.features counted components. They did not supply 79 test oracles.

In backend/web_objectives.py see CANDIDATES (349), autonomous_plan (536 at this commit), relationship_flows (672) and record_plan (298). Discovery polls for late controls, classifies dependent candidates and extracts eligible associations. backend/web_state.py explore_states (270) samples changed states, prioritizes previously unseen control families and reports depth, action or time exhaustion. Local discovery still needs explicit permission. The walk follows one path and does not replay dependencies. Component scan, readiness and representative sampling bounds remain. backend/qa_runtime.py dispatches reviewed operations. backend/qa_web.py validate_price_sort (69) rechecks the exact native price direction and rejects submitting forms. observe_property (108) reads back state. backend/approved_web.py classify and reconcile still gate coverage.

Reproduce with RUNS_DIR=runs/phase07 LLM_PROVIDER=none, start backend.server:app, open Studio in Chromium, public Rules only, https://practicesoftwaretesting.com/, URL discovery, local interactions enabled, Watch off, depth four. Review generated controls before approval. No manually provided selectors or products. Under runs/phase07:

* ui-1797363475625227000 exposed premature candidate collection. First executed run ending 010903 had one pass, a false category mismatch from pairing a parent with a child and a protected sort rejection. No product bug credited. Requiring leaf siblings gave two passes at 011230, with the initial sort check inconclusive before readiness.
* ui-1797363868477204000 and practicesoftwaretesting.com_20261216_011452 recorded one page, six states, five same-route transitions, four local probes, depth reached. 43 untested and 36 requirements-needed component entries. Three distinct reviewed properties generated and executed. Sort direction selection asc→desc→asc passed four checks. Category and brand sibling selection, peer retention and full deselection each passed eight. The oracle is the approved native selection state after a specified operation. All 20 actuals matched. No failed, blocked or inconclusive cases in this final batch. No confirmed application defect. One serial Chromium worker, 29.18 execution seconds, zero model calls, tokens and USD. No CPU or peak memory measurement.
* No credit for result relevance, membership, numeric ordering, product identity, navigation, pagination, totals or backend changes on Toolshop. No authenticated operations or writes. Other typed generators require explicit structure and independent witnesses. No site-wide coverage percentage.

### Toolshop requirements import checklist · live BLOCKED

1. Configure local per-tenant read credentials for Jira and Confluence in Studio. Check connection status and QPL project access. Never put secrets in the evidence archive.
2. Import only applicable QPL issues and linked page versions. Verify criteria citations, source IDs, linked changes and duplicate-free incremental sync. Reject unrelated requirements and clarify unspecified search, pricing and filtering rules.
3. Review each criterion, approved steps, expected result, allowed environment and prerequisites. Map exact observed controls. backend/atlassian/bridge.py preview_web_contract is a local preview helper for explicit approved clauses. It preserves revisions and assertion IDs and does not launch a run. The normal Studio requirements path still uses _tests_for and collect. Automatic Studio dispatch of the new preview remains unvalidated.
4. Approve the reviewed scope, run against the authorized target, reconcile actual receipts with versioned cases, compare matrix, coverage and accountability. Require a private target for writes.
5. Reimport an owner-provided revision. Confirm earlier evidence remains historical, current credit disappears and a new review and execution are required. No live Atlassian acceptance or writeback occurred.

### Independent follow-up evidence

a873e2fecf421efd428de4501006dd93c51d16d8 adds structurally linked list filters and explicit contains/filter searches with positive and negative witnesses plus restoration. No live product-list validation. These additions followed the final Studio batch. No guesses about free-text ranking or unseen products.

Android API 36.1, Medium_Phone_API_36.1, read-only disposable data, no snapshot, four cores and 3072 MB. Two earlier boots did not yield usable hierarchies. ADB launched android.settings.SETTINGS, DISPLAY_SETTINGS and SETTINGS in com.android.settings. UIAutomator dumps were read locally using backend/android.py extract_screen and backend/android_dynamic.py stable_fingerprint. First sample 76→63→78 nodes had unequal Settings hashes. After boot settled, repeat with three seconds between launch and inspection gave 78→63→78 with identical first/last hashes and a distinct Display hash. See mobile.json and mobile-repeat.json. This exercises inspection and identity only, without autonomous device navigation, APK acceptance, writes or cross-platform parity claims. The emulator was stopped.

Focused commands in pilot-engine, management venv. 403 passed in 155.80 s, then 54 passed in 110.96 s after linked-list changes (overlapping tests). The requirement mapper test used local data only.

```sh
../management/.venv/bin/python -m pytest -q --tb=short tests/test_phase05.py tests/test_approved_web.py tests/test_strict_web.py tests/test_web_objectives.py tests/test_advanced_web.py tests/test_phase0{3,4,6}.py tests/test_phase07_properties.py tests/test_android_dynamic.py tests/test_qa_contracts.py tests/test_qa_web_pipeline.py tests/test_atlassian_*.py tests/test_jira_workflow.py tests/test_requirement_assertion_evidence.py tests/test_requirements_execution.py tests/test_requirements_api.py
../management/.venv/bin/python -m pytest -q --tb=short tests/test_phase05.py tests/test_approved_web.py tests/test_strict_web.py tests/test_web_objectives.py tests/test_advanced_web.py tests/test_phase03.py tests/test_phase04.py tests/test_phase07_properties.py
```

[Local archive of 53 artifacts](../runs/phase07/live-evidence.zip) SHA-256 b703c5fcf6846d33793219e6f29ee8fa38b422b63728f3b16fbdc9d7e62ffc2c. Ignored by Git. Prior unsuccessful runs retained alongside final receipts. No live Jira, Confluence or release acceptance.

## 2026-12-16 · independent increments on a0505c2

Source commits 4fbdb9d55fb65768abdd5d50119b3d7d2029bcd1, ffd683e177326b1e7115c2dbdd8efd94897177ea and 6f6a8835d9fbd51c0d6d05dc9a0ab7f4d5d7efb2. Local artifacts below are relative to runs/continuation. verified-evidence.zip holds selected case manifests, checks, screenshots, closure metrics, native evidence and test logs. No raw browser profiles, databases, server logs, APKs or credentials in the archive.

### Private Django Oscar 4.0 sandbox

The original Studio UI run 127.0.0.1_8822_20261216_094046 used a generated contract (ui-1797394243226336000/preview.json). Its two adds and £27.98 line check are bounded prior evidence. A developer supplied the generator, disposable store, operator opt-in, URL and approval. No manually authored contract or product selection. The generator uses a predefined English form and price pattern. It does not infer arbitrary cart rules.

At 115130 the first extended Studio run was inconclusive after 12 cart checks. The JS submit handler dispatched XHR instead of navigation. After narrowly allowing the validated AJAX submission, 115235 passed (27 cart and four detail assertions). Further row-scope tightening initially rejected a fragment-only action as a competing identity. The resolver now ignores same-document references.

Final Studio run 127.0.0.1_8822_20261216_120152, ui-1797402705357031000/{preview.json,review.png,studio.png}. With the local sandbox running, set QPILOT_LOCAL_CART_ORIGIN=http://127.0.0.1:8822 on the Studio process. Use http://127.0.0.1:8822/en-gb/catalogue/ in Rules only, anonymous session, autonomous properties, prior run 127.0.0.1_8822_20261216_094046. Review and approve. In this snapshot 1/2 current proposals had matching evidence. The obsolete cart flow got no credit. Only local_cart ran, 37 steps, 27/27 assertions in 2.869 s. Reconciliation against the two current contracts from 115235 gave 2/2. This denominator excludes undiscovered functionality.

| Operation | Independent expected value | Observed |
|---|---|---|
| Two distinct titles captured from listing | Library Resources & Technical Services and Php And Mysql Web Development, one each | Both matched by item path and captured title, quantities 1 and 1 |
| Initial basket | £13.99 + £6.99 | £20.98 |
| Update first line | £13.99 × 2 = £27.98, combined £34.97 | Quantity 2, £27.98 and £34.97 |
| Set first quantity to zero | First absent, second unchanged, £6.99 | One line, second title matched, quantity 1, £6.99 |
| Set second quantity to zero | Second absent, zero quantity controls and empty message | All matched |

Component trace showed two tag lookups and eleven item lookups with 2 visible candidates and 1 match each. These are lookups, not separate features. Independent read-only catalog regression rejected 20 identical buttons, resolved two distinct discovered records to unique forms, and rejected an unknown path. No checkout, order, account or payment actions. The quantities use form submission, not the Remove link. No discount, shipping or tax oracle.

### Public Toolshop and coverage

Public read-only Studio runs practicesoftwaretesting.com_20261216_093219 (6 cases, 37 checks) and _093638 (2 additional isolated cases, 12 checks). Price order both ways, known exact item search, reversible pagination, product name and price, and facet controls. Category membership 4/9 → 7/7 → 4/9, brand 5/9 → 9/9 → 5/9. Two assertion windows overlapped 0.598 s. The list metadata establishes consistency with displayed results only. The backend classification itself remains unverified.

deep-closure.json recorded three resolved detail destinations out of three attempts within four pages. These are sibling destinations. Multi-hop depth was not demonstrated. Product identifiers rotated. Only one of seven current proposals matched prior evidence. Of six remaining, two newly resolved cases ran via the runtime in details-1797402478128438000. Pliers $12.01 and Bolt Cutters $48.41 matched catalog names, destination paths and prices (8 checks, 4.895 and 4.817 s). Four remain outside this follow-up execution (first item, search, pagination and sort-control retention). Playwright logged route cancellation callbacks on shutdown. No assertion credit comes from those callbacks.

### Android and regressions

Tasks.org 15.14.2 on read-only emulator-5582, Android API 36.1, airplane mode on, Wi-Fi off. APK SHA-256 639218b9a1f787be037b71df3954fe1475bc982088a8ea865e067fe02cd16a37. Operator selected offline onboarding. Unlike native-result.json (editor opened manually), native2-result.json records autonomous discovery of Create new task from the list, generated title, Save, exact text, app termination/relaunch and exact text again. Probe 787e76c9b76d matched, 2 checks, 15.153 s. Direct Appium adapter, no Studio Android acceptance. Archive hashes hierarchy fingerprints. All reported functional probes ran deterministically with zero model calls, tokens or model fees. Development and infrastructure cost unmetered.

Focused regressions at ffd683e used ../management/.venv/bin/python -m pytest -q --tb=short tests/test_phase0{3,4,5,6}.py tests/test_phase07_properties.py tests/test_web_objectives.py tests/test_advanced_web.py tests/test_approved_web.py tests/test_strict_web.py tests/test_android_dynamic.py tests/test_requirements_execution.py tests/test_qa_contracts.py tests/test_scoped_execution.py (133 passed). Final targeted check with QPILOT_PRIVATE_CATALOG set to the local URL and the origin opt-in used tests/test_scoped_execution.py tests/test_phase05.py tests/test_phase06.py tests/test_android_dynamic.py tests/test_approved_web.py tests/test_phase07_properties.py (42 passed, overlapping). node --check frontend/chat.js passed. Local helpers ui_closure.py and native2.py require the approved disposable environments. Emulator and local test services stopped.

## 2026-12-17 · frozen completion

[Issue-to-gate evidence](ISSUE_GATE_LEDGER.md) records the authorized Oscar, Toolshop and Tasks.org diagnostics, exact commit lineage, retained failures, tested denominator and limitations. Previous results remain historical.

### Frozen B · 17 December 2026
See ISSUE_GATE_LEDGER.md and runs/gate-b. At 8f789aa real Studio Oscar download matched both executed cases and nine assertion IDs. Browser constraint matrix separately passed on Expand Testing. Aurora blind discovery failed to generate a single executable scenario under either budget. No acceptance credit for navigation. The subsequent 0123ee5 traversal change has 33 focused checks only. Independent inventory and both original plans retained separately.

### B recovery · 17 December 2026
See ISSUE_GATE_LEDGER.md and runs/gate-b/correction-evidence.zip. Recovered two automatically generated Magento product consistency cases in separate diagnostic runs (6 and 4 checks). Export identities checked. The focused proposal duplicates one of those flows. No model-mediated result, fresh blind score, mobile validation or new acceptance.

### Live inference and blind evaluation · 17 December 2026
See ISSUE_GATE_LEDGER.md for exact commits, validation commands, exclusions and receipt hashes. Actual llama3.1:8b model selection led to a verified Magento comparison. Cumulative historical receipts increased from two to six including an independent known-item search. TestMu's frozen blind sample failed 0/8. Three exact document routes were verified only after the blind run. 155 focused checks passed, one skipped. Evidence remains in runs/gate-b/live-inference.zip.

### Continuation from 91343807

The continuation entry in engineering/ISSUE_GATE_LEDGER.md indexes runs/next/measure.log, runs/next/parity/summary.json and runs/android_local_probe_02/android_results.jsonl. Web Scraper grew from 6 to 28 reviewed signatures within one property family. Oscar grew from 3 to 13 across two bases. Android persistence passed two assertions with insufficient overall evidence. No independent acceptance credit.

### Gate B frozen execution 4cd1e18

See ISSUE_GATE_LEDGER.md and runs/outcomes/{preflight.sha256,holdout/plan.json,holdout.log,post.sha256,regression.log}. Independent sample sealed before execution. 0/11 verified. Earlier development checks are separate.

### Gate B e372261

See ISSUE_GATE_LEDGER.md and runs/trace/{original-40.json,final/summary.json,preflight.sha256,post.sha256,blind/summary.json}. Nine diagnostic assertions passed. Two holdout control checks received no business credit.

### Gate B · 6a7df9f

See ISSUE_GATE_LEDGER.md and runs/table/{measured/exec/results.json,preflight.sha256,post.sha256,blind/exec/results.json,reg.log}. All measured execution checks passed. Independent completeness target missed.

### Composed workflow diagnostics

See runs/composition/evidence/exec/results.json and runs/composition/hockey/exec/results.json. These are known-target diagnostics. No independent Gate B credit.

### Bounded composition evidence

See runs/bounded/evidence.sha256 and ISSUE_GATE_LEDGER.md. Practice Automation passed 11 composed assertions, Hockey Teams passed ten compatibility assertions, and six negative receipt variants earned no pass credit. Diagnostic scope only.

### Review corrections

See ISSUE_GATE_LEDGER.md and runs/review-fixes/evidence.sha256. The three diagnostics passed 28 assertions across seven workflows. Modified receipts earned zero coverage.

### Studio v2 functional grounding

Frozen candidate `b26e5e75af2faeaea28e3a9c3220584891470b38` passed the Automation Exercise and CommitQuality diagnostics in Chromium Studio. The separate QA Store holdout failed **0/5** at the unchanged **90%** threshold. The earlier CommitQuality independent verdict remains **0/4**. [Diagnostic and holdout evidence](STUDIO_V2_FUNCTIONAL_GROUNDING.md).
