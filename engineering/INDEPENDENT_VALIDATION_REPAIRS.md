# Qpilot — independent validation correction report
16 December 2026

**Disposition: implementation repaired; independent live revalidation required. NOT ACCEPTED for release.**

- Parent: `307a466630e58b5cc40bf3bbaf9b4ae146569265`, clean integration/qpilot-consolidated.
- Implementation: `e462cc925897169243c519613532898b5dd8d9a8`.
- Scope: correct the findings in the independent evaluation supplied by the user. No new demonstration application, no site-specific selector or threshold change, no final merge, push or deployment.

## What was implemented

| Independent finding | Repair | Evidence / outstanding gate |
|---|---|---|
| HTTP 500 with ordinary DOM could pass | Main-frame navigation response observer records the status and blocks verification after any main-document HTTP error. A successful document witness is required for new execution; HTTP 401/403/429 is blocked. Old receipts without a successful document witness cannot close new catalog or option coverage. Non-navigation resource errors do not automatically become document errors. | Focused regression checks; browser fault injection against the existing catalog fixture added but not executed in this workspace. Re-run auditor's external-site 500 injection. |
| Toolshop quantity 0 clamped to 1 reported as a defect | Separate typed adjacent-range rejection assertion. It validates the declared min/max and immediately preceding fill, accepts native range rejection or normalization into the valid range, checks valid endpoints separately, and persists numeric observations and validity flags. Ambiguous optional empty values do not imply rejection. | Focused regression checks; real Toolshop retest outstanding. |
| Readiness timeout crashed planner | Expected browser readiness, access and connection errors produce an incomplete model, reason, inventory and no executable proposals instead of an unhandled readiness error. | Regression checks; live timeout retest outstanding. |
| Browser cleanup traces hidden | Advanced public and approved browser contexts use lifetime payment-navigation guards, avoiding per-navigation fallback page route churn on these paths; context goes offline before page and context handler drains. Browser cleanup errors prevent new pass credit. Acceptance drill captures asynchronous callback traceback markers in the child process and refuses a clean verdict when detected. | Focused checks; the previous tracebacks' exact cause has not been proven. Re-run original live drill and inspect asynchronous_shutdown_errors. |
| Android Studio startup/teardown repeated errors | Persistent per-device session marker survives process exits; a session is marked uncertain before Appium startup, never cleared without successful quit or matching confirmed parent cleanup. Longer bounded cleanup timeout replaces the normal action timeout for quit. Duplicate DELETE attempts are refused; setup failure stops subsequent cases as blocked. Explicit recovery command for the operator's restarted disposable emulator/server. | Focused checks; full real Android Studio run remains unverified. No claim that isolated Tasks.org probe proves general Android testing. |
| Zero gaps despite untested controls | Distinct observed interactive inventory, unresolved outcome binding count, blocked count, and proposal-set coverage. Recognize common interactive ARIA roles in addition to native HTML tags. No full-site coverage claim. Prioritize candidate functional properties over option retention/control-only cases, label the latter in Studio. | Focused checks; real feature-to-outcome binding and AFCC remain incomplete. |

## Verification on the pinned implementation commit

- Clean worktree before and after.
- 209 passed, 0 failed, 9 deselected (18.56 s). Focused files: test_independent_validation_repairs, test_state_replay, test_phase05, test_phase07_properties, test_scoped_execution, test_destination_closure, test_android_web, test_android_continuation, test_android_improvements, test_android_pipeline, test_android_error_fixes, test_android_remaining.
- 20 new non-browser regression cases passed (included in 209). The new real browser HTTP 500 case is deselected; browser-based Android guide and real/live tests also not run. Earlier attempts collected the same environment errors because a Chromium executable could not be launched.
- JavaScript syntax, Git whitespace and Python compilation checked. Existing repository lint findings remain; new independent regression/recovery files pass ruff. This is not a full regression claim.
- The environment has Python 3.12 and installed development dependencies; the exact previous pinned dependency environment was not reproduced. Chromium CDN installation returned HTTP 403; the system Chromium wrapper has no actual binary. No Android emulator or Appium service here. Consequently no new external-app or device execution was counted.
- Previous independent live results remain historical results, not evidence for this implementation. No change to baseline, truth or expected benchmark goals.

## Exactly what remains

1. Mac independent acceptance on the same external catalog: real 2xx control passes, HTTP 500/normal HTML never passes, wrong names/prices fail, blank pages inconclusive, one/two-worker parity and overlap, zero asynchronous cleanup errors. Recheck Toolshop clamped quantity, actual sorting/filtering/search outcomes, and incomplete discovery under a timeout.
2. Real coverage ledger: map feature identities and business outcomes with actual assertion evidence, not inventory presence or a control readback. AFCC remains incomplete. Validate dynamic state replay, serial/parallel barriers and interruption/resume live; add genuinely independent functional witnesses where the app exposes them.
3. Android: full Studio execution against real Tasks.org on the disposable offline emulator, then an unfamiliar app and a different workflow. The existing native creation-persistence probe remains narrow and cannot justify autonomous mobile acceptance. For a quarantine marker, do not delete the lock blindly. Only after manually restarting **your own** disposable emulator and local Appium server, use `python -m backend.android_session_recovery --device-id emulator-5554 --confirm-owned-restart` (substitute the actual device, and pass --appium-url when using another local port/base path). The command does not restart or delete sessions; it requires local Appium readiness and explicit restart confirmation.
4. Live Jira/Confluence: BLOCKED pending user's configured connections. Production readiness is still NOT ACCEPTED. Do not repeat the entire regression or claim 100% on this change until independent gates pass.

References for implementation (not acceptance evidence): Playwright Python response and page navigation documentation (https://playwright.dev/python/docs/api/class-response and https://playwright.dev/python/docs/api/class-page); Appium UiAutomator2 driver capabilities (https://github.com/appium/appium-uiautomator2-driver).
