## Task 23: Batch predictions and production UI (web)

**Do:** In the Studio v2 style: a "Batch predict" panel on the deployment
page (upload, progress, download, error list), and restyle
`DeploymentDetail`, `Deployments`, `DriftDashboard` and `Monitoring` pages.
**Depends on:** Tasks 3, 22.


**Controller notes:** Worktree `.worktrees/sv2-t23`, branch `feat/studio-v2-t23`, base 64a3373a (T22 batch API, T24 drift alerts/retraining panels, T40b density pass, T42/T44 deploy & export panel are all merged). Batch API: `POST /deployments/{id}/batch` (CSV/Excel/Parquet), `GET /batch-jobs/{id}`, `GET /batch-jobs/{id}/download` — read the routes and their error shapes (missing/extra columns) before building the panel. Keep T24's DriftAlertsPanel / RetrainingPanel and T44's DeployExportPanel working; restyle around them, don't rewrite them. Studio v2 style: Geist, lucide line icons, no emojis, PageHeader, compact pages without giant scrolls, dark variants, works at 375px. Owner wants a "Batch predict" flow that a non-expert understands (upload → progress → download → error list with which columns are missing/extra).
