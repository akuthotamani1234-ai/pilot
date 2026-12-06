# Qpilot — Live Validation Plans (awaiting approval, nothing executed)

Branch `dev/scalable-execution` (see STATUS.md for the validated commit) · dev Studio port **8001**, kept separate from the stable Studio on 8000.

## Rules for every plan

- **Data:** use a separate data folder (`RUNS_DIR`, inventory, evidence history, AI coordination DB, approvals, requirements DB, privacy policy). The stable Studio's historical data on port 8000 stays read-only.
- **Credentials:** entered only in the Studio's credential fields or the environment's secret store, never in chat. Check run folders afterwards for leaked passwords or keys; the Phase 8 test does this automatically.
- **Budget:**
  - `LLM_BUDGET_USD` caps each run; the cross-process coordinator refuses requests that would exceed it.
  - AI estimates are Qpilot's list-price estimates, not the provider's invoice. Hugging Face and unpriced models are reported as "pricing unknown", not estimated.
- **Approval and stop rule:** each plan below needs separate approval. Stop at the first unexpected failure, investigate it, and don't retry blindly.

**Recommended profiles:**

| Profile | Limits |
|---|---|
| Quick | 25 pages, 60 cases |
| Standard | Values from `.env` |
| Thorough | AI budget is capped to `.env` `LLM_BUDGET_USD` = $2 |
| Large | Max pages is capped to `HARD_PAGE_CAP` = 500 |

**AI cost basis:** estimates assume gpt-4o-mini-class pricing (about $0.15 per million input tokens and $0.60 per million output). A larger model raises cost roughly 10–20×. Rules-only runs cost $0.

---

## 1. SauceDemo (public demo shop)

| Item | Plan |
|---|---|
| Credentials | Public demo users (`standard_user`, plus `problem_user` for a negative check), password from the site's own login page. Enter them in the Studio, not in chat. |
| Devices / services | Chromium on the Mac. One AI provider (OpenAI or Gemini). |
| Strategy | Hybrid: autonomous discovery behind login, plus the approved QPL cases that target SauceDemo. |
| Profile | **Quick** first, then **Standard** with one continuation round. |
| Expected functionality | Login (valid, locked-out, empty), inventory sort, add/remove cart, cart badge, checkout info validation, overview total, finish, logout, reset app state. |
| Authorization scope | Public demo intended for test automation. Login as provided demo users only. |
| Safety | No load or stress. Workers ≤ 4. No brute-force login attempts. `locked_out_user` is used once, as a negative check. |
| Expected coverage | Discovery reaches all ~7 routes. ≥ 90% of designed cases executed. |
| Mandatory assertions | Error text for empty and invalid login; cart badge count after add/remove; sorted order; subtotal = sum of item prices, and tax + total shown; checkout-complete message. |
| Estimated AI | Quick: about 40–80 requests, ≈ $0.05–0.20. Standard + 1 continuation: ≈ $0.20–0.60. |
| Acceptance | Run completes. Zero unexplained failures. Every approved case is Passed, Failed with evidence, or Blocked with a reason. `cost.json` stays within budget. No secret in the run folder. |

## 2. Demoblaze

| Item | Plan |
|---|---|
| Credentials | A throwaway account you create for this purpose. Ensure `AUTO_REGISTER` is off unless you approve sign-up. |
| Devices / services | Chromium. One AI provider. |
| Strategy | Autonomous; public-only first, then logged-in. |
| Profile | **Quick**. |
| Expected functionality | Category filter, product page, add-to-cart alert, cart list and delete, Place Order modal validation, About/Contact modals. |
| Authorization scope | Public demo. The purchase is fake (no payment). |
| Safety | Don't submit "Place Order" more than once per run. No sign-up spam. Workers ≤ 2 (the site is slow and rate-sensitive). |
| Expected coverage | All 3 categories visited. Modals detected as controls. |
| Mandatory assertions | Alert text "Product added"; cart row count and total; required-field validation on Place Order; confirmation dialog contents. |
| Estimated AI | ≈ $0.05–0.25. |
| Acceptance | As in plan 1. Native alert dialogs are handled, not reported as failures. |

