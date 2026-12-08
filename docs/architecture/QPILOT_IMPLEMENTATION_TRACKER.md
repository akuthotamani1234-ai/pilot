# Qpilot intelligence roadmap: implementation tracker

The single place that says, per phase and roadmap item, what is implemented, how it was verified, where the evidence
is, which commit carries it, and what is still open. The plan and the definitions are in
[QPILOT_INTELLIGENCE_AUDIT.md](QPILOT_INTELLIGENCE_AUDIT.md) (Parts F, H and I); this file does not repeat them.

Status words:
- **Verified**: implemented and verified here, in the Linux cloud checkout, deterministic mode, no paid AI.
- **Environment pending**: implemented; the remaining check needs hardware or access this checkout does not have.
- **Partial**: some of the acceptance criteria are met; the rest is named.
- **Blocked**: cannot proceed without an owner decision, credentials, hardware or approval.
- **Deferred**: intentionally left for a later phase.
- **Not implemented**: not started.

Branch `dev/demoblaze-rca`. The protected branch `final` stays at `1912223`; nothing is merged or deployed.

## Phases

| Phase | Items | Status | Commit |
|---|---|---|---|
| 1. Accuracy and reporting foundation | R0-a, R0-b, R0-c/H7, B-fx, R0-d, R1-g, H9, S1, S2 | Verified (details: audit Part I) | `4c5d782` |
| 2. Execution reliability and state-aware discovery | R2, R2-b, R4, S3, sampling consistency | see below | this phase's commit |
| 3. Core application intelligence | R1, R1-u, R3, R5/H3, R6, R6-b to R6-d | Not implemented | |
| 4. Adaptive intelligence | R7, R8, R9, R10/H6 | Not implemented | |
| 5. Cross-platform intelligence | X1, X2, X3 | Not implemented | |
| 6. Controlled benchmarks and validation readiness | deterministic panel, recorded AI, live plan | Not implemented | |

## Phase 2: execution reliability and state-aware discovery

