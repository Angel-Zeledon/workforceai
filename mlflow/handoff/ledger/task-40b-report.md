# Task 40b report: density pass part 2 + deferred fixes

Branch feat/studio-v2-t40b (worktree sv2-t40b), base 844e076e.

## Before / after
| Page | Before | After |
|---|---|---|
| RunResults | Custom header, models table unbounded | PageHeader; Tabs "All models" (paginated 20/page, clampPage) and "Deploy & export" (empty slot, marker comment `DeployExportPanel mounts here (Task 44)`) |
| TrialDetail | Hand-rolled header (many buttons) and custom tab strip | PageHeader (breadcrumb, rank/kind pills in title, actions right), shared Tabs primitive, new "Deploy & export" tab slot (same marker comment) |
| TrialCompare | Header + 4 stacked sections | PageHeader + Tabs: Metrics, Pipeline structure, Diagnostics |
| ExperimentDetail | Setup params then runs stacked | PageHeader (task/target subtitle) + Tabs: Runs (paginated) and Setup parameters |
| ProjectDetail, RunDetail, PipelineStudio | Hand-rolled headers | PageHeader (actions kept); run error shown as card below |
| DeploymentDetail | Metrics + 4 long cards stacked | PageHeader; metrics always visible; Tabs Test / Versions / Predictions / Drift; metadata aside unchanged |
| ModelCard, RegisteredModelDetail, WorkspaceDetail, WorkspaceHome, ForecastWorkbench, DriftDashboard | Mixed inline-styled / ad hoc headers | PageHeader (breadcrumbs preserved) |
| Schedules, Webhooks, Templates | Form above list, long scroll | PageHeader; two columns at xl (form left, list right); lists paginate at 20 |
| Connections, Secrets, Monitoring, Notebooks, GitRepositories | Ad hoc header + button | PageHeader with primary action on the right |
| Approvals, Lineage, Analyses, QueueAdmin, AdminWorkspace, AdminIntegrations, LLMSettings, WorkspaceMembers, ApiKeysScreen, Workspaces, AllDatasets, Datasets | Ad hoc headers | PageHeader with one-line subtitle |
| AccountSettings | Narrow single column of 5 cards | PageHeader; two columns at xl |
| PipelineStudioList | Ad hoc header, unbounded list | PageHeader; list paginates at 20 |
| DataSourcesSection | Unbounded list | Paginated 20/page |

## Deferred fixes
- Studio config drawer: Escape closes, `role="complementary"` + aria-label "Step configuration", focus moves into it on open (below xl) and returns to the opener on close.
- AuthGate: refresh failing for network/5xx (`lastRefreshError`) with tokens still present shows "Can't reach the server" + Retry instead of redirecting to /login; `clear()` and refresh start reset `lastRefreshError`.
- Onboarding `datasets` now counts every workspace data source (CSV/Excel/Parquet uploads, registered database/remote sources), same as the data-sources list API. Test added.

## Not done / notes
- Pages only got a header swap (no tabs) where content is already short or a single list: Approvals, Lineage, Analyses, QueueAdmin, AdminWorkspace, AdminIntegrations, LLMSettings, WorkspaceMembers, ApiKeysScreen, Connections, Secrets, GitRepositories, Monitoring (already 2-col), Notebooks, ForecastWorkbench, DriftDashboard, WorkspaceHome (already 2-col).
- DataSourcesSection still lists only csv_upload sources (unchanged behaviour); only onboarding count changed.
- Deploy & export tab is an intentionally empty slot until Task 44 merges.

## Tests
New: pageHeaders.test.tsx (7 pages, PageHeader present), PipelineStudio drawer test (Escape/focus/landmark), AuthGate offline + clear() tests, onboarding all-kinds API test.

## Release notes
- CHANGED: Every page now uses the same header (title, one-line description, actions on the right).
- CHANGED: Run results, trial, experiment, deployment and trial-compare pages use tabs instead of long stacked sections; long lists paginate.
- CHANGED: Schedules, webhooks, templates and account settings use two columns on wide screens.
- IMPROVED: The Studio step-config drawer closes with Escape and is announced as a landmark, with focus handled.
- IMPROVED: A temporary network or server error while restoring your session now offers "Retry" instead of signing you out.
- FIXED: The getting-started checklist counts Excel, Parquet and database data sources as datasets.

## Fix round 1
1. Data kinds: WorkspaceDetail stat counts every data source; DataSourcesSection kind filter untouched (Task 39 owns it); its empty-state copy now reads "Add data: upload a CSV, Excel or Parquet file, or connect a database" with an "Add data" action (AllDatasets and WorkspaceDetail render this section).
2. Density finished:
   - ForecastWorkbench: Tabs Forecast / Decomposition / Residuals / ACF-PACF, inline hex replaced by tokens.
   - DriftDashboard: paginated, tokens + pill classes (dark mode), table scrolls inside with sticky header, filters reset page.
   - WorkspaceDetail: Tabs Projects / Data sources, projects paginated.
   - Datasets versions, Connections, Secrets, GitRepositories, Notebooks, ApiKeysScreen, Approvals, Monitoring rules, Workspaces, WorkspaceMembers, Lineage edges, saved Analyses: paginate at 20 with clampPage.
   - Two columns at xl: ApiKeysScreen, LLMSettings (max-w dropped), Analyses, Approvals.
   - AdminWorkspace: model library in a collapsible; Lineage graph scrolls inside (max-h 60vh).
   - Monitoring metric chart already shows one metric at a time (kept).
3. Tests: tabs.test.tsx (Deployment incl. tester kept mounted, Experiment, TrialCompare), RunResults tab swap, pagination.test.tsx (Secrets and Webhooks shrink on last page clamps), exact Studio heading name restored, AuthGate Sign out.
Minors: Escape scoped to drawer/body focus; focus restored only if focus was in the drawer or body; Studio, RunDetail and TrialDetail h1 are text-only (pills/select in subtitle); PageHeader subtitle wraps below md; AuthGate offline has Sign out and dark text; DeploymentDetail PredictTester stays mounted (hidden); imports regrouped and single-child action fragments removed.

Command: cd apps/web && npm run typecheck && npm run lint && npx vitest run --testTimeout=30000 && npm run build
Output: typecheck/lint exit 0; Test Files 45 passed, Tests 304 passed (run with --testTimeout=30000, machine loaded); build see commit.
