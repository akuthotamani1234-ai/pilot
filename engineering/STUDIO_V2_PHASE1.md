# Studio v2 Phase 1 validation

The checkout started clean at `72277c1` on `design/qpilot-studio-v2`. Work stayed on that branch. Phase 1 remains open because the independent Gate B result is **FAIL, 0/4**. The threshold remains **90%**. Phases 2–6 were not started.

## Local inference and design

| Probe | Observed response | Model load | Wall time |
| --- | --- | ---: | ---: |
| `llama3.1:8b` on the 8 GiB Mac | 16 input tokens, 2 output tokens | 52.04 s | 71.78 s |
| `qwen2.5:1.5b`, installed locally | 35 input tokens, 2 output tokens | 4.88 s | 5.26 s |

The local endpoint and installed-model list were already reachable. Cold model load plus slow generation explained how the old 70-second request could expire even on a minimal prompt. The 8B model remains installed. The smaller model made local inference usable in the tested setup. Studio reused its loopback-only provider client and bounded inference preflight, recorded probe usage, and distinguished explicit rules fallback from AI runs. The tests used `LLM_PROVIDER=ollama`, `LLM_MODEL=qwen2.5:1.5b`, `OLLAMA_NUM_CTX=4096`, and one worker. Raw timing responses are in [local-inference.json](evidence/studio-v2-phase1/local-inference.json). Model load and usage fields follow the [Ollama chat API](https://docs.ollama.com/api/chat).

In the standard Studio pipeline, the old 20-journey design prompt timed out twice even after the smaller model passed the preflight. The prompt now respects the case budget, and explicitly focused runs send the supplied instructions without requesting unrelated AI journeys first. The focused Automation Exercise run returned a grounded Blue Top search design in 19.42 seconds. It then revealed that the six-case cap could drop the user’s scenario behind six smoke or blocked rows. The case-selection fix retains supplied scenarios and applies the remaining budget to supplemental cases.

Once the reviewed search reached script generation, Ollama logged dropping a 7,176-token prompt to 2,050 tokens. The first bounded retry returned model output within 29 seconds, but script validation rejected it. The compact prompt puts the exact case and required outcome first, supplies only relevant observed controls, and requires the existing Playwright fixture and exact test function name. The scoped request has a 640-token output limit and one correction. Newly generated smoke files honor the review selection. Existing script validation and browser guards still apply.

One compact-prompt run returned code in 7.45 seconds and executed only the retained test. The generated assertion called `expect(...).should(...)`. Playwright raised `AttributeError` before any business assertion passed, and Studio classified it as a **script defect**. The same archived code now fails static validation before launch. The prompt uses the documented assertion API. [Playwright Python text assertions](https://playwright.dev/python/docs/api/class-locatorassertions#locator-assertions-to-contain-text)

The next Studio run reached `/products?search=Blue%20Top` and performed one text comparison. The generated locator addressed a detail link whose observed text was `View Product`. The assertion expected `Blue Top`. Studio reported **Inconclusive**, with no business credit and no application defect. The compact observations now distinguish link selectors from record names. The grounding check rejects this assertion when earlier observations show the mismatch. The [archived script replay](evidence/studio-v2-phase1/archived-script-rejections.json) proves both rejections without another live execution. The final grounding check was validated by replay and focused regressions.

The last reviewed Studio diagnostic made five run-time model calls, with 4,548 input and 444 output tokens and $0.00 in local inference cost. Across the recorded standard Studio diagnostics, 34 run-time calls returned 36,425 input and 3,001 output tokens in the provider accounting. Four attempts timed out and returned no token counts. The direct connection probes, Studio preflight and independent reviewer usage are recorded separately.

Control-only contracts now report **Control verified** when their mandatory receipts match. They receive zero business-coverage credit. Property reporting uses the approved case’s scope and requires a supported mismatch receipt before labeling an application defect. Anonymous single-page previews preserve that navigation boundary.

## Reviewed catalog execution

Chromium opened Studio with the verified Qwen provider selected and discovered three executable Web Scraper catalog contracts. The local connectivity preflight ran, while deterministic rules generated the contracts and the execution used zero model calls. The three reviewed contracts passed all 15 mandatory assertions in 3.9 seconds of run time.

| Contract | Runtime evidence |
| --- | --- |
| Page transition | Six assertions. Active page changed from 1 to 2. A witness previously absent appeared on page 2. |
| Record identity | Five assertions. Lenovo IdeaTab opened at the approved product 10 destination. The captured name and canonical identity matched and the detail price was 69.99. |
| Listing and detail consistency | Four assertions. The selected product name and its 69.99 listing and detail prices agreed. |

All three earned business-verification credit. The application-wide report remained **Insufficient Evidence**. The run was a development diagnostic and does not count toward the independent holdout. See [recorded case and assertion receipts](evidence/studio-v2-phase1/studio-runs.json).

The [receipt audit](evidence/studio-v2-phase1/catalog-receipt-audit.json) accepted all three original cases and denied credit to all nine modified copies. It exercised missing mandatory assertions, an assertion tied to another case and an altered observed result. Only in-memory copies were changed.

## Independent Gate B

The [CommitQuality public practice application](https://commitquality.com/) was absent from the engineering history and prior holdout records checked. The [publisher offers it for automation practice](https://www.youtube.com/watch?v=orOx-zZ5lFM). Scope was one Chromium worker, the anonymous product-list page, and reversible local interactions. A tools-disabled Claude Pro reviewer received the public browser observation only. Qpilot received the URL and execution scope, and the separately [sealed inventory](evidence/studio-v2-phase1/holdout-inventory.sealed.json) remained outside generation. SHA-256 `8bfae29a6af38b284552e61bafc91e70809d41b344419f9f0f936b37ae497487`.

Frozen candidate `d6d5cb8` returned HTTP 200 from Studio preview. It observed one state, zero transitions, and 12 candidate entries, including 11 unresolved interactive entries and one blocked entry. The table sampler read ten rows and bound zero controls. The filter input and activation buttons had no authorized typed binding. The existing compiler depends on an explicitly linked local search, a validated GET search form, or recognized typed pager controls. Neither it nor the model could produce an approved case from the available bindings. The preflight took 0.092 seconds with 12 input and 3 output tokens. The planner made zero model calls. No application assertion ran and no product defect was established.

| Independent objective | Verdict |
| --- | --- |
| Initial product list and data | Untested |
| Matching-only filter results | Untested |
| Restoration after reset | Untested |
| Additional records through Show More | Untested |

The original four-objective denominator stays fixed. The later one-page scope regression covers excluding typed document paging and GET search submissions from a single-page preview. That follow-up did not rerun or revise the frozen holdout. See [holdout result and candidate trace](evidence/studio-v2-phase1/holdout-result.json).

## Validation boundaries

The live phase gate remains blocked on safe, independently testable bindings for unlabeled or unlinked application controls, including their effect on data and restoration. Credentials, devices and later integrations were left untouched. Full browser artifacts, initial failures and model logs are under `runs/phase1-resume/`.

A focused sweep passed 74 tests. Two reporting tests needed to supply the approved manifest or expect an inconclusive unbound failure. Seven targeted reruns passed after those test corrections. The final single-page scope regression and the focused generation, adjudication and sandbox checks also passed. No full regression suite was run.
