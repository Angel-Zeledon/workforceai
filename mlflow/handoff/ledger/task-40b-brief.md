# Task 40b: Density pass, part 2 (owner feedback: no giant scrolls)

Task 40 delivered the labeled sidebar, the `PageHeader`, `Tabs`, `Pagination`
(+ `paginate`/`clampPage` helpers) primitives, the viewport-fitting Pipeline
Studio and a compact data-profile table. This task finishes the pass on every
remaining page.

## Rules (same as Task 40)
- Every page uses `PageHeader` (title, one-line subtitle, actions right) and
  the 1280px content width.
- Long stacked sections → `Tabs` or collapsible cards, most important first.
- Lists > ~20 rows paginate (with `clampPage` when data shrinks).
- Two columns at ≥ 1280px where a page stacks independent cards.
- Panels with long content scroll internally with sticky panel headers.
- No page should need more than ~2 viewport heights of scroll at 1440×900 in
  its default state.

## Pages
TrialDetail, TrialCompare, RunResults (coordinate: another task adds a
"Deploy & export" panel to RunResults/TrialDetail at the same time — put
your structure in place with a clearly marked slot/tab named "Deploy &
export" rendering nothing yet, so the merge is trivial), ExperimentDetail,
ProjectDetail header (PageHeader), RunDetail header (PageHeader),
PipelineStudio header (PageHeader, keep its actions), DeploymentDetail,
Monitoring, DriftDashboard, Connections, Schedules, Webhooks, Templates,
Approvals, Lineage, Notebooks, Analyses, Secrets, LLMSettings, GitRepositories,
QueueAdmin, AdminWorkspace, AdminIntegrations, WorkspaceMembers,
WorkspaceHome, WorkspaceDetail, AllDatasets/Datasets, DataSourcesSection
container, PipelineStudioList (+ PipelineManagement), AccountSettings,
ApiKeysScreen, ModelCard, ForecastWorkbench, RegisteredModelDetail.

## Also (deferred minors from earlier reviews)
- Studio lg config drawer: Escape closes it, `role="complementary"` +
  aria-label, focus moves into it on open and back on close.
- AuthGate: when the session still has tokens but the refresh failed for a
  network/5xx reason (`lastRefreshError`), show "Can't reach the server —
  Retry" instead of redirecting to /login; reset `lastRefreshError` on
  `clear()` and at refresh start.
- Onboarding checklist `datasets` count: count all user-added data sources
  (CSV, Excel, Parquet, database), matching the datasets list.

## Tests
PageHeader present on each changed page (one smoke test per page group);
pagination clamp; drawer Escape/focus; AuthGate offline state; onboarding
count. Report a before/after table (page, what changed, why).
Release-notes text in the report.
