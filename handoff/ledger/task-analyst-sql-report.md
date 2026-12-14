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

## Tests
Docker labels: an-sql-1 (web: tsc, eslint, vitest), an-sql-py-1 (pytest). See results below.

## Gaps
No server-side CSV route (CSV is built in the browser from returned rows, capped by the row limit). No SQL syntax highlighting (plain textarea).
