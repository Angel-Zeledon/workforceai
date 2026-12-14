# N3 report - Project Overview (feat/studio-v2-n3)

Status: DONE_WITH_CONCERNS (code complete, NOT machine-verified).

## Changed
- components/FlowStepper.tsx (new): pure `deriveFlow(counts)` + `FlowStepper` (data, pipeline, train, compare, deploy, monitor; done/next/todo).
- pages/ProjectDetail.tsx: PageHeader v2; primary = next step; Tools overflow (Notebooks, Analyses, Members and access dialog); recent runs and recent pipelines cards; Experiments/Data/Members tabs removed; BackButton/breadcrumb removed.
- i18n en+es workspaces.json: `flow.*`, `overview.*`, `project.tools`, `project.membersAccess`.
- pages/workspaces.i18n.test.tsx: project tests rewritten for the new page (outside file set, necessarily).

## Step semantics (real data only)
data = workspace data sources > 0 (data sources are workspace-scoped); pipeline = pipeline specs in project > 0; train = sum of experiments' run_stats.total > 0; compare = a succeeded run with non-empty leaderboard; deploy = non-archived deployment whose run_id is one of the project's runs; monitor = such a deployment with inference_count > 0.
Runs come from a client fan-out over the 25 newest experiments that have runs (same query key as ExperimentDetail). Deployments without run_id (legacy pipeline_id-only) are not attributed to the project.
Viewers get no create primary; links use `/runs/:id/results` (N2 redirects) and `/workspaces/:ws/datasets?project=:p`.

## Not done / concerns
- Tests, typecheck, lint, build NOT run: the shared studio-v2/apps/web/node_modules is partial (no vitest, typescript). My worktree's node_modules is a junction to it (do not commit). Needs a complete install, then run: `npx vitest run src/pages/workspaces.i18n.test.tsx` and typecheck/lint/build.
- GetStartedChecklist.tsx left unchanged (workspace-level; FlowStepper does its own derivation). Its review link still uses /runs/:id/results.
- Possible lint hits: one eslint-disable for react-hooks/exhaustive-deps on allRuns memo.

## Fix round 1
- Typecheck: N10 had removed `home.status.*`; added `overview.status.*` (en+es) and pointed ProjectDetail at them.
- Tests: overflow trigger is pseudo-translated (`pseudo('More actions')`); allow-listed genuine fixture data (project description, run-id fallback names, tags). workspaces.i18n.test.tsx: 18/18 pass. typecheck clean; eslint 0 errors (2 react-refresh warnings in FlowStepper.tsx for exporting `deriveFlow`/`FLOW_STEPS` beside the component).
- Merged feat/studio-v2 first. Build not re-run.
