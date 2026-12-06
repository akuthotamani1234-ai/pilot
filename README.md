# Qpilot

Qpilot connects approved requirements to executable tests and records what the target application actually did. Teams can start from Jira requirements, explore an authorized application autonomously, or combine both strategies. The Studio links results to test cases, assertions and run artifacts.

The website engine uses LangGraph to coordinate discovery, test design, Python script generation, pytest execution and reporting. It can compare baselines and attempt repairs when locators change. REST tests use documented API operations and response checks. Mobile tests use Appium, with UiAutomator2 on Android and XCUITest on iOS. Built-in website checks can run without an AI provider. Generating fresh automation from Jira cases requires a configured provider.

## Quick start
On Windows 10 / 11 with [Python 3.13](https://www.python.org/downloads/):
```powershell
git clone --branch final https://github.com/akuthotamani1234-ai/pilot.git qpilot
cd qpilot
.\ui.bat
```
The first start installs everything (a few minutes), then opens http://127.0.0.1:8000. Paste a website you may test
and press **Start testing**. No git? Download the repository as a ZIP from GitHub, unzip it and double-click `ui.bat`.

### macOS and Linux

From the repository root, create a Python 3.13 environment and start the local Studio. On a fresh Linux host, use Playwright’s `install --with-deps chromium` if system browser libraries are missing.

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
test -f .env || (umask 077 && cp .env.example .env)
python -m backend.server
```

Open `http://127.0.0.1:8000/requirements` for the Jira workspace. Connect the site, select a project, preview the import, review the analyses and approve the cases before execution. The report records the run folders and case outcomes. Web automation is stored under `runs/<run>/generated_tests/`. Separate focused generations can supply scripts for a later replay.

Windows supplies the one-click installer and DPAPI credential protection. Linux CI exercises repository tests. The local macOS Jira acceptance covers Chromium. Install the platform-specific Appium driver and provide a device or simulator for mobile execution. [Mobile and target acceptance](LOCAL_ACCEPTANCE_TESTING.md) · [iOS setup](docs/IOS_SETUP.md)

## Contents
For the team demonstration, follow [Local demonstration and verification](docs/local-demo.md).

1. [Requirements](#1-requirements)
2. [Install](#2-install)
3. [Configure](#3-configure)
4. [Run](#4-run)
5. [Output of a run](#5-output-of-a-run)
6. [Change detection and self-healing](#6-change-detection-and-self-healing)
7. [AI cost](#7-ai-cost)
8. [Safety rules](#8-safety-rules)
9. [Deploy to another PC](#9-deploy-to-another-pc)
10. [For developers](#10-for-developers)
11. [Troubleshooting](#11-troubleshooting)
12. [More documents](#12-more-documents)
13. [Repository layout](#project-structure)

## Key features
- Web testing with Playwright (discovery, design, execution, healing, HTML/Excel reports)
- Android / Appium testing (native APK, installed package, or website in Android Chrome)
- Jira workspace (`/requirements`): Jira / Confluence requirements -> reviewed test cases -> executions on websites,
  native and hybrid Android, iOS (Appium XCUITest on a Mac) and REST APIs (OpenAPI), with automatic prerequisites,
  per-case evidence and traceability. Jira / owner test cases need an AI (no rules fallback). What is live-verified
  and what still needs your devices / accounts: [LOCAL_ACCEPTANCE_TESTING.md](LOCAL_ACCEPTANCE_TESTING.md)
- Optional LLM providers (Ollama, OpenAI, Gemini, Anthropic, Hugging Face) or **No AI / rules** (built-in website tests)
- Release gates with plain-English verdicts; secrets redacted from logs and reports
- Local-first privacy controls; optional Slack / Jira / GitHub integrations when configured

## Tech stack
Python 3.13 · FastAPI · LangGraph · Playwright · Appium · pytest · ruff · vanilla HTML/CSS/JS studio UI

## 1. Requirements
- **Windows 10 or 11.** Developed and tested on Windows 11. The web UI, the sandbox limits (Windows Job Object) and
  the encrypted account store (Windows DPAPI) are built for Windows.
- **Python 3.13** (tested; 3.14 also works). If it is missing, the installer (`setup\install.bat`) installs 3.13 by
  itself, with python.org's *Python install manager* (the `py` command) or with winget. **Python 3.15 can't install
  the packages yet** (PyYAML, needed by langgraph, has no ready-made Windows package for it), so the installer never
  uses it. With the classic installer, tick *Add python.exe to PATH*.
- **Internet** for public websites, cloud AI providers and the first install. (The web page loads its fonts from the
  internet; without it, the PC's own fonts are used.)
- Memory: tested on a 16 GB laptop. Every test browser uses memory, so on a smaller PC lower `TEST_WORKERS` in `.env`.
- Optional:
  - [Ollama](https://ollama.com) to use a local AI (free, no page data leaves your PC; slow on a PC without a graphics card)
  - an API key for OpenAI, Google Gemini or Anthropic Claude to use a cloud AI
  - git to download GitHub repos (without git the repo is downloaded as a zip)
  - Node.js / Python, if you test a project from its code (whatever that project needs to run)

## 2. Install
Get the code with `git clone <repository-url> qpilot` (or download the ZIP from GitHub and unzip it), then
double-click **`ui.bat`** in that folder: it installs whatever is missing and then starts the tester. To only
install, open the **`setup`** folder and double-click **`install.bat`**. The first time, the installer:
1. installs Python 3.13 if it is missing, and creates the Python environment `.venv`
2. installs the packages of `requirements.txt` and the Chromium browser, at exactly the tested versions
   (`constraints.txt` pins every package, also the ones the main packages need)
3. copies `.env.example` to `.env`

This takes a few minutes, once. Every later start checks each part in about 2 seconds and installs only what is
missing: the packages again when `requirements.txt` / `constraints.txt` changed or a package is missing, Chromium if
it was deleted. Double-clicked by itself, `install.bat` waits for a key at the end so you can read what happened.

That installer does not download the Android JDK, SDK, or Appium. Those stay separate because they are large and
already installed on a PC that tests Android apps. When they are present, **Start Android test** starts the local
Appium server and the selected emulator. Choosing Android or refreshing device status only checks them.

By hand, the same steps are:
```powershell
cd qpilot
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m playwright install chromium
copy .env.example .env
```

## 3. Configure
All settings are in **`.env`**. Each line of `.env.example` explains its setting. Usually you only set the AI:

MCP uses `QPILOT_UI_URL`; `QPILOT_SECRET_*` / `QPILOT_DB_*` hold private flow references and
`QPILOT_CHROMEDRIVER` optionally selects an existing driver. Legacy names remain accepted.

Android continuation manages `ANDROID_PENDING_CASES` internally; use **Resume unfinished tests** instead of setting it in `.env`.

| You want | Set in `.env` |
|---|---|
| No AI (built-in rules only) | `LLM_PROVIDER=none` |
| Local AI with Ollama | `LLM_PROVIDER=ollama` and run `ollama pull llama3.1` once (or set `LLM_MODEL` to a model you pulled) |
| OpenAI | `LLM_PROVIDER=openai` and `OPENAI_API_KEY=...` (default model `gpt-4o-mini`) |
| Google Gemini | `LLM_PROVIDER=gemini` and `GEMINI_API_KEY=...` |
| Anthropic Claude | `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY=...` |
| Large shop, test a few products | `SWARM_SAMPLE=3` (the studio uses 3; Thorough forces 0). This sample is unchanged: the run opens that many products and leaves the rest. Checkout and payment stay blocked. Each chosen product's worker gets its own synthetic account, cart, and order, tagged with the run. The other Qpilot X rules for that run are written to `capabilities.json`. |

The web UI also lets you pick the AI for each run. A key pasted there is used for that run only and never saved.

Other settings you may want:
- Qpilot's UI defaults to **Watch**: one visible Chrome window and a 1,000 ms delay per user action. Uncheck Watch
  for **Fast** execution with isolated headless workers. The live timeline retains actions missed between refreshes.
- When two or more Fast workers are assigned, **Live execution** shows a parallel-worker panel: one browser card and
  cursor indicator per worker, with that worker's latest recorded action and target. It visualizes real worker events;
  it is not a pixel-for-pixel recording of the hidden browser windows.
- `FINALIZATION_RESERVE_S` (default 120) reserves time inside `RUN_TIME_LIMIT_MIN` for deterministic findings and reports.
- `DISCOVERY_BUDGET_FRACTION` (default 0.4) caps discovery's share of the overall budget; `CRAWL_TIME_LIMIT_MIN` remains
  an additional cap. Discovery-only runs retain their selected discovery budget.
- After execution, **AI fixes** reads your selected GitHub repository at a pinned commit. Select supported findings,
  prepare changes, review the diff and validation limitations, then create a pull request. Repository repair uses the
  configured AI provider and privacy policy; temporary API keys from a finished QA worker are not retained.
  Syntax checks are automatic for supported file types; project regression commands require your CI or local review.
- Discovery performs input checks without submitting write forms. Planned authorized fixture/staging workflows retain
  their existing write guards. Interrupted write workflows require record reconciliation before replay.
- `LLM_BUDGET_USD` (default 2): the most a run may spend on the AI. After that it uses the built-in rules.
- `TEST_WORKERS` (default 4): how many browsers run tests at the same time.
- `MAX_PAGES`, `MAX_DEPTH`, `HARD_PAGE_CAP`, `CRAWL_TIME_LIMIT_MIN`, `RUN_TIME_LIMIT_MIN`: how much of the website is
  explored and for how long.
- `TEST_ENVIRONMENT`: `test` (default), `staging` or `production`. See [Environments](#environments) below.
- `VISION` (default `auto`): the AI looks at screenshots (on with a cloud AI or an Ollama vision model; `on` / `off`).
- `TEST_RETRIES` (default 0): run failed tests again to spot flaky ones (1 = once).
- `UI_PORT` (default 8000): the web UI's port.
- Optional Studio SSO: `QPILOT_SSO_EXPECTED_STATE` and `QPILOT_SSO_EXPECTED_NONCE`. When set, `/api/sso/callback` rejects a mismatched OIDC state or ID-token nonce. `QPILOT_SSO_REPLAY_JTI=1` rejects a repeated or missing JWT `jti`. `QPILOT_OIDC_REDIRECT_ALLOWLIST` rejects a callback URI that is not listed. `QPILOT_OIDC_PKCE_REQUIRED=1` rejects a token exchange that has no `code_verifier` (the callback query or `QPILOT_OIDC_CODE_VERIFIER`). A future `nbf` is always rejected. Hosted IdP login stays open.
- Optional enterprise URLs (`POSTGRES_URL`, `REDIS_URL`, `OBJECT_STORE_URI`): leave empty for local-first mode.
  A URL alone does not enable Postgres/Redis/MinIO until those adapters are wired and verified.
- Schema SQL lives in `migrations/`. Apply offline with
  `python -c "from backend.migrate import apply_migrations; print(apply_migrations())"`
  (SQLite default). Postgres apply/isolation drills are not established yet.

**`.env` holds your keys. Never share it, copy it to another person or put it in a repository.** `.env.example` is
the empty template that is shared. Git ignores `.env` (see `.gitignore`).

## 4. Run

### Web UI (recommended)
Double-click **`ui.bat`** (or `run.bat`). It opens http://127.0.0.1:8000 in your browser. Keep the black window open
while you use it. Double-clicking again restarts the UI with the latest version (an older open UI window closes by
itself; a test that is still running is never interrupted).

**The chat page** (http://127.0.0.1:8000/):
1. Paste a website URL, GitHub repo or project folder in the chat box. The agent opens the website and shows if it works.
2. It asks which **AI (LLM)** to use. **Ollama** is selected by default; pick Gemini / OpenAI / Claude / No AI if you want,
   choose the model, the number of pages, and whether to **watch the tests in a Chrome window** (on by default:
   ONE real Chrome window shows the whole run, exploring and then every test one after another - you see every
   click live; slower than hidden browsers in parallel).
   - **Website has a login?** Give a **test account** (never a real one). It is used for this run only: never saved,
     never in logs, screenshots, scripts or AI requests. No account? Tick *Allow me to create one* only if creating
     an account on that website is OK - otherwise only the public pages are tested. MFA / CAPTCHA are reported, never bypassed.
   - **⚙ Advanced settings** (all optional - empty = the tester decides): environment (test / staging / production),
     click depth, page timeout, record a video, login page URL, login boxes (CSS), text shown only when logged in,
     extra allowed hosts, paths to leave out, and your **workflows / expected results / user roles** in plain words.
   - Tick **"I own this website, or I have written permission to test it"** (required; remembered per website).
   Press **Start testing**. Missing or wrong setup details get a clear message before anything starts.
3. The **to-do list** on the right ticks ✓ each step as it finishes. The chat posts what happened at each step: the
   pages found, the **test cases** (with a **⬇ Download Excel** button), every test case turning Passed / Failed live,
   and the **final report** with the verdict, what to fix and the **AI cost**.
   - Under each problem in *What you should fix*: **Code now → Change to** (the exact line of the page's HTML/JS and
     the corrected line, with a Copy button). Common HTML problems (`novalidate`, missing `required`, `type="text"`
     on an email box, missing `maxlength`) are fixed by built-in rules; for the rest the AI writes the corrected line
     (check it before use). Server-side code can't be seen, so those problems get advice in words only.
   - The report also shows **why** the verdict is what it is (the **release gates**), **three separate coverages**
     (pages visited / found, controls tested / found, test cases run / designed), the login outcome, **bug reports**
     (steps to reproduce, expected, actual, screenshot + Playwright trace) and **⬇ Test cases (JSON)**.
   - **🔁 Run the same tests again** runs the saved scripts unchanged (a regression run) and shows which test cases
     started failing, were fixed or still fail (test cases keep the same ID, e.g. `TC-3F2A91C0`, in every run).
   - **Apply fixes to your code:** give the website's GitHub repo; *Prepare changes* shows exactly which files and
     lines would change (nothing is sent), *Create Pull Request* puts them on a new branch + Pull Request. The main
     branch is never changed. Needs `GITHUB_TOKEN` with Contents + Pull requests: write.
4. If the AI is slow (e.g. a timeout), the chat says so; that step uses the built-in rules and the test continues.
5. **Recent tests** (left) re-opens any earlier test; **＋ New test** starts again; **■ Stop** stops a run and still
   gives a report of what was done so far.

### Command line
```powershell
.venv\Scripts\python.exe main.py https://the-internet.herokuapp.com --max-pages 15   # a website
.venv\Scripts\python.exe main.py localhost:3000                       # a site already running on your PC
.venv\Scripts\python.exe main.py https://github.com/user/repo         # GitHub code: download, install, run, test
.venv\Scripts\python.exe main.py C:\Users\you\Projects\my-site        # a local project folder
.venv\Scripts\python.exe main.py <source> --show-browser              # watch the browser
.venv\Scripts\python.exe main.py <source> --fresh                     # forget the last run, regenerate everything
.venv\Scripts\python.exe main.py <repo> --start-cmd "npm run dev -- --port {port}"   # if auto-detection fails
.venv\Scripts\python.exe main.py --resume <run folder name>           # go on with a run that stopped
.venv\Scripts\python.exe main.py https://site.com/practice-page/ --scope section    # site | section | page
.venv\Scripts\python.exe main.py https://staging.site.com --env staging             # forms ARE sent (see below)
.venv\Scripts\python.exe main.py https://shop.example.com --section /electronics    # one part of a very large site
.venv\Scripts\python.exe main.py https://shop.example.com --incremental             # only new / changed pages in full
.venv\Scripts\python.exe main.py --merge <run1> <run2> ...            # one report over several --section runs
.venv\Scripts\python.exe main.py --approve-visual <run folder name>   # its changed look becomes the approved look
.venv\Scripts\python.exe main.py <url> --my-test "Search for Blue Top - it is listed"   # your own test, kept for the site
.venv\Scripts\python.exe main.py --recheck <run folder name> [test id]   # after a fix: only that bug's test runs again
.venv\Scripts\python.exe main.py <url> --no-open --exit-code          # CI: exit code 1 when Not Ready / Insufficient Evidence
.venv\Scripts\python.exe main.py --help                               # every option
```
`run.bat <url>` does the same as `main.py <url>`, with the setup check first. Then open the report:
`start runs\<folder>\report.html`.

### What a run tests
What is explored is decided from the link (`CRAWL_SCOPE=auto`): a home page link explores the whole website (up to
`HARD_PAGE_CAP`, 500 pages), a folder link (`site.com/shop`) that section, a deeper link only that page; `--scope`
forces one. **With a test account it logs
in first** (it finds the "Sign in" link itself; one-step and two-step logins), then explores **the pages behind the
login before the public ones**, inspects every page (page type and features: search, filters, sort, pages, options,
cart, wishlist, orders …) and tests every feature it found: a test per feature, user journeys (search → product →
option → cart → the cart lists it; orders → details) and site-wide checks. Pay / order / delete / save / log out are
never clicked: they are listed as **Blocked**.

Before every "Add to cart" (and "Add to wishlist") it chooses a valid, available value for each option the item needs
(size, colour, swatches, required boxes and short custom text). A sold-out item, a control it cannot fill (e.g. a file
upload) or a required control it does not recognise is reported as **skipped with that reason**, never as a defect; a
website that asks for an option that *was* chosen, or a cart line that shows another size, fails the test.

**Shop journeys** (only on `test` / `staging`, generated from discovery, no AI needed): the checkout and order
lifecycle, an empty cart (as a visitor), leaving the checkout (cart kept, no order created), the wishlist (save, no
duplicates, count, price, move to cart, remove), a product on sale (the struck price, a stated "-20 %", the same price
in the cart and checkout) and a guest checkout. Each one removes what it added. Test orders are placed only on staging
with `ALLOW_ACTIONS=pay`, `TEST_PAYMENT=1` and a payment sandbox you control; otherwise the journeys stop at the order
button. Verified so far on the local test shop `tests/order_shop.py` only ([audit](docs/ECOMMERCE_CAPABILITY_AUDIT.md)).

### Environments
- `test` (default) and `production` never send anything: forms are filled and submitted through a write guard that
  stops the request in the browser, so a form is judged by what it would send.
- `staging` sends forms for real, creates records tagged `qa-<run>-…`, finds, edits and deletes them, and lists
  anything left behind in `created.json` and the report. Delete / logout / password / pay stay blocked unless
  `ALLOW_ACTIONS` names them. On a host without staging / test / qa / dev / uat / preview / sandbox in its name, it
  also needs `--confirm-writes` (a second confirmation in the UI).

### Optional checks in the Studio (C2)
*Advanced settings › Optional checks for this run* lists every opt-in check of this page with its description, its
default (or the value in `.env`) and what this computer supports: shop checks (`TEST_STOCK_ORDER`,
`TEST_COD_ORDERS`, `TEST_DUPLICATE_SUBMIT`, `TEST_AFTER_SALES`, `TEST_PROMO_RULES`, `TEST_SHOP_RULES`), visual
browsers / devices / masks, performance budgets, network checks; the Jira execution center adds the API
(`API_AUTH_MATRIX`, limited / expired / role tokens, roles, cross-account) and Android / iOS network checks. A value
chosen here applies to this run only and overrides `.env`; nothing is changed in `.env`. Checks that place orders stay
disabled until *Staging*, *This really is a test copy* and *test mode* are set. Tokens are password fields: sent with
the run, never stored in the browser, shown only as *set / not set*, redacted from the run folder. The *effective
configuration* table shows what the run will use; a wrong value blocks the start.

### A run always ends with a report
If an agent crashes, you press Ctrl+C (once: it stops at the next safe point; twice: at once), you press **■ Stop**
in the web UI, or the run hits `RUN_TIME_LIMIT_MIN` (90 min), the report is written with everything done so far:
verdict *Insufficient Evidence*, the reason first, and every limit that was hit. Such a run does not become the
baseline. `--resume` goes on before the stage that did not finish (`runs/<run>/checkpoint.sqlite`, deleted when the
run finishes). The test account is never saved, so give it again in `.env` for a resume.

### Browsers and screen sizes
The generated tests run in **Chromium** by default. Choose another in ⚙ Advanced settings, with `--browser` /
`--viewport`, or with `TEST_BROWSER` / `TEST_VIEWPORT` in `.env`:

| Browser | How it is installed | Note |
|---|---|---|
| chromium | `python -m playwright install chromium` | default |
| firefox | `python -m playwright install firefox` (Linux: also `install-deps firefox`) | no mobile emulation: mobile size + touch only |
| webkit | `python -m playwright install webkit` (Linux: also `install-deps webkit`) | Playwright's WebKit build - **not Safari** |
| chrome / msedge | the browser installed on the machine | never downloaded by Qpilot |

Screen sizes: `desktop` 1366×900, `laptop` 1280×800, `tablet` 820×1180, `tablet-landscape` 1180×820, `mobile` 390×844,
`mobile-landscape` 844×390, or `WIDTHxHEIGHT`. While exploring, every page's layout (sideways scroll, controls off
screen or covered) is checked at the phone width, and also at each size in `RESPONSIVE_VIEWPORTS`
(e.g. `tablet,laptop,mobile-landscape`); each finding names the size it was seen at. The tests themselves write
`runs/<run>/browser.json` (engine, version, user agent, size) and the report shows the browser that **really** ran.
Each result and failure screenshot carries the browser. To compare browsers, run once per browser and then:
`python main.py --compare-browsers <run-chromium> <run-firefox>` (or `POST /api/compare-browsers`): tests that pass in
one browser and fail in another are listed as browser-specific. A browser that is not installed can't be chosen.

### Performance (lab)
Every explored page is measured by the browser itself: Largest Contentful Paint, Cumulative Layout Shift, Navigation
Timing (time to first byte, DOMContentLoaded, load), its resources (the slowest ones) and the requests that failed. A
metric the browser does not expose is listed as *not measured*, never replaced by another number. `PERF_BUDGETS`
sets the limits (e.g. `lcp_ms=2500,cls=0.1,slow_resource_ms=2000`); results in `performance.json` and the report.
These are one visit by the tester's own browser (lab data), not real-user monitoring.

### Network resilience (opt-in)
`NETWORK_CHECKS=true` opens the first `NETWORK_MAX_PAGES` pages again, each in a fresh browser window, and checks how
they behave when the network goes away for a moment, when every response is slow (`NETWORK_SLOW_MS`), and when the
page's first data request (fetch / XHR) fails - and that a reload recovers. A page that goes blank, loses its content
or throws uncaught errors is a finding (crawl issues + `network.json`). Only page loads happen (nothing is clicked or
sent); the delays and failures are made inside the test browser, and the checks never run on production.

### More shop checks (W8)
On a test or staging shop, besides the order journey, Qpilot checks, from what the product pages show:
**stock** (a product saying "Only 3 left" never puts more than 3 in the cart - not when adding, not when raising the
cart line), **personalization text** (an engraving / name-to-print box: text with `<`, `>` and `&` comes back in the
cart exactly as typed and as text, never turned into page elements, never cut without a word) and **wishlist
persistence** (after a reload, and - with a test account - in a new browser signed in as the same account). In the
order journey, a **Cancel payment** control on the checkout must place no order and keep the cart. With
`TEST_DUPLICATE_SUBMIT=1` (your own test shop, sandbox payments only) the order journey also cuts the order request
inside the test browser before it reaches the shop (a *simulated* time-out) and checks that the buyer can retry, presses
the order button twice (a double click), and - when the page sends the order with a script - sends that same request
once more: exactly one order must result. `TEST_AFTER_SALES=1` (also your own test shop only) places one more test
order of two units and checks an **exchange** (no extra charge, the total unchanged) and a **partial return** of one
unit (the refund is that unit's share of what was paid - its price less its share of the discount, with or without its
tax; shipping is not assumed refunded - never the whole order). The time-out is simulated in the browser, not a real
provider outage. Stock going down after a placed order is checked by the opt-in `TEST_STOCK_ORDER` (below).

### Stock after an order, cash on delivery, comparison, option prices, visitor cart, promotion rules (R4-R8)
Also on a test or staging shop, each only where the pages show the feature (or the owner declared the rule):
- **Stock after an order** (`TEST_STOCK_ORDER=1`, your own test shop, sandbox payments only): a new browser signed in
  as the test account places one test order of a product that states its stock; the stated stock must go down by
  exactly the quantity ordered, and cancelling that order must put the units back.
- **Cash on delivery** (a page says so): the checkout must offer it, choosing it must add exactly the fee its label
  names (or nothing), and no card number may be required. With `TEST_COD_ORDERS=1` a test order is placed: it must not
  say *Paid* before delivery, and it is cancelled again. Without it the check stops at the order button.
- **Product comparison** ("Add to compare"): two products are compared at the prices their pages show; adding one
  again must not list it twice; *Remove* takes it out. What this test added is removed again.
- **Option prices** ("L (+$1.50)"): choosing the option changes the shown price by exactly that amount, and the cart
  charges the same.
- **A visitor's cart at sign-in** (a shop with a test account): a product added in a new browser that never signed in
  must still be in the cart after signing in there. The line is removed again.
- **Promotion rules** (`TEST_PROMO_RULES`, JSON - only what you declare is checked, nothing is guessed): an expired
  code gives no discount; a minimum-purchase code is refused below its minimum and accepted at it; a second coupon is
  not added to the first; delivery is free from the declared subtotal. In its own new browser.

### REST API contract: headers, 401 / 403, document versions; UI <-> API (R9)
The schema tests also check the **headers** an answer's documentation promises (e.g. `X-Request-Id`) and that a
JSON-only answer says JSON in its `Content-Type`; checks planned for a requirement may name a `header`.
`API_AUTH_MATRIX=1` checks **every secured operation** that documents 401 / 403 and can be sent with values the
document gives: no credential and a deliberately invalid one must be refused; with a second, lower-role token
(`API_LIMITED_TOKEN`, a secret: from the environment only, never shown) each operation documenting 403 must answer 403.
Writes are sent only for the methods the run allows. The Studio's API run keeps the previous **OpenAPI document** of
each API (`runs/.api_specs`) and writes `api_spec_diff.json`: removed operations, new required inputs, removed or
retyped response fields and removed enum values are listed as *breaking*, additions apart. While exploring a website,
each page is compared with the JSON its **own API calls** returned: a price or a stated stock shown next to an item's
name that differs from the API's is a crawl issue (`ui_api_mismatch`). The answers are read in memory and dropped.

### Network interruption on an Android phone (R10, opt-in)
`ANDROID_NETWORK_CHECK=1` adds a phone check: with the app open, Wi-Fi and mobile data are switched off (`adb shell
svc`), the app is opened again - it must not close or crash (an offline message is noted) - then the network is
switched back on and the app must recover: open, no new crash in the phone's crash log, no "offline" message left.
The phone's network is always put back as it was, also when a step fails. Verified only with a mocked adb and driver:
not on a real phone or emulator.
C11 adds: the network cut while the app starts, the signed-in session kept after reconnection, and (with
`ANDROID_NETWORK_ACTION`, never a protected action) an action done offline: done once, or refused with a message -
lost silently or done twice is a finding. Each result says *emulator verified*, *real-device verified* or *not
verified*. On the web, `NETWORK_DEVICE=Pixel 7` repeats the network checks in a Chromium phone profile (Android Chrome
simulated, not a phone). iOS has no network control here: `IOS_NETWORK_CHECK` writes what is unsupported and why.

### Upload and confirmation-dialog checks
A file box that says which types it takes (`accept=".png,image/*"`) gets a file of an allowed type, and - when text
files are not allowed - a wrong-type file that must be refused. A wrong file kept without a word is reported as
*inconclusive* (the site may check only when the form is sent), never as a pass. A safe control that asks "Are you
sure?" (seen while exploring) is clicked and the question answered **Cancel**: the page must stay as it was. The
uploaded files are tiny built-in samples (a 1×1 PNG, a one-page PDF, a text line).

### Drag and drop
An item that can be dragged (`draggable`, or the markers drag libraries use) is dragged onto a drop area seen on the
page: the item must **land there** and must **not vanish**. A list of three or more draggable items is treated as
sortable: its first item is dragged onto the last, and the order must change with **every item still there exactly
once** (none lost, none duplicated). HTML5 drag events are used first; when nothing moved, a slow pointer drag in
small steps follows, as libraries that follow the pointer need. Nothing is sent: only the page itself changes.

### Authentication checks (opt-in)
`AUTH_CHECKS=true`, after the crawler signed in with the test account, checks - each in its own fresh browser, never
the crawler's session: **logout** (the protected page must ask to sign in again), a **dropped session** (cookies and
storage cleared - a *simulated* expiry, the site's own timeout is not waited for), **persistence** (a second tab stays
signed in, a new browser does not), **remember me** (some cookie must outlive the browser with the box ticked - only
cookie names and lifetimes are recorded), **two accounts** (with a second one in `TEST_ACCOUNTS`: neither sees the
other's name / e-mail) and, only with a test mailbox you control (`RESET_MAILBOX_URL`), the **password-reset link**
(it opens a new-password form; a changed link must be refused; the new password is never saved). A check without
what it needs says *not applicable* / *inconclusive*, never passed. Results: crawl issues + `auth_checks.json`.
Never on production.

### REST API: idempotency, dependencies, dynamic values, webhooks (W9)
API tests (an OpenAPI document; writes only with operation-specific permission) also cover: **idempotency** - a
POST / PATCH that documents an `Idempotency-Key` header is sent twice with the same key, a PUT twice, and both answers
must match (same status, same id / answer; a 5xx on a repeat always fails); **dependencies** - a test that needs an
earlier one (`depends_on`) is *Blocked* when that one did not pass, never sent with stale data; **dynamic values** -
`{{$uuid}}`, `{{$now}}`, `{{$rand}}` give each test fresh data (the same for its repeats), next to the values saved from
earlier answers (`{{name}}`); **webhooks** - a test may expect the API to call back: a receiver on 127.0.0.1 records the
delivery, which must arrive in time, match its checks and the documented payload schema (OpenAPI 3.1 `webhooks` /
callbacks) and, with `API_WEBHOOK_SECRET`, carry a valid HMAC-SHA256 signature. The receiver is only started for an API
on this machine: a public API cannot call 127.0.0.1, so a webhook test there is Blocked, never passed.

### Test design techniques (W10)
Every designed case names the technique it applies (`technique` in `test_cases.json`), and the run writes
`test_design_techniques.json` with the models behind them - **designed coverage, not results**:
- **Boundary value analysis** - only the limits a page declares (`min` / `max`, `minlength` / `maxlength`): both
  sides of each limit. The form test of a box now also types the values *on* its limits (exactly the minimum / maximum,
  exactly the min / max length), which must not be refused: an off-by-one limit fails with "Boundary value refused".
  On staging these limit values are not sent (each would create another record).
- **Equivalence partitioning** - one value per class of a box (a valid value, each invalid class, the attack classes).
- **Decision table** - per data form: the conditions are its boxes; R0 (all valid) must be accepted, Ri (box i wrong,
  the others valid) refused, and "every box empty" refused. Each rule names its test case, or says why there is none
  (the box's purpose is unknown, `MAX_WRONG_BOXES`, an existing record's edit form).
- **State transition** - the page-to-page transitions of the journeys and, when shop journeys are designed, the order
  life cycle with its invalid transitions: check out an empty cart, place the same order twice, put more than the stock
  in the cart, and cancel an already cancelled order (the order journey now checks it is not offered again, or changes
  nothing - no second refund).

### Accessibility checks
While exploring, the first `A11Y_MAX_PAGES` pages (default 25) are checked with **axe-core 4.14.1** (bundled in
`backend/vendor/axe-core`, MPL-2.0, its SHA-256 checked before every use) for the WCAG 2.0/2.1/2.2 A and AA rules,
and the first `A11Y_KEYBOARD_PAGES` (default 10) are tabbed through: controls a keyboard can't reach, focus that is
not visible, keyboard traps, click handlers on elements a keyboard can't use. Only Tab is pressed - nothing is clicked
or typed. Each finding has its rule id, severity, the affected elements and the evidence (`accessibility.json`, and a
section in the report). These automated checks find part of the problems; **passing them is not WCAG conformance**.
`A11Y_CHECK=false` switches them off.

### Test dependencies (P4) and the dependency graph (W13)
Every strategy (autonomous, requirement, hybrid) runs its cases in prerequisite order:
- **Where prerequisites come from** - a case's own `depends_on` (requirement cases: Jira links such as "is blocked
  by", preconditions, or set by hand) and one rule: a case that needs the signed-in account comes after the run's
  login journey. Circular prerequisites are reported and never followed.
- **At run time** - prerequisites are scheduled first; a dependant on another worker waits for its prerequisite
  (at most `QA_DEPENDENCY_WAIT_S`, default 120 s); independent cases run in parallel as before. A test may hand a
  value to its dependants (`pytest.qa_share("order_id", v)` / `pytest.qa_shared("order_id")`; values are redacted).
- **Blocked vs Failed** - when a declared prerequisite failed, its dependant is not run and is reported *Blocked by
  prerequisite X*, never Failed. After the run, a non-passing case whose prerequisite chain failed is reclassified
  Blocked (its own result is kept); a dependant that passed stays Passed. The login rule only orders cases: it never
  skips them.
- **Reruns** - re-checking a case also re-runs its prerequisites that did not pass, first.
- **Studio › Dependencies** - the prerequisite graph of an execution with each case's **recorded** outcome (failed
  prerequisites and the cases they blocked shown in red / amber), the reason and evidence, and the engine graph of the
  execution's run (`dependencies.json`). Nothing in it is simulated; with no execution yet it says so.
- **Banking fixture** - `tests/bank_site.py` (synthetic: sign-in, accounts, transfer with limits, statement) with
  planted defects, used by `tests/test_bank_w13.py` and the dependency tests.

### Several test accounts in parallel (P3, opt-in)
With one test account the cart / order tests run one after another (one cart cannot be shared). With
`TEST_POOL_ACCOUNTS=user1:pass1,user2:pass2,...` (at most 16, **test accounts you own**), those tests are split
between the accounts and run in parallel, each signed in its own browser context (own cookies, storage and cart):
- an account is **leased** to one worker at a time (`account_leases.sqlite` in the run folder) and released when its
  test ends; a worker that crashed loses its lease (the dead process or an expired lease is taken over);
- with fewer free accounts than workers, a worker **waits** (at most `QA_POOL_WAIT_S`, default 300 s) - two tests never
  use the same account at once;
- `account_pool.json` records the accounts used (numbers only, never names or passwords), waits, recoveries and the
  most in use at once. The pool's passwords and names are redacted from logs, reports and scripts.
Limits: the Studio has no field for the pool yet (`.env` only); the end-of-run cleanup uses the main account.

### Parallel agent stages (P1, opt-in)
`QPILOT_STAGE_PARALLEL=1` runs the **visual check** in the background from the moment change detection starts, so it
no longer holds up test design, script generation and execution; it is joined before the report (at most
`QPILOT_STAGE_JOIN_TIMEOUT_S`, default 1800 s). Change detection and test design stay in order (test design reads
the detected changes). Execution does not start beside it: if the visual check is still running, execution waits for it and then uses every browser (the run is never longer than the sequential order). A crash or time-out of the
background stage is recorded in the log and the run goes on; a resumed run performs it at the join. Off (the
default) is the sequential graph, unchanged.

## 5. Output of a run
Every run writes a folder `runs/<site>_<time>/`:

| File | What |
|---|---|
| `report.html` | **Open this.** Verdict, what to fix, changes, healed scripts, failures and screenshots; every test case with its expected and observed result, notes, limitations (not executed, partial, unsupported, missing evidence...) and evidence - **safety enforcement** (a protected action Qpilot refused) listed apart from functional verification |
| `summary.json`, `metrics.json` | the verdict and its reasons; every number of the report, counted once (the UI reads these) |
| `test_cases.xlsx` | Test cases (steps, expected result, automation + execution status, AI cost per case), results, cost summary |
| `screenshots/` | Every page visited |
| `generated_tests/` | The test scripts (run again any time with `pytest`) |
| `failure_screenshots/` | Screenshot at the moment a test failed |
| `traces/` | Playwright trace of every failed test (open with `playwright show-trace <file>`; passwords removed) |
| `changes.json` | What changed since the last run |
| `visual.json` + `visual/` | The visual check: each page's look vs. its approved look, with the approved / changed pictures |
| `integrations.json` | What was sent to Slack / Teams / e-mail, and the Jira defect proposals queued for approval (only when set up; a run never creates a Jira issue) |
| `recheck.json` | Every re-check of a bug after a fix: fixed / still failing, and when |
| `comparison.json` | Test-case results compared with the last run (regression) |
| `crawl.json` | Route coverage: visited / not visited (page limit) / skipped with reason / blocked |
| `login.json` | Login outcome and its evidence (never the password) |
| `healing_log.json` + `healing/` | Which scripts were repaired (old versions kept) |
| `results_pytest_output.txt`, `execution.json` | pytest's own output, sandbox limits, time-limit info |
| `results_junit.xml` | the results in JUnit format, for CI tools |
| `registry.json`, `coverage.json` | every page and feature found with its status; every control found, tested or not (and why) |
| `fixes.json` | the "What you should fix" list, with the code changes |
| `videos/` | a video of the test browsers (only when *Record video* / `RECORD_VIDEO` is on) |
| `console.log` | the whole console output of a run started from the web UI |
| `run_args.json`, `checkpoint.sqlite`, `resume.json` | what `--resume` needs (no password / key / test account) |
| `created.json` | staging only: every record the run created and whether it was deleted again |
| `strength.json` | per test: strong / weak / no check (a test with only weak checks is "smoke", never "verified") |
| `review_request.json`, `review_answers.json` | the human review's questions and your answers |
| `roles.json` | several roles: which page each role could open / was refused (never a password) |
| `jscov.json` | how much of the website's own JavaScript the crawl and the tests used, per script |
| `llm_usage.jsonl`, `cost.json` | every AI call with its tokens, and the cost breakdown |
| `setup.log` | Install / start output when you test code |
| `app_map.json`, `test_cases.json`, `results.json`, `failures.json` | Raw data |

Next to `runs/`:
- `baseline/<site>/` holds the last run's pages and scripts, which the next run compares against. Delete it to
  start fresh.
- `logs/audit.jsonl` records who started, stopped or deleted which test (never secrets).
- `accounts/<site>.json` holds a test account the tester created, protected by Windows DPAPI or owner-only file permissions (only if you allowed sign-up).

Old runs can be deleted from the web UI (or delete their folders).

## 6. Change detection and self-healing
Test the same site again after its frontend changed (don't tick *Fresh start*). The second report shows:
- **Frontend changes**: which pages are NEW, CHANGED (buttons / inputs / forms) or REMOVED
- **Self-healing**: tests whose selectors broke (e.g. a button id changed) are repaired and re-run
- Real website bugs are **not** "healed"; they stay reported. A repair may change **how** an element is found, never
  **what** is checked.

**Visual check** (`VISUAL_CHECK=true`, on by default): the first run saves the look of every page, at desktop and at
phone width, as the approved look (`baseline/<site>/visual/`). Later runs show per page what changed: elements that
are gone, moved (a block that moved together is one change) or now overlap, and how much of the picture changed (the
changed pixels in red). Carousels, ads and cookie banners are left out. A change is for you to judge, never a bug by
itself, and the old look stays the approved one until you press **Approve the new look** in the app (or run
`main.py --approve-visual <run>`).
**Per browser** (`VISUAL_BROWSERS=firefox,webkit`): each page is also opened in that engine (as a visitor; pages behind
the login are left out and said) and compared with **that engine's own** approved look (`/ [firefox]`), approved on its
own like any other. A page an engine could not open is reported, never counted as the same. WebKit is Playwright's
build, not Safari. **Masked areas** (`VISUAL_MASK="#clock, .user-avatar"`): the areas you choose (a clock, a live
counter, a user's picture) are left out of the comparison - their pixels and the elements inside them. The run's
screenshots are not painted over.

**Your own tests in plain English:** write them in the chat's start card (📝, one per line) or with `--my-test`. They
are kept for that website (`baseline/<site>/my_tests.json`, kept by *Fresh start* too) and every test of it includes
them: the AI turns each one into steps from what it found, then it is scripted and run like the rest. A test the
website can't do, or a run without an AI, shows as *Not automated* with the reason.

**Review before the scripts** (the tick "Let me review the test cases", or `REVIEW=on`): untick test cases you don't
want in this run, answer the questions, add tests of your own. The run waits up to 15 minutes, then goes on.

**Re-check after a fix:** the final report lists the bugs and open questions a test found, each with **🔁 Re-check**:
only that test runs again against the website as it is now, and the answer is *Fixed* or *Still failing*.

**Scheduled tests:** **⏰ Repeat this test** in a report runs it every hour / day / week with the same settings, while
ui.bat is open and the PC is on (a time missed while it was closed is skipped). The list is in the sidebar.

**Multi-step forms:** a later step opened directly by a new visitor (step 2 without step 1) must not be offered. If it
is, you are asked whether that is allowed, the same way as the rules between fields.

**2-step login:** with the test account's authenticator key (`TEST_TOTP_SECRET`, or the chat's login box) the tool
types the login code itself. E-mail / SMS codes still need you in the Chrome window.

**Continuous testing and team tools** (all optional, set in `.env`; see `.env.example`):
- `.github/workflows/qpilot.yml` tests the website in GitHub Actions after a push, a deployment, every day or by hand, and
  fails the job when the verdict is *Not Ready* or *Insufficient Evidence*. The report is attached to the run.
- `SLACK_WEBHOOK_URL`: one Slack message when a run finds application defects at or above `SLACK_MIN_SEVERITY`.
- `TEAMS_WEBHOOK_URL` (W12): the same message as a Microsoft Teams card. E-mail (W12): `SMTP_HOST` + `SMTP_FROM` +
  `NOTIFY_EMAIL_TO` send it through your own SMTP server - only with TLS (STARTTLS, or SMTPS on 465), except to a
  server on this PC; `SMTP_PASSWORD` is never logged. Each has its own minimum severity. Tested here against local
  mock servers only - not against real Teams or a real mail provider.
- **PDF report (W12):** the Studio's "Report as PDF" (or `REPORT_PDF=true` for every run) prints `report.html` to
  `report.pdf` with Chromium; only the run's own files are read while printing.
- **GitLab CI and Jenkins (W12):** `ci/gitlab-ci.yml` and `ci/Jenkinsfile` are templates like the GitHub workflow:
  the secrets come from masked CI variables / Jenkins credentials, the job fails on *Not Ready*, and the report is
  kept as an artifact. They are checked for syntax and content here; not run on a real GitLab or Jenkins server.
- `JIRA_URL` + `JIRA_EMAIL` + `JIRA_API_TOKEN` + `JIRA_PROJECT`: one Jira Bug **proposal** per application defect
  (steps, expected / actual, failed check, screenshot path and SHA-256). **A run never writes to Jira** (since
  5 December 2026): each proposal waits in the Studio's Jira > Write-back queue for a named reviewer, and is sent only
  with `QPILOT_JIRA_WRITEBACK=1`, write-back switched on for a Jira connection, and a separate write token. The same
  problem is never proposed twice. Test-script problems and inconclusive results are never proposed.
- Visual baselines: a changed look becomes the approved look only when a named person approves it with a reason
  (Studio button or `main.py --approve-visual RUN --approver NAME --reason TEXT`). Who, when, why, the previous and
  proposed pictures and the difference are recorded; the previous pictures are kept. `VISUAL_AUTO_APPROVE` is ignored.
- Jira stories and Confluence pages as requirements (in progress): read-only connectors read stories from Jira
  Cloud and requirement pages from Confluence Cloud (sections, tables, lists, linked pages) into a local, versioned
  store, and link each story to the pages that specify it. They use their own read token, `JIRA_READ_API_TOKEN` (and
  `CONFLUENCE_API_TOKEN`), never the defect-creation `JIRA_API_TOKEN`, and never write to Atlassian. A read-only command
  line tests a connection, lists work-item types and imports: `python -m backend.atlassian --help`.
  In the Studio, **Jira** (`/requirements`) is one guided test: connect, import, select, analyse, review, generate
  test cases, run them on the target website (detected or asked for) with a live view, and read the report; **New
  Test** starts the next one and keeps earlier reports. It shows criteria, analysis and the review center. An analysis step then copies each acceptance criterion with its source,
  version and quote; finds ambiguous, incomplete, duplicate and conflicting criteria; and proposes positive,
  negative, boundary and security test ideas, each marked explicit (quoted) or inferred and approved by a person in
  the approval queue. AI ideas are used only when the privacy settings allow it. Accepted ideas become stored test
  cases (Test Case Builder) that the **Execution Center** runs as a normal Qpilot website run - requirement-based,
  hybrid or autonomous - with results per test case, evidence and a traceability matrix (story → criterion → test
  case → run → result). Tested against a mock Atlassian site; one real run with a real AI is recorded. Setup, test
  instructions and status are in `docs/REQUIREMENTS_INTELLIGENCE.md`.
- `WEBHOOK_TOKEN`: a deploy script on this PC starts a run in the open UI with `POST http://127.0.0.1:8000/api/hooks/run`
  (header `X-QA-Token`, body `{"url": "https://..."}`).
- `QPILOT_DASHBOARD_TOKEN` (optional): when set, `/api/approvals` requires `Authorization: Bearer <token>`.
- `QPILOT_DASHBOARD_AUTH` (optional): `none` | `bearer` | `webhook` | `principal` | `oidc`. Webhook also accepts
  `X-QA-Token` / `WEBHOOK_TOKEN`; principal resolves Bearer `<principal_id>` via tenancy RBAC; `oidc` validates JWT
  iss/aud/exp. Gate I still needs live hosted SSO before it can be marked complete.
- `QPILOT_TENANT_ID` (optional): when set, finished runs are indexed into SQLite tenancy for
  `GET /api/tenancy/runs` (principal mode). Cross-tenant denials are audited. Studio SSO still required for Gate G.
- `QPILOT_OIDC_ISSUER` / `QPILOT_OIDC_CLIENT_ID` / `QPILOT_OIDC_AUDIENCE` / `QPILOT_DASHBOARD_HOST` (optional): declare
  intended SSO/hosting contracts. `POST /api/sso/validate-bearer` checks JWT iss/aud/exp (and signature when
  `PyJWT` + JWKS are available). Loopback drill: `POST /api/ops/drills/loopback-sso` — hosted IdP SSO still open.
  Configuration alone never completes Gate I — live IdP login still required.
- `REDIS_URL` (optional): when set, discovery swarm DurableQueue prefers Redis (else per-run SQLite).
- `POSTGRES_URL` / `REDIS_URL` / `OBJECT_STORE_URI` (optional): live drills via
  `POST /api/ops/drills/postgres-isolation`, `/redis-queue`, `/minio`. Evidence under `docs/ops-evidence/`.
  Gate G stays incomplete without Studio SSO/multi-tenant ACLs and independent review.
- `ADMIN_PORTAL_URL` (optional): use the AdminPortal `remote_delete` lifecycle adapter for Gate C cleanup.

## 7. AI cost
Every AI call is logged with its tokens (`runs/<run>/llm_usage.jsonl`); `cost.json` holds the final breakdown.
- **Overall cost** = the sum of all AI calls in the run (Ollama is always $0).
- **Cost per test case (end-to-end)** = its share of the test-design and script-writing calls for its page, plus any
  self-healing of its own test, plus an equal share of whole-run calls (failure analysis, fix advice).
- Prices are estimates from public list prices, per 1M tokens. Set your own with `LLM_PRICE_INPUT_PER_M` /
  `LLM_PRICE_OUTPUT_PER_M`.
- Example: on Nov 2, 2026 a run on a small public shop with OpenAI `gpt-4o-mini` cost $0.0062 (9 AI calls).
- **Limits:** `LLM_BUDGET_USD` per run, and `QPILOT_AI_CREDENTIAL_BUDGET_USD` for one key's total across all runs
  of this installation. Both are enforced before each call, across parallel runs. A call whose worker crashed stays
  charged at its upper estimate. The ledger is `RUNS_DIR/.ai_coordination.sqlite`: a different `RUNS_DIR` starts a new
  ledger from $0. These are Qpilot's estimates, never your provider's bill: check the provider's usage page too.
- **Per-run caps (W11):** `LLM_MAX_TOKENS_RUN` (tokens used or reserved - it also caps a model whose price is
  unknown) and `LLM_MAX_RETRIES_RUN` (busy / timed-out retries in all). Both are enforced in the same shared ledger,
  so parallel workers cannot together pass them; when a cap is reached the run continues with its built-in rules.
- **Before the run** the Studio's limits preview shows the likely AI use as a **range** (calls, tokens, cost): from
  this installation's last runs with AI use (3 or more), otherwise from stated assumptions. The budget and token cap
  clip the high end. It is an estimate, not a quote. **During the run** the AI cost box shows what is left of each cap
  and warns at 80 %. `cost.json` keeps measured (provider-reported) and estimated usage apart.

## 8. Safety rules
- Only test sites you own or may test (confirmed before every test). Only the website's own host is opened
  (+ `ALLOWED_HOSTS`); private networks and cloud metadata addresses are blocked; logout / delete / pay links and
  buttons are never used; no account is created unless you allow it.
- AI-written code is checked before it runs (import allow-list) **and** runs in a sandbox: own process, no API keys,
  no programs / network / file writes outside the run, Windows memory + process limits, per-test time limit.
  This is not a container.
- Passwords and keys are never shown: they are removed from logs, results, traces and AI requests.
- The web UI only answers on this PC (127.0.0.1 / localhost), and every change needs a header that other websites
  can't send, so another website can't start, stop or delete tests.
- Testing GitHub code (or a project folder) runs that code on your PC, **without a sandbox**: the project's own
  install and start commands (`npm install`, `START_CMD`, its package scripts) run in a shell with your user's rights
  (only Qpilot's API keys and the test password are removed from their environment),
  your files and your network. Only use repositories you trust, ideally in a throw-away VM or user account. The
  repository address itself is checked (no shell syntax reaches `git clone`); a container sandbox is not built yet.
- Test orders: only with a payment sandbox you control (its official test cards; any other card-like number is
  refused). A test may cancel or return only the order it placed itself. `TEST_DUPLICATE_SUBMIT=1` re-sends an order
  form on purpose: use it on your own test shop only.
- Big public sites (Amazon, etc.) block bots. Use your own, staging or practice sites.

## 9. Deploy to another PC
Each tester runs their own copy: `git clone` it (or unzip it) on their PC and double-click `ui.bat`. To update later:
`git pull`, then `ui.bat` installs any new packages by itself. See **[DEPLOYMENT.md](DEPLOYMENT.md)** for the
details, what never to copy, checking that it works, and why a shared server is not supported yet.

## 10. For developers

### Project structure
```
qpilot/
├── backend/              the Python engine: agents, AI wrapper, web server        → backend/README.md
├── frontend/             the web page of the UI (plain HTML / CSS / JS, no build)  → frontend/README.md
├── tests/                tests of the tester + practice websites with planted bugs → tests/README.md
├── main.py               command-line entry point: runs the whole pipeline (used by run.bat and the web UI)
├── setup/install.bat     the installer: Python 3.13, .venv, the packages, Chromium, .env - only what is missing
│                         (double-click it, or ui.bat / run.bat call it before every start)
├── ui.bat                double-click: start the web UI
├── run.bat               double-click = ui.bat;  run.bat <url> = test a site in this window
├── requirements.txt      the app's packages (pinned)
├── constraints.txt       every package's tested version, also the ones the app's packages need
├── requirements-dev.txt  + the code checker and test-only packages
├── pyproject.toml        project info + code checker (ruff) settings
├── pytest.ini            plain `pytest` runs only tests/
├── .env.example          settings template (copy to .env)
├── DEPLOYMENT.md         installing on another PC and updating
├── CONTRIBUTING.md       setting up the code, checking a change, coding rules, commits and Pull Requests
├── SECURITY.md           reporting a security problem, what the tool protects
├── .github/workflows/    ci.yml: Ruff and quick tests for main, final and pull requests
│                         qpilot.yml: test YOUR website in GitHub Actions after a push / deployment (optional)
├── .gitignore            keeps secrets, runs and caches out of git
├── .gitattributes        line endings (the .bat files keep CRLF)
├── .editorconfig         indent, line length and line endings for your editor
│
│   created while you use it (local data, ignored by git, never shared):
├── .env                  your settings and keys
├── runs/                 the output of every run
├── baseline/             the last run per site (change detection) + the approved look (visual/) + jira.json
│                         + your own tests (my_tests.json)
├── schedules.json        scheduled tests (⏰ Repeat this test)
├── accounts/             platform-protected test accounts the tester created (only if you allowed it)
├── logs/                 audit.jsonl: who started / stopped / deleted which test
└── workspace/            GitHub repos downloaded for testing
```

### Working on the code
**[CONTRIBUTING.md](CONTRIBUTING.md)** has everything for developers: setting up, the code checker and the tests to
run before a change is handed in, the coding rules, commits and Pull Requests, keeping secrets out of git, and the
known limits of the code base. In short:
```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt               # once: + ruff, vulture, httpx
.venv\Scripts\python.exe -m ruff check .                                      # must say "All checks passed!"
.venv\Scripts\python.exe -m pytest -q -n 3 --dist loadfile -m "not slow"      # quick regression suite, a few minutes
```
GitHub Actions runs the same checks on every push and Pull Request (`.github/workflows/ci.yml`).

## 11. Troubleshooting
| Problem | What to do |
|---|---|
| `Python 3.13 was not found` / `Could not create .venv` | Install Python 3.13 from python.org (classic installer: tick *Add python.exe to PATH*), then double-click `ui.bat` again. Python 3.15 alone is not enough yet |
| Studio reports that its port is occupied | Close the process using that port or set `UI_PORT` explicitly |
| "A test is running in the UI that is already open" | Wait for that test to finish (or stop it), close the old window, start `ui.bat` again |
| The AI step is slow or times out | Ollama without a graphics card is slow: choose a cloud AI or No AI, or raise `LLM_TIMEOUT` |
| "AI budget ... is used up" | The run spent `LLM_BUDGET_USD`; the rest of the run uses the built-in rules |
| Pages show your antivirus's block page | Security software on the PC blocked the site; the tester never works around it. Ask your IT team, or test from where the site is allowed |
| A big public site answers 403 / CAPTCHA | It blocks bots; test your own, staging or practice sites |
| A run paused for hours | The PC went to sleep; keep it plugged in and awake during long runs |
| `PermissionError` when deleting a test | A file of it (e.g. the Excel file) is open in another program; close it |

## 12. More documents
- [STATUS.md](STATUS.md): what is implemented vs verified (single status page)
- [LOCAL_ACCEPTANCE_TESTING.md](LOCAL_ACCEPTANCE_TESTING.md): step-by-step live acceptance on a MacBook (Jira, web, Android, hybrid, iOS, API, payment sandbox, SSO / MFA)
- [docs/IOS_SETUP.md](docs/IOS_SETUP.md): what an iOS run needs
- [ARCHITECTURE.md](ARCHITECTURE.md): directory rules, file-size limits, assistant guardrails
- [DEPLOYMENT.md](DEPLOYMENT.md): install on another PC, update, what never to copy
- [CONTRIBUTING.md](CONTRIBUTING.md): branching, Conventional Commits, PR checklist
- [SECURITY.md](SECURITY.md): reporting a security problem, and what the tool protects
- [backend/README.md](backend/README.md): the pipeline and every backend module
- [frontend/README.md](frontend/README.md): the web page and the API it uses
- [tests/README.md](tests/README.md): the tests, the practice websites and the accuracy benchmark

### Acceptance and verification records

- [Release gates](FINAL_ACCEPTANCE_GATES.md) define the evidence required to close each gate. The [local acceptance guide](LOCAL_ACCEPTANCE_TESTING.md) provides the procedure for testing a configured installation.
- The [phase index](docs/QPILOT_X_PHASE7_RELEASE_STATUS.md) records earlier engineering milestones. [Project status](STATUS.md) gives the current verification summary.
- The [OrangeHRM acceptance report](acceptance/orangehrm/qpilot-orangehrm-acceptance.html) records a separate website run. The [Jira workspace gallery](docs/workspace-redesign/index.html) shows the before-and-after desktop and mobile screens used for UI review.

### Optional components and runtime data

`mcp_entry.py` starts the optional MCP integration. Install its SDK dependencies from `requirements-mcp.txt`. The main Studio serves plain HTML, CSS and JavaScript. The separate React dashboard has its own npm lockfile and distributable bundle. SQL migrations live in `migrations/`. Git ignores local credentials, generated tests and run data. Selected historical verification artifacts are tracked deliberately.

The repository currently contains no standalone project license file. Confirm redistribution terms with the owner before distributing a copy.

## Native Android testing

Native form recognition, grouped country/radio selection, submission outcome checks and session-loss handling are
described below. Short-lived Android validation
toasts are retained for assertions, and list screens reached by a successful form continue into safe item/control
exploration. The engine remains Python/Appium.

Appium + UiAutomator2 testing is available alongside the existing Playwright website workflow.
In Standard testing, selecting a closed emulator after confirming permission starts its boot while you finish setup.
**Start Android test** waits for Appium and the selected device before uploading the APK or creating a test run. The
setup panel shows the current preparation step and elapsed time. Selecting Android or refreshing device status only
checks the environment. Missing SDK, Java, Appium or UiAutomator2 installations still need setup; a USB phone must be
connected and authorized. An already running Appium server or emulator is reused.
Form screens are kept distinct from pages sharing the same native scroll-view shell. In authorized test-build mode,
Signup validation runs before registration, and empty checks clear password fields privately. Full-coverage mode,
durable actions, safe continuation, and approved flows stay inside the Android engine. Current results and remaining
limits are in [STATUS](STATUS.md). The controlled fixture is [tests/android_demo/README.md](tests/android_demo/README.md).
Real device tests are opt-in.

In test-build mode a run also does what a tester adds after the screens work: your own tests first (up to 10
lines), a control repeated on every list item checked once, the app opened with Wi-Fi and data off, sent to the
background and back, its deep links opened, and the start screen checked in dark mode, at a 130% font and in German
(every phone setting is put back). On an emulator, camera, scanner, fingerprint and similar features are reported as
"not testable here". Cold start time and memory are measured. When the app asks for a one-time code (SMS / e-mail),
the run pauses and Studio shows a box to type it; the code is never saved. Set `fresh_start` to clear the app's
data before a run. Payment, admin and seller tools are never pressed. Some of these checks are unit-tested but not
yet proven on a device: see CHANGELOG.


## Local MCP integration

Optional AI-client access to the existing Playwright/Appium services: install with **setup/install-mcp.bat**, start **ui.bat**, then configure your MCP client using **mcp-config.local.json**. Connection alone never starts a test.

The MCP panel shares Standard testing's account, AI, exploration and approved-flow controls. **Prepare assistant
request** validates settings and keeps private inputs in Studio memory; the assistant receives an expiring reference
and starts that exact configuration with `start_prepared_test`. Prepared Android starts also prepare installed local
Appium and the selected emulator. Restart Studio and reconnect the MCP client after updating.


## Choose your workflow and privacy

Select **Playwright or Appium**, then **Standard testing** or **AI-assisted testing**. Privacy & connections defaults to local AI processing; cloud providers and MCP data access require approval.

**AI-assisted testing** (option 02): enter the website, write what to test (one test per line), press **Run it here
with Qpilot AI**, choose the AI model and account, and press it again. Your lines become the run's own tests: the
pages they name are explored first, the AI writes a plan with assertions, and the report answers each line under
**Your request**. A line the AI cannot automate is reported as not automated, never as a pass. A cloud AI needs its
API key in `.env` (for example `OPENAI_API_KEY=`); a key typed in the UI is used for that one run only. Connecting an
external assistant (Cursor / Claude through MCP) is optional; see Local MCP integration.

The local project folder is `Qpilot`. After moving or renaming a checkout, regenerate the MCP configuration with
`setup/mcp_config.py` or Studio's **Copy server configuration**, update the client and reconnect it. MCP connects
that local Python checkout to the running Studio at `http://127.0.0.1:8000`; the run's AI provider is selected separately.


## Clear website setup and crawl verification

After entering a URL, choose **Account, AI engine, Exploration, and More checks**. Whole-site exploration is the default; account creation, AI fallback and limited scope are explicit choices.
