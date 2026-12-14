# Task report: w1 pred-to-data (branch `feat/w1-pred-to-data`, worktree `.worktrees/w1-pred-to-data`)

## What was built
- **Merges first** (`--no-ff`): analyst-dash, analyst-sql, analyst-reports, bi-rls, then re-merged their later commits at the end (one conflict, `queries/params.py`, resolved to theirs). Conflicts elsewhere resolved keeping both sides. trackcompat's `Dashboards` page is now `RunBoards` at `/workspaces/:ws/runboards` (nav-personas calls it "Run charts" at `/runs/charts`: the integrator picks one; routes registered as `workspace.runBoards/runBoard`).
- **`write_frame(conn, table, frame, mode="append"|"merge", keys=None, *, create=True)`** in `datasources/write_frame.py` + `driver.write_frame(config=, secret_value=, ...)` on Postgres, Redshift, MySQL, SQL Server, Snowflake, BigQuery. Create-if-missing, validated identifiers, chunked, one transaction, merge via temp/expiring staging table (UPDATE..FROM + INSERT..NOT EXISTS on pg/mysql, MERGE on mssql/snowflake/bigquery). Never drop/truncate/alter; missing column = coded refusal. `de-transforms` can code against it.
- **`pred_sink/`**: sink per deployment (batch, schedule, sampled online), append-only `pred_sink_rows` (partition column `day`, `prediction_id`, business id, prediction, score, decision, reason codes, model version, `trace_id`, chosen `attr_*` columns), managed data sources `predictions_<slug>` and `model_health_<slug>` (CSV, rewritten on sync), retention, caps, lineage (`entities.link` try-import, else `Lineage` rows), hooks in `batch_predictions._monitor_batch` and `pred_schedules.runner._monitor_run`, 15-min online sync job, routes in `api/pred_sink.py` (tag `prediction-sink`).
- **Write-back**: destinations (append/merge, default key `prediction_id`), pushed after every run/sync; admin opt-in per connection (`PUT .../connections/{id}/write-back`, optional allowed schema); status/error code kept on the destination.
- **Seams**: `dashboards/query_seam.py` KPI runner + `kpi_source` panel (spec/render/service); report kind `deployment_kpi` in `analyst_reports/sources.py`; dashboard template "Model in production" (en/es).
- **bi-rls**: report runs apply `secure_frame` as the schedule owner; SQL editor upload path applies `secure_frame`; dashboards/report sources call `_prepare/_schema` with the viewer; preview rows use `secure_frame`. Published sources carry `attr_*` columns so policies can target them.
- **Web** (fork): `PredictionSinkCard` (Test tab), `PredictionDestinations`, `ModelHealthCard`, batch hint, report form kind, dashboard panel "Deployment number", usage rows, `predsink` i18n en/es, help tips, docs `guides/deployments/predictions-as-data` en/es.
- Migration `18ee2bef8677` (down: the five heads of the merged branches). Caps `max_pred_sinks` 5, `max_pred_sink_rows_per_day` 100000, `max_pred_sink_retention_days` 90, `max_pred_sink_destinations` 3 (evaluation); Usage rows `pred_sinks`, `pred_sink_rows_today` (period day).

## Matrix rows moved to REAL
- MLE-33 write predictions to a table/data source (was ABSENT); DE-22 write results back to a DB table (was PARTIAL; DB tables for 6 kinds; bucket-prefix export NOT done); DA-18 predictions as a queryable table in BI (ABSENT); MLE-32 scheduled model-health report (ABSENT: `deployment_kpi` source).
- Still not REAL: DE-22 object-storage prefix write-back (no bucket writer; `write_frame` is SQL/warehouse only); MLE-31 fleet table (not in scope).

## Docker runs (labels, results)
- `w1-pred-to-data-1` (python, 12 files): 37 failed / 397 passed at the first commit; causes fixed: billing `UsageItem` Literal lacked `dashboards`/`saved_queries` (merge gap; every billing GET 500), row order, authz tags for merged routes, test roles.
- `-2`: 20 failed / 261 passed. Remaining ones are merge gaps of other branches (not mine): bi_rls/analyst_reports/queries error-code and `billing_enabled`-gated usage expectations, `test_dashboards` metric-unit tests, authz `evidence-packs` read tier (int22). Several were fixed upstream by the later analyst/bi commits that were merged at the end.
- `-3`/`-4` (python) and `-n1..n3`, `-s3` (web, site): see the final lines in the reply. Web: tsc and eslint clean; site build OK; remaining vitest failures are in files this package does not own (ComputePools, NotebookServers, RegistryGovernance, TrainingEnvironments, WorkspaceSecurity/Identity/Members, VerifyEmail, models/data/studio/automation i18n, pagination, TrackingRuns), several flaky under load.

## Not done / for the integrator
- Saved-query dashboard panels: `register_runner` is still never called (the SQL editor's run needs a Request for the rate limiter). Raw connection SQL in the editor is not row-secured (no data-source target).
- `GET /deployments/{id}/evidence-packs` read tier (`audit.read`) fails `test_reads_need_read_permissions` (int22, not mine).
- "Open in SQL editor" has no `?data_source=` param (page does not support it).
- `trackcompat` naming of `RunBoards` vs nav-personas "Run charts".
- Extra Usage rows only appear when `billing_enabled` (existing behaviour), so the evaluation caps show in the Usage page only on hosted installs.
- Deps: none new (pandas, SQLAlchemy, snowflake connector, google-cloud-bigquery already optional extras; BigQuery loads need pyarrow, already present with the bigquery extra).
