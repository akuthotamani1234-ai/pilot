# Qpilot — Deep navigation continuation

**Date:** 16 December 2026  
**Integration branch:** integration/qpilot-consolidated  
**Parent checkpoint:** f7b560fae1b3c96b0a74b022f31afe8a3f4a86a2  
**Tested implementation:** 2c960b7 (clean code revision)  
**Verdict:** Bounded functional progress, not full roadmap acceptance.

## Implementation
- Added a bounded breadth-first frontier for public, visible, unique, same-origin navigation links and priced record links. Navigation landmarks are prioritized. The crawler stays inside the authorized entry-path subtree and excludes query/fragment routes, ambiguous links, form actions, download/new-window links and unsafe routes.
- Generates replayable multi-hop contracts only when an existing independent property can be checked at the destination. Path validation alone is not a verified business outcome. Path, depth and page-budget gaps are kept visible.
- AFCC follow-up uses the same local-state exploration option.
- Numeric-list readiness now applies at the sort action rather than assuming the list exists at the entry page.
- No new application-specific selectors, artificial live acceptance application or new dependency. Existing authorization guards and privacy redaction remain in place.

## Live independent evidence
Application: https://webscraper.io/test-sites/e-commerce/static (public training catalog).

The actual Qpilot planner and guarded Chromium contract runtime were invoked directly, not via a new Studio UI rehearsal. Rules-only execution, one worker, no model calls. The original approved safety controls remained active.

| Measurement | Result |
|---|---|
| Unique pages observed | 12 |
| Navigation attempts | 11 |
| Generic navigation routes resolved | 6 |
| Generated priced-record contracts | 5 |
| Two-hop contracts generated | 3 |
| Selected two-hop contracts executed | 2 |
| Assertions | 12 passed |
| Discovery | 58.78 s |
| Combined elapsed time | 76.23 s |

| Generated case | Route | Captured price / actual price | Result |
|---|---|---|---|
| Lenovo Legion Y520 | Root → Computers → product/107 | 1133.91 / 1133.91 | Passed, 6 assertions |
| Dell Vostro 15 | Root → Computers → product/46 | 488.78 / 488.78 | Passed, 6 assertions |

Each case verifies the intermediate route, record identity, destination route and independent catalog-to-detail name and numeric price correspondence. The name comparison is privacy-redacted in the assertion receipts. These checks establish catalog/detail consistency, not the commercial correctness of prices.

Three other generated cases were **not run**. The crawl reached deeper category pages, but they did not have executable independent properties in this run. 18 paths were left due to budget and 6 lacked an eligible property. A Playwright route callback emitted a cancellation exception during teardown; the plan returned and both selected cases completed.

See [sanitized actual execution evidence](evidence/deep-navigation-verification.json) for individual assertions, discovered paths, gaps and case reconciliation.

## Affected integration checks

70 passed, 1 skipped, 0 failed in 56.65 s. These were focused web-contract, guided UI, scoped execution and Phase 03–07 regression files, not the full repository suite. The narrower checks passed 37 with 1 skipped and overlap with this suite. Ruff fatal/syntax checks and whitespace validation passed.

## Status and remaining work

Prior bounded Phase 01–06 acceptance remains unchanged. No later phase is declared complete by this increment. The new recursive walk is constrained to safe public navigation and existing supported business properties; it does not guarantee all pages, roles, authenticated flows or dynamic states. Deeper state-dependent option learning and API membership properties remain to be integrated. The next major milestone is broader destination-property generation and adaptive closure against a live inventory, followed by isolated bulk execution and Android expansion. Android requires the appropriate Appium/ADB device environment. Live Jira and Confluence acceptance remains blocked pending configured access.

Stable final is untouched; no push, deployment or merge into final.
