# Task 16 report - first-run experience

Branch feat/studio-v2-t16 (worktree sv2-t16).

## Backend (commit fc789db1)
- POST /workspaces/{ws}/quickstart/sample {sample_name='diabetes'} in sample_data.py: creates (or reuses) the sample DataSource, a Dataset, a Project ("Sample - <name>", numbered on collision), backing Experiment and a PipelineSpec, all in ONE commit. Unsupervised samples -> 400 with no side effects; unknown -> 404.
- Extracted _add_sample_data_source (shared with from-sample).
- Tests: services/api/tests/test_quickstart_sample.py (4) + existing test_upload_object_store.py pass (17 passed). ruff clean.

## Web
- components/ui/EmptyState.tsx: reusable (lucide icon, title, one sentence, one primary action via to/onClick). Others (e.g. PipelineStudioList) can adopt it.
- components/GetStartedChecklist.tsx on WorkspaceHome: 4 steps tick from data sources / pipeline specs / runs / a succeeded run; Review links to /runs/:id/results; "Try a sample dataset" (one quickstart call, navigates to the pipeline studio) + "Browse samples" (existing modal); dismissible (localStorage, try/catch); hides when all done.
- EmptyState adopted: datasets (DataSourcesSection, replacing its local copy), models (RegisteredModels), deployments, workspace-home recent runs.
- Tests: GetStartedChecklist.test.tsx (4, mocked APIs).
- Checks: typecheck, lint, 162 tests (29 files), build all pass.

## Concerns
- /runs/:runId/results route is not in App.tsx at this base; the link depends on another task adding it.
- Pipelines list empty state left to PipelineStudioList owner (not edited). No separate global runs page exists.
- Checklist computes progress with per-project fan-out requests (fine for first-run scale).

## Release-notes text
ADDED: Studio v2 first-run - workspace "Get started" checklist, one-click sample project (POST /workspaces/{id}/quickstart/sample), shared EmptyState component on datasets, models, deployments and recent runs.

## Fix round 1
Changes:
- Quickstart race-safety: IntegrityError -> rollback -> one retry (names re-picked) -> else 409 "try again". Tests: retry succeeds ("Sample - tiny (2)"), always-collide gives 409 with no new rows.
- New GET /workspaces/{ws}/onboarding -> {datasets (csv_upload sources, same as datasets list), pipelines, runs, succeeded_run_id, first_project_id, first_pipeline_spec_id} via COUNT/LIMIT-1 queries, membership-checked. Checklist uses it (one request), skips fetching when dismissed, shows an error state with Retry.
- "Try a sample dataset" shows whenever no pipeline exists and the checklist is incomplete.
- Backend tests added: mid-transaction failure leaves no rows, non-member 403, unknown workspace 404, created rows/steps asserted, unreadable CSV header -> 500 with clear detail (no longer swallowed), onboarding counts / succeeded id / 403 / 404. byte_count confirmed nullable.
- Web tests: Browse samples, quickstart error state, onboarding error+retry, dismissed does not fetch, Review link href="/runs/r9/results", EmptyState link/role=status.
- EmptyState: Link when `to` set, aria-hidden icon, role="status"; WorkspaceHome action now "Start a pipeline".
Commands/output: pytest test_quickstart_sample.py + test_upload_object_store.py -> 25 passed; ruff check/format clean; npm run typecheck, lint (max-warnings 0) clean; npm test -> 29 files, 168 tests passed; npm run build -> built in 5m 39s.
