# P3 report: data connectors (T39 parked minors)

Worktree `.worktrees/sv2-p3`, branch `feat/studio-v2-p3`, base 9530a970. Nothing was pushed or merged. `orchestrator.py` was not touched.

## Commits
- `bf3fc3da` fix(api): clear 422 messages for invalid connection and table names
- `2dc1b003` fix(api): BigQuery table preview via list_rows, browse without default dataset (includes the release notes)

## Changes
1. **BigQuery previews of tables over 10 GiB** (task-39 follow-up finding 1). The fix is in `bigquery_driver.py`.
   - Table-mode `introspect` now calls `client.get_table(TableReference)`.
   - When `table_type == "TABLE"`, it reads the sample with `client.list_rows(table, max_results=n, timeout=…)` and `.to_dataframe(create_bqstorage_client=False)`.
   - It takes `row_count` / `byte_count` from the table metadata.
   - No SQL job runs, so nothing is billed and there is no injection surface.
   - Views and external tables can't be read with `tabledata.list`. They, and every other non-`TABLE` type, still take the dry-run-checked, bytes-capped `_run_user_select` path.
   - Query mode and table `read_full` are unchanged.
   - The `TableReference` is built from the checked parts by the new `_table_reference`, so the path string is never re-parsed. This also works for the `example.com:proj` form.
   - Names are checked before the client is built.
2. **Browse → Register / Preview without a default dataset** (finding 2).
   - In `connections._target_config`, BigQuery now stores `dataset.table` as `dataset` + `table`; other kinds still use `schema`.
   - The driver's new `_table_parts` falls back to `schema`, which fixes sources registered before this change.
3. **Clear message for invalid names** (finding 3).
   - New `sql_guard.InvalidNameError(QueryRejectedError)`. All existing handlers pass it through as a 422 with the server's own text.
   - Used by:
     - the BigQuery project / dataset / table checks; their messages now name the bad value, truncated to 200 characters, and the project message mentions the `domain:` prefix (Nit 6)
     - a BigQuery table that has no dataset (the message explains how to fix it)
     - `_quote_ident` in the Postgres, MySQL, SQL Server, Oracle and Snowflake drivers (the old text was "invalid identifier"; it now says "cannot be used: it contains …")
     - `_sql_common` `checked_host`, `checked_name`, `checked_database`, `checked_port` and `checked_odbc_driver`
   - Also fixed (Nit 4): a lone surrogate is now rejected by the category check before `encode()` runs.

## Tests
These were run with `uv run --package pycaret-server --extra postgres --extra mysql --extra bigquery pytest … -q -p no:cacheprovider`, two files at a time. The BigQuery client was a fake and no cloud calls were made.

| Files | Result |
|---|---|
| `test_sql_guard.py` + `test_datasource_driver_bigquery.py` | 550 passed, including the real-package `_table_reference` / `_client` tests |
| `test_connections_new_kinds_api.py` + `test_datasource_integration.py` | 27 passed, 20 skipped (5 new BigQuery API tests) |
| mssql + mysql driver tests | 19 passed, 1 skipped |
| oracle + postgres driver tests | 17 passed, 1 skipped |
| redshift + snowflake driver tests | 21 passed, 1 skipped |

- Without the extras, 5 tests in `test_sql_guard.py` fail with `ModuleNotFoundError` (pymysql / psycopg). That is the environment, not this change.
- `ruff check` and `ruff format --check` are clean on the touched files.

New tests:
- **Driver:** the list_rows path runs no SQL, previews a 50 GiB table and honours `max_results`; a VIEW falls back to the guarded path; query mode never lists rows; the `schema` fallback; a missing dataset gives `InvalidNameError`; break-out cases U+FF40, U+2028, U+200B and a lone surrogate (Nit 7).
- **API:** a connection with no dataset runs preview, register and refresh on `ds2.events`; a bad table, a bad dataset or a missing dataset gives a 422 with a clear message and no BigQuery call.
- **sql_guard:** `_quote_ident` in each driver and the `_sql_common` checks raise `InvalidNameError`, and `safe_driver_error` passes it through.

## Concerns
- `test_connection` returns its error as a string, so a bad host / port still shows the generic "connect" text there.
- The row count for a table with an active streaming buffer comes from metadata, so it can lag slightly.
- No web changes: the messages are server-side English, the same as the existing `QueryRejectedError` texts.
- The pre-existing unformatted migration `20261111_1500_…add_external_deployments.py` was left as it is.
