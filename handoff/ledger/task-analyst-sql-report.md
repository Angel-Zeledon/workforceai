# ANALYST SQL wave: status (paused by coordinator)

- DONE (committed backend 3eea26392, web partly in progress): queries package (params, builder, upload_engine, limits), api/queries.py, models SavedQuery/SavedQueryVersion, migration c4e6a8b0d2f1 (down_revision a8c2e4f6b1d3), PlanLimits max_saved_queries/max_query_rows, errors en+es, tests test_queries_unit.py/test_queries_api.py, web types/endpoints/i18n/route and components (ResultsGrid, ParamsPanel, SchemaSidebar, queryUtils).
- NOT DONE: VisualBuilder, SavedList, pages/Queries.tsx (route already points to it, so tsc fails until written), vitest tests, design-analyst-sql.md, docs en+es, release notes.
- NOT RUN: all tests (analystsql-py1 was queued and was killed by PID; no pytest, test_public_api, test_error_codes, tsc/eslint/vitest results exist). New deps: none (SQLite from stdlib for uploads).
- Seams: drivers accept server-only config `_no_count`; connection params are typed literals re-validated by sql_guard (no bind channel in guard path).
