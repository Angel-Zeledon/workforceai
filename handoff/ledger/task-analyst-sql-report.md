# ANALYST SQL: report (branch feat/studio-v2-analyst-sql)

## Built
- Backend: `queries/` (params, builder, upload_engine, limits), `api/queries.py`, models SavedQuery / SavedQueryVersion, PlanLimits caps, coded errors en+es, OpenAPI tag, demo-mode write block (`demo.py` `_QUERIES`), tests `test_queries_unit.py`, `test_queries_api.py`.
- Web: page `pages/Queries.tsx` (source picker, SQL / visual tabs, params, results, save dialog), components in `components/queries/` (SchemaSidebar, VisualBuilder, SavedList, ParamsPanel, ResultsGrid with CSV download + copy, queryUtils), route `/workspaces/:wsId/queries`, nav entry under Data, i18n en+es (`queries.json`, HelpTips), vitest `Queries.test.tsx`, `queryUtils.test.ts`.
- Docs: `apps/site/content/docs/{en,es}/guides/data/sql-editor.mdx` + nav entry.
- Merged `feat/studio-v2-int21` (conflict in serving.py: kept integrity verify + `_loads`).

## Migration
Revision renamed to `e7b3d9f1a5c8` (file `20261213_1100_e7b3d9f1a5c8_saved_queries.py`), down_revision `a8c2e4f6b1d3`. Integrator adds the merge migration.

## Routes (workspace-scoped, under /api/v1/workspaces/{ws}/queries)
POST run, POST compile, GET schema, GET schema/columns, GET/POST saved, GET/PATCH/DELETE saved/{id}, GET saved/{id}/versions[/{n}], POST saved/{id}/run[?version=n].
RBAC: read/run = workspace member; connection sources need a SQL-run role; saved create/update/delete = writer, update/delete owner or admin; demo accounts cannot save.

## Seam for dashboards / reports
Python: `pycaret_server.api.queries.run_saved_query(db, user, request, workspace_id, query_id, params=None, *, limit=None, version=None) -> dict`
Returns `columns` [{name,type}], `rows`, `row_count`, `truncated`, `row_limit`, `elapsed_ms`, `source`, `mode`, `sql`, `saved_query` {id,name,version}. Raises coded `ApiError`. Same guard, row cap, timeout, typed binding and rate limit as an interactive run.
HTTP: `POST /api/v1/workspaces/{ws}/queries/saved/{id}/run` body `{"params": {...}, "limit": n}`.

## Caps / env
PlanLimits `max_saved_queries` (50) and `max_query_rows` (10000) in evaluation mode (`PYCARET_EVALUATION_MODE`); `rate_limit_queries_user` / `_window_seconds`. No new deps.

## Test status (Docker, run 2026-12-13)
- Web `an-sql-3` (tsc, eslint, vitest on Queries page, queries components, i18n, nav, data.i18n): PASSED, exit 0 (tsc and eslint clean). Earlier `an-sql-2` had one failing vitest (collectParams expectation); test fixed.
- API `an-sql-py-3` (`test_queries_unit.py`, `test_queries_api.py`, `test_error_codes.py`): 208 passed, 3 failed. The 3 failures are all `test_error_codes.py` and come from the int21 base, not this branch: `scale_dataset_too_large_for_memory` is in `tests/_error_codes.py` but has no en/es string in the catalogue. No SQL editor test fails.
- Fixed on the way (an-sql-py-2 had 19 failures): `_bad` helper renamed `_param_invalid` (the code scanner treated it as a helper, so codes looked non-literal); BigQuery/Spark literals use the other quote character (the guard refuses doubled quotes); recursive CTE reads allowed in the upload authorizer (`sqlite_*`/`pragma_*` still denied); tests aligned (empty query is `query_text_required`; `pg_sleep` is bounded by the statement timeout, not the guard).
- NOT RUN: Alembic upgrade of `e7b3d9f1a5c8`; `test_public_api`; docs site build (`apps/site` `npm run build`). Next: `./run-py.sh <worktree> an-sql-py-4 "services/api/tests/test_public_api.py"`.

## Gaps
No server-side CSV route (CSV is built in the browser from returned rows, capped by the row limit). No SQL syntax highlighting (plain textarea).
