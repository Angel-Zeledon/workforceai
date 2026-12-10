# design-datarefresh: real data connectors with automatic refresh (2026-11-29)

Owner: "almost no small business has its data in a clean CSV; without connectors every retrain is manual work".
Branch `feat/studio-v2-datarefresh`, worktree `sv2-datarefresh`, on migration head `b3e7c1a9d5f2`.

## 0. Inventory (what is true in the code today, before this task)

Legend: UI = works end to end from the web app; API = only through the REST API; MISSING = not there.

| Piece | State |
|---|---|
| Drivers: postgres, mysql, sqlserver, oracle, redshift, bigquery, snowflake, http JSON, csv/excel/parquet upload | code exists, `datasources/*_driver.py`; all go through `sql_guard` (single read-only SELECT, row cap `sql_query_max_rows`, timeouts) and the egress guard (`security/egress.guard_sql_engine`: no private / loopback / metadata addresses unless the operator sets `ALLOW_PRIVATE_EGRESS`) |
| Create connection + secret, test, list tables, preview, register as data source | UI (Add data > Database tab: kind picker, host/port/db/user/password-as-secret, "Test connection", table or SQL query, preview 10 rows, save) |
| Coded connection errors | API+UI for `auth_failed`, `host_unreachable`, `timeout`, `database_not_found`, `permission_denied`, `invalid_config`, `unknown` (en+es). MISSING: SSL errors, "address not allowed" (egress), "driver not installed" |
| SSL options on the form | MISSING (only SQL Server has `encrypt` / `trust_server_certificate` in the driver, not in the form) |
| Preview rows | UI shows 10 (API allows 50) |
| URL import (`from-url`): public CSV/TSV/JSON/Excel/Parquet, GitHub blob, Google Sheets publish + `/edit` share link | UI (Add data > From a link). Stored as a plain `csv_upload` copy: the link is NOT kept, so it cannot be re-fetched. OneDrive / SharePoint / Dropbox / Drive links: MISSING (they return an HTML page, "this is a web page") |
| `POST /data-sources/{id}/refresh` | UI button on the Datasets page. It only **introspects** (schema + 20 sample rows) and writes a `Dataset` version row: no data is copied, so nothing downstream sees new data |
| Using a connector data source in a pipeline / run | **MISSING**. `runs/dispatch.py` refuses every kind except `csv_upload` ("data source kind not yet supported for runs"). A database source can be profiled and analysed (reads live through `read_full`) but cannot be trained on. This is the real gap behind "every retrain is manual work" |
| Schedules (`ScheduledJob`, `scheduler.py`, `api/schedules.py`) | API+UI (Schedules page): `dataset_refresh` kind exists, ticks enqueue a `Job` and the worker handler `_handle_dataset_refresh` repeats the introspect-only refresh. Plan frequency cap (`check_schedule`) enforced. No history, no change detection, no triggers |
| Retrain (`retraining.py`, kind `deployment_retrain`) and drift (`drift_monitor.py`, kind `drift_monitor`) | API+UI, guarded promotion, per deployment. Not connected to data refresh: a refresh never starts either |
| Notifications | webhook events `drift.alert`, `retrain.decision`; email only for drift. Nothing for data |
| Docker image (`infra/docker/Dockerfile.api`) | installs extras `prod` (psycopg, boto3, redis) + `export`, `parquet`, `excel`. **pymysql, pyodbc (and the Microsoft ODBC driver), oracledb, google-cloud-bigquery, snowflake-connector are NOT in the image**, although the UI offers all of them (the test image lacks them too, which is why some driver tests need mocks). Picking MySQL / SQL Server / Oracle in production fails at connection time with an import error |

Conclusion: connection and preview are mostly there; what stops a small business is (a) the drivers that are not in the image,
(b) a database/URL source cannot be trained on and cannot be re-fetched, (c) refresh is introspection only, (d) nothing reacts when data changes.

## 1. Decisions

