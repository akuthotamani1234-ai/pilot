# Studio v2 functional grounding

Candidate `b26e5e75af2faeaea28e3a9c3220584891470b38` on `design/qpilot-studio-v2`, based on `0bf08ee`. The two known failures now have live Studio diagnostics. The fresh independent holdout failed at **0/5 (0%)** against the unchanged **90%** threshold. Phase 1 remains open.

## Archived replay and correction

- **Automation Exercise, TC-F4AB2A9A.** Replaying the archived Python script against its saved application map reproduced the grounding rejection. The selected anchor says “View Product.” “Blue Top” belongs to the surrounding product card. Discovery now uses the established card structure, a visible entity name and the record’s same-origin detail path. The approved search flow rechecks the control and requires an exact successful GET plus a fresh record observation. If the container changes, it makes one bounded structural re-observation per assertion poll using the same identity and expectation. It never resubmits the search to recover an assertion.
- **CommitQuality.** The archived sampler saw ten rows and zero declared control bindings. The controls and table shared a unique local container, but the old planner required an explicit ARIA link or form. The composer now binds a single filter field to its uniquely named column and validates Apply, Reset and Show More as separate typed operations. Runtime assertions check the observed column, retention of known matching records, exclusion of nonmatching rows, reset restoration and expansion. The browser blocks network requests for these local workflows and captures row hashes rather than raw cells.

The validator binds filter evidence to the approved query, column and initial snapshot. Catalog retrieval evidence is tied to the reviewed record path and exact GET response. The generic reset prohibition stays in place. A reset can be dispatched only from the reviewed local workflow after its preconditions are revalidated. The candidate ledger records unresolved controls and rejected bindings. The generic ledger still marks reset as protected even when the dedicated workflow executes it.

## Chromium Studio diagnostics

| Outcome | Independent expectation and actual evidence | Result |
| --- | --- | --- |
| Automation Exercise search | The captured Blue Top record at `/product_details/1` should remain identifiable after the search. The field was initially empty and accepted the public name. `/products?search=Blue%20Top` returned HTTP 200 GET, and the results contained Blue Top at the approved record path. | 5 assertions passed |
| Automation Exercise details | The detail URL, name and price agreed with the selected listing card. Both prices were 500. | 4 assertions passed |
| Automation Exercise required field | The declared review-name constraint accepted `A` and rejected an empty value. No form submission. | 6 control assertions passed |
| CommitQuality filter and reset | The name predicate retained all four matching input rows. All five displayed result rows matched. Reset returned an empty filter and restored the same ten original records. | 3 assertions passed |
| CommitQuality Show More | The expanded view should retain all original records and add a distinct record. The view grew from ten to eleven with no loss or duplicate row. | 1 assertion passed |

The shipped adjudicator granted four business-verification credits. The required-field case earned control-level credit. The search case proves retrieval of the known item. Broader search exclusions require declared semantics. The table cases cover the visible collection. They do not establish dataset completeness, unknown-query results, or reset ordering. Existing guarded pagination still requires an independently bound page transition. An ambiguous Next button stays unresolved.

The recorded diagnostics ran in 9.4 s and 8.3 s, excluding Studio preview. Together with the holdout, their three recorded Ollama preflights used 36 input and 9 output tokens. An earlier search diagnostic preflight used another 12 input and 3 output tokens. An intermediate failed preview did not return provider counters. The recorded diagnostics and holdout used zero semantic-planning or execution model calls and $0.00 in local inference charges. Studio had Qwen selected, then used deterministic contract generation and execution. [Assertion receipts and artifact hashes](evidence/studio-v2-functional-grounding/studio-diagnostics.json).

`../management/.venv/bin/python -m pytest -q tests/test_table_outcomes.py tests/test_workflow_values.py tests/test_web_objectives.py tests/test_approved_web.py` passed **52 tests**. It includes the wrong-link and unlinked-collection regressions plus negative receipt tests.

## Fresh independent holdout

[QA Store](https://qa.randomly.online/products) is a public storefront [published for browser automation practice](https://qa.randomly.online/about). Its domain was absent from the tracked engineering, implementation and test history checked before evaluation. An authorized tools-disabled Claude Pro reviewer received public catalog and product-detail observations only. Its [five-objective inventory](evidence/studio-v2-functional-grounding/holdout-inventory.sealed.json) was sealed before Studio ran. Studio received the URL and anonymous storefront scope. Scope excluded accounts, cart, purchases and shared changes, with one browser worker and a two-page discovery budget.

| Independent critical outcome | Verdict |
| --- | --- |
| Catalog count, core data and distinct records | Untested |
| Discount arithmetic | Untested |
| Listing-to-detail consistency | Untested |
| Product option selection and state | Untested |
| Search relevance, empty results and restoration | Untested |

Studio observed one page, two states, one transition and 281 accounted candidates. It produced zero executable contracts and zero assertions. The isolated follow-up DOM observation found 1,000 distinct product links with script handlers, zero eligible typed record bindings, and a search field with no ID, name or matching submit control. The browser could observe these features. The planner had no authorized typed edge for them. It recorded `no_eligible_frontier` without invoking Ollama for reasoning. No application defect was confirmed. The reviewer made one call using 5,061 input tokens including cache accounting and 1,484 output tokens. The CLI estimated $0.03255 under the authorized subscription. [Holdout verdict and eligibility evidence](evidence/studio-v2-functional-grounding/holdout-result.json).

The archived CommitQuality Gate B failure remains **0/4**. Its later diagnostics do not revise that independent run. The frozen candidate did not change during acceptance.
