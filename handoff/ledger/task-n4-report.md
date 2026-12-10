# N4a + N4b report (branch feat/studio-v2-n4)

## Changed
- API: `GET /api/v1/projects/{id}/runs` in services/api/pycaret_server/api/runs.py (viewer role via require_project_role; query limit<=200, offset, status, experiment_id; newest first). Items carry experiment_name, pipeline_name (PipelineSpec, nullable), best model (is_best trial, else lowest rank among succeeded), primary metric via retraining.pick_primary_metric, started/finished/duration. Schemas ProjectRunItem/ProjectRunListResponse in api/schemas.py.
- Test: tests/test_runs.py::test_list_project_runs (pagination, status filter, best/metric, 404, unauth) passes; ruff clean.
- Web: pages/ProjectRuns.tsx (table, status filter, client text search, empty state -> Pipelines, PageHeader v2 with Train primary), runsApi.listForProject in api/endpoints.ts, types in api/types.ts, i18n `runs:projectRuns.*` en+es, ProjectRuns.test.tsx (2 pass). Typecheck + eslint on touched files clean.

## Notes
- No auth/scopes.py exists in this tree (auth has deps/passwords/tokens only), so nothing registered in an API-key scope table.
- App.tsx not edited: N2 must route `/workspaces/:wsId/projects/:projectId/runs` to `ProjectRuns` (registry entry project.runs already exists).
- Train button/empty CTA link to `.../pipeline-studio` (pick a pipeline to train).
- Full `npm run build` / lint of whole project not run (memory); only touched files linted.
- apps/web/node_modules is a junction to sv2-n0's; not committed.
