# Task report: analyst dashboards (`feat/studio-v2-analyst-dash`)

Branch `feat/studio-v2-analyst-dash`, worktree `.worktrees/sv2-analyst-dash`. Merged `feat/studio-v2-int21` (a1a85d53b) first; the one conflict (`serving.py`: artifact integrity check + joblib-aware `_loads`) keeps both. Nothing pushed.

## Built
- Backend (earlier commits): versioned dashboard documents (`dashboards/` package: spec, render, service, limits, public page), `api/dashboards.py`, share snapshots, migration `c4e6a8b0d2f1` (down `a8c2e4f6b1d3`; sql branch must rename its own id), `PlanLimits.max_dashboards` (evaluation 10) + `PlanLimitsRead` + usage meter, config `dashboard_*` knobs, OpenAPI tag, en+es errors.
- This session:
  - Saved-query seam: `dashboards/query_seam.py` (`SavedQueryRunner` protocol, `register_runner`/`get_runner`). A panel may carry `saved_query_id` (exclusive with data_source_id/metric/plan). Without a runner the panel fails with coded `dashboard_saved_query_unavailable` (en+es), the rest renders. Global filters are skipped for these panels and reported in `skipped_filters`.
  - Web: `pages/Dashboards.tsx` (list, create, delete, usage cap), `pages/DashboardPage.tsx` (view, global filters, editor: title, description, filter defs, panels add/edit/move/remove, save as version with `base_version`, versions dialog, share dialog), routes in `App.tsx`, nav already in `nav/routes.ts` (Reports > Dashboards). Fixed the `formatDateTime` tsc error.
  - Help tips: 26 new entries in `help/data.json` en+es (<=320 chars); `HelpLabel` on every form field, tips on headings, filters, versions, share, usage.
  - Vitest: `components/dashboards/dashboards.helpers.test.ts`, `pages/Dashboards.test.tsx`. API tests added to `services/api/tests/test_dashboards.py` (seam: 2 tests).
  - Docs en+es: `apps/site/content/docs/{en,es}/modeling/dashboards.mdx` (es stamped), nav entry `modeling/dashboards`.

## Test status (HONEST)
- NOTHING WAS RUN. The Docker rig stayed queued behind campaign c2; runs `an-dash-web-1/2` were cancelled before starting. Python tests (old and new) have never been executed.
- Next, web: `cd handoff/testrig && ./run-node.sh <worktree> an-dash-web-3 apps/web "npx tsc --noEmit -p . ; npx eslint src/pages/Dashboards.tsx src/pages/DashboardPage.tsx src/components/dashboards src/api src/nav src/App.tsx ; npx vitest run src/pages/Dashboards.test.tsx src/components/dashboards src/i18n"`
- Next, API: `./run-py.sh <worktree> an-dash-py-1 "services/api/tests/test_dashboards.py -q"` with `PYTEST_ADDOPTS="--timeout=400"`; also `test_error_codes.py` (new code) and the OpenAPI/RBAC tests.
- Site: `cd apps/site && node scripts/i18n.mjs status && npm run typecheck`.

## Known risks / gaps
- Web code unverified: expect small tsc/lint/test fixes (HelpId union check for the new `data.dashboard*` ids, JSX edits made by script in `DashboardPage.tsx` around filter labels).
- Stray `*.tsx-E` files came in from the int21 merge (sed backups); not mine, should be deleted by the integrator.
- Panel editor has no UI for `saved_query_id` yet (spec + render only); the saved-queries branch should register a runner (`query_seam.register_runner`) and add a "saved SQL query" mode in `PanelDialog`. Interface: `run(db, user, workspace_id, query_id, *, limit) -> {columns, kinds, rows}`; must raise `ApiError` when missing or not allowed.
- `deep_validate` does not check saved query existence (render-time error instead).
- No UsagePlan page entries beyond the billing usage meter; no scheduled refresh or email of dashboards (reports branch `ReportSource` seam).
- Alembic: integrator adds the merge migration (several heads off `a8c2e4f6b1d3`).

## Release notes (also appended to release-notes-int21.md in main)
- ADDED Dashboards: versioned documents of kpi/table/bar/line/pie/text panels over approved metrics, saved query plans or (via seam) saved SQL queries; global date and category filters; read-only snapshot links; Reports > Dashboards pages en+es; docs en+es; evaluation cap 10 dashboards per workspace.