1. **Image.** Add extras `mysql` (pure Python) and `oracle` (oracledb thin mode, no client) to the image, and the SQL Server stack
   (`pyodbc` extra + `unixodbc` + Microsoft `msodbcsql18` from Microsoft's apt repository, build arg `WITH_MSSQL=1`, switch off with `--build-arg WITH_MSSQL=0`).
   BigQuery and Snowflake wheels are large and both connectors are labelled experimental: they stay out of the image **and the UI says so**:
   `GET /datasource-kinds` now reports `available` per kind (can its driver library be imported in this process?) and the Add data dialog
   disables a kind that is not installed ("not installed on this server") instead of failing at connection time. The image build
   gets a check script (`scripts/check_image_drivers.py`) so a missing driver fails the build, not a customer.
2. **A data source that is not a file is snapshotted.** `pycaret_server/data_refresh.py::refresh_data_source(db, ds, user_id=, trigger=)`
   reads the source in full (database: `driver.read_full` under the existing read-only guard and row cap; URL source: the guarded fetch of
   the stored link), writes a CSV into the workspace's object-store area (`data-sources/<ws>/<uuid>.csv`, the same location rules and
   `authorize_upload` as uploads), and records a `Dataset` version with `content_hash`, schema, row count, bytes, `snapshot_uri`.
   Runs read the **active snapshot**: `runs/dispatch.py` resolves `data_source_path` through `active_snapshot_path(db, ds)`; a database
   source without snapshot gets its first one on first use. This is the function SCHEDPRED (scheduled predictions) must call to get
   fresh data: `refresh_data_source(db, ds, user_id=..., trigger="schedule")` returns a `RefreshResult` (never raises for "unchanged").
3. **Unchanged data creates no new version.** The hash is the SHA-256 of the CSV bytes for files / links and an order-insensitive row
   hash for databases (a table without ORDER BY would otherwise "change" every hour). Same hash: only `last_checked_at` moves.
4. **Schema changes are detected on every new snapshot** (added / removed / renamed (heuristic: same type + similar name or same position) /
   type changed, types compared by family: number, text, boolean, date). A **breaking** change = removed, renamed or type changed.
   A scheduled refresh with a breaking change is **held** (`Dataset.status = "held"`): stored and visible, not active, nothing is
   retrained on it, the owner is notified, and "Use this version" (accept) activates it. Added columns are not breaking. Policy
   `schema_policy = "pause"` (default) or `"accept"` in the schedule spec. Manual refresh always accepts (the person asked).
5. **Triggers after a changed refresh** (schedule spec `on_change`): `retrain_deployment_ids` (starts the existing **guarded**
   `start_retrain`, so nothing is promoted unless it wins; the deployment needs its `deployment_retrain` schedule, the UI offers only those),
   `rerun_pipeline_ids` (plain run of the pipeline recipe, no promotion), `drift_check` (runs `check_drift` for linked deployments).
   Never fired for unchanged or held snapshots.
6. **Scheduling reuses `ScheduledJob` / `scheduler.py`.** Kind `dataset_refresh` is kept (target = data source id). New friendly endpoint
   `PUT /data-sources/{id}/auto-refresh` (hourly / daily / weekly / off) creates or updates the single schedule row of the source and runs the
   same plan check (`check_schedule`: min interval of the plan). One schedule per source (409 otherwise). Limits: plan interval, dataset
   rows / bytes / storage on every snapshot (`dataset_rows_limit`, `plan_limit`), snapshot keep count (default 5, max 20, files beyond it
   are deleted, metadata rows stay), URL download cap = the smaller of server and plan caps.
7. **Notifications**: webhook events `data_source.changed` (schema changed or held) and `data_source.refresh_failed` (first failure and when
   the error code changes; consecutive failures counted in `refresh_failures`), plus an email to the schedule's creator. No new user switch:
   configuring auto-refresh with "notify me" on (default) is the opt-in.
