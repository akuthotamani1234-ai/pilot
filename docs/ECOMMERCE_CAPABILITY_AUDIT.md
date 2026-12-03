# E-commerce and website testing capability audit

Audited on `dev/scalable-execution`, starting from `ec7e4e0` plus the changes of 3 December 2026 (see "Changed in this audit"). The audit ran in a **cloud Linux container**, so macOS and Windows execution was not verified here.

## Status meanings and evidence

**Statuses**

- **VERIFIED (LOCAL)**: run in a real Chromium browser against a local fixture, with the whole tester (`main.py`), rules only and no AI.
- **VERIFIED (REAL, RECORDED)**: real execution against a public site is recorded in the repository's evidence (`LOCAL_ACCEPTANCE_TESTING.md`, Nov 2026). It was **not re-run** in this audit.
- **IMPLEMENTED, NOT LIVE**: the code and unit tests exist, but there was no real-site execution in this audit.
- **PARTIAL**, **NOT IMPLEMENTED**, **BLOCKED**, **N/A**: as named.

**How the evidence was produced**

- **No paid AI request was made.** AI-dependent paths were checked with local fakes only, and that proves nothing about a real provider's output quality.
- **Fixtures** (in `tests/`):
  - `order_shop.py`: new, a full order lifecycle with planted defects;
  - `demo_store.py`, `classic_shop.py`, `big_store.py`: existing.

## Engine vs. website

Everything listed below is **generic engine code**. Each website-specific result comes from running that code on a fixture.

**No website-specific selectors, URLs, product names, prices or order IDs exist in the engine.** Site names appear only in code comments that explain why a heuristic exists. The exception is one built-in SauceDemo example contract listed in the Studio (`server.py`, `sauce-cart`), which is opt-in sample data.

## Functionality matrix

### Authentication

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Login with a test account | VERIFIED (LOCAL) | `auth.py`, `discovery.py`, `script_generator._journey_test('login')` | `test_classic_shop.py::test_with_the_test_account…`; OrderShop runs | |
| Invalid credentials | VERIFIED (LOCAL) | `script_generator._login_wrong_test` | ClassicShop and OrderShop "Login with a wrong password is rejected" | Never brute force: one wrong attempt only. |
| Required fields and invalid email | VERIFIED (LOCAL) | `forms.py` `_check_wrong`, `test_design._variants` | Form-variant cases | |
| Registration | IMPLEMENTED, NOT LIVE | `discovery._create_account` (only with "allow sign-up") | Unit tests | Off by default (no account spam). |
| Logout and session exit | PARTIAL | `requirement_tests.requires_session_exit`, conftest logout exception | Unit tests | Built-in tests never log out. Only an owner's or Jira case does, with `ALLOW_ACTIONS=logout`. |
| Session persistence and protected pages | VERIFIED (LOCAL) | `_journey_test('login')` (pages behind the login must not log out) | ClassicShop | |
| Password recovery | NOT IMPLEMENTED as a flow | `actions.PASSWORD` protects it | | Deliberately protected, since it emails real inboxes. |

### Product discovery

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Menus and navigation | VERIFIED (LOCAL) | `builtin_journeys` 'navigate' | All fixtures | |
| Categories, filters | VERIFIED (LOCAL) | `features.py` 'filter', `site_feature_cases` | ClassicShop, DemoStore | |
| Search, empty search, suggestions | VERIFIED (LOCAL) | `features.py` 'search' / 'suggestions', `_submit_search` | ClassicShop planted search bug is caught | |
| Sorting | VERIFIED (LOCAL) | `script_generator._sort_rule`, `_in_order` | ClassicShop planted sort bug is caught | |
| Pagination | VERIFIED (LOCAL) | `features.py` 'pagination' | DemoStore | |
| Infinite scroll | PARTIAL | `discovery.py` scroll-to-load | DemoStore `/deals` | Discovered; no dedicated assertion. |
| Availability and stock | PARTIAL | `script_generator.ERROR` ('out of stock' fails an add) | | No stock-count check. |