| Item | Status | What changed | Files | Evidence |
|---|---|---|---|---|
| R2 / KB-1 observation half | Verified | `observe.diff` records the list change in parts (`list_change`: identity, order, count, address). An address-only change (`?limit=50` on a 5-item page, `?q=`) is effect `address`, never `list`; `list_changed` is true only when the items themselves changed | `backend/observe.py` | `tests/test_r2_observation.py` (12) |
| R6 list half (oracle chosen from the observation) | Verified | The learned-case check asserts only the kind of change observed: other items (identity), another order (order), another count (count); an `address` case checks that the same page's address changed. No assertion stronger than the observation. The KB-1 assertion (`names != set(listed_before)` for every list case) is gone | `backend/agents/script_generator.py` (`_check_learned`), `backend/agents/test_design.py` | the 5 KB-1 tests below |
| KB-1 acceptance | Verified | The 5 baseline end-to-end failures pass, no test changed: `test_classic_shop.py` clean shop + planted bug, `test_accuracy.py` clean website + planted bugs, `test_order_journey.py` clean shop | | one run, 3 workers: 60 passed in 49 min 54 s (the 5 KB-1 tests + the rest of those files) |
| R2 re-read after an account action | Verified (unit); benchmark effect below | After a test-account action that did something, the page's lasting same-site links (present before and after) are read again once each - also pages whose link text never changes (a cart link without a count). Before, only links whose text changed were re-read | `backend/observe.py` (`kept_links`, `_record`) | `tests/test_r2_observation.py`; modal-shop numbers in the benchmark table |
| R2-b component capability matrix | Verified | Every report has a "Component support" box and `component_matrix.json`: each kind found with count, pages and support level (supported / partially supported / unsupported), plus what was not tested and why (inaccessible, safety-blocked, sampled out, not tried at the limit, lazy-load / pagination bounds). Virtualized lists are detected from their declared size (`aria-rowcount`, `aria-setsize`) and read "partially supported: N of M items seen". `summary.json` carries the totals | `backend/component_matrix.py`, `backend/page_inventory.py`, `backend/agents/reporter.py` | `tests/test_r2b_component_matrix.py` (5, one in a real browser on a virtualized-list fixture page) |
| R4 resource groups | Verified (unit); parallel = serial below | Each generated test's own code (AST) is read: actions classified `test_account` put it in the account-state group, allowed writes in `writes`, read-only tests stay parallel; marks already set are kept. The AI's journeys (`test_flows_ai.py`), which had no group (audit P0-1), are covered. The plan is written to `generated_tests/resource_groups.json` | `backend/resource_groups.py`, `backend/agents/script_generator.py` (`save`) | `tests/test_r4_resource_groups.py` (5) |
| R4 parallel = serial | Verified (demo fixture, 10 rounds) | `tests/parallel_equivalence.py`: one generated suite (206 tests) executed once serially and 10 times in parallel (4 workers, `--dist loadgroup`); the site is restarted with its starting data and the test account signs in again before the serial run and before every round. **0 verdict differences in 10 rounds**; serial 336 s, parallel 85-88 s per round (about 3.9x). Round 1 checked on its own: 206/206 ids on both sides, none missing or duplicated, all 13 account-state-group tests ran on one worker. Completed rounds are resumable (conditions fingerprint + per-round end marker) | `tests/parallel_equivalence.py` | `tests/benchmarks/phase2_parallel_equivalence.json`; `tests/test_parallel_equivalence_resume.py` (3). Two harness defects were found and fixed on the way (not engine defects): rounds reused one long-lived site, so data from earlier rounds (a cart line at its maximum quantity, a full wishlist) showed up as 28 false differences; then a stale saved login from the previous site made a round run signed out. Measured on the demo fixture only |
| S3 no-follow opens | Verified on Linux; Windows environment pending | `safety.open_no_follow`: O_NOFOLLOW (POSIX), and on every system after the open the handle must still be the plain file the path names with no link or junction on the way; truncation only after those checks. Used by the finalization write / append / copy / read helpers and by the generated tests' result, event, shared-value, coverage, created-record, browser-info and live-frame writes | `backend/safety.py`, `backend/finalization.py`, `backend/templates/conftest.py` | `tests/test_s3_no_follow_open.py` (race: a link swapped in between the check and the open is refused on write, append, copy and read; the target is untouched) + 88 link / template tests |
| Sampling consistency | Verified | The command line now starts from the profile default (3 items per listing), like the Studio, Jira and MCP; it was 0 (every item). `--sample N` overrides; an explicit `SWARM_SAMPLE` always wins | `backend/config.py`, `main.py` | `tests/test_phase2_sampling_consistency.py` (3) |

**Default change (documented).** `python main.py <url>` without `SWARM_SAMPLE` opened every listed item; it now opens
3 per listing, as every other entry point does. To keep the old behaviour: `--sample 0` or `SWARM_SAMPLE=0`. An
installation whose `.env` sets `SWARM_SAMPLE` keeps its value.

### Phase 2 benchmark (deterministic, hermetic, all sites, against the Phase 1 baselines)

One serial, hermetic run of every site, clean and with its planted bugs (`--site all --ai deterministic`, about
55 min, no AI). The gate check (`--gate tests/benchmarks/baselines.json`) reports **"gates held for admin, big,
classic, crm, demo, modal, travel"**: no gate is worse than its Phase 1 baseline. Evidence:
`tests/benchmarks/phase2_seven_site.json` (raw kept runs are not committed). Phase 2 value (Phase 1 baseline):

