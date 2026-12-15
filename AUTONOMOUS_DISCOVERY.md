# URL-only functional discovery

In Studio, select public access on an authorized test or staging site, enable
**Discover functional checks from the public URL**, and leave objectives empty.
Review the proposed actions and properties before execution. The preview opens
the supplied page and at most one inferred same-origin detail destination.
Path exclusions and single-page budgets are refused in this mode. Discovery
does not submit forms. Execution uses the existing approved contract runtime.

The generator samples up to three declared field or panel properties and one
record comparison. Numeric checks use integral endpoints and adjacent values.
Required text checks use a single character and an empty field. Panel checks
use an explicit control relationship. Record checks compare a captured label and
numeric amount with a later page. They cannot establish currency equivalence
or business correctness of the listed amount. A missing oracle leaves a gap.

Coverage distinguishes checks from observed controls. A fully verified property
does not imply coverage of other behavior on the same control or page.
The observed inventory can change between preview and execution. The final
coverage table uses the execution inventory. Only the public check labels,
identifiers, expected comparisons and sanitized evidence should be used for review.

## Source techniques

Independent implementations informed by the following source files. No source
was vendored. Check the exact version and license before copying upstream code.

* [Stagehand frame capture](https://github.com/browserbase/stagehand/blob/main/packages/extension/understudy/a11y/snapshot/capture.ts#L376-L406)
  (MIT) informed frame-scoped observations.
* [Browser Use DOM service](https://github.com/browser-use/browser-use/blob/0.11.2/browser_use/dom/service.py#L519-L552)
  (MIT) informed shadow-root and frame metadata.
* [Crawlee request queue](https://github.com/apify/crawlee/blob/v3.13.0/packages/core/src/storages/request_queue_v2.ts#L139-L164)
  (Apache-2.0) informed bounded work and deduplication by stable keys.
* [Playwright frame retries](https://github.com/microsoft/playwright/blob/main/packages/playwright-core/src/server/frames.ts#L1138-L1205)
  (Apache-2.0) informed condition waits and locator re-resolution.
* [Hypothesis stateful rule eligibility](https://github.com/HypothesisWorks/hypothesis/blob/c88a0531d39fa4e6629efff5fc639a92fdba6a63/hypothesis/src/hypothesis/stateful.py#L1301-L1336)
  (MPL-2.0) informed precondition filtering before generating property checks.
  This is deterministic sampling without Hypothesis generation or shrinking.

MIT requires retention of copyright and permission notices for copies or
substantial portions. Apache-2.0 redistribution has license, modification and
applicable attribution/NOTICE requirements. MPL-2.0 has file-level source
obligations for distributed covered code.
