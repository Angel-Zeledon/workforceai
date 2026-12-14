# N10 report - Workspace Projects page

Branch feat/studio-v2-n10 (worktree .worktrees/sv2-n10).

## Component N2 should route to
`WorkspaceDetail` (`pages/WorkspaceDetail.tsx`) for `/workspaces/:id`. It reads `:id` or `:wsId`.
`WorkspaceHome.tsx` is now only `export { WorkspaceDetail as WorkspaceHome }` so the old
`/workspaces/:wsId/home` route keeps working; N2 should turn it into `<Navigate replace to="/workspaces/:wsId">`
and may then delete WorkspaceHome.tsx (and its import in the i18n test).

## Changes
- WorkspaceDetail: PageHeader v2 (title, description in meta, primary "New project" -> modal, secondary "Start from a use case" -> /use-cases);
  no breadcrumb/actions/subtitle. GetStartedChecklist always rendered (self-hides when done/dismissed); EmptyState (ui) when no projects.
- Project cards: next step from `experimentsApi.list(projectId)` run_stats (queries only for visible page, key ['experiments', id] shared with ProjectDetail).
  `nextStepFor()`: no experiments -> add data/build pipeline; active runs -> training in progress; any succeeded -> compare and deploy; only failed/cancelled -> review failed runs; experiments, no runs -> train first model.
- Removed: stats strip, Data sources tab (Data is its own nav item; DataSourcesSection still used by AllDatasets/ProjectDetail), the KPI/recent-runs/shortcuts dashboard.
- i18n en+es workspaces.json: added detail.fromUseCase, detail.next.*; removed unused detail.stat*/tabsAria/tabDataSources and the whole `home` block (grep showed no users).
- Tests: workspaces.i18n.test.tsx - replaced the two WorkspaceHome cases with an alias case and a next-step case.

## Verification
- vitest workspaces.i18n.test.tsx (-t workspace detail / home alias / next step): 4 passed. An earlier full-file run: 16 passed, 1 failed (my wrong expectation, since fixed and re-run green).
- typecheck / lint / build: NOT VERIFIED. The shared node_modules junction (studio-v2/apps/web/node_modules, 455 entries) lacks typescript and eslint (`tsc` not found; npx eslint tried to download, ECOMPROMISED). Needs a repair of the shared install, then run typecheck/lint/build.

## Outside file set
None (WorkspaceDetail/Home, their locale keys, and the shared i18n test). node_modules junction in the worktree is git-ignored, not committed.
