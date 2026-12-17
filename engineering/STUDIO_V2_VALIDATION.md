# Qpilot Studio v2 handoff

The redesigned source is `70d3266577a994261c793d5055368a937ecabf70` on `design/qpilot-studio-v2`. The original `qpilot-studio-demo` tag remains at `5aff098`. The demo changes concern presentation and existing evidence access. The independent Gate B result remains **FAIL (0/3)** at the original **90%** threshold.

## Start locally on macOS

From the repository root:

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
RUNS_DIR=runs/studio-v2-local LLM_PROVIDER=none python -m uvicorn backend.server:app --host 127.0.0.1 --port 8900
```

Open `http://127.0.0.1:8900/`. The sidebar links to the Studio, requirements, accuracy lab and dashboard. The header switches appearance, and the desktop rail button collapses navigation. Small viewports use the existing drawer. The dashboard build is included. Rebuild it with `npm ci` and `npm run build` from `frontend/dashboard` if editing the dashboard. The build leaves shared appearance assets at the backend’s `/static/` path.

For the public web demos, open Web testing, use **Rules only** and confirm permission. Under Advanced settings enable **Discover functional checks from the public URL**, choose **Only the URL section**, limit to two pages and turn off Watch mode. Configure, preview and review the case assertions before selecting **Approve and run scenarios**. The actual frame endpoint remains subject to the existing capture and access rules. The preview displays the last available frame or an explicit unavailable state.

## Functional rehearsals in Chromium

Executed on the Mac through the actual Studio UI. The earlier candidate and the redesigned Studio had the following bounded outcomes. No model calls were needed.

| Application | Verified candidate | Studio v2 | Verified behavior |
|---|---:|---:|---|
| Practice Automation Tables | 9 cases, 31 assertions | 9 cases, 31 assertions | Off-page search, numeric order, terminal reported-view reconciliation, and filter restoration. One ambiguous table binding remained unresolved. |
| Hockey Teams | 6 cases, 21 assertions | 6 cases, 21 assertions | Retrieval membership, pagination, page-size response and signed difference. The counts include two control-level cases. |
| Web Scraper Tablets | 3 cases, 15 assertions | 3 cases, 15 assertions | Numbered page transition, listing/detail match and approved canonical identity. |

The 18 cases passed 67 assertions. The overall reports retained **Insufficient Evidence** for site-wide coverage. The local history reopened a real completed run, its HTML report resolved successfully, and its Excel file downloaded through Studio. The approved web rehearsals recorded no live frames, and the redesigned preview disclosed that state.

Desktop and phone screenshots cover the Studio, dashboard, requirements and accuracy lab at 1440 and 390 pixels. Additional dark and light checks at 360 pixels covered Android setup, privacy, navigation and requirements integration, execution and reports. Focused checks covered 17 guided UI, Android UI, studio-asset and live-frame tests. The dashboard rebuilt with its existing lockfile and all changed plain JavaScript parsed successfully.

## Limits and restore

Android device execution and live Jira or Confluence access were not exercised. Their setup and workspace screens remained reachable without a device or credentials. Earlier Toolshop limitations and Gate B evidence remain recorded unchanged. This is a Studio redesign with bounded live verification.

The full-history Git bundle and companion evidence archive are beside the repository. Use the supplied checksum file and `git bundle verify` to check them. Clone the bundle with `git clone -b design/qpilot-studio-v2 /path/to/qpilot-studio-v2.bundle restored-qpilot` and use the startup steps above. The archive contains browser screenshots, case and report evidence, and the audit inventory. Credentials, private session state and locally installed tooling are excluded.
