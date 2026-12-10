# task-datarefresh report (2026-11-30)

Branch `feat/studio-v2-datarefresh` (worktree `sv2-datarefresh`), on migration head `b3e7c1a9d5f2`; new revision `d1a7f3c5e9b2`. Design: `design-datarefresh.md` (inventory in section 0).

## Inventory finding
Connection / test / table-or-query / preview / save already worked in the UI. The real gaps: (1) runs refused every non-`csv_upload` source, so a database source could not be trained on; (2) refresh only introspected (no data copy, no history); (3) URL imports dropped their link (no re-fetch); (4) the production image lacked pymysql, pyodbc + ODBC driver, oracledb (and bigquery/snowflake) although the UI offered them.

## Built
- Image: extras mysql, oracle, sqlserver + unixODBC + msodbcsql18 (build arg `WITH_MSSQL`), build-time check `scripts/check_image_drivers.py`. `/datasource-kinds` reports `available`; the dialog disables kinds not installed. BigQuery / Snowflake stay out of the image (owner call).
- Connect a database: SSL mode (postgres/redshift/mysql/sqlserver), new coded errors `ssl_failed`, `host_blocked`, `driver_unavailable` (en+es), preview 50 rows, "public addresses only" note + HelpTip, source saved with its first data copy (`snapshot: true`).
- Links: Google Drive, OneDrive personal, SharePoint, Dropbox converted to download links; Box / iCloud / Notion / folders answer `url_provider_unsupported`; sign-in pages answer `url_login_required`. Link stored encrypted (`config.refresh_url_secret`, masked everywhere).
- `pycaret_server/data_refresh.py::refresh_data_source(db, ds, user_id=, trigger=)` (reusable by SCHEDPRED): copies data, hash (order-insensitive for databases), no version when unchanged, history with keep-N file pruning, schema diff (added / removed / renamed / type), breaking changes held on schedule (`schema_policy` pause|accept), accept endpoint, failure recording with one notice per outage, plan checks (rows, bytes, storage, schedule interval). Runs now read the active snapshot (`runs/dispatch.py`); retraining ignores held versions.
- Schedule: reuses `ScheduledJob` kind `dataset_refresh` and the worker handler; `GET/PUT /data-sources/{id}/auto-refresh` (hourly/daily/weekly/off), follow-ups on change: guarded retrain of deployments, pipeline re-run, drift check. Webhooks `data_source.changed`, `data_source.refresh_failed` and email to the schedule creator.
- UI: "Keep this data up to date" card on the data source page (last refreshed / checked, next run, frequency, follow-ups, history with column changes, held-version banner, linked pipelines and deployments), version chips; en+es, HelpTips.

## Tests (VPS)
- pytest, commit `HEAD` at run `drf2`: test_data_refresh 32 passed; test_connections_new_kinds_api 39 passed; test_connect_errors 25; test_error_codes 7; test_session33_phase9_schedules 2; test_data_import_api 44; test_billing 26 passed (12 skipped); test_drift_alerts_retraining 40.
- test_egress_wiring: all 25 tests error at setup because its autouse fixture imports `pymysql`, which the test image lacks (pre-existing, not caused here; one assertion in it was updated to `host_blocked`, not runnable on this image).
- vitest/tsc/eslint ALL: see final message (label `drfci1`).

## Not verified
Dockerfile build (no docker here); real MySQL/SQL Server/Oracle connections and TLS modes (mocked); OneDrive/SharePoint/Dropbox/Drive links against the real services (URL rewrite unit-tested only); the MySQL "verify" mode checks the certificate chain, not the host name (the connection dials a pinned IP).

## Decisions for the owner
1. BigQuery / Snowflake not in the image (+~150 MB if wanted).
2. msodbcsql18 is Microsoft proprietary, installed at image build (EULA via `ACCEPT_EULA=Y`).
3. A scheduled change that removes/renames/retypes columns is held by default; added columns pass.
4. Retrain on new data needs the deployment's own guarded-retrain schedule.
5. SCHEDPRED also adds a migration: two heads will exist at merge; chain `d1a7f3c5e9b2` after theirs or vice versa.
6. Plain uploads are not refreshable (nothing to fetch).