### Product details

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Name and price consistency (list → page → cart) | VERIFIED (LOCAL) | `_journey_test('product')`, `order_journey` | ClassicShop, OrderShop | |
| Variants (size, colour) | VERIFIED (LOCAL) | `_choose_options`, `features.OPTION_HINT` | OrderShop size, ClassicShop option | Picks a valid value. A combination matrix is not tested. |
| Quantity | VERIFIED (LOCAL) | `site_feature_cases` (2 and −1), `_one_more` | ClassicShop, OrderShop | |
| Discount display on the product | NOT IMPLEMENTED | | | Only cart and checkout discounts are checked. |
| Images | VERIFIED (LOCAL) | `site_script` ("pictures load") | All fixtures | |
| Reviews, ratings, related products | PARTIAL | Generic tabs and links only | | No review-specific assertions. |

### Wishlist

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Add to wishlist | VERIFIED (LOCAL) | `features.py` 'wishlist', `site_feature_cases` | DemoStore planted wishlist bug is caught | |
| Remove, duplicates, move to cart, persistence | NOT IMPLEMENTED | | | Remaining work (W-1). |

### Cart

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Add, remove own line, badge, quantity update | VERIFIED (LOCAL) | `CART_HELPERS`, `_journey_test('product')`, `order_journey` | ClassicShop, DemoStore, OrderShop | |
| Line total = quantity × unit price | VERIFIED (LOCAL) | `order_journey`, `_total_follows` | ClassicShop planted cart-total bug; OrderShop `cart_total` bug | |
| Subtotal = sum of lines | VERIFIED (LOCAL) | `order_journey` | OrderShop | |
| Coupon and discount | VERIFIED (LOCAL) | `order_journey` (owner-given `TEST_COUPON` only) | OrderShop SAVE10 | Without a test coupon it is reported as not tested, never guessed. |
| Empty cart | PARTIAL | | | No dedicated empty-cart assertion. |
| Multiple products | VERIFIED (LOCAL) | `order_journey` sums every line | OrderShop (discovery left a second item) | |

### Checkout

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Checkout navigation, address fields, required fields | VERIFIED (LOCAL) | `order_journey._fill_checkout` (by autocomplete, name or label) | OrderShop | Values are generic test values. |
| Shipping methods and charges | VERIFIED (LOCAL) | `order_journey._shipping_choice` (charge must appear in the summary) | OrderShop | |
| Order summary arithmetic (subtotal − discount + shipping + tax = total) | VERIFIED (LOCAL) | `WorkflowContext.arithmetic` (Decimal, to the cent) | OrderShop `total` bug is caught | |
| Tax rate | VERIFIED (LOCAL) when a rate is declared | `order_journey` (`TEST_TAX_RATE`, optionally `TEST_TAX_ON_SHIPPING`) | OrderShop `tax` bug is caught | Without a declared rate only the arithmetic is checked, and the report says so. |
| Guest checkout | PARTIAL | `order_journey` notes when checkout asks for a login | | |
| Checkout cancellation (leaving it) | NOT IMPLEMENTED | | | |

### Payment

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Sandbox success | VERIFIED (LOCAL) | `payment_sandbox.py`, `order_journey._sandbox_card` | OrderShop (Stripe test card) | Only official test instruments. Any other card-like number is refused in every mode (conftest). |
| Sandbox failure (declined card places no order) | VERIFIED (LOCAL) | `order_journey` | OrderShop: one `/order` request is declined, then exactly one order is placed | |
| Live payment pages | Protected | conftest `_payment_target`, `SANDBOX_HOSTS` | `test_payment_sandbox.py` | |
| Payment cancellation, duplicate-payment prevention | NOT IMPLEMENTED | | | Remaining work (W-3). |

### Order management

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Authorized test order placement | VERIFIED (LOCAL) | `order_journey` + conftest demo/sandbox mode | OrderShop | Requires staging, `ALLOW_ACTIONS=pay`, `TEST_PAYMENT=1` and a sandbox. |
| Confirmation and order ID extraction | VERIFIED (LOCAL) | `workflow_context.order_id` | OrderShop `order_id` bug is caught | |
| Order history lists the same order and total | VERIFIED (LOCAL) | `order_journey` | OrderShop `history` bug is caught | |
| Order details (items, quantity, amounts, statuses) | VERIFIED (LOCAL) | `order_journey`, `statuses()` | OrderShop `status` bug is caught | |
| Tracking and invoice | VERIFIED (LOCAL) | `order_journey` | OrderShop | Reported as not applicable when not offered. |
| Test order cancellation and refund amount | VERIFIED (LOCAL) | `order_journey`, conftest `_own_order_action` | OrderShop `refund` bug is caught | Only the order this test placed, and only in demo/sandbox mode. |
| Return request and refund | VERIFIED (LOCAL) | as above | OrderShop(deliver=True) | |
| Existing-order browsing (no order placed) | VERIFIED (LOCAL) | `_journey_test('orders')` | DemoStore | |