| Site | page recall | feature recall | state recall | workflow completion | false defects | planted-bug recall | false passes | assertion correctness | script invalid | scenario contradictions |
|---|---|---|---|---|---|---|---|---|---|---|
| demo | 1.0 (1.0) | 1.0 (1.0) | 0.667 (0.667) | 1.0 (1.0) | **0 (1)** | 1.0 (1.0) | 0 (0) | 1.0 (1.0) | 0.0 (0.0) | 0.0 (0.013) |
| classic | 1.0 (1.0) | 0.95 (0.95) | 1.0 (1.0) | 1.0 (1.0) | **0 (1)** | 1.0 (1.0) | 0 (0) | 1.0 (1.0) | 0.0 (0.0) | 0.0 (0.01) |
| big | 1.0 (1.0) | 0.75 (0.75) | 0.5 (0.5) | 1.0 (1.0) | 9 (9) | 1.0 (1.0) | 0 (0) | 1.0 (1.0) | 0.12 (0.12) | 0.18 (0.18) |
| modal | 1.0 (1.0) | 0.917 (0.917) | 1.0 (1.0) | 0.333 (0.333) | 2 (2) | 0.0 (0.0) | 3 (3) | 0.0 (0.0) | 0.08 (0.08) | 0.08 (0.08) |
| admin | 1.0 (1.0) | 0.96 (0.96) | 1.0 (1.0) | 1.0 (1.0) | 0 (0) | 1.0 (1.0) | 0 (0) | 1.0 (1.0) | 0.0 (0.0) | 0.0 (0.0) |
| travel | 1.0 (1.0) | 1.0 (1.0) | 1.0 (1.0) | 1.0 (1.0) | 0 (0) | 1.0 (1.0) | 0 (0) | 1.0 (1.0) | 0.0 (0.0) | 0.0 (0.0) |
| crm | 1.0 (1.0) | 1.0 (1.0) | 1.0 (1.0) | 0.667 (0.667) | 4 (4) | 0.0 (0.0) | 4 (4) | 0.0 (0.0) | 0.0 (0.0) | 0.114 (0.114) |

How each removed false defect went away (checked case by case in the kept runs):
- classic: the same case `TC-ABF5A9DF` still runs. It is now "'Per page:' changes its value (Special Offers)": an
  assertion about the change that was observed. It **passed** in both the clean and the buggy run. This is a genuine fix.
- demo: the baseline case `TC-1A523F6D` ("'Search' changes the list (Shop)") is **no longer generated**. The
  search box's submit is now observed as moving to a results page (an address change), not as an in-page list change, so
  no learned list case is made for it. It did not turn from failed to passed. The search feature stays covered by
  three cases that ran and passed: `TC-C4920EA0` (finds 'Ripe'), `TC-2EF5F878` (no results for a nonsense term) and
  `TC-05B9C685` (a 500-character text). The demo false defect is removed by a correct classification, not by a
  passing replacement of the same case.

Reading: KB-1 removed the one false defect on demo and on classic. The other five sites are unchanged: Phase 2 did not
target their remaining false defects or missed bugs (big: shop search / pagination checks; modal: modal log-in and
the order modal, M1-M6 not caught; crm: C1-C6 not caught, 4 false defects). These stay assigned to Phase 3 gates.
The R2 re-read did not raise the modal shop's workflow completion (0.333 before and after). On classic, the
buggy run still shows 1 false alarm ('Per page:' changes the list), as in the baseline. Execution time is within 10% of the
baseline on every site (not a gate on this hardware).

### Phase 2 limitations
- R4: parallel = serial is measured on the demo fixture only (10 rounds, 0 differences); the other fixtures are not measured in parallel.
- R2: the re-read after an account action is unit-verified; the benchmark shows no change in the modal shop's
  state recall (1.0) or workflow completion (0.333): its effect on the order modal is not visible in the numbers.
- R2-b: virtualized lists are detected only when they declare their size (`aria-rowcount` / `aria-setsize`); a list that
  declares nothing is read as an ordinary list of the items rendered. A detection by scrolling is not implemented.
- S3: Windows (reparse-point refusal after the open) is pending on the owner's laptop (audit Part G).
- KB-2 (the banking wrong-password case) is unchanged and stays in Phase 3.