## 3. OrangeHRM (opensource-demo)

| Item | Plan |
|---|---|
| Credentials | The public demo admin shown on the login page. Enter it in the Studio. |
| Devices / services | Chromium. One AI provider. The opt-in live acceptance test already exists (P0-8). |
| Strategy | Hybrid: guided instruction "PIM employee search", plus autonomous discovery. |
| Profile | **Standard** (the site is large; Quick misses modules). |
| Expected functionality | Login, dashboard widgets, PIM search by name/ID, autocomplete pick, custom dropdowns, div tables, leave list filters. |
| Authorization scope | Shared public demo. **Read and search only.** |
| Safety | Refuse destructive actions: no delete, no "save" on admin/user records. The demo is shared and reset nightly, so data changes affect other people. The destructive-refusal logic exists from G2. Workers ≤ 3. |
| Expected coverage | PIM, Leave, Admin list pages visited. ≥ 1 search assertion per searchable table. |
| Mandatory assertions | Search result rows contain the searched value; "No Records Found" for a nonsense value; autocomplete suggestion selected. |
| Estimated AI | ≈ $0.30–1.00 (larger DOM). Budget cap $2. |
| Acceptance | No create/update/delete requests in the browser network log; it is recorded and checked. |

## 4. Approved REST spec

| Item | Plan |
|---|---|
| Credentials | Only the API key or token the spec owner issues for testing. Saved as an environment secret for that host. |
| Devices / services | None; HTTP only. One AI provider for planning, or Rules for status-only checks. |
| Strategy | Requirement-based: approved cases → REST plan (Phase 3 retrieval) → HTTP checks + schema assertions → typed verification (Phase 6). |
| Profile | **Quick**. |
| Expected functionality | Each documented GET. Write operations **only** if the spec's sandbox explicitly allows them. |
| Authorization scope | **You must name the API and confirm written permission.** The Petstore public sandbox (`petstore3.swagger.io`) is a possible default for a read-only dry run. |
| Safety | GET-only unless approved. Rate ≤ 2 requests/s. No fuzzing or auth bypass attempts. |
| Expected coverage | Every documented GET path exercised once. |
| Mandatory assertions | Status in the documented set; response matches its schema; required fields present. |
| Estimated AI | ≈ $0.02–0.10. |
| Acceptance | Each approved case reports per-expectation verification (complete / partial / unverified), never silently passed. |

## 5. Native Android

| Item | Plan |
|---|---|
| Credentials | Test account for the app, if needed. |
| Devices / services | Mac: Android SDK, `adb`, emulator AVD (API 30–34) or USB device, Appium 2 + UiAutomator2 driver at `127.0.0.1:4723`. **None of these could be verified from the cloud container.** |
| Strategy | Autonomous screen exploration + approved cases. |
| Profile | **Quick**. |
| Expected functionality | Launch, main navigation, forms, back stack, deep links, rotation, dark mode / locale / font scale (from the Android checklist). |
| Authorization scope | An APK you own or have permission to test. |
| Safety | Emulator preferred. No real payments. Uninstall/reset only on an emulator. |
| Expected coverage | All reachable activities in 2 levels. |
| Mandatory assertions | Element visible / text equals on each approved expectation; no crash dialog (ANR / "has stopped"). |
| Estimated AI | ≈ $0.10–0.50 (screenshots raise token use). |
| Acceptance | `/api/android/environment` shows `ok: true` before start. A crash is reported with logcat evidence. |

## 6. Hybrid Android (WebView app)

As in plan 5, plus:

- **Strategy:** native + WEBVIEW context switching.
- **Requirement:** the app must be a debuggable build (`setWebContentsDebuggingEnabled`).
- **Mandatory assertions:** at least one assertion inside the WebView context, and the context name is recorded.
- **Acceptance:** report states which steps ran in NATIVE_APP vs WEBVIEW.

## 7. Android Chrome (mobile web)

