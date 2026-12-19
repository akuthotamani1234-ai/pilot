# Doomsday overnight report — Android testing that doesn't stop at the first obstacle

**Branch:** `Doomsday`  ·  **Base:** `b1ff718`  ·  **New work:** 3 commits (`93ce409`, `c259a77`, `2e447ab`), 17 files, +394/−34.  **Nothing pushed or merged.**

## The one-line result

On a real e-commerce app, Qpilot now **finds a real crash it used to miss completely**, and no longer stalls, discards its work, or reports false errors at the first obstacle.

| App | Before (committed code) | After (Doomsday) |
|---|---|---|
| **Sauce Labs My Demo App** (e-commerce) | 0 defects found; opened 1 product; 5-min limit discarded everything | **2 real crashes caught** with exact stack trace; verdict **Not Ready** |
| **Google Clock** | 3 **false** errors (Qpilot's own 500 ms restart), or whole run aborted after 31 s | **0 false errors**; 6 passed, 1 failed; run completes cleanly |
| **StackLab shoe store** | Hung 180 s on a phone-number box it mistook for an OTP, then lost the session | Fix applied (no re-run: needs a real SMS code to pass login) |

## What was broken, and what I changed

Every fix is committed on `Doomsday` with unit tests. The full Android test suite was run: the only failures are 6 that **already fail on the base branch** (confirmed by stashing my changes and re-running); my work adds **zero** new failures.

1. **OTP / login stall** (`android_code.py`, `android.py`). A box that *collects* a phone number ("we'll send you an OTP") was mistaken for a box that *asks for* the code, so Qpilot waited up to 3 minutes for a person — but Appium's idle timeout was only 2 minutes, so the session died and the device locked. Fix: a phone/email/number entry is no longer treated as a code box, and the Appium `newCommandTimeout` is kept above the human wait.

2. **App restart false errors** (`android.py` `stop_app`/`restart_app`, used from 5 call sites). Appium's `terminate_app` waits only 500 ms; Google Clock keeps a service running, so 3 of 8 tests ended in "still running after 500ms" — errors that were Qpilot's, not the app's. Fix: restart through `mobile: terminateApp` with a real 10 s timeout (adb fallback); a slow close is no longer a test error. **Proven: Clock went from 3 false errors to 0.**

3. **Time-limit discard** (`android_pipeline.py`). Exploration and user-like testing shared one 5-minute budget; when it ran out the whole run — screens, verified flows — was thrown away. Fix: interaction runs get a far larger default budget so a healthy run finishes and keeps its results; phone checks are skipped (not overrun) when under 2 minutes remain. (The hard stalled-device safeguard is unchanged.)

4. **Optional offline check aborted the run** (`android_pipeline.py`). The "save one record and relaunch" check needs the phone offline; when it wasn't, the *entire* run ended after 31 s (Clock). Fix: skip just that one check and keep exploring.

5. **Crash monitor** (`android_evidence.py`, `android_pipeline.py`, `android_reporting.py`). Qpilot never looked at the device crash log. Fix: it now reads the crash log during exploration and reports **every** crash of the app under test (not just the first), tied to the action and screen that triggered it, with the stack frame. A crash forces **Not Ready**.

6. **Catalog sampling** (`android.py` `safe_navigation_elements`). In a product list Qpilot opened only the **first** item, so a defect on later items was invisible. Fix: sample the **first, a middle and the last** item (at most 3, still bounded, still in-app).

7. **Confirmed crash beats "incomplete"** (`agents/reporter.py`). An incomplete run always read "Insufficient Evidence", which hid a real observed crash. Fix: an incomplete run with a failed check now reads **Not Ready** with the defect first.

8. **New "keep my sign-in" account mode** (`android_accounts.py`, `android.py`, UI). For apps behind a login Qpilot must not automate (Google sign-in, SMS code), a person signs in by hand once on the emulator and Qpilot keeps that state — never typing or creating an account.

## The proof (My Demo App, run `android_20261219_104943_b46cd9`)

Qpilot opened the first, a middle and the last product. Opening the middle and last crashed the app, and the crash monitor caught both:

```
crash after 'Product Image' on Products:
  java.lang.ArrayIndexOutOfBoundsException: length=6; index=12
  at ...ProductCatalogFragment.lambda$setAdapter$0(ProductCatalogFragment.java:156)   (114 s in)
  java.lang.ArrayIndexOutOfBoundsException: length=6; index=23
  at ...ProductCatalogFragment.java:156                                                (156 s in)
```

This is exactly the defect found by hand on 2026-12-18 (products 7–24 crash because the open-product code looks them up in a list of only 6). **The committed code found zero; Doomsday finds it, locates it to the line, and marks the app Not Ready.**

## What is still NOT solved (honest limits)

- **First-run tooltips / coach-marks still block discovery.** Clock opens onto a one-time tip overlay; Qpilot saw only 1 of its 5 screens and never reached Alarms, Timers or the stopwatch. Dismissing arbitrary first-run overlays is not built.
- **Login walls that need a real code** (StackLab OTP) still can't be passed autonomously. The fix stops the *hang*; it does not obtain an SMS code. Use the new "keep my sign-in" mode (sign in by hand once) for these.
- **Depth, not just breadth.** Qpilot still mostly checks that screens and controls appear. It does not yet compose a full business workflow (search → open → add to cart → check total) or know the *correct* result without a requirement. This is the Gate-B work described in `WORKFLOW_COMPOSITION_REVIEW.md` and remains the largest open item.
- **StackLab and the deeper My Demo App cart flow were not re-run live tonight.**

## Suggested next steps

1. Re-run StackLab with the new "keep my sign-in" mode after a one-time manual sign-in, to test its catalogue and cart.
2. Add first-run-overlay dismissal (a bounded "skip/got it/close" pass on the launch screen) so apps like Clock get past their intro tip.
3. Begin the workflow-composition layer (operations + variables + general correctness rules) — the real path to verifying features, not just visibility.

## Evidence on disk

- My Demo App: `runs/android_20261219_104943_b46cd9/` (`exploration_crashes.json`, `summary.json`, `screens.json`).
- Google Clock: `runs/android_20261219_111308_9e253f/`.
- Tests for the fixes: `tests/test_doomsday_fixes.py` (plus updated `tests/test_android_app.py`, `tests/test_android_checks.py`, `tests/test_android_package_redaction_lessons.py`).
