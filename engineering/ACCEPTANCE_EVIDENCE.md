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
