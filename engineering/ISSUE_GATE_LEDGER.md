# Frozen completion plan · issue and gate ledger

Baseline a0ad2adb7403a20ad61c92b79af2a4bf63e036d2, clean integration/qpilot-consolidated, checkpoint/frozen-a0ad2ad. The master roadmap remains authoritative. Evidence paths are under runs/gate-a unless otherwise stated. Raw failures retained locally. Python 3.14.2, Playwright 1.64.0, pytest 9.1.1, Appium 3.9.1 and Python client 6.0.0.

## A · bounded technical evidence collected, external review pending

| Issue | Change and evidence | Result |
|---|---|---|
| A1 navigation lost all proposals | a33bb8c7f2757f0cfcddfec0c51f665b777a21a1, oscar6/plan.json and run/results.json. Private Oscar copy with exploration enabled. GET sort returned 200, state 9be29170dffb018e7d2b → 3bd0a862a880106235a6 → original. Four retained cases, 39 checks including 27 basket checks. Unexpected checkbox navigations refused. | Pass within tested scope |
| A2 transport and main document status | 1bb815852753e11766fe29e719cf7d783dbb508e and db3f153e11b5d015fe6f81c254fe191ba26cb19a. Browser-local Oscar diagnostics transport2.log and transport3.log. Aborted document returns incomplete inventory, no proposals. Setup 500 inconclusive. Approved destination 500 failed with observed_server_error, root cause unconfirmed. Initial broad interception stalled in route drain (transport.log), equivalent retry after parser wait passed with no shutdown traceback. | Pass for these diagnostics |
| A3 disclosure | a33bb8c, disclosure/plan.json and summary.json. Mobile Toolshop had one unresolved target, no unique reverse association, no independently testable panel. Fallback requires a unique reverse aria-labelledby and a hidden-to-visible witness. | Explicit blocked exception, no positive live replay credit |
| A4 cancellation | db3f153, stop/results.json. One started case Stopped, next Not run. Earlier a33bb8c mixed.log recorded four unstarted rows before dispatch and four on resume. Parallel Oscar hit an actual SQLite lock and HTTP 500. No parity claim. Prior blocked mutation markers retained. | Pass for stop accounting |
| A5 deadline | db3f153, android-fresh.log and android-fresh/device_deadline.json. Prior lock on 5582 left untouched. Fresh read-only AVD 5592 offline, Tasks.org. Two platform Wait recoveries then repeated ANR, zero screens and actions, incomplete at 64.552 s of 100, cleanup confirmed. No mobile business credit. Hard watchdog and recovery retry tested separately as regressions. | Bounded failure receipt, app execution blocked |
| A regressions | 1bb8158 web2.log 94 passed after fixing two stop classifications. db3f153 mobile.log 92 passed, overlapping. Initial web.log retained. No full suite. | Focused pass |
| A external validation | review/input.txt submitted to tool-disabled Claude CLI at db3f153. Weekly limit, no review result, zero billed API cost. No approval implied. | Pending |

Use ../management/.venv/bin/python from pilot-engine. Exact test file sets are test_{independent_validation_repairs,state_replay,destination_closure,phase03,phase06,metrics,strict_web,approved_web,advanced_web}.py and test_{android,android_pipeline,android_dynamic,android_thorough,android_app,discovery_deadline,independent_validation_repairs}.py in tests/ with -m pytest -q --tb=short. Oscar ran via ../validation-evidence-a0ad2ad/scripts/discover_and_run.py with the loopback catalog URL on port 8823, new output directory and five actions, operator opt-in on that origin only. The controlled HTTP scripts, stop.py and android_fresh.py are retained next to their logs. Functional probes had no model calls. No paid services used.

## B · autonomous business properties and export

All paths below are under runs/gate-b. Development applications are excluded from holdout scoring.

