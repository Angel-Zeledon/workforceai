# CUSTPACK report (2026-12-07)

Branch `feat/studio-v2-custpack` (worktree `sv2-custpack`, from main 2b5700de), 3 commits, not pushed. Design: `design-custpack.md`.

## Built
- `services/api/pycaret_server/customers/` (mapping, orders cleaning, analysis, features, service, example) and `api/customers.py`: `POST /workspaces/{ws}/customers/example`, `POST /data-sources/{id}/customers/analyze|export|build`. RFM segments, ABC (customers and products), cohorts, overdue watch list (no ML), churn and 12-month value training tables with a date cut-off (no future leakage), a "customers today" scoring table, and a project with two pipelines. Scopes: analyze/export `read`, others `write`. Rate limits, row/customer caps, 10 coded errors in en+es.
- Web: page `/workspaces/:wsId/customers` (entry button on Datasets), en+es, HelpTips, tabs, CSV downloads, build button; route registered in nav.
- MCP: read-only tool `analyze_customers`. Docs: guide `guides/data/customers` en+es, MCP table rows.
- Tests written: `services/api/tests/test_customers.py`, `apps/web/src/pages/Customers.test.tsx`, additions to `nav/resolve.test.ts` and `packages/mcp-server/tests/test_tools.py`.

## Verification
- custpack-py1 (first commit set): test_customers 14 passed / 2 failed (both wrong test expectations, fixed); test_error_codes 7 passed; test_public_api 750 passed; mcp test_tools broke because the new tool had no entry in `TOOL_SCOPES` (fixed).
- custpack-ci1 (vpsci ALL): tsc 0, eslint 0, vitest 2074 passed / 3 failed, all in Customers.test.tsx (test raced the async dataset list; fixed by waiting for the option). Submitted custpack-ci2 (ALL) on the fix, awaiting controller.
- Submitted custpack-py2 (test_customers.py + mcp test_tools.py) on the fix commit, awaiting controller. No local polling.

## Security review fixes (task-custpack-review.md)
- CSV exports: every text cell and header goes through `pred_schedules.output.safe_frame` (customer ids starting with = + - @ get a leading quote). Test added.
- build: upfront `check_dataset_count(adding=3)` (plan and demo checks now take `adding`; default 1 so other callers are unchanged), plus project check; any failure rolls back and deletes datasets already created (row and stored file). Two tests added.
- Channels: top 20 kept, the rest become "other"; main channel per customer vectorised (no per-customer Python loop). Test added.
- Submitted custpack-py3 (test_customers.py, test_error_codes.py), awaiting controller. custpack-py2 and custpack-ci2 were queued earlier; ci2 predates these fixes, so a final vpsci ALL on the last commit may be needed.

## Not done / notes
- Nothing executed locally, so expect possible small fixes after the first VPS results (code was written blind).
- Scored list with model output is not automated: train, deploy, then batch-predict the "customers today" dataset (existing flow).
- Only csv_upload sources accepted. Store/CRM connectors are Ola 2. The build registers 3 datasets in separate commits (a partial failure can leave datasets without the project).
- Dataprep, Data Doctor and AutoFE are not in this base, so the builder is self-contained pandas (no new dependencies).
- Commit trailers follow brief-common (Opus 5.5).