### Account

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Profile and address forms filled (not sent) | VERIFIED (LOCAL) | `builtin_journeys` 'form' (`verification_level: input_only`) | DemoStore | Marked "input only", never as proof of saving. On staging, `forms.py` sends forms with tagged data and cleans up. |
| Profile update persisted | IMPLEMENTED, NOT LIVE | `forms.py` `_check_crud` (staging) | Unit tests | |

### General web

| Functionality | Status | Source | Tests / evidence | Limits |
|---|---|---|---|---|
| Forms, buttons, links, dropdowns, checkboxes, radios, modals, tabs | VERIFIED (LOCAL) | `script_generator` `_dropdown_test`, `_radio_test`, `_checkbox_test`, `_modal_test`, `_tabs_test` | All fixtures | |
| Iframes and shadow DOM | VERIFIED (LOCAL) | `discovery._frame_inventory` | DemoStore `/lab` | |
| Broken links, HTTP errors | VERIFIED (LOCAL) | `all_links_script`, `site_script` | All fixtures | |
| JavaScript errors | VERIFIED (LOCAL) | conftest `console_errors`, `_no_new_errors` | All fixtures | |
| Network failures | IMPLEMENTED, NOT LIVE | `browser_controls.py` (network fault injection, staging only) | Unit tests | |
| Responsive | PARTIAL | `device_matrix.py`, `mobile.py` | Unit tests | |
| Accessibility | PARTIAL | `a11y_page.json` from discovery | | Basic checks, not a full WCAG audit. |
| Performance observations | PARTIAL | discovery timings, `performance.json` | | Observations, not load testing. |

## Strategies

| Strategy | Multi-step business workflows | Evidence |
|---|---|---|
| Autonomous (rules) | **Yes.** The order journey is generated from discovery alone on test and staging. It places a test order only when authorized. | OrderShop runs, real browser, no AI. |
| Autonomous (AI) | The AI designs long journeys (`test_design.txt`). Its prompt forbids completing a purchase; the deterministic order journey covers that. | Mocked only. |
| Requirement-based | The AI writes each approved case (`my_test_cases`, `script_generator._llm_flows`). Checkout may be finished in demo or sandbox mode. **New:** the AI is given `WorkflowContext` / `amounts` / `order_id` / `statuses` to carry and compare values across pages. The built-in order journey is not added (by design). | Existing tests with stub AI, `test_payment_sandbox.py`. Real browser on OrderShop without AI: the approved case was **Blocked: no AI**, with no order placed. Real AI on an order flow: **not run**. Recorded earlier: SauceDemo QPL cases (27 Nov). |
| Hybrid | Approved cases first, never cut (`requirement_tests.hybrid_suite`), then the exploratory suite, which includes the order journey. | `test_phase2_approved_case_preservation.py`. Real browser on OrderShop (no AI): the order journey **passed** (one order, cancelled, refund = total). The approved case was Blocked: no AI. |

## Real-browser runs on OrderShop (rules only, no AI)

Each run is the whole tester (`main.py`) in real Chromium against `tests/order_shop.py`. The settings were staging, `ALLOW_ACTIONS=pay`, `TEST_PAYMENT=1`, sandbox `stripe`, `TEST_COUPON=SAVE10` and `TEST_TAX_RATE=0.08`, except where stated. A planted defect must make the order journey **fail**, and self-healing must not repair it away.

| Variant | Expected | Result | What the order journey reported |
|---|---|---|---|
| Clean, cancel path | Pass | **Passed** (43 checks) | Order OS-7001 placed after one declined card, cancelled, refund 124.16 = total |
| Clean, return path (`deliver=True`) | Pass | **Passed** | Status "Return requested", refund 124.16 |
| Not authorized (no sandbox, form mode) | Pass, no order | **Passed** | Stopped at the order button: no `/order` request, no order. The report reads "not possible on this website: placing the test order was not authorized for this run" |
| `cart_total` | Fail | **Failed** | "The cart subtotal is 62.40, the sum of its line totals is 112.3" |
| `tax` | Fail | **Failed** | "The tax is 8.98, the declared rate 0.08 of 101.07 is 8.09" |
| `order_id` | Fail | **Failed** | "The order history does not list order XS-7001" (the confirmation showed a wrong number) |
| `history` | Fail | **Failed** | "The order history does not list order OS-7001" |
| `status` | Fail | **Failed** | "history_status: the order details (order status) shows 'Shipped', the order history showed 'Processing'" |
| `refund` (cancel) | Fail | **Failed** | "total: the refunded amount shows 123.16, the checkout summary showed 124.16" |
| `total` | Fail | **Failed** (before any order) | "subtotal - discount + shipping + tax = 124.16, the page's total is 109.16" |
| `refund` (return) | Fail | **Failed** | "the refunded amount shows 123.16, the checkout summary showed 124.16" |

