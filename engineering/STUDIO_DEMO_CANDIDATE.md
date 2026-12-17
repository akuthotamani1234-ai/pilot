# Qpilot macOS Studio demonstration candidate

The tested source commit is `25a7f098ff481a2a087506ca61c455512681c220` on `integration/qpilot-consolidated`. This is a bounded demonstration candidate for the public, read-only web flows below. Gate B remains failed at **0/3** on the original sealed LetCode evaluation, against the unchanged **90%** bar.

## Start Studio

From the repository root on a Mac with Python 3.13 installed:

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
RUNS_DIR=runs/demo-local LLM_PROVIDER=none python -m uvicorn backend.server:app --host 127.0.0.1 --port 8898
```

Open `http://127.0.0.1:8898/` in Chromium. Use the normal Web testing workflow and enter an authorized URL. Select **Rules only**, use public access, and confirm testing permission. Under Advanced settings enable **Discover functional checks from the public URL**. Choose **Only the URL section** and a limit of two pages. Turn off Watch mode for the configuration used in validation. Start to preview the cases. Review the actions and expectations, then select **Approve and run scenarios**. Ctrl+C in the terminal stops the local server. Public sites can change or be unavailable.

## Chromium execution on the Mac

The UI driver entered the URLs, configured each run and used the ordinary Studio approvals. It polled the Studio status endpoint for completion. No model was used.

| Target | Results | Demonstrated behavior |
|---|---|---|
| `https://practice-automation.com/tables/` | 9 cases, 31 assertions passed | Off-page search, reported-view reconciliation to 25 rows, numeric sorting, combined paging/search, filter and restoration. One separately observed table remained unresolved. |
| `https://www.scrapethissite.com/pages/forms/` | 6 cases, 21 assertions passed | Search membership, paging, page-size changes and signed-difference arithmetic. The batch includes two control-level cases. |
| `https://webscraper.io/test-sites/e-commerce/static/computers/tablets` | 3 cases, 15 assertions passed | Page transition, listing-to-detail name and price, and canonical record identity bound to the successful guarded GET. |

The Studio fixed-path LetCode preview returned HTTP 200, reported skipped table observations and produced no executable checks. This preview was captured on `62b2be7` before the follow-up search-ID compatibility correction. A focused regression on the final commit covers unavailable, malformed and detached observations alongside an independent valid sample. The original holdout score was preserved.

## Limitations

The Toolshop Studio run approved 11 proposals and stopped before any assertions at the existing 64 KB contract size check. Its result is Insufficient Evidence. Earlier Toolshop facet-and-sort results in `runs/review-fixes/facet3/` came from the focused execution harness. Android, private cart operations and other environments were outside the Studio demo rerun. Reported-view reconciliation validates the displayed dataset within the witnessed view. Source-system correctness and universal autonomous coverage remain unestablished. There is no production readiness claim.

## Evidence and recovery

Studio preview and status JSON, screenshots, approved manifests, result JSON, and reports are indexed in the companion evidence archive. Original Gate B score, planning trace and sealed inventory are included. Credentials, private run configuration, installed dependencies and browser binaries are excluded.

Restore the repository history with `git clone -b integration/qpilot-consolidated /path/to/qpilot-studio-demo.bundle restored-qpilot`. Check out the local `qpilot-studio-demo` tag for the candidate package and use the startup steps above. Verify the bundle and companion archive with the supplied SHA-256 checksums.
