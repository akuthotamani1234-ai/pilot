# Grid composer — the final stage to real verdicts on card-grid shops

## Where we are
Three layers are in and tested on the Doomsday branch:
- `GRID_SAMPLE` + `valid_grid_sample` (`backend/web_objectives.py`) — live-validated on
  automationexercise.com/products (34 cards → 34 clean `[name, price]` rows, 34 unique keys).
- `snapshot_collection` grid fallback (`backend/qa_web.py` `_snapshot_grid`).
- Proven chain (`tests/test_grid_chain.py`): `GRID_SAMPLE → snapshot_witness → collection_relation`
  gives discriminating verdicts (subset/contains/restored true only correctly; foreign rows fail).

What is missing: nothing in `autonomous_plan` yet *emits* a grid workflow, so a live `/products`
run still recognises no collection and verifies 0 features. This doc specifies that last stage.

## Why it is a dedicated pass, not a quick edit
The table composer (`backend/web_workflows.py:compose_table`) and binders
(`backend/web_operations.py:local_bindings`) are table-DOM specific:
- cell selectors are literal (`table > tbody > tr:visible > td:nth-child(n)`),
- the search→contains proof relies on **pagination** to fetch an off-page value, which
  automationexercise `/products` does not have,
- every emitted flow must pass the review → schedule → execute pipeline to yield a verdict.

So the grid path must be **additive and self-contained** (a new module), never a change to the
table path, and it must be validated by a **real Studio run**, not only unit tests — the emitted
steps depend on how `capture_text` / `assert_same` / `contains` behave on grid DOM, which must be
observed, not assumed.

## Design (additive, safe)

### 1. Grid controls recognizer — `GRID_CONTROLS` (new, separate from GRID_SAMPLE)
A read-only browser probe returning, when present and safe:
- `search`: `{ input: <css>, submit: <css> }` — a text input + submit button whose identity is
  not `protected()` (no account/password/etc.).
- `categories`: up to N category/filter links `{ label, href }` that stay on the same site.
Keep it separate so the live-validated `GRID_SAMPLE` is untouched.

### 2. Grid operations — `backend/web_grid_workflows.py: grid_operations(sample, controls)`
Bind only safe, read-only operations (mirror `_bind_local_result_operations`'s `protected()` gate):
- `grid_search` (`entry → searched`): `capture_text` a known product name from an entry row, then
  `fill` the search input with `reference` = that capture, then `tap` submit.
- `grid_category` (`entry → categorised`): `tap` a category link (navigation only).
No create/cart/checkout/account operations — those stay blocked.

### 3. Composer — `compose_grid(sample, controls, model)`
Emit, with the same `step()`/`propose()` shape as `compose_table` (locator value `"grid"` so the
runtime uses `_snapshot_grid`):

**A. Search finds the known item** (sound invariant, no pagination needed):
```
snapshot_collection grid value=entry
capture_text  <entry name cell>  value=known
grid_search.fill(reference=known) ; grid_search.submit
snapshot_collection grid value=searched
assert_relation grid relation=contains operands=[searched, known_singleton]
```
where `known_singleton` is a one-row snapshot of the captured item. **Verify in a run** how the
table path represents the single captured row for `contains`; reuse that exact mechanism. If a
clean single-row snapshot is not available, fall back to `assert_same <searched name cell> = known`
plus a non-empty assertion.

**B. Category is a subset** (only if the category result is genuinely drawn from the entry set;
confirm in a run — if categories surface items not on the entry page, drop this invariant):
```
snapshot_collection grid value=entry
grid_category.tap
snapshot_collection grid value=categorised
assert_relation grid relation=subset operands=[entry, categorised]
```

Register each proposal in `model["workflow_candidates"]` exactly as `compose_table` does, so
coverage/reporting pick them up unchanged.

### 4. Hook into `autonomous_plan` (one additive block, ~lines 1387–1415)
After the `observed_tables` loop, add a parallel loop that runs **only when `observed_tables`
produced no collection** (so table sites are unaffected):
```
if not model.data.get("table_bindings"):
    controls = page.evaluate(GRID_CONTROLS)
    sample = page.evaluate(GRID_SAMPLE, None)
    if valid_grid_sample(sample):
        ops = grid_operations(sample, controls)
        flows.extend(compose_grid(sample, controls, ops, model.data))
```
Guard with the same review/approval gating the table path uses.

## Acceptance (what "done" means)
1. A live Studio run on automationexercise.com/products emits ≥1 grid workflow.
2. That workflow runs through execute and reports **Verified** when search works, and **Failed**
   when pointed at a deliberately broken search (prove both — a check that cannot fail proves
   nothing).
3. The existing 62 core web/contract tests and the table path are unchanged.
4. No create/cart/account/checkout operation is ever emitted without authorization.

## Risks
- `capture_text`/`assert_same`/`contains` grid-DOM semantics are assumed above; confirm by run.
- Category-subset invariant may be unsound on some shops; keep search→contains as the primary.
- Keep all grid code in `web_grid_workflows.py` + the one guarded hook, so the table path cannot
  regress.