| Scope | Evidence | Result |
|---|---|---|
| 667d6c0ad810b1c3bcc46f8122d31229ffd5f89c | probe.py, attempt2.log and 1797447504216373000. Oscar URL-only proposal, filtered to the new property for this diagnostic. The declared same-origin GET, exact query, successful document receipt and returned title agreed for Php And Mysql Web Development. | 5 checks. Known-item retrieval only. No guarantee about ranking or exclusion. |
| Required pairs during 667d6c0 development | forms.py, forms2.log and 1797447437568132000. Expand Testing /form-validation, required text and date. Empty pair → text only → both → date only → empty. Expected and observed invalid counts 2,1,0,1,2. | 16 checks passed. Browser constraints only. Cleared test fields. No POST or persistence claim. |
| 8f789aa88814ef4e66f60b4945f1a4f952657b32 | ui.py, ui-1797449636789672000 and 127.0.0.1_8823_20261217_010401. Chromium Studio, Oscar private copy, rules only, anonymous URL, preview, download and explicit execution. | 2/2 passed, 9/9 IDs matched, 1.9 s reported run, zero AI calls and USD 0. Downloaded manifest digest matched approved_cases.json SHA-256 053dc3c8294e7f7ea1fef52424c487f80a6b019be88d88014570301df399b3c0. No approval token exported. |
| Regression | regression.log at 667d6c0. Run ../management/.venv/bin/python -m pytest -q --tb=short tests/test_{form_outcomes,advanced_web,web_objectives,phase04,phase05,phase06,phase07_properties,state_replay,destination_closure,approved_web,strict_web,qa_contracts}.py | 134 passed in 83.31 s. Export increment separately checked with test_form_outcomes.py (9 passed) and node --check frontend/chat.js. |

### Blind holdout

No prior Aurora match found in local Git history or searched target metadata. This cannot establish use outside the workspace. Independent inventory SHA-256 e29c2b430c4fde0a29dd915227d579dc31a62948b749a709175e619155be02ab, stored outside the checkout. Only provenance and access terms checked before generation. No inventory supplied to Qpilot. Aurora invites testing at https://auroracreation.com/knowledge/magento-2-demo/ and robots.txt returned 404. Restricted this measurement to paced public same-host GETs with one worker. No account, order or cart mutation. No AI calls.

At 8f789aa, blind/check.py called autonomous_plan from the public English entry URL. First budget 3 pages, 4 actions, depth 2. In 27.03 s, 3 pages, 5 states, 4 transitions, 20 gap records and zero executable contracts. The 460 candidate entries are not a feature denominator. Two visited destinations had no eligible independent property. Preserve blind/plan.json and initial.sha256. Increased only the page budget to 10 in blind/wide/check.py before scoring.

**Gate B failed.** Same build, 62.34 s, wide/plan.json SHA-256 dd0c751efdb85b591e3200657840a3f9454b2900a7889ed845d2aec8e61d0bba under blind. Nine attempts, seven resolved destinations, eight recorded paths including a slash variant, 12 states, 11 transitions. Seven destinations lacked eligible properties, two were inconclusive (route or property unresolved), 13 deferred by budget/path. External stylesheet blocked by the additional host guard. No generated cases, no business executions or assertions, no confirmed application defect. No handcrafted fallback.

After sealing both plans, the independent file checksum matched. Minimum inventory comparison, 0/34 scenarios generated, none verified. Counts include scope conflicts so omissions remain visible.

- M1 navigation and M2 landing content observed only. No property coverage for M3–M10 or M21. M16–M18 outside permitted actions. No verified module.
- P1–P9 missed (search, sort, filter, page, bundle, identity). N1, N10, N11 missed. N2–N3 security-style inputs and N4–N9, N12 non-storefront or restricted flows excluded. B1–B3, B6–B9 and B13 missed. R1–R5 missed. No assumed inventory value treated as a confirmed defect.
- Outside minimum, P10–P11 and R6–R10 blocked in the GET-only run. Other inventory extras remain untested. No cross-user data or write tests.

At 8f789aa backend/web_objectives.py search_submission requires unique declared form and record binding. walk_public_graph queued all initial links before children and emitted no destination case without eligible property_flows or relationship_flows. No record contract resolved. The two unresolved exceptions cannot be diagnosed more precisely from this capture. 0123ee505c230e5c577f93b743bfe42989cacb17 now prioritizes a novel child on an unproductive root branch without preempting a shorter queued path. Records exception type and stage without raw error content. Run ../management/.venv/bin/python -m pytest -q tests/test_{phase07_properties,destination_closure,form_outcomes}.py --tb=short (frontier2.log, 33 passed). Logic validation only. No retrospective rescore. A new independent holdout is needed for a fresh blind acceptance measurement. Claude's inventory is separate from the pending source and execution review.
