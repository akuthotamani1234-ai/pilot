# Qpilot consolidation and functional follow-up — 16 December 2026

**Result: PASS for integration; PARTIAL for the overall roadmap.** No push, release branch merge or deployment.

## Preserved Git histories

- Mac development: e9b8c01538e07cfc9c9e9fbfd146fda6cf2ffc17.
- ChatGPT continuation: 5f25e0340a768c079e5d4ef68a0c777737b55665.
- Common checkpoint: 4fbdb9d55fb65768abdd5d50119b3d7d2029bcd1.
- Merge commit: 0e9705e5a9f26facb2d553e1923fb9568f502a1b, with both development tips as parents.
- Follow-up fix: 379964a3aef3b801d5f4cc4dc1acaf9056279cad.
- Branch: integration/qpilot-consolidated.

Conflicts in approved_web.py, web_objectives.py and PHASE_STATUS.md were resolved manually. Both previous histories remain unchanged. The common signature omits worker-isolation and scheduler ID but retains component identities, expected values and all other flow semantics; the Mac gap summary retains counts of previous scenarios outside the current scope. The plan explicitly states that the application version is not established. The record traversal retains breadth-first scheduling, stable destination IDs and deduplicated gaps. Mac cart lifecycle, component identity, native persistence and requirement revision code remain present.

The automatically merged sort code initially produced a redundant control-only case alongside the real numeric assertion case (one test failed during the first integration attempt). It now combines control checks and numeric results in a single ascending → descending → ascending workflow, preserving restoration. If no data-backed collection exists, only control behavior can be verified and the missing business result is recorded.

## Focused verification

- At merge commit 0e9705e: **110 passed, 0 failed, 1 skipped**, 48.37 seconds, 12 files (advanced_web, approved_web, phase03, phase04, phase05, phase06, phase07_properties, android_dynamic, web_objectives, strict_web, scoped_execution, requirements_execution). One dependency deprecation warning.
- The skipped live private catalog probe requires an opted-in loopback storefront that is not available in this recovery environment.
- At 379964a: **54 passed, 0 failed, 1 skipped**, 2.05 seconds (phase05, phase07_properties, scoped_execution, requirements_execution; overlapping, do not add counts).
- The new AFCC regression failed on the merge commit before the fix, and passed after it. It checks both run orders and ensures a prior observed failure still prevents conflicting verification credit.
- Narrow Ruff syntax/undefined-name checks and Git whitespace checks passed. No full repository or full cross-platform regression was executed.

## Actual live functional execution

Both public practice applications were tested using the existing Qpilot planner and typed browser runner directly, guarded read-only, one worker, without AI calls. This is not Studio UI validation. No new synthetic application was created. Existing fixture tests are separate regression evidence.

### Catalog adaptive closure

Site: https://webscraper.io/test-sites/e-commerce/static/phones/touch

At 0e9705e, three pages were reached and two read-only product consistency contracts discovered. Both cases were frozen in the initial manifest, intentionally executing only the first.

| Step | Result |
|---|---|
| Initial Nokia 123 comparison | Passed, 4 assertions; 24.99 observed both in listing and details. |
| Initial coverage | 1 of 2 verified; one unexecuted. |
| Fresh follow-up discovery | Exactly one remaining contract, no repeated execution of the verified case. |
| LG Optimus comparison | Passed, 4 assertions; 57.99 observed both in listing and details. |
| Initial final coverage calculation | Incorrectly stayed 1 of 2: the original Not run receipt vetoed later successful evidence. |
| Reconciliation at 379964a using the unchanged live receipts | 2 of 2 verified; 0 remaining. |
| Fresh live follow-up planning at 379964a | 2 of 2 verified; 0 additional contracts generated. |

Both browser executions and their initial discovery passes took 36.65 s together at 0e9705e. The ledger fix is verified by rescoring those original live receipts and by a separate fresh live plan; the two browser assertions were not rerun on 379964a. A never-executed case with zero checks and no assertion evidence now abstains rather than contradicting a later valid receipt. A prior failed or ambiguous result is still left unresolved in the presence of conflicting evidence. This is closure of two observed contracts only, not exhaustive website coverage or version-aware proof.

### Toolshop sorting

Site: https://practicesoftwaretesting.com/

At 0e9705e, automatically discovered the numeric sorting candidate after collection readiness (6.219 seconds, 25 attempts). Generated one contract instead of a separate control-only case plus numeric case. All seven assertions passed:

- Sort control enabled.
- Ascending control value and actual visible numeric ascending prices.
- Descending control value and actual visible numeric descending prices.
- Restored ascending control value and actual visible numeric ascending prices.

Planning plus execution: 26.2 seconds. No confirmed application defect. This validates the newly combined sort case, not all Toolshop workflows at this commit.

Selected live receipts are preserved in engineering/evidence/consolidated-functional-verification.json. Original earlier independent and Mac evidence documents are preserved separately.

## Remaining scope

No roadmap phase is newly accepted in full. 01–06 retain bounded acceptance with stronger observed coverage reconciliation; full multi-hop exploration, universal business inference and larger live bulk execution remain open. Private cart and Android results supplied by the Mac branch were not independently repeated here; no device, Appium server or authorized private storefront was available. Live Jira/Confluence remains blocked pending the user's configured connection. Multi-device, cross-platform coverage and release validation are incomplete.

## Import

The incremental bundle requires the existing Mac development commit e9b8c01. Fetch the resulting integration branch into a new review ref. On the Mac, abort the prior uncommitted merge only if no manual edits have been made since the reported conflicts, and then fast-forward integration/qpilot-consolidated to the verified integration tip. Preserve both original branches. Do not reset or push.
