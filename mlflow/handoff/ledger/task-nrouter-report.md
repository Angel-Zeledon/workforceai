# NROUTER report (feat/studio-v2-nrouter)

Base a66e63bb, merged feat/studio-v2 (for displayExperimentName) cleanly.

## Done
1. App.tsx: settings routes now render N8's `WorkspaceSettings` (unknown slug still 404 via `SettingsRoute`); legacy settings redirects generated from `LEGACY_SETTINGS_REDIRECTS` (keeps hash: llm -> integrations#llm, secrets -> connections#secrets, ...). `Redirect` takes an optional `hash`. New redirects: /account/api-keys, /admin/audit, /admin/queues, /runs/:id/compare (keeps a/b), /runs/:id/forecast. Already present from N2: home, results, approvals, lineage, monitoring, drift (+ `?project=` kept). /runs/:id/model-card unchanged. There is no un-scoped /home, /monitoring, /drift route in the registry, so only the workspace-scoped forms exist.
   Deleted redirect-only wrappers: RunResults, TrialCompare, ForecastWorkbench, ApiKeysScreen, AuditLogViewer, QueueAdmin exports, and WorkspaceHome.tsx. Tests that used them now target the panels (admin.i18n, settings.i18n, pageHeaders, RunDetail, workspaces.i18n).
2. Links updated: AIAdvisorWidget (llm), ProjectMembersSection (members), MonitorTab, GetStartedChecklist, Layout user menu, TrainingChip, TrainingOverlay, ProjectDetail, TrialDetail (compare keeps a/b). Not touched (N12/N13 files): PipelineStudio.tsx:589 (`/runs/:id/results`, still works via redirect) and its test.
3. WorkspaceDetail opens the New project dialog on `?new=project` and strips the param.
4. RunDetail: running-card footer copy (en/es) no longer says "below"; "Register best model" in the overflow (editors, succeeded run) using `runsApi.trialPromote` on the best trial (same API as the trial Promote dialog); spec 2.5 single "Combine..." button (CombineDialog chooser Blend/Stack, then the existing EnsembleDialog) replaces the two bar buttons. i18n en/es added.
5. displayExperimentName applied in ProjectRuns (RunDetail, ProjectDetail already used it).
6. App.routing.test.tsx covers every redirect (exact target incl. query/hash). Lint fix: moved deriveFlow/FLOW_STEPS to `components/flowSteps.ts`, un-exported `nextStepFor` (both were failing the max-warnings 0 lint on base).

## Verification
typecheck, lint (0 warnings), build pass. vitest, one file per process: App.routing 76, RunResults 16, RunDetail 14, runs.i18n 12, TrainingOverlay 9, GetStartedChecklist 10, Layout 26, workspaces.i18n 19, admin.i18n 8, settings.i18n 11, pageHeaders 2, ProjectRuns 2 - all pass. (First routing run had one cold-start timeout on the lazy settings chunk; passed on re-runs.)

## Follow-ups / not done
- Registry still lists dead entries (project.runResults/runCompare/runForecast, workspace.approvals/lineage/monitoring/drift/members/..., account.apiKeys, admin.audit/queues); the command palette builds links from them (they redirect, but should be removed from the registry/palette by N0/N1 owner, CommandPalette.test asserts them).
- Thin standalone pages Approvals, Lineage, Monitoring, DriftDashboard are unrouted but still imported by tests; left in place.
- No new unit test for Register best dialog or Combine chooser beyond the updated RunResults blend/stack flow tests.
- ProjectRuns search still matches the raw experiment name (intentional).