8 of 8 planted defects were caught. The matrix ran before the price-parser fix below. After the fix, the same scenarios ran again as automated tests (`tests/test_order_journey.py`) in the full regression and passed. No self-healing repair removed a check: healing changes locators only, and rejects any repair that drops an assert (`tests/test_order_journey.py`). The same scenarios run as automated tests in `tests/test_order_journey.py`, including a two-step checkout (address page, then review page).

**The clean run** verified 43 checks:
- unit price list → cart;
- line total 99.80 = 2 × 49.90;
- subtotal = sum of lines (112.30);
- coupon discount 11.23;
- Express shipping 15.00;
- summary arithmetic 124.16;
- tax 8.09 = 0.08 × 101.07;
- the declined card placed no order;
- order OS-7001 placed;
- confirmation, history, details and invoice totals equal;
- statuses consistent across details and tracking;
- cancelled, with a 124.16 refund.

The fixture's request log shows two `/order` posts (the declined one, then the successful one) and exactly one order.

## Changed in this audit

1. **`backend/workflow_context.py`.** A structured cross-page context:
   - Decimal money parsing in common formats;
   - labelled amounts, order number and statuses;
   - comparisons and arithmetic, each recorded.
2. **`backend/order_journey.py`.** The generic checkout and order-lifecycle journey: `test_order_journey.py`, generated by `test_design.builtin_journeys`.
3. **`backend/templates/conftest.py`.**
   - The checkout opens for the order-journey file.
   - `pytest.qa_own_order` and `_own_order_action`: cancel or return only the order this test placed, and only in demo/sandbox mode.
   - `pytest.qa_order_settings`.
4. **`backend/actions.py`.** Return and refund controls are now protected actions by default.
5. **Run settings for the order journey:**
   - test coupon, declared tax rate and tax-on-shipping (`config.py`, `server.py`, Studio advanced settings);
   - payment sandbox choice in the Studio (`chat.js`), validated by the server;
   - sandbox card kinds (`executor._sandbox_env`).
6. **`backend/llm/coordination.py`.** `QPILOT_AI_CREDENTIAL_BUDGET_USD` caps one key's total spend across every run. A run with unknown pricing is refused under the cap.
7. **AI-written tests** get the workflow-context helpers injected (`_with_said`), plus a prompt rule on how to use them.
8. **`tests/order_shop.py`**, **`tests/test_order_journey.py`**, **`tests/test_ai_credential_budget.py`**.

## Remaining work (not done)

- **W-1 Wishlist lifecycle:** remove, duplicate, move to cart, persistence.
- **W-2 Guest vs. account checkout as two journeys.** Leaving checkout (cancellation).
- **W-3 Payment cancellation and duplicate-submit prevention:** clicking "Place order" twice must give one order.
- **W-4 Discount display on product pages.** Empty-cart assertion.
- **W-6 Required options in the per-product "Add to cart" check.** The existing check (not changed here) does not choose a required size or colour first. On OrderShop it gave 8 false "Nothing changed" failures in the hybrid run. The product and order journeys choose options and are not affected.
- **Fixed during validation:** the price parser read a number written before a price (`Item 141 $12.00`, `- 1 $18.50`) as the price. This caused 3 false failures on DemoStore and ClassicShop in the first full regression. It now has regression tests.
- **W-5 Orchestration proposals P1–P4** (`docs/ORCHESTRATION_DESIGN.md`). These need your approval.
- **Live validation on public sites.** Each needs separate approval: SauceDemo, Demoblaze, nopCommerce, OrangeHRM.
  - Public demo shops have **no payment sandbox the owner declared**, so the order journey stops at the order button there. SauceDemo's "Finish" is a demo order: it can be finished only through the existing demo-checkout path (staging + pay + test payments, no sandbox), and SauceDemo has no order history.
