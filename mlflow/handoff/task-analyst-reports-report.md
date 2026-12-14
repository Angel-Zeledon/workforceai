# ANALYST wave: scheduled reports and threshold alerts (report, 2026-12-13)

Branch `feat/studio-v2-analyst-reports` (worktree `.worktrees/sv2-analyst-reports`), HEAD see `git log` (last commit after test fixes). int21 (a1a85d53b) merged; only conflict was `serving.py` (kept the artifact-integrity verify AND int21's `_loads`).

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

## Tests (final status, 2026-12-13)
| Area | Status | Label / command |
|---|---|---|
| Web: tsc + eslint + vitest (ScheduledReports, helpers, WorkspaceSettings, nav, i18n, HelpTip) | PASSED, 18 files / 229 tests, tsc and eslint clean (HEAD d385baef2) | `an-reports-web1` |
| Backend `test_analyst_reports.py` + `test_error_codes.py` | PASSED after fixes: `an-reports-2` gave 46 passed / 1 failed (HEAD 92d9b323d); the one failure re-run alone as `an-reports-3` PASSED (HEAD 4570494d0). First run `an-reports-1`: 40 passed / 7 failed. | `PYTEST_ADDOPTS="--timeout=400" ./run-py.sh <wt> <label> "services/api/tests/test_analyst_reports.py services/api/tests/test_error_codes.py -q"` |
| test_public_api, migration chain/heads, PlanLimits vs PlanLimitsRead coverage, OpenAPI tag tests | NOT RUN | `./run-py.sh <wt> an-reports-4 "services/api/tests/test_public_api.py services/api/tests/test_migrations*.py services/api/tests/test_billing*.py -q"` |

Fixes made after the first run: four test expectations were wrong (mail table has a header row, two 422s are schema-level `field_invalid`, a second create lacked recipients); `tests/_error_codes.py` lost the orphan stored-code entry `scale_dataset_too_large_for_memory` (int21 had already dropped its string, so `test_error_codes` failed on int21 itself too).

## Gaps / for the integrator
- Run both test sets once the rig is free; expect fixes (tests never executed).
- `authz.py` central permission matrix lives on `main`, not on int21: when merged, classify the 10 routes (read = viewer, write/send-now/pause/resume = member+, delete = member+).
- Alembic merge migration needed (several heads off `a8c2e4f6b1d3`).
- `ScheduledReports.tsx` was reformatted with prettier (--single-quote --print-width 120); the repo has no prettier config.
- Stray `HpoRunOptions.tsx-E` file arrives with the int21 merge (not mine).
- New deps: none.
