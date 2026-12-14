# Task 39 follow-up review: identifier quoting (ccf281d5..75b68c64)

**Verdict: Approved.** No Critical or Important findings. All three follow-up issues are closed. The findings below are Minor and Nit and can wait for a later cleanup.

Scope: `bigquery_driver.py`, `snowflake_driver.py`, `Connections.tsx`, `Datasets.tsx`, and the two driver test files. The worktree is `sv2-t39`.

## Verification of the three issues

### 1. BigQuery table-mode break-out: closed
- `_table_ref` (`bigquery_driver.py:150-161`) checks every part before it builds the backtick reference. The checks use `fullmatch`, so a trailing `\n` cannot slip past them. They use no `re.I`, and their ASCII-only classes stop the case-folding tricks `ı`, `İ` and `K` (Kelvin sign), which were tested and rejected.
- The table rule allows L*, M*, N*, Pc, Pd and Zs. The backtick (Sk), the fullwidth backtick U+FF40 (Sk), backslash, quotes, `.` and `;` (all Po) are excluded. So are Cc, Cf (zero-width characters, BOM), Zl and Zp (U+2028/2029), and Cs (surrogates). I ran a probe on every code point in the allowed categories under NFC, NFKC and NFKD. No normalised form produces a backtick, backslash, quote, `;` or control character. The only hit is `.`, from the enclosed numbers U+2488–U+249B (see finding 5).
- **Inputs probed**: `t`; DROP …`, the dataset and project variants, U+02CB (accepted: it is Lm and is not a backtick to the BigQuery lexer), a combining mark straight after the opening quote (harmless), NBSP (accepted, valid), blank, more than 1024 bytes, `a:b:c`, `p:`, `-p`, `EXAMPLE.com:p`. All are handled correctly.
- **Dots inside names**: a table payload `a.b.c` becomes `schema=a, table=b.c` in `_target_config`, and `_checked_table` then rejects it. Datasets reject `.` too. A dot can never add a path segment.
- **Where the check runs**: validation happens where the SQL is built, not at the API. Configs from the generic data-sources create endpoint, from register-from-connection and from preview all pass through it.

### 2. Snowflake `SHOW TABLES IN`: closed
- `_quote_ident` is applied to both database and schema before `_connect` runs (`snowflake_driver.py:123-129`). In a Snowflake double-quoted identifier only `"` ends the quoted text, and there is no backslash escape. Rejecting `"` (and therefore the `""` escape form) closes the break-out. Rejecting C0 and DEL characters is extra defence on top of that.
- Cost: real object names that contain `"` cannot be listed. That is acceptable.
- The tests confirm that nothing reaches `cur.execute` for the five hostile configs.

### 3. Raw error objects in the web pages: closed
- `Datasets.tsx:81`, `Connections.tsx:265`, `:338` and `:468` now call `errorMessage()`. It returns the FastAPI `detail` (a string, or validation `msg`s joined together), else `err.message`. No `(x as Error)` remains in either file.

### Guarded BigQuery table path
- `_run_user_select` (`bigquery_driver.py:72-100`) works like this:
  - The dry run sets `dry_run=True, use_query_cache=False, maximum_bytes_billed=max_bytes`.
  - The statement type must be exactly `"SELECT"`; anything else raises `QueryRejectedError` before the real job.
  - The real job sets `maximum_bytes_billed` and `job_timeout_ms`.
  - The result call has its own `timeout`.
- Both table-mode `read_full` (`:244`) and `introspect` (`:217-221`) now go through this path. `test_read_full_runs_the_resolved_query`, `test_table_mode_introspect_is_dry_run_checked_and_capped` and `test_table_mode_rejects_a_non_select_dry_run` assert the order dry → real, the bytes cap on every job, and that a SCRIPT result stops after the dry run.

### Query path: no regression
- Query mode's `read_full` is unchanged.
- Query mode's `introspect` used to run in its own branch, which this commit removed. It now runs the same `_resolve_query` → `limited_select` / `counted_select` → `_run_user_select` sequence. `resolve_user_query` still validates first, and a query still wins over a table.
- `test_connection` still runs a constant `SELECT 1`.

