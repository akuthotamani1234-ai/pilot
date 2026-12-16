# Qpilot — Independent continuation, 16 December 2026

**Status: PARTIAL.** The uploaded Git bundle includes 4fbdb9d55fb65768abdd5d50119b3d7d2029bcd1, a newer checkpoint than a0505c2b88c79e4cc6fc7d50e62d397b4c91a72a. Its branch was restored without a separate patch. The original bundle was not changed. No push, final-branch merge, or deployment was performed.

## Implementation

| Commit | Change |
|---|---|
| 96c4685fad8a1a363c173e1accf5692b8d4216aa | Retain exact evidence-backed scenario coverage in partially completed batches; validate supplied manifests; leave conflicts and unexecuted scenarios open. Stable scenario identities, breadth-first record traversal and deduplicated gaps. |
| 9d685e9aa27a64369f7761c4031ffa898319e2fa | Bounded readiness checks distinguish dynamically loaded business candidates from an already visible page shell; report unavailable collections. |
| 8092f4e874ff769f49b9af62e559974f1600927d | Wait for comparable numeric collection data before starting ordering contracts. Preserve finite, non-sensitive ordering and membership mismatch classifications in result evidence. No changed verdict thresholds. |

The prior checkpoint's guarded public query and private-cart changes are inherited, not authored or independently reverified in this continuation.

## Live functional verification

All new live runs used the existing Qpilot autonomous planner and typed contract runner directly, not the visible Studio UI. One worker, fresh context per case, authorized public read-only practice applications, no AI calls. No new synthetic application was created. An existing public training catalog was used to check generalization. The live environment's proxy certificate was installed in a scratch browser trust store and normal certificate validation retained.

### Toolshop

Public application: https://practicesoftwaretesting.com/

Before the readiness repair, an observed catalog had no product-list candidates, so only a control relationship could be planned. A later diagnostic observed a successful read-only product query and delayed product rendering. After the repair at 9d685e9, the autonomous planner reached three pages, eight states, seven transitions and identified 195 candidate components. The catalog was ready after 18 attempts (4.401 s); total planning was 16.67 s. Two record paths were attempted, one yielded a verifiable comparison. The remaining path is explicitly unresolved. Route callbacks reported cancellation during teardown, but the planner returned its completed output.

| Automatically generated workflow | Result | Assertions passed | Scope |
|---|---|---:|---|
| Pagination | Passed | 7 | Known first-page record absent on page 2 and present again on return |
| Search | Passed | 5 | Nonempty relevant visible results and exact known product |
| Category membership | Passed | 6 | Initial 4 of 9 matching; filtered 7 of 7; original 4 of 9 restored |
| Brand membership | Passed | 6 | Initial 5 of 9 matching; filtered 3 of 3; original 5 of 9 restored |
| Catalog-to-product detail | Passed | 4 | Combination Pliers; captured price 14.15 equals detail price |
| Category sibling controls | Passed | 8 | Control behavior only |
| Brand sibling controls | Passed | 8 | Control behavior only |
| Price sorting, initial attempt | Failed | 2 | Ascending postcondition mismatch; retained as original failed attempt |
| Price sorting, corrected runner | Passed | 5 | Actual visible numeric order ascending and descending |

Original eight-case execution at 9d685e9: 7 passed, 1 failed, 46 passing assertions, 104.99 s. A separate guarded diagnostic observed initial unordered prices, then sorted prices approximately 0.522 s after each selection. This supported a readiness repair rather than a reported product defect. At 8092f4e, the sorting-only rerun passed all five assertions in 15.49 s. These are two executions at different commits, **not an eight-case passing rerun on one commit**.

Cart addition, cart calculation and deletion were not repeated. The previously reported private-cart verification was supplied from the earlier development session, not reproduced here. Pagination and filtering were evaluated against the observed public records, not exhaustive catalog coverage.

### Generalization check on existing public training catalog

https://webscraper.io/test-sites/e-commerce/static/phones/touch

At 96c4685, autonomous planning visited three pages and three states, and generated two detail comparison cases. Both passed all four assertions each (28.19 s, discovery plus execution). Nokia 123 displayed 24.99 in the catalog and details; LG Optimus displayed 57.99 in both. Both record paths were resolved. This does not establish handling of every website shape.

Selected assertion receipts are in `engineering/evidence/live-functional-continuation.json`. They retain actual expected and observed evidence, with source redactions unchanged; the diagnostic is separate from the scored execution. Raw network payloads and telemetry are not packaged.

## Research and methodology

The existing roadmap and research register were preserved. The traversal uses bounded breadth-first candidate selection with path deduplication, informed by state-flow graph exploration (https://github.com/crawljax/crawljax). Readiness and execution use condition-based waits rather than action success (https://playwright.dev/docs/actionability). The Toolshop release documentation describes the product QUERY interface (https://github.com/testsmith-io/practice-software-testing/releases). No upstream source was copied and no new runtime dependencies were added.

## Verification and environment

Focused checks used Python 3.12.16, Playwright 1.62.0 and Chromium 158.0.8127.0 provisioned in the recovery environment (not the original Mac setup). Narrow syntax/undefined-name Ruff checks and Git whitespace checks passed; no claim of full repository lint cleanliness or full regression. Existing fixtures in the focused suite are regression evidence only, not live acceptance.

At 8092f4e the final focused command passed **74 tests, zero failures, in 47.71 seconds** (one anyio deprecation warning). The ten files were test_advanced_web, test_approved_web, test_phase03, test_phase04, test_phase05, test_phase06, test_phase07_properties, test_android_dynamic, test_web_objectives and test_strict_web. Code was unchanged during the run; the selected evidence document was staged for preparation separately.

## Roadmap status

No remaining roadmap phase is newly accepted in full.

| Area | Current boundary |
|---|---|
| Deep discovery (03) | Improved multi-page breadth-first record traversal; arbitrary navigation, authenticated states and universal coverage remain unverified. |
| Autonomous functional generation (04) | Actual live data checks demonstrated; richer business rules and broader workflows remain open. |
| AFCC (05) | Partial evidence reuse fixed and tested; full adaptive loop and live closure across workflows not established. |
| Bulk/parallel (06) | Existing isolated local focused tests passed; fresh external runs in this continuation were serial. Live worker parity and mutable-data isolation remain to be measured. |
| Jira/Confluence (07) | BLOCKED on configured authorized connection. Existing requirement code preserved. |
| Android (08–10) | Existing inspector and dynamic state checks preserved; live execution BLOCKED in this recovery environment: no ADB, Appium server, connected device or /dev/kvm. |
| Cross-platform AFCC and release validation (11–12) | Pending. |

No claim of production readiness, exhaustive coverage or 100% accuracy. No new credentials were used. Preserve the original application authorization and data privacy protections.

## Import on the Mac

The continuation bundle is incremental; it requires base 4fbdb9d55fb65768abdd5d50119b3d7d2029bcd1 to be present. Fetch to a new review branch. Inspect the changes and fast-forward the development branch only if clean and its history is compatible. Never reset the Mac checkout if newer work exists. Do not merge into final or push.