| Item | Plan |
|---|---|
| Devices / services | Emulator with Chrome + Appium + chromedriver matching Chrome's version. |
| Target | SauceDemo (plan 1 scope, same authorization). |
| Profile | **Quick**. |
| Mandatory assertions | As in plan 1, plus viewport-specific layout (menu button visible). |
| Estimated AI | ≈ $0.05–0.20. |
| Acceptance | The same approved cases pass on mobile Chrome. Differences from desktop are reported per case. |

## 8. Native iOS

| Item | Plan |
|---|---|
| Devices / services | Mac with Xcode, an iOS Simulator runtime, and Appium XCUITest driver (WebDriverAgent build). **Not verifiable from the container (Linux).** |
| Target | A simulator `.app` build you own. |
| Strategy | Requirement-based (XCUITest adapter) + exploration. |
| Profile | **Quick**. |
| Safety | Simulator only. No signing with distribution certificates. |
| Mandatory assertions | Per-expectation typed assertions (the L1 audit applies to iOS). |
| Estimated AI | ≈ $0.10–0.50. |
| Acceptance | Planner screen summary stays within the structured bound (L2). Blocked provider failures are classified, not hidden. |

## 9. Hybrid iOS

As in plan 8, plus a WKWebView context (`isInspectable` / a debug build). At least one assertion runs inside the web context, and the report says which context each step ran in.

## 10. Existing QPL Jira requirements

| Item | Plan |
|---|---|
| Credentials | `JIRA_READ_API_TOKEN` (read scope) for the QPL Cloud site. It is not set in the cloud container. Add it via the environment secret form or the Mac's `.env`. Defect creation writes to Jira: **off**. |
| Devices / services | Jira Cloud (read). Chromium. One AI provider **only if** fresh design is approved. Otherwise replay the validated automation (no AI). |
| Strategy | Requirement-based execution of approved cases. **Re-run in the dev Studio's own database copy**; never on the stable Studio's history. |
| Profile | **Standard**. |
| Scope | 13 requirements and 30 approved cases. **27 eligible**: the 3 authentication-control cases stay **held out** and are not executed. |
| Safety | No Jira writes (comments, transitions, defects). The held-out auth stress cases stay excluded. |
| Expected coverage | 27/27 executed; requirement roll-up complete for 12/13. |
| Mandatory assertions | Every approved expectation is bound to a passing typed assertion; partial means "Requires review", not Passed. |
| Estimated AI | Replay: $0. Fresh design: ≈ $0.30–1.00. |
| Acceptance | The new run's receipt totals reconcile with the per-case table. The historical `EX-80540a9859` is unchanged: `python3 scripts/verify_jira_receipts.py EX-80540a9859` counts its receipts on every basis and verifies the database's SHA-256 before and after. |

## 11. Confluence

| Item | Plan |
|---|---|
| Credentials | A read-scoped Atlassian token for the Confluence space. No Confluence space is connected today (STATUS.md). |
| Devices / services | Confluence Cloud (read). |
| Strategy | Import pages as requirement sources → analysis → draft cases (human approval required) → no execution until approved. |
| Profile | Not applicable until execution. |
| Safety | Read-only connection. No page edits or comments. |
| Expected coverage | Every page in the chosen space/label is imported with a version and content hash. |
| Mandatory assertions | Not applicable at import stage. Draft cases cite the source page section. |
| Estimated AI | Analysis ≈ $0.01–0.03 per page. |
| Acceptance | Re-sync of an unchanged page creates no new version. A changed page marks dependent cases "needs revalidation". |

## 12. Shop journeys on a shop you own (staging)

Verified so far **only on the local fixture** `tests/order_shop.py` (real Chromium, rules only, no AI). Not run on any external website.

