# Qpilot — Destination properties, adaptive batches and parallel navigation

Date: 16 December 2026
Branch: integration/qpilot-consolidated
Baseline: da2b40d0fe8f802a0b740704e256cec6965d2a46
Tested code: be2c4a28037d861e4b35f2470644daa761e85c0a
Verdict: implementation and focused regression PASS; new live application acceptance BLOCKED.

## New implementation
- Reuses independently justified property generators on discovered category and record-detail pages. Destination filter and finite-option cases retain their observed route prefix. The contract validator requires a complete filter witness, matching membership and restored mixed list, bound to the same filter and collection.
- API membership metadata is accepted only from read-only requests dispatched on the correct destination and received while still on that route. A late response from the entry page cannot furnish destination evidence. Missing or contradictory metadata does not receive verification credit. Destination prerequisites are classified as prerequisites even after navigation.
- Mixed AFCC batches no longer get forced into the legacy root-only option closure. First/last representative cases remain stable. Follow-up adds middle-value pair representatives without crediting unexecuted cases.
- A bounded proposal inventory (up to 1,000) is separate from the approved batch limit (100). Already verified proposals do not consume new batch slots. The excess candidates remain visibly deferred. Unknown routes and dependent states are tracked separately; closing the current contract inventory is not site-wide closure.
- Existing two-worker opt-in now permits navigation followed by an exact public-path assertion. Before dispatch, the runtime rechecks the live anchor, expected route, approved origin and ordinary link constraints. Form submissions, ambiguous actions, and basket mutations remain outside the concurrent eligibility rule. The concurrency limit is unchanged.
- The Studio review reports remaining discovery entries and deferred cases.
- Added an opt-in acceptance launcher for a real authorized public catalog. It discovers contracts, compares one and two workers with fresh contexts and records verified receipts, actual assertion overlap and elapsed time.

## New evidence (local logic regression, not live acceptance)

| Check | Result |
|---|---|
| Destination filter and option contract generation | Pass |
| Wrong filter target or unsafe destination rejected | Pass |
| Entry-page response arriving late refused as destination evidence | Pass |
| Mixed AFCC receipts retained and expanded sample generated | Pass |
| 125 observed proposals, first batch of 100, then 25 remaining | Pass |
| Concurrent navigation eligibility and runtime anchor rejection | Pass |
| Destination initial conditions remain prerequisites | Pass |

The 125-case check tests the scheduler and evidence reconciliation in memory. It does not mean 125 actual web workflows were executed.

Focused suite on clean commit be2c4a2: **85 passed, 0 failed, 2 deselected**, 2.03 seconds. Earlier related runs: 38 passed, then 70 passed, then 85 passed on 1c799ff; overlapping, not additive. An initial environment setup attempt lacked defusedxml; installing it resolved that infrastructure error. Fatal/syntax Ruff checks, Python compilation, JavaScript syntax and Git whitespace checks passed. One dependency deprecation warning. No full regression.

Python 3.12 with available installed package versions; these differ from the repository's pinned Mac/Windows requirements. No dependency pin was modified.

## Live acceptance boundary

This execution environment did not contain a runnable Chromium binary. The Playwright browser download was refused by network policy. No new independent public-browser, private storefront, Android device or Atlassian executions occurred. No generated or mocked result was used as live evidence. Prior successful real-world results at da2b40d and before remain historical evidence only.

On the Mac, after importing the new commit, use the existing working Python environment and Chromium installation. From the repository root:

```bash
python -m tests.live_destination_batch \
  --url https://webscraper.io/test-sites/e-commerce/static \
  --authorized-read-only --pages 12 --cases 3 \
  --output "runs/live-destination-batch-$(date +%Y%m%d-%H%M%S)"
```

The command invokes the existing direct planner and typed runtime, not the Studio UI. It samples three cross-page consistency contracts (or fewer if not available), prioritizing multi-hop contracts. Both browser arms use the exact same manifest. Pass requires parity of the case and assertion records, independently complete receipts for every case and measured overlap on the two-worker execution. Browser and network access may still block validation. This drill does not establish filter-specific live acceptance; that remains a separate follow-up.

## Remaining roadmap
- New destination filter and option behavior requires independent browser validation.
- The finite proposal/page/depth budgets and unsupported business properties remain explicit gaps. Adaptive closure of all accessible states has not been established. Deeper same-document state replay is still incomplete.
- Concurrent navigation requires actual serial/parallel parity evidence. Larger mixed write/read batches, dynamic shared-account isolation and larger worker pools remain unaccepted.
- Mobile/device and Jira/Confluence live acceptance remain blocked separately.
- No later phase is newly accepted in full. The production release verdict is not accepted. Stable final is untouched. No push, merge into final or deployment.
