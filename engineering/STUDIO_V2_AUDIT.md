# Studio v2 repository audit

Baseline `5aff098fb71a828e37ff7030777b7b8d4acc9b6b`, also tagged `qpilot-studio-demo`. The redesigned Studio lives on the local `design/qpilot-studio-v2` branch. Its baseline file inventory is in the evidence archive at `tracked-inventory.json`.

## Classification and decisions

| Area | Classification | Decision |
|---|---|---|
| Backend, entry points, migrations, packaging and lockfiles | Required | Retained. The server change includes the appearance assets in its existing cache fingerprint. Execution, authorization and evidence APIs use their existing implementations. |
| Studio HTML, JavaScript and CSS | Required, with a redundant intro component | Kept existing configuration, contracts, previews, polling, history, reports and privacy handlers. Removed the repeated promotional introduction and numbered mode ornaments. |
| Requirements, Jira/Confluence, Android and accuracy lab | Required | Retained their existing screens, controls and fallback behavior. Applied the shared appearance. |
| Dashboard React source and Vite distribution | Source required, distribution generated and served | Kept both. The server intentionally serves the checked-in build for installations without Node. Removed only the superseded hashed entries after rebuilding the HTML and confirming the current entries load. |
| Python and JavaScript dependencies | Required or uncertain | Retained the current manifests and lockfile. No package additions. Inter is served locally with its upstream OFL license. |
| Tests, fixtures, documentation, migrations and engineering evidence | Required for validation or recovery | Retained. Tracked files under `artifacts/` are earlier engineering evidence even though new scratch artifacts in that directory are ignored. |
| Run logs, browser screenshots, caches, local datasets and bundles | Generated | New validation material is under ignored `runs/studio-v2/`. Added an ignore rule for local Git bundles. Kept prior run and backup files. |
| Unreferenced-looking modules or controls behind flags, dynamic imports or routes | Uncertain | Retained. Static name searches alone cannot establish that these are dead. No runtime module, API route, form field or supported configuration option was deleted. |

## Removed or replaced

| Location | Change and evidence |
|---|---|
| `frontend/chat.html`, `frontend/chat.js`, `frontend/qa-lab.html` | Removed the second visual wordmark, the three decorative introductory cards and the two numbered workflow ornaments. Existing test controls, IDs and handlers remain. A concise empty state explains where execution evidence will appear. |
| `frontend/studio.css`, `frontend/qpilot.css` | Removed selectors unique to those retired elements after searching all frontend entry points and scripts. Other selectors in shared selector lists were retained. |
| Studio, Lab and dashboard HTML | Removed remote font declarations. The same Inter font is served locally in all redesigned surfaces. |
| `frontend/dashboard/dist/assets/` | Replaced `index-CgqDLHqG.js` and `index-DzK9Z-QB.css` with the new build. The old hashes remain in the verified baseline tag. |

No broad deletion of docs, fixtures, old runs, credentials or unrelated workspace files was undertaken.