8. **Links**: `url_fetch.normalise_url` learns Google Drive file links, OneDrive personal (share API content link) and SharePoint /
   OneDrive for Business share links (`download=1`), Dropbox (`dl=1`). Box, iCloud, Notion, and any link that needs sign-in answer with the
   coded error `url_login_required` / `url_provider_unsupported` ("not supported yet" or "turn on 'anyone with the link'") instead of "this is a web page".
   The normalised link is stored encrypted in `config.refresh_url_secret` (masked in every response) so the source can be re-fetched.
9. **SSL**: `config.ssl_mode` in `default | require | verify` for postgres/redshift (`sslmode`), mysql (`ssl_*` options) and sqlserver
   (`Encrypt` / `TrustServerCertificate`). New coded connection errors `ssl_failed`, `host_blocked` (egress policy), `driver_unavailable`.
10. **Egress**: unchanged policy, now said in the UI ("only public addresses are reachable from this service; the operator can allow private ones").

## 2. Data model (migration `d1a7f3c5e9b2`, on top of `b3e7c1a9d5f2`, reversible, Postgres + SQLite)

`datasets`: `content_hash` (str 64, null), `schema_changes` (JSON, null), `trigger` (str 16, null: manual / schedule / first_use / create),
`status` (str 12, default `active`: `active` | `held`).
`data_sources`: `last_refresh_at` (datetime), `last_checked_at` (datetime), `last_refresh_status` (str 16: ok / error), `last_refresh_error`
(str 64: stable code), `refresh_failures` (int, default 0).
Schedule spec (`ScheduledJob.spec`, kind `dataset_refresh`): `{keep, schema_policy, notify, on_change: {retrain_deployment_ids[], rerun_pipeline_ids[], drift_check}}`.

## 3. API (all coded errors en+es, OpenAPI described, same auth patterns)

- `POST /data-sources/{id}/refresh` (editor+, SQL role for SQL kinds, demo blocked from schedules only): now a real snapshot refresh; body of the
  old response (the dataset) plus `refresh: {status: unchanged|updated|held, changed, schema_changes, breaking}`.
- `GET /data-sources/{id}/auto-refresh`: `{refreshable, reason?, schedule: {frequency, enabled, next_run_at, last_run_at, last_status, ...}, settings, last_refreshed_at, last_checked_at, last_refresh_status, last_refresh_error_code, history: [last 20 snapshots], linked: {pipelines, deployments}}`.
- `PUT /data-sources/{id}/auto-refresh` (workspace admin, like schedules): `{frequency: hourly|daily|weekly|off, hour?, weekday?, keep?, schema_policy?, notify?, on_change?}`.
- `POST /data-sources/{id}/datasets/{dataset_id}/accept`: activates a held snapshot.
- `GET /datasource-kinds`: adds `available` and `unavailable_reason`.
- `POST /workspaces/{ws}/data-sources/from-connection`: takes the first snapshot so the new source is trainable at once (a failure there is a coded error and nothing is saved).
- `POST /workspaces/{ws}/data-sources/from-url`: keeps the (encrypted) link; response unchanged.
- webhook events `data_source.changed`, `data_source.refresh_failed`.

## 4. UI (en + es, HelpTips, 375 px, light + dark)

- Add data > Database: SSL select, "preview 50 rows", egress note, unavailable kinds disabled, new coded errors.
- Add data > From a link: provider hints (Google Sheets, Drive, OneDrive, SharePoint, Dropbox) and the sign-in message.
- Data source page (Datasets): new "Keep this data up to date" card: last refreshed / last checked, next refresh, frequency picker, what to do
  on change (retrain deployments, re-run pipelines, drift check), history table with row counts and schema changes (added / removed /
  renamed / type), held snapshot banner with "Use this version", linked pipelines and deployments.

## 5. Open questions for the owner

- BigQuery / Snowflake are not in the image (size, experimental). Add `--extra bigquery --extra snowflake` to the Dockerfile if they are wanted (+~150 MB).
- `msodbcsql18` is Microsoft proprietary software installed at image build time (licence accepted via `ACCEPT_EULA=Y`).
- Snapshot files count against plan storage; default keep 5.
- Retrain from a refresh needs a `deployment_retrain` schedule on the deployment (its guard, margin and timeout live there).