### Legacy domain-prefixed project ids: acceptable cost, not a functional break
The premise needs a correction: domain-prefixed ids are **not** rejected. `_PROJECT_OK` accepts `example.com:my-project`, and a test covers it.

What is rejected is uppercase letters, underscores, and ids that start with `-`. GCP never issues project ids like that, so no real project is locked out.

The backtick form `` `example.com:proj.ds.t` `` is the syntax BigQuery documents for domain-scoped projects.

### Test run
`uv run --package pycaret-server pytest services/api/tests/test_datasource_driver_bigquery.py services/api/tests/test_datasource_driver_snowflake.py -q` → **53 passed**.

## Findings

1. **Minor: table-mode preview and introspect now fail for tables larger than `sql_bigquery_max_bytes_billed` (10 GiB by default).**
   - Where: `bigquery_driver.py:217-221`.
   - Cause: BigQuery bills `SELECT * … LIMIT 20` for the full columns it scans, so the 20-row preview of a table over 10 GiB now fails with the bytes-billed message. Before this commit it worked, but it billed the whole table.
   - The report documents this as intended. It is safe, but it hurts the "Add data" preview for large warehouses.
   - Fix: in table mode, read the sample with `client.list_rows(ref, max_results=n)` and the row count with `client.get_table(ref).num_rows`. Both are free and run no SQL, so they add no injection surface. `_run_user_select` would then stay for query mode and for table `read_full` only.

2. **Minor, pre-existing and outside this diff: Browse → Register / Preview fails for a BigQuery connection that has no `dataset` set.**
   - Where: `connections.py:201-205` and `bigquery_driver.py:152`.
   - Cause: `list_tables` returns `ds.table`. `_target_config` splits that into `schema` and `table`, but the BigQuery driver reads `dataset`, so it raises "needs … dataset". This only works today when the connection already has a dataset configured.
   - Fix: in `_target_config`, write `dataset` when `c.kind == "bigquery"`, or have `_table_ref` fall back to `config.get("schema")` (it would still go through `_checked_dataset`). Add a test for registration from a connection without a dataset.

3. **Minor: the clear messages for invalid names never reach the user.**
   - Where: `connections.py:491-492` and `data_sources.py:610-613`.
   - Cause: `_checked_*` raise `DatasourceDriverError`. `safe_driver_error` passes through only `QueryRejectedError` and `RowCapExceededError`, so the user sees "Could not preview. See the server log for details."
   - Fix: raise `sql_guard.QueryRejectedError`, which is safe to pass through and gives a 422. Or add a dedicated, server-written error subclass to the pass-through list.

4. **Nit: a lone surrogate in the table name (for example `"t\ud800"`) raises `UnicodeEncodeError` from `name.encode("utf-8")`, not `DatasourceDriverError`.**
   - Where: `bigquery_driver.py:136`.
   - The generic `except Exception` handlers catch it, so nothing leaks and it is not a bypass.
   - Fix: run the category `all(...)` check before the byte-length check. Cs fails the category check, so the surrogate is rejected cleanly.

5. **Nit: U+2488–U+249B (category No) become `N.` under NFKC.**
   - This only matters if BigQuery applied NFKC to identifiers before splitting the path, and it does not. No normalisation form reaches a backtick, quote, backslash or control character.
   - No action needed. Optionally exclude `No` from the allowed table categories.

6. **Nit: project id error text and regex looseness.**
   - Where: `bigquery_driver.py:118` and `:109`.
   - The error text does not mention that a `domain:` prefix is allowed.
   - The regex also accepts `p-` and `a..b:p`. These are harmless: they are not valid ids, BigQuery rejects them, and they cannot break out.

7. **Nit: tests.**
   - Add U+FF40, U+2028, U+200B and lone-surrogate cases to `test_table_ref_rejects_identifiers_that_could_break_out`.
   - The `errorMessage` change in the web pages has no render test (the report says so).
   - Raw `(x as Error).message` remains in 8 other files outside this scope: BackupRestoreCard, ExperimentTrialsCard, PredictTester, Analyses, ExperimentTemplates, GitRepositories, QueueAdmin and Secrets. It should be tracked separately.