| Item | Plan |
|---|---|
| Target | A **staging copy of a shop you own**, with a payment sandbox you control (e.g. Stripe test mode). Not a public demo, not production. |
| Credentials | One test account, entered in the Studio. Its cart, wishlist and orders are changed. |
| Settings | Environment `staging`; `ALLOW_ACTIONS=pay`, `TEST_PAYMENT=1` and the sandbox only if test orders may be placed; `TEST_COUPON` / `TEST_TAX_RATE` only if you made / know them. |
| Journeys generated | Order lifecycle, empty cart (as a visitor), checkout abandonment, wishlist (only when a wishlist button and page are found), product discount (skipped as not applicable when no price is struck through), guest checkout. Product options (size, colour, required boxes) are chosen before every add. |
| Orders placed | With placing authorized: the order journey's order (cancelled afterwards when the shop offers cancellation) and **one guest order that stays placed** (a visitor has no page to cancel it). Without authorization: none; both stop at the order button. |
| Duplicate submission | `TEST_DUPLICATE_SUBMIT=1` re-sends the placed order's form once and expects no second order. **Never on a website you do not control**: on a shop with the defect it places a second real order. Off by default. |
| Safety | No real card, only the sandbox's official test cards. Each journey removes the cart / wishlist lines it added. Workers as usual: cart journeys run one after another (`cart` xdist group). |
| Mandatory assertions | Option chosen and kept in the cart line; empty cart message, total 0, badge 0, no checkout; cart kept and no order after leaving the checkout; wishlist identity, price, count, no duplicate, move, remove; sale price equal on list, page, cart and checkout, stated % matches; empty guest checkout refused; one checkout = one order. |
| Estimated AI | $0 (rules only). |
| Acceptance | Every journey Passed, Failed with evidence, or Skipped with a stated reason (not applicable / unavailable product / unsupported control / missing prerequisite). Your sandbox dashboard shows only the expected test payments. |

## 13. Prerequisites, parallel accounts and parallel stages (P4, P3, P1)

Verified so far **only on local fixtures** (`tests/bank_site.py`, the account-cart fixture in
`tests/test_account_pool_p3.py`; real Chromium, no AI). Not run on any external website.

| Item | Plan |
|---|---|
| Target | A staging site you own with a login (P4, P1); for P3 a staging shop with **several test accounts you own**. |
| P4 | Run any strategy. Check `dependencies.json` (logged-in cases after the login journey) and Studio › Dependencies. Then break the sign-in on staging (e.g. a wrong `TEST_PASSWORD`): the login journey must fail, dependants that did not pass must read *Blocked: its prerequisite … did not pass*, never Failed. With requirement cases linked "is blocked by" in Jira, the same in the requirement execution. |
| P3 | `TEST_POOL_ACCOUNTS=a:…,b:…,c:…` and `TEST_WORKERS=3`. Each account's cart must hold only its own test's items; `account_pool.json` shows 3 accounts, `still_held: 0`. With one pool account the cart tests run one after another (waits recorded). Passwords must appear nowhere in the run folder (`grep`). |
| P1 | `QPILOT_STAGE_PARALLEL=1` on a site with many pages. Compare with an unset flag on the same commit: the same cases, outcomes and visual counts; `phase_timings.jsonl` and the wall time show the gain (or none). |
| Safety | No real payment; staging only; the accounts' carts are emptied by the tests themselves. |
| Estimated AI | $0 with `LLM_PROVIDER=none`; P2 needs one approved real-AI run to measure design and generation time. |
| Acceptance | As above, with results reported separately from the local-fixture results. |

## 14. Remaining gaps R1–R10 (INP, drag, visual baselines, shop rules, API contract, Android network)

Verified so far **only on local fixtures** (`tests/order_shop.py` with planted bugs, the mock REST API in
`tests/test_api_r9.py`, a mocked adb phone in `tests/test_android_network_r10.py`; real Chromium where the test
says so, no AI). Not run on any external website, real phone, Safari, macOS or Windows.

