# Qpilot — state replay, mixed execution and native assertion evidence

16 December 2026. **PARTIAL — implemented, focused engineering checks pass, fresh live acceptance blocked.**

Integration branch: `integration/qpilot-consolidated`. Base: `bb6814afe3e576ae1b89b1bac5afc3f8a5413cba`. New code: `5245028b090caf29c2fba5ca92281892c756e638`. Studio preview regression: `e3460a1acfa5a19d4412f74f6cdc6676438b59d8`. No push, merge into final, production deployment, benchmark threshold change or synthetic application used as acceptance.

## Last actual live evidence

The user's Mac terminal receipt at the clean base reported three planned catalog cases and three verified, serial/parallel verdict and assertion parity, and overlapping execution on two workers. It explicitly scopes the result to selected observations rather than site-wide coverage. The supplied log contained 34 textual occurrences of `asyncio.exceptions.CancelledError` in Playwright route callbacks. These are not 34 failed tests. The transcribed receipt is in `evidence/mac-destination-batch-receipt.json`; the complete raw run directories have not been independently reviewed in this environment.

## New implementation

| Area | Change | Verification |
|---|---|---|
| Browser lifecycle | Stop new network traffic by taking a guarded context offline; drain pending routes with Playwright's wait behavior before closing the context. Preserve all guards if offline fails. Record cleanup stage and exception class, not private details. Discovery's local-only handler delegates to persistent guards after exploration rather than unregistering during a callback. | Focused engineering checks; shutdown-warning disappearance still requires Mac browser re-run. |
| Dynamic state discovery | Retain a typed replay prefix only for a unique, declaratively bound main-document disclosure whose panel was initially hidden and actually became visible. Await the actual panel rather than treating an early fingerprint change as proof. Observe the state at the depth boundary. | Focused checks of delayed reveal, nested prefixes, ambiguous identity, final-depth observation and original route delegation. |
| Functional properties behind panels | Propose panel-contained native field constraints, linked-list/table filter exclusion and restoration, and line arithmetic. Each case includes the proved prerequisite chain and an independent property assertion. Recheck the live button-to-panel binding; disallow leaving the document. Old unmarked contracts retain their original behavior. | Planner/runtime schema and policy checks; no new live panel outcome measured. |
| AFCC | Stable case identity includes the replay path and property; record each dependent candidate and link planned cases without verifying them. Unhandled or uncontained candidates remain gaps. Existing receipt-based catalog closure remains authoritative. | Focused checks; not exhaustive closure. |
| Mixed bulk execution | With explicit isolation approval, dispatch consecutive eligible read-only cases in groups of at most two concurrent workers. Serial-only cases are barriers and run alone, with no reordering across them. Stop before later groups if worker shutdown is uncertain. Preserve STOP/resume checks and one terminal row for each pending case. Studio review signs which cases may overlap and which must run alone. | Scheduler overlap, barriers, exception handling, STOP and preview-policy regression tests; not a new live timing result. |
| Android evidence | Native typed text assertions now emit per-assertion receipts with comparison, assertion ID, observation flag and timestamp. The new metric requires a complete set of receipts for explicit approved post-action text expectations; visibility checks, replay-derived expectations and legacy check counts alone do not qualify. No arbitrary actual screen text is stored in these receipts. The approved offline create/persistence probe requires its complete two-assertion receipt. Studio and HTML distinguish configured checks from stronger text outcome evidence. | Engineering tests only; no fresh Android device run. |

The new disclosure path remains deliberately bounded to a proven chain of unique ID-based ARIA disclosure controls in the main document. It does not claim complete branch exploration, hidden controls in every frame/shadow root, infinite states, or universal semantic understanding. Pure visibility checks are not business outcomes. The Android metric verifies approved text comparisons, not every form, backend invariant or business requirement. Previously configured-check metrics remain available for compatibility; no retrospective credit for missing assertion receipts. User-supplied approval remains required for writes and other protected actions.

## Pinned validation

On clean commit `e3460a1`: **186 passed, 0 failed, 3 deselected**, 4.62 seconds. The focused selection covers state replay, native receipts, destination closure, Phases 04–07 properties, scoped execution, requirements execution, selected strict and advanced contract tests, Android workspace/discovery/coverage, safety and oracle checks. Earlier overlapping checks: 160 passed at 5245028, 7 preview/dispatch tests passed before the regression-test commit. Counts are not additive. Python fatal/syntax Ruff checks, JavaScript syntax and Git whitespace checks passed. Two dependency deprecation warnings (AnyIO pytest compatibility, Android UiAutomator selector). These are engineering tests, not live product acceptance. Full regression was not run.

A direct launch check confirmed the expected Playwright Chromium executable is missing in this execution environment. The previous browser installation attempt was refused by network policy. No ADB or Appium executable was available on PATH. Jira and Confluence connections are still pending configuration; no attempt to bypass authorization or substitute fake live results.

## Independent Mac acceptance commands

After importing the incremental bundle into the existing `pilot-engine` checkout, activate the working environment already installed in the separate management checkout:

```bash
cd "$HOME/Desktop/untitled folder/pilot-engine"
source "$HOME/Desktop/untitled folder/management/.venv/bin/activate"
python -m tests.live_destination_batch \
  --url https://webscraper.io/test-sites/e-commerce/static \
  --authorized-read-only --pages 12 --cases 3 \
  --output "runs/live-destination-batch-$(date +%Y%m%d-%H%M%S)"
```

This repeats the actual previous live scope at the new code revision, recording parity, verified cases, overlap and cleanup diagnostics. Capture terminal output as well, since callback warnings may occur outside the run receipt. Only a subsequent real execution establishes whether shutdown warnings are resolved.

The existing drill also supports `--dependent` for an explicitly authorized public read-only URL with a suitable dynamic panel, with `--actions 10 --depth 5 --pages 4 --cases 2`. It selects only discovered disclosure-dependent properties with independent field, collection or arithmetic assertions, runs them serially, and reports Not measured if no eligible case is found. No unrelated cases are executed. Do not interpret an inaccessible or unsuitable target as passing. The option does not enable writes or bypass authorization.

## Roadmap position

- Phases 01–06 retain their prior bounded acceptance; 03–06 have additional implementation and engineering evidence.
- Phase 07: live Jira and Confluence remains BLOCKED. Previously validated version tracking is retained.
- Phases 08–09: previous Tasks.org create/persist result remains historical bounded evidence. New Android receipts are an increment, not fresh device acceptance.
- Phase 10: broader multi-device and application workflows remain unaccepted.
- Phase 11: cross-platform AFCC and complete discovery/coverage closure remain unaccepted.
- Phase 12: release readiness not accepted. Independent new web execution, Android device testing, live Atlassian mapping and wider reliability remain open.

Do not mark Qpilot universally complete based on either a passing catalog batch or the focused engineering test count.
