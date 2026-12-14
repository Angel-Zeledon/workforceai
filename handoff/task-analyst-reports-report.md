# ANALYST wave: scheduled reports and threshold alerts (report, 2026-12-13)

Branch `feat/studio-v2-analyst-reports` (worktree `.worktrees/sv2-analyst-reports`), HEAD d385baef2. int21 (a1a85d53b) merged; only conflict was `serving.py` (kept the artifact-integrity verify AND int21's `_loads`).

## Built
- Backend package `pycaret_server/analyst_reports/`: `sources.py` (`ReportSource` seam: governed metric + saved Ask-your-data query plan; dashboards/saved SQL queries plug in as new sources), `timing.py` (daily/weekly/monthly/interval), `alerts.py` (gt/gte/lt/lte/rises_pct/falls_pct, fire once per breach, cooldown), `render.py` (HTML + CSV), `delivery.py` (one mail per verified member, bilingual en/es via existing mailer; signed webhook via `webhooks.fire_event`, events `report.delivered|alert|failed`), `limits.py`, `runner.py`, `jobs.py` (scheduler glue + purge; scheduler already wrapped by `leader_gate`, so only the lease holder ticks).
- Routes (tag `analyst-reports`, registered with description): GET/POST `/workspaces/{id}/report-schedules`, POST `.../report-schedules/preview`, GET `.../report-recipients`, GET/PATCH/DELETE `/report-schedules/{id}`, POST `/report-schedules/{id}/pause|resume|send-now`, GET `/report-schedules/{id}/runs`. Read = workspace access, write = `require_workspace_writer`; demo-mode write block in `demo.py`; send-now rate limited.
- Migration `d5f7a9c1e3b5` (down_revision `a8c2e4f6b1d3`): `report_schedules`, `report_runs`.
- Errors: 26 `report_*` codes, en+es in `errors.json`.
- Env: `PYCARET_REPORT_*` (max schedules/recipients/runs/emails per workspace, email rows, history retention, purge interval, min interval, time limit, send rate limit).
- Caps (evaluation + default plans): `max_report_schedules`, `max_report_recipients`, `min_report_interval_seconds`, `max_report_runs_per_day` in PlanLimits and (added this session) `PlanLimitsRead`.
- Web: `pages/ScheduledReports.tsx` + `scheduledReports.helpers.ts`, `reportsApi` in `endpoints.ts`, `settings.scheduledReports.*` en+es, 33 new help entries in `help/data.json` en+es (<=320 chars) with a HelpTip/HelpLabel on every field, badge, column header and the limits line.
- Docs: `monitoring/scheduled-reports` en+es + nav entry.

## Name clash decision
The main nav item "Reports" (`workspace.reports`, versioned tracking documents, `pages/Reports.tsx`, `ReportEditor.tsx`) is unchanged. Scheduled reports are NOT a 10th nav item: they render in Settings > Automation as sub-area `#scheduled-reports` (below Schedules), with redirect `/workspaces/:id/scheduled-reports`. The editor component was renamed `ScheduledReportEditor` to avoid clashing with `pages/ReportEditor`. UI title: "Scheduled reports and alerts" / "Informes programados y alertas". Docs say explicitly that the two are different.

## Tests (honest status, 2026-12-13 wrap-up)
| Area | Status | Command |
|---|---|---|
| Web: tsc + eslint + vitest (ScheduledReports, helpers, WorkspaceSettings, nav, i18n, HelpTip) | PASSED: label `an-reports-web1`, HEAD d385baef2, 18 files / 229 tests, tsc and eslint clean | `cd handoff/testrig && ./run-node.sh <wt> an-reports-web2 apps/web "npx tsc --noEmit -p . && npx eslint src/pages src/nav && npx vitest run src/pages/ScheduledReports.test.tsx src/pages/scheduledReports.helpers.test.ts src/pages/WorkspaceSettings.test.tsx src/nav src/i18n src/components/ui/HelpTip.test.tsx"` |
| Backend `services/api/tests/test_analyst_reports.py` + `test_error_codes.py` | FAILURES SEEN, run unfinished when wrapped up: label `an-reports-1` (log `handoff/testrig/logs/an-reports-1.txt`) showed `....F....F.F` after the first 12 tests (at least 3 failures, names not yet read). The tests were never run before this, so expect test/product fixes. | `cd handoff/testrig && PYTEST_ADDOPTS="--timeout=400" ./run-py.sh <wt> an-reports-2 "services/api/tests/test_analyst_reports.py services/api/tests/test_error_codes.py -q"` |
| Other suites (test_public_api, migration chain/heads tests, PlanLimits vs PlanLimitsRead coverage, OpenAPI tags) | NOT RUN | `./run-py.sh <wt> an-reports-3 "services/api/tests/test_public_api.py services/api/tests/test_migrations*.py services/api/tests/test_billing*.py -q"` |

## Gaps / for the integrator
- Run both test sets once the rig is free; expect fixes (tests never executed).
- `authz.py` central permission matrix lives on `main`, not on int21: when merged, classify the 10 routes (read = viewer, write/send-now/pause/resume = member+, delete = member+).
- Alembic merge migration needed (several heads off `a8c2e4f6b1d3`).
- `ScheduledReports.tsx` was reformatted with prettier (--single-quote --print-width 120); the repo has no prettier config.
- Stray `HpoRunOptions.tsx-E` file arrives with the int21 merge (not mine).
- New deps: none.
