# Task sdc: security fixes for data connectors and data sources (P-DC)

- Worktree `.worktrees/sv2-sdc`, branch `feat/studio-v2-sdc`, base `38ee22fa`.
- Not pushed or merged.
- Commits:
  - `738a8628` fix(api): scope data-source locations, secrets and connector reads (audit P-DC)
  - `4721bd0a` docs: release notes for the P-DC security fixes
- Findings fixed: DC-1, DC-2, DC-5, DC-6, DC-7, DC-8.
- DC-3 and DC-4 (SSRF, BigQuery ADC) are left to snet, as agreed.
- `runs/orchestrator.py` was not touched. No migrations.

## Fixes

### DC-1 (Critical): arbitrary file read through a forged upload path

- `create_connection` refuses the upload kinds with 400. `register_connector`, `create_connection` and `_target_config` strip the server-only keys `path`, `stored_path`, `uri`, `connection_id` and `source` (`datasources/uploads.py` `strip_server_only_keys`).
- Connection routes (tables, preview, test, from-connection) go through `_get_connection`, which refuses upload-kind rows left over from before the fix.
- `read_upload_bytes`, `open_upload` and `upload_stamp` honour only server-issued locations (`check_upload_location`):
  - a direct child of `artifact_dir/data-sources/`, resolved, so `..` and symlinks cannot escape;
  - an `s3://<bucket>/data-sources/<name>` key;
  - a `.csv` file in the bundled samples tree.
- Anything else raises a generic error, and the location is only logged.
- `api/plots.py` `_load_dataset_frame` reads a file only for upload kinds.

### DC-2 (Critical): secrets bound to an attacker-chosen endpoint or across workspaces

- New `check_secret_binding` (`api/connections.py`): the secret must be in the same workspace (otherwise 400), and the caller must be a workspace admin or the secret's creator (otherwise 403).
- It is used on connection create and on git repository create and patch.
- Resolvers check the workspace before decrypting: `decrypt_workspace_secret` in `_resolve_secret` and in `list_connection_tables`, and `git/service.py` `_resolve_pat`.
- `resolve_datasource_secret` is replaced by `resolve_datasource_read(db, ds) -> (config, secret)`:
  - The endpoint comes from the linked Connection at read time. Only `table`, `query`, `schema` and `dataset` come from the DataSource.
  - There is no secret when the linked connection belongs to another workspace or another kind.
  - Callers updated: profile, refresh, analyses, and the two worker paths.
- `connection_id` is written only by `register_datasource_from_connection`.

### DC-5: forged URIs used to delete arbitrary objects

- `delete_upload` removes only `data-sources/<uuid>.<ext>` objects, and never a sample.
- The delete route and `storage/purge.py` keep any object that another row still names (`upload_is_shared`).
- Purge collects locations only from upload-kind rows.

### DC-6: configs and sample rows returned to every member

- `datasources/redaction.py` `redact_config` masks the following in every Connection and DataSource response:
  - HTTP `headers` values;
  - credential-looking keys;
  - credential-looking `params`.
- The stored config is unchanged and key names stay visible. **Note:** masking applies to all roles, not only non-editors. No UI reads these values (Connections.tsx only shows `k=v`).
- Dataset `sample_rows` are returned only to `SQL_RUN_ROLES`, in the list and refresh responses.

### DC-7: raw read errors returned to the client

- Upload read failures and the profile CSV failure now return generic messages, and the detail is logged.

### DC-8: connector reads not bounded

- HTTP driver:
  - Responses are streamed through `_send_capped`.
  - `MAX_RESPONSE_BYTES` (64 MB) applies to the whole walk, across all pages.
  - A declared `Content-Length` over the cap is refused early.
- SQL drivers: table-mode `read_full` of Postgres, Redshift, MySQL, SQL Server, Oracle, Snowflake and BigQuery goes through the guarded path (read-only, time-bounded, `sql_query_max_rows`).
- Storage quota: `billing/plans.py` `_dataset_bytes` counts `Dataset.byte_count` where `snapshot_uri` is set.

## Tests

- New `services/api/tests/test_security_datasources.py` (31 tests). All 29 that reproduce a scenario failed before the fix and pass after. The other 2 check that existing behaviour is kept.
- Updated fixtures:
  - `test_upload_object_store.py`, `test_datasource_driver_excel_parquet.py`, `test_session33_phase9_schedules.py` and `test_account.py` now place uploads under `artifact_dir/data-sources/`, with uuid names where deletion is expected.
  - `test_datasource_driver_snowflake.py` and `test_datasource_driver_bigquery.py`: table-mode `read_full` now expects the row-capped, guarded SQL.
- Passing, run two files at a time with `PYCARET_TEST_TIMEOUT_FACTOR=3`:
  - security plus upload object store;
  - connections new kinds plus data source uploads API;
  - every driver test (http, excel/parquet, postgres, mysql, mssql, oracle, snowflake, bigquery, redshift) plus datasource integration;
  - account, phase9 schedules, phase9 finish, billing, plots endpoints, llm advisories, quickstart sample, drift alerts, session25, storage.
- Extra pairs (recommendations/profile_signals_api, llm_pipeline_suggestion/llm, project_roles/batch_predictions): see the addendum at the end.
- The full suite was not run.
- `ruff check` and `ruff format` are clean.

## Open items and coordination

- **Residual risk:**
  - A row forged before the fix can still name another tenant's real `data-sources/<uuid>` upload and read it, because upload keys carry no workspace.
  - Deletion through such a row is blocked.
  - Closing the read path fully needs workspace-prefixed keys, or recording upload ownership, plus a migration or cleanup of existing forged rows.
- **Merge overlap with snet:**
  - `datasources/http_driver.py`: `_request` now calls `_send_capped` instead of `client.request`. The egress guard should hook around that line, or inside `_send_capped`.
  - `bigquery_driver.py`: only `read_full` changed.
- **Merge overlap with saz (AZ-1):** `git_repos.py` create and patch, and `connections.py` / `data_sources.py` role checks. I did not add write-role gating: viewers can still create secrets and connections, and that is AZ-1's job. The secret-binding check is independent of it.
- **Release notes:** six lines (5 `FIXED`/`SECURITY` and 1 `TESTS`) at the end of the Studio v2 "Fixed" list. Other packages adding lines in the same place will conflict trivially.
- **Not touched:** `runs/plans.load_csv` still includes the path in its ValueError text. The path is validated now, so it can only echo the caller's own row.

## Addendum: extra pairs

All three extra pairs passed:

- recommendations_api / profile_signals_api: 23 passed.
- llm_pipeline_suggestion / llm: 38 passed.
- project_roles / batch_predictions: 52 passed.