| Item | Plan |
|---|---|
| Target | A staging copy of a shop you own (R4–R8), a staging REST API with its OpenAPI document (R9), an Android test phone or emulator with a debuggable build of your app (R10). |
| R1–R3 | Any staging site: an INP-style lab number is reported per interaction tried (not real-user INP; none when no interaction ran); drag checks only on controls that declare they can be dragged; visual baselines are kept per browser, masks come from your own `VISUAL_MASK` selectors, and a changed baseline still needs approval. |
| R4 Stock | `TEST_STOCK_ORDER=1` with `ALLOW_ACTIONS=pay`, `TEST_PAYMENT=1` and a payment sandbox: one test order lowers the shown stock by the quantity, cancelling it restores it. Only on a product whose stock you may change. |
| R5 COD | `TEST_COD_ORDERS=1`: one order paid on delivery must show the stated fee once and read as unpaid; cancelled afterwards when possible. |
| R6–R7 | Comparison, priced options and the visitor cart change only the test account's cart / comparison list, emptied by the journeys. |
| R8 Promotions | `TEST_PROMO_RULES` lists only rules you declared (expired code, minimum purchase, one coupon, free shipping from). Nothing is guessed. |
| R9 API | `API_AUTH_MATRIX=1`; `API_LIMITED_TOKEN` only for a low-privilege staging account (stored as a secret, redacted in the run folder). The spec diff compares with the previous version kept under `runs/.api_specs/`. GET-only UI↔API comparison during discovery. |
| R10 Network | `ANDROID_NETWORK_CHECK=1` on a test phone: Wi-Fi and mobile data are switched off and restored to their previous state, also when a step fails. Never on a phone in daily use during a call or upload. |
| Estimated AI | $0 (rules only). |
| Acceptance | Each check Passed, Failed with evidence, or Skipped with a stated reason; results reported separately from the local-fixture results. |

## 15. Completion items C1–C12 (Studio controls, per-case report, drag, visual, shop rules, API, mobile network)

Verified so far **only locally** (Linux container, OrderShop and the mock REST API with planted bugs, a mocked adb
phone, real Chromium and the installed Google Chrome; no AI). Not run on a live site, Microsoft Edge, Safari, a real
phone, macOS or Windows.

| Item | Plan |
|---|---|
| Target | A staging shop you own, its staging REST API with OpenAPI, an Android emulator (then a test phone) with a debuggable build. |
| C2 Studio | On macOS and Windows: open *Advanced settings › Optional checks*; confirm the order checks stay disabled until Staging + *test copy* + *test mode*, a wrong JSON value blocks the start, tokens are password fields and the effective configuration shows them as *set*, and `.env` values appear as the default. Check at 390 px: no horizontal scroll. |
| C3 Report | After any run: the *Test cases - expected and observed* section lists every case; a protected step appears under *Safety enforcement*, never as a functional pass; `test_cases.xlsx` columns *Verification* / *Safety Enforcement* match the page; `report.pdf` shows the same section. |
| C4–C5 | A page with drag and drop: invalid targets refused, before / after screenshots in the run. Visual: `VISUAL_BROWSERS=chrome,msedge` on a machine with Edge installed, `VISUAL_DEVICES=Pixel 7`; first run creates baselines per configuration that need approval; a changed window height reads *config changed*. |
| C6–C9 | `TEST_SHOP_RULES` with only rules the shop really has (return restock, max quantity, comparison limit, COD min / max / regions); sandbox orders only (`TEST_STOCK_ORDER`, `TEST_COD_ORDERS`), each cancelled. An undeclared rule must read *needs configuration*. |
| C10 API | `API_AUTH_MATRIX=1`, `API_EXPIRED_TOKEN` (a really expired staging token), `API_ROLE_TOKENS` / `API_ROLE_ACCESS` for low-privilege staging roles, `API_CROSS_ACCOUNT` naming a second test account's own resource. GET-only; tokens entered in the Studio, never in files. |
| C11 Mobile | `ANDROID_NETWORK_CHECK=1` on an emulator, then a test phone (not in daily use); `ANDROID_NETWORK_ACTION` only a harmless action (e.g. *Save note*); the report must say *emulator verified* / *real-device verified*. Android Chrome: a real phone's Chrome, compared with the simulated profile. iOS: no network control (stated unsupported). |
| C12 | One Jira requirement run with every opt-in check on: only the approved cases appear. |
| Estimated AI | $0 (rules only). |
| Acceptance | Each check Passed, Failed with evidence, or Blocked / Not verified with a stated reason; reported apart from the local results. |
