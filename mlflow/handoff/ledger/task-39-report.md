# Task 39 report: unified "Add data" (upload + database)

Branch feat/studio-v2-t39 (worktree sv2-t39).

## What changed
- `DataSourcesSection`: one "Add data" CTA (header + empty state) opening `AddDataDialog`; list now shows all data-source kinds (not only csv_upload); delete uses an in-app `Dialog` (no window.confirm).
- `AddDataDialog` (SegmentedControl: Upload a file | Connect a database).
  - Upload: drop zone + picker for .csv/.xlsx/.xls/.parquet, routed by extension to `/upload`, `/upload-excel`, `/upload-parquet`; upload progress bar (axios onUploadProgress); server messages shown (413 size cap); Excel/Parquet "extra not installed" mapped to a clear message (422 or openpyxl/pyarrow text). Excel: API has no pre-upload sheet listing and the sheet is fixed at upload, so UI states "read from their first sheet" (no picker).
  - Database: connector chips from `GET /datasource-kinds` with Experimental badge (upload kinds hidden), reuse existing connection or create inline (password stored as encrypted Secret, linked by id), Test connection, table picker or SQL query (not for http), preview first rows + row count, register as data source.
- `ConnectionForm.tsx` + `connectionForm.helpers.ts`: per-kind schemas/secret handling extracted from `Connections.tsx` and shared (added schemas for oracle, redshift, snowflake, bigquery; Connections page now also supports inline new password). `MaturityBadge` moved there.
- API gap (small, tested): `POST /workspaces/{ws}/connections/{id}/preview` (table or query, limit 1-50) and `from-connection` now accepts `query` instead of `table`. Test: `test_preview_and_register_by_query`.

## Verification
- API: `test_connections_new_kinds_api.py` 7 passed; ruff check + format clean.
- Web: typecheck, lint (0 warnings) clean; new tests AddDataDialog (13) and DataSourcesSection (3) pass with pristine output; full `npm test` and `npm run build` see summary in reply.

## Concerns
- `Connections.tsx` still uses window.confirm for connection delete (outside this task's scope).
- Preview and SQL query rely on each driver's `introspect`/`query` config; only postgres paths read in detail, other drivers untested against live services.
- Hand-rolled secret name `<connection>-password`; collision with an existing secret name would surface the API error.

## Release-notes text
ADDED: Data step "Add data" dialog: upload CSV, Excel (.xlsx/.xls) or Parquet files with a drop zone and upload progress, or connect a database (any registered connector, Experimental badge for unverified kinds), test the connection, pick a table or write a SQL query, preview rows and register it as a data source.
ADDED: `POST /workspaces/{ws}/connections/{id}/preview`; `data-sources/from-connection` accepts a SQL `query`.
CHANGED: Data sources list shows every kind of source; connection form shared between the Connections page and the Data step; data-source delete confirmation uses an in-app dialog.
TESTS: AddDataDialog, DataSourcesSection, preview API.

---

# Fix round 1 (review findings)

## Changes
1. Critical, SQL query path. New `services/api/pycaret_server/datasources/sql_guard.py` (no new dependency: a small lexer instead of sqlparse, so no ADR needed):
   - `validate_readonly_query`: rejects comments (`--`, `/* */`, `#`), any `;` outside a literal (including a trailing one), anything not starting with SELECT/WITH, and INSERT/UPDATE/DELETE/MERGE/TRUNCATE/DROP/ALTER/CREATE/GRANT/REVOKE/COPY/CALL/EXEC/EXECUTE/INTO/OPENROWSET/OPENQUERY/OPENDATASOURCE/XP_CMDSHELL/DBLINK outside string literals and quoted identifiers (so DELETE inside a CTE is caught). Backslash is deliberately not an escape. 20 000 char cap. Dialect-aware for `[ident]` (SQL Server) and `$$` (Postgres).
   - Used by every driver's `_resolve_query`, so preview, from-connection (API pre-validates, 422) and snapshot (`read_full`) share it.
   - Preview/introspect: `SELECT * FROM (<q>) AS _pc_src LIMIT n` (Oracle `FETCH FIRST n ROWS ONLY`; SQL Server unwrapped and bounded with `fetchmany`, no row count); snapshot reads are capped at `sql_query_max_rows` (setting, default 1 000 000, error when exceeded; only the database is asked for cap+1 rows).
   - Sessions (query path only): Postgres `SET TRANSACTION READ ONLY` + `SET LOCAL statement_timeout`; Redshift same with `SET statement_timeout`; MySQL `SET SESSION TRANSACTION READ ONLY` + `max_execution_time`; Oracle `SET TRANSACTION READ ONLY` + call_timeout; Snowflake `STATEMENT_TIMEOUT_IN_SECONDS` + login/network timeouts; BigQuery result timeout (SELECT jobs cannot modify data); SQL Server `connect_args timeout` (no session read-only available: best effort, validation only). connect timeouts everywhere (settings `sql_connect_timeout_seconds` 10, `sql_query_timeout_seconds` 120). Never committed (rollback + close).
2. Role check: preview, test, tables and from-connection now require `SQL_RUN_ROLES` = workspace admin roles (owner/admin/project_admin) + ml_engineer, data_scientist, member. The repo had no role gate for connections (any member). viewer and service_account get 403. Superusers pass.
3. Errors from drivers are mapped to fixed client messages (`_safe_error`); the raw detail is logged server-side. Also applied to the stored `last_test_error`.
4. Excel/Parquet "not installed" detection now matches the real 400 messages ("Missing optional dependency", "Unable to find a usable engine", "No module named"); the dead 422 and 413 branches are removed. Corrupt-file 400 shows the server text, never "isn't installed".
5. Add-data connection flow: secret + connection are created, tested, and deleted again if the test fails (or if connection creation fails), so retries do not stack duplicates; same secret cleanup in the Connections page dialog.
6. `_target_config` pops `query` when a table is chosen (and vice versa); sending both is 422.
Minors: Pydantic payload models (`PreviewPayload`, `FromConnectionPayload`, query max 20 000); client-side 64 MB pre-check (mirrors `_MAX_UPLOAD_BYTES`); `errorMessage` now handles FastAPI list-shaped 422 detail; duplicate preview column names rendered by index; DB-flow test sped up with fireEvent and default timeout restored; BigQuery now offers an optional service-account JSON key (the Connections page never offered a secret for it; the driver uses the secret as that key and falls back to server credentials).

## Commands and output
- `uv run --package pycaret-server pytest services/api/tests/test_sql_guard.py test_connections_new_kinds_api.py test_datasource_driver_{mysql,mssql,oracle,redshift}.py -q`: 105 passed. An earlier run including the postgres, snowflake, bigquery and integration driver tests passed before I touched the four sqlite-based driver tests (which now stub session guards).
- `uv run ruff check` + `ruff format --check` on touched Python files: clean.
- `cd apps/web && npm run typecheck && npm run lint`: clean. AddDataDialog + DataSourcesSection tests: 23 passed, pristine. Full `npm test` under heavy machine load showed timeouts in AuditLogViewer, PipelineStudioList, RunResults, NewExperiment (unrelated files, rechecked in isolation; see reply).

## Known limits
- SQL Server and (partly) BigQuery lack a database-enforced read-only session; they rely on validation plus a read-only DB role. Table-based sources are unchanged (identifiers are quoted by the driver). Row cap and session guards apply to query sources only.

---

# Fix round 2 (adversarial re-review: write bypasses)

Defense in depth: a strict per-dialect lexer **and** driver-level single-statement enforcement, read-only / time-bounded transactions that are always rolled back, and least-privilege guidance where the engine has no read-only session.

## Changes
1. **Lexer** (`datasources/sql_guard.py`, rewritten, fail-closed; `dialect` is now required and must be a SQL kind):
   - Rejects any backslash anywhere; control characters; non-ASCII outside quotes; `--`, `/* */`, `#`, `//` comments; `;`.
   - T-SQL `[ident]`: rejects `]]` and any quote char inside, and unterminated brackets. `$` rejected on Postgres/Redshift/Snowflake (dollar quoting, `SYSTEM$`, variables). Oracle `q'...'` / `nq'...'` rejected. BigQuery: doubled / triple quotes rejected (its `''` is not an escape). Backticks only on MySQL/BigQuery. `{}` (ODBC escapes) rejected on SQL Server/MySQL.
   - Paren depth tracked: rejected when it goes below zero or does not end at zero (wrapper break-out).
   - Forbidden words extended (COMMIT, ROLLBACK, BEGIN, START, SET, RESET, DECLARE, USE, RESTORE, BACKUP, KILL, SHUTDOWN, DBCC, DENY, RECONFIGURE, WAITFOR, RECEIVE, SEND, LOCK, DO, EXPORT, LOAD, UNLOAD, UNDROP, PUT, REMOVE, SET_CONFIG, UESCAPE, LOAD_FILE, GET_LOCK, VACUUM, ANALYZE, LISTEN/NOTIFY, PREPARE, ...) plus prefixes DBLINK, POSTGRES_FDW, XP_, SP_, LO_, PG_TERMINATE / CANCEL / RELOAD / READ / ROTATE / SWITCH / LS_ / FILE / ADVISORY / ..., QUERY_TO_XML, DBMS_, UTL_, SYSTEM$. Quoted names used as a call (`"set_config"(`, `"pg_catalog"."set_config"(`) are checked too; quoted column names are not. `FOR SHARE / FOR KEY SHARE / FOR NO KEY UPDATE` rejected.
   - SQL Server: leading `WITH`, top-level `ORDER BY` without TOP/OFFSET, `WITH (` table hints and lock-hint words, and any `SELECT` that does not start the query / a subquery / follow UNION|EXCEPT|INTERSECT (T-SQL needs no `;`) are rejected with clear messages.
   - Documented restrictions (module docstring): `#>` / `#>>` rejected (use `->` chains or `jsonb_extract_path`); the derived-table wrapper needs unique, named columns (clear error mappings added).
2. **Driver-level enforcement** (`fetch_query_rows` now runs on the raw DBAPI connection):
   - Postgres/Redshift: user SQL is executed with psycopg `prepare=True` (extended protocol). Verified on psycopg 3.3.3 against Postgres 16: plain `execute` and `execute(sql, ())` both use the simple protocol and ACCEPT `SELECT 1; SELECT 2`; `prepare=True` raises "cannot insert multiple commands into a prepared statement". No params are sent, so `%` is not a placeholder (tested with `LIKE 'n%'`).
   - Every user-SQL execution (sample and COUNT) gets its own transaction: guards (`SET TRANSACTION READ ONLY`, `SET LOCAL statement_timeout`) run, then the query, then rollback; the COUNT re-asserts the guards in a fresh transaction (finding 4). Never committed.
   - MySQL: `prepare_raw_connection` refuses a connection whose `client_flag` has `CLIENT.MULTI_STATEMENTS` (or has no int flag).
   - SQL Server: `SELECT TOP (n) * FROM (<q>) AS _pc_src` and `COUNT_BIG(*)` over the derived table (row count now available); pyodbc per-statement `conn.timeout = qt` (fails closed if it does not stick); `SET LOCK_TIMEOUT`; transaction always rolled back.
   - Oracle: FETCH FIRST + `SET TRANSACTION READ ONLY` + `call_timeout` (python-oracledb 4.0.2 exposes `Connection.call_timeout`, verified).
   - Snowflake: `cur.execute(sql, num_statements=1, timeout=qt)`, `autocommit=False`, rollback; STATEMENT_TIMEOUT kept.
   - BigQuery: dry run first (`dry_run=True`, no cache) and require `statement_type == "SELECT"` (SCRIPT / DML / DDL rejected before anything runs); `maximum_bytes_billed` (new setting `sql_bigquery_max_bytes_billed`, default 10 GiB) on the dry run and the real job, plus `job_timeout_ms`; the false "SELECT jobs cannot modify data" comment is gone.
   - Engines: `NullPool` in all SQL drivers (`sql_guard.guarded_engine` for queries, `_sql_common.make_engine` for table paths).
3. **API** (finding 5): `POST /data-sources/{id}/refresh` requires the SQL role for database kinds; refresh, profile (`data_sources.py`) and analyses (`analyses.py`) map driver errors through `safe_driver_error` (QueryRejected / RowCap pass through as 422 with our own text). New error mappings: duplicate column names, unnamed computed columns, SQL Server ORDER BY in a derived table, BigQuery bytes-billed limit. Also found and fixed: `analyses._resolve_df` loaded any data source by an id from the request body without a workspace check (`/analyses/run-once`, `/analyses/{id}/run`), so a user of another workspace could run a SQL source; it now calls `_require_access`.
4. **UI**: the connector form shows a least-privilege hint for SQL Server, BigQuery and Snowflake (`readOnlyLoginHint`).

## Probes (scratchpad probe.py + probe2.py), after the fix
- probe2.py: 9/9 rejected. T-SQL `]]` smuggles (3) -> "']]' inside a [bracketed identifier] is not allowed"; BigQuery / MySQL / Snowflake / Postgres backslash smuggles (4) -> "Backslashes are not allowed"; `dblink_exec` -> rejected (DBLINK prefix); paren break-out `SELECT 1 AS a) AS q, (SELECT 2 AS b` -> "unmatched closing parenthesis".
- probe.py: 138 cases, 111 rejected, 27 accepted. Accepted by design: benign reads / literals (`'/*'`, `'it''s'`, backticked `a;b`, `[a;b]`, keywords inside literals or identifiers, CTEs, ORDER BY / LIMIT, `TOP 5 ... ORDER BY` on T-SQL, Snowflake `AT(OFFSET => ...)`) and contained functions: `pg_sleep`, `generate_series`, MySQL `SLEEP` / `BENCHMARK` (statement timeout / max_execution_time); `nextval` / `setval` (verified on Postgres 16: "cannot execute nextval()/setval() in a read-only transaction"); `pg_notify` (allowed in a read-only transaction but only delivered on COMMIT; we roll back); MySQL `@a := 1` (session variable, connection closed); Oracle `my_autonomous_tx_fn()` (residual, least privilege).
- All 120 rejected probes are must-reject cases in `test_sql_guard.py::test_reviewer_probes_are_rejected`; the 27 accepted ones are in `test_neutralised_probes_still_wrap_cleanly` (asserts they stay inside one derived table).

## Tests and commands
- `uv run --package pycaret-server pytest services/api/tests/test_sql_guard.py -q` -> 261 passed. Covers probes per dialect, lexer cases, and fake-DBAPI tests: guarded transaction per execution, COUNT re-guarded after rollback, `prepare=True` only for user SQL, SQL Server wrapper + pyodbc timeout (fatal if it does not stick), Oracle call_timeout, MySQL MULTI_STATEMENTS refusal, NullPool, BigQuery dry-run rejection of SCRIPT / DELETE / CTAS / None with only the dry run sent, bytes cap on all four BigQuery jobs, Snowflake `num_statements=1` + rollback.
- Same plus `test_datasource_driver_{mysql,mssql,oracle,redshift,postgres,bigquery,snowflake}.py` -> 326 passed (the sqlite-backed driver tests stub the raw-connection hooks).
- Real databases: `docker compose -p sv2t39-it -f infra/docker/docker-compose.integration.yml up -d --wait` (Postgres 16, MySQL 8.4), then `uv run --package pycaret-server pytest services/api/tests/test_datasource_integration.py -m integration -q` -> 18 passed, 2 skipped (the two Postgres-only tests on the MySQL param). New tests: with the lexer monkeypatched to a no-op, `SELECT 1 AS a) AS q; COMMIT; DELETE FROM <t>; SELECT * FROM (SELECT 1 AS b` fails at the driver on Postgres ("cannot insert multiple commands into a prepared statement") and MySQL (syntax error, multi-statements off), and all 5 rows remain; a SELECT calling a DELETE-ing SQL function fails with "read-only transaction" and rows remain; `pg_sleep(5)` with a 1 s timeout fails with "statement timeout"; `%` survives. Containers stopped afterwards (`down -v`).
- `uv run --package pycaret-server pytest services/api/tests/test_connections_new_kinds_api.py -q` -> 22 passed (new: refresh role gate 403 viewer / 201 admin; refresh, profile and run-once sanitise driver text, 422 passthrough for QueryRejected; run-once by an outsider -> 403 and the driver is never called). An earlier run of test_connections_new_kinds_api + test_api + test_signup + test_upload_object_store + test_pipeline_specs_api (before the analyses access fix and new API tests) -> 76 passed.
- `uv run ruff check` + `ruff format` on touched Python: clean. Web: `npx vitest run src/components/connectionForm.helpers.test.ts` -> 2 passed; `npx tsc --noEmit -p .` exit 0; `npx eslint --max-warnings 0` on the three touched files exit 0.

## Residual risk
- SQL Server, Snowflake and BigQuery have no read-only session the server can force; a user-defined function with side effects (and an Oracle autonomous-transaction function) can still write. The mitigation is a least-privilege, read-only login / role / service account (UI hint and release notes).
- Redshift's extended-protocol support was not verified against a real cluster (same psycopg `prepare=True` path as Postgres). SQL Server, Oracle, Snowflake and BigQuery paths are verified with fakes only.

## Release-notes text (fix round 2)
FIXED (security): SQL-query data sources could be made to write on Postgres/Redshift, BigQuery and SQL Server through quoting mismatches (backslash escapes, T-SQL `]]`) and parenthesis break-out. The query check is now strict per database (no backslashes, dollar or q-quotes, comments, unbalanced parentheses, transaction / session / admin keywords or side-effecting functions), and every driver also refuses a second statement (Postgres/Redshift extended protocol, MySQL without multi-statements, Snowflake `num_statements=1`, BigQuery dry run must report a single SELECT, SQL Server derived table). Each preview, count and snapshot runs in its own read-only (where supported), time-bounded transaction that is always rolled back.
ADDED: `sql_bigquery_max_bytes_billed` setting (default 10 GiB) for BigQuery query sources; SQL Server per-statement query timeout.
CHANGED: SQL Server, Snowflake and BigQuery connections used for SQL queries must use a least-privilege read-only login / role / service account (the connector form says so). Postgres `#>` / `#>>`, `$`, backslashes, and T-SQL CTEs / ORDER BY without TOP are not accepted in data-source queries.
FIXED: `POST /data-sources/{id}/refresh` requires the SQL-running role for database sources; refresh, profile and analysis routes no longer return raw driver error text; analyses check that the caller belongs to the data source's workspace.
TESTS: reviewer bypass probes as must-reject cases; driver-level multi-statement, read-only and timeout tests on real Postgres and MySQL.

---

# Fix round 3 (re-review of round 2)

## Changes
1. **[Important] Numbers glued to words** (`sql_guard._lex`): a numeric literal is now lexed as one token, `(?:[0-9]|\.[0-9])(?:[0-9A-Za-z_$.]|(?<=[eE])[+-])*`, and must fully match `(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?` (plus `0x[0-9A-Fa-f]+` on SQL Server/MySQL only); anything else is rejected ("'1e1DELETE' is not a valid number. Put a space between a number and the next word..."). This closes `1e1DELETE`, `0x1DELETE`, `1.e1UNION`, `1e1SELECT`, `1e1WAITFOR`, `1e+1DELETE`, `.5e1DROP`, `1DROP`, which hid keywords and defeated the T-SQL SELECT-start check. Only ASCII blanks are trimmed now (` `, NBSP, `\x0b` at either end are rejected instead of silently stripped).
2. **Prefixes only as calls**: side-effecting prefixes (`lo_`, `dbms_`, `utl_`, `pg_read...`, `dblink`, ...) are rejected only when the name is called or qualifies a call (`name(`, `pkg.fn`), so columns like `lo_count`, `utl_rate`, `dbms_id` work. T-SQL keeps `sp_` / `xp_` rejected anywhere (procedures run without parentheses; quote as `[sp_x]`). Exact keywords used as column names get a hint to quote them in the dialect's style (`"start"`, `` `load` ``, `[use]`). On Postgres/Redshift/MySQL a keyword after a period (`a.load`) is accepted (always an identifier there) unless it is called. Added: `PG_TRY_ADVISORY`, `PG_STAT_RESET`, `PG_STAT_STATEMENTS_RESET`, `HTTPURITYPE` / `DBURITYPE` / `XDBURITYPE` prefixes; T-SQL `WRITETEXT`, `UPDATETEXT`, `READTEXT`, `SETUSER`, `REVERT`, `RAISERROR`, `THROW`, `PRINT`, `GOTO`, `OPENXML`.
3. **Oracle hint**: `readOnlyLoginHint('oracle')` asks for a read-only user without EXECUTE on UTL_HTTP / HTTPURITYPE-style packages and says a read-only transaction does not stop autonomous-transaction functions; release notes below.
4. **Consistent gate**: `GET /data-sources/{id}/profile` (`_require_profile_access`) and analyses `_resolve_df` now require the SQL-running role for database kinds, the same as refresh/preview (file sources keep plain membership). Viewers get 403 and the SQL is never run.
5. **Encoding + URLs**: `connect_args` pins `client_encoding=utf8` (psycopg) and `charset=utf8mb4` (pymysql); `prepare_raw_connection` refuses to run user SQL unless `conn.info.encoding` is UTF-8 / `conn.charset == "utf8mb4"`. Every SQL driver's `_build_url` now returns `sqlalchemy.engine.URL.create(...)` via `_sql_common.build_sql_url`: no string re-parsing (user/password need no escaping), host must be a plain hostname/IP, database/service/SID names are limited to `[A-Za-z0-9_.$#-]`, port must be 1-65535, and the SQL Server ODBC driver name is validated (no `;{}`), so `?charset=sjis`, `options=-c ...`, `host=... dbname=...` and ODBC `;Encrypt=no` injections are rejected. Driver tests compare `render_url(url)`.

## Probe3 (scratchpad probe3.py)
159 cases: 80 rejected, 79 accepted. All digit-glued probes are rejected on every dialect (also must-reject tests across all 7 dialects). New rejections include `pg_try_advisory_lock`, `pg_stat_reset`, `HTTPURITYPE(...)`, T-SQL `WRITETEXT/UPDATETEXT/READTEXT/PRINT/RAISERROR/THROW/REVERT/SETUSER/OPENXML`. The false-positive probes `SELECT sp_x, lo_count, xp_total FROM t` and `SELECT utl_rate, dbms_id FROM t` (Postgres) are now accepted; `start, comment`, `set, use` etc. are rejected with a quoting hint. The remaining accepted ones are benign reads, functions contained by timeout / read-only / rollback (pg_sleep_for, txid_current, MySQL *_POS_WAIT), or engine-specific reads that a least-privilege login governs (BigQuery EXTERNAL_QUERY runs read-only on the external DB, Snowflake RESULT_SCAN, Oracle XMLTYPE). Worst-case lexing time for 20 000-char pathological inputs: 0.16 s.

## Tests and commands
- `uv run --package pycaret-server pytest services/api/tests/test_sql_guard.py test_datasource_driver_{postgres,mysql,mssql,oracle,redshift,bigquery,snowflake}.py -q` -> 445 passed (new: glued numbers x 7 dialects, well-formed numbers, hex per dialect, ASCII-only trimming, prefixes as calls only, quoting hints, qualified keyword columns, T-SQL statements without `;`, encoding pin + refusal for SJIS/GBK, URL-part injection for host / database / service_name / sid / port across all URL drivers, URL objects built from parts, ODBC driver name).
- `uv run --package pycaret-server pytest services/api/tests/test_connections_new_kinds_api.py -q` -> 22 passed + the new `test_profile_and_analyses_rerun_sql_only_for_the_sql_role` (viewer 403 on profile and run-once with the driver never called; member 200 on both) passed on rerun after stubbing `run_analysis` (the first run failed only because the test fed invalid t-test params into the real procedure).
- Real DBs (to prove the encoding asserts hold on live connections): `docker compose -p sv2t39-it ... up -d --wait`, `pytest services/api/tests/test_datasource_integration.py -m integration -q` -> 18 passed, 2 skipped; containers removed (`down -v`).
- Web: `npx vitest run src/components/connectionForm.helpers.test.ts` -> 2 passed; `npx tsc --noEmit -p .` exit 0; `npx eslint --max-warnings 0` on the three touched files exit 0. `ruff check` + `ruff format --check` on the 15 touched Python files: clean.

## Residual risk
- Unchanged from round 2: SQL Server, Snowflake, BigQuery (and Oracle autonomous-transaction functions) depend on a least-privilege read-only login. Database names with spaces or other punctuation are now rejected (quote-free names only); existing connections with such names need renaming or a follow-up.

## Release-notes text (fix round 3)
FIXED (security): numbers glued to keywords (`1e1DELETE`, `0x1DELETE`) could hide statements from the SQL-query check; numbers are now read as whole tokens and malformed ones rejected. Connection host / database / port values can no longer inject driver options (URLs are built from parts and validated), and Postgres / MySQL connections that run user SQL are pinned to UTF-8 / utf8mb4.
CHANGED: profiling or analysing a database data source re-runs its SQL and now needs the same role as refresh (workspace viewers get 403). Function-name rules only apply to calls, so columns such as `lo_count` work; reserved words used as column names must be quoted (the error says how). Oracle connections used for SQL queries should use a read-only user without EXECUTE on UTL_HTTP / HTTPURITYPE-style packages (a read-only transaction does not stop autonomous-transaction functions); the connector form says so.
TESTS: reviewer probe3 cases (glued numbers on every dialect, false positives, URL injection, encoding pin).

---

# Fix round 4 (re-review of round 3) — commit ccf281d5 on feat/studio-v2-t39

## Changes
1. **[Important] Qualified-keyword regression** (`sql_guard._lex` / `validate_readonly_query`): `_Tok.lead` replaced by `_Tok.qualified` + `_Tok.end`. A word is exempt from the keyword list (Postgres / Redshift / MySQL only, and only when not called) iff the character right before it is `.` AND the previous token is a word or quoted identifier that ends exactly at that `.`. Numbers and string literals add no token, so `1. INTO`, `a=1. LOCK`, `'x'.INTO`, `(a).INTO` are not qualified; blanks on either side of the period (`a. INTO`, `a .INTO`) are not qualified either (MySQL reads `a. INTO` as the keyword). `*` before the period is deliberately NOT treated as a qualifier (`t.*.INTO` rejected; no legitimate query needs it). New must-reject test `test_keyword_after_a_number_or_a_spaced_period_is_rejected`: 14 queries x 7 dialects (all reviewer cases plus `a .INTO`, `a . INTO`, `1.5. INTO`, `'x'.INTO`, `.5 .INTO`, `1.e5 INTO @v`, `(a).INTO`, `* .INTO`, `t.*.INTO`). Accepted (Postgres/Redshift/MySQL): `t.load`, `t.lo_count`, `a.export`, `db.schema.table`, `t.into`, `"t".load`, `` `t`.load ``; `t.load(1)` still rejected.
2. **[Minor] IPv6 hosts** (`_sql_common.checked_host`): hostnames / IPv4 match the old regex; otherwise brackets are stripped and the rest must parse with `ipaddress.IPv6Address`; it is returned bare and normalised (`[::1]` -> `::1`, `2001:DB8::10` -> `2001:db8::10`). **Zone ids are rejected** (`fe80::1%eth0`, `[fe80::1%eth0]`): the text after `%` is free-form and link-local DB targets are not a supported use. Tests assert `url.host` and what SQLAlchemy hands psycopg / pymysql (`host='::1'`) and pyodbc (`Server=::1,1234;`). Unbalanced brackets, `[db.internal]`, `:::` rejected.
3. **[Minor] Database names** (`checked_database`): only blank names and control characters (C0, DEL, C1, incl. NUL / newline) are rejected. `my db`, `Ventas Año`, `my-db`, `analytics.prod`, `a;b` accepted on Postgres / MySQL / SQL Server. `test_hostile_database_names_stay_inert` asserts the rendered driver input: psycopg `make_conninfo` gives `dbname='x options=-csearch_path=evil'` and `conninfo_to_dict` has no `options`; pyodbc string has `Database={db;Encrypt=no};` and the real `Encrypt=yes`; `{x}` -> `Database={{x}}};`; pymysql gets `database='x?charset=sjis'` with no `charset` kwarg from it. Oracle service names and SIDs keep the strict `[A-Za-z0-9_.$#-]` check (they go into a TNS descriptor; the SID path now calls `checked_name` explicitly).
4. **[Nit]** "If it is a column name, quote it" is shown only for names where quoting helps (bare T-SQL `sp_` / `xp_` names); quoted calls (`"lo_import"(...)`, `"pg_catalog"."set_config"(...)`) and unquoted calls get no hint (test `test_quote_hint_only_when_quoting_would_help`). `DatasetExploreModal` shows `errorMessage(profile.error)` (server `detail`), with a vitest case for a 403 AxiosError.

## Probe flip table (probe.py + probe2.py + probe3.py + 12 round-4 cases x 7 dialects; 414 validate calls; runner `scratchpad/r4_flip.py`, compare `scratchpad/r4_cmp.py`)
Accepted counts: base dbc5c7ec 156, HEAD f3820b56 163, new ccf281d5 139.

| Transition | Count | Cases |
|---|---|---|
| rejected at base -> accepted now | 9 | only the intended round-3 false-positive fixes: probe3 `SELECT a.load, a.export, a.import FROM t a`, `SELECT sp_x, lo_count, xp_total FROM t`, `SELECT utl_rate, dbms_id FROM t` (postgres); `SELECT a.export FROM t a` and `SELECT t.load, t.lo_count FROM t` on postgres / redshift / mysql |
| rejected at HEAD -> accepted now | 0 | — |
| accepted at HEAD -> rejected now | 24 | the round-4 regression cases on postgres / redshift / mysql: `1. INTO OUTFILE`, `a=1. INTO @v`, `a=1. LOCK IN SHARE MODE`, `a. INTO OUTFILE ... FROM t a`, `1. INTO newt`, `a .INTO newt`, `(a).INTO newt`, `t.*.INTO newt` |

## Commands and output
- `uv run --package pycaret-server pytest services/api/tests/test_sql_guard.py -q` -> 498 passed (after `ruff format`: 498 passed).
- `uv run --package pycaret-server pytest services/api/tests/test_datasource_driver_{postgres,mysql,mssql,oracle,redshift,bigquery,snowflake}.py -q` -> 65 passed.
- `uv run --package pycaret-server pytest services/api/tests/test_connections_new_kinds_api.py -q` -> 23 passed (83 deprecation warnings), 193 s.
- `uv run ruff check services/api/pycaret_server/datasources services/api/tests/test_sql_guard.py` -> All checks passed; `ruff format --check` -> 18 files already formatted.
- Web: `npx vitest run src/components/DatasetExploreModal.test.tsx` -> 4 passed; `npx tsc --noEmit -p .` exit 0; `npx eslint --max-warnings 0` on the two touched files exit 0.
- Docker not started (no live-DB behaviour changed: lexer, URL parts and a UI message only).

## Residual risk
- SQL Server with a bare IPv6 host (`Server=::1,1433`) is what SQLAlchemy renders; not verified against a real ODBC driver. IPv6 zone ids are unsupported by design.
- Database names are now passed through with any printable character; safety rests on the drivers' own quoting (psycopg conninfo quoting, SQLAlchemy pyodbc brace quoting, pymysql handshake), which the tests pin for the current versions (SQLAlchemy 2.0.49, psycopg 3.3.3).
- Unchanged: SQL Server / Snowflake / BigQuery (and Oracle autonomous-transaction functions) depend on a least-privilege read-only login.

## Release-notes text (fix round 4)
FIXED (security): `1. INTO ...` / `a. INTO ...` (a period after a number, or with a space after it) were treated as a qualified column name on Postgres / Redshift / MySQL and slipped past the SQL-query check; only a word glued to `name.` is now treated as a column.
FIXED: IPv6 connection hosts (`::1`, `[::1]`) work again (zone ids such as `%eth0` are not supported); database names may contain spaces and non-ASCII letters again (only control characters are refused); the dataset explorer shows the server's error message.
TESTS: round-4 probes as must-reject cases on every dialect; rendered driver connection strings for hostile database names.

---

# Follow-up: identifier quoting — commit 75b68c64 on feat/studio-v2-t39

## Changes
1. **[Important] BigQuery table mode** (`bigquery_driver.py`): `_table_ref` now validates every part before building `` `project.dataset.table` ``: project id `(?:[a-z0-9][a-z0-9.-]*:)?[a-z0-9][a-z0-9-]{0,62}` (lowercase, digits, `-`, optional legacy `domain.com:` prefix); dataset `[A-Za-z0-9_]{1,1024}`; table: BigQuery's rule (Unicode categories L*, M*, N*, Pc, Pd, Zs only; not blank; at most 1024 UTF-8 bytes). So a backtick, backslash, quote, period, `;` or control character can never reach the SQL. `list_tables` validates project / dataset too. Table-mode `introspect` and `read_full` now go through `_run_user_select` like query mode: dry run first (must report `statement_type == "SELECT"`, else `QueryRejectedError` and nothing else runs), `maximum_bytes_billed` on the dry run and the real job, `job_timeout_ms`. Introspect uses the same `limited_select` / `counted_select` wrappers. Table-mode `read_full` has no row cap, same as the other drivers' table reads. **Behaviour change:** a full-table BigQuery read larger than `sql_bigquery_max_bytes_billed` (10 GiB by default) now fails instead of running.
2. **[Minor] Snowflake `list_tables`**: `SHOW TABLES IN` quotes database / schema with `_quote_ident`, which rejects an embedded `"` and (new) any control character. This runs before the connection is opened.
3. **[Nit]** `Datasets.tsx` "Refresh failed" and `Connections.tsx` (tables, register, save errors) use `errorMessage()`. Other `(x as Error).message` sites outside this scope are unchanged (GitRepositories, Secrets, QueueAdmin, ExperimentTrialsCard).

## Tests
- `test_datasource_driver_bigquery.py`: the fake client now handles `job_config`, dry runs and `statement_type`. New tests: table-mode `read_full` sends a dry run and then the real job, both with the bytes cap; table-mode introspect gives dry, real, dry, real, all capped and all wrapped in `_pc_src`; a `SCRIPT` dry run in table mode is rejected after only the dry run; 19 break-out identifiers rejected (`` t`; DROP TABLE `p.d.x `` in each of table / dataset / project, plus backtick, `.`, quotes, `;`, backslash, NUL, newline, blank, 1025 chars, `d-x`, `Proj`, ...); valid names accepted (`my-project-123`, `example.com:my-project`, `Ventas Año`, `daily-orders 2024`, `表_1`); `list_tables` validates the dataset.
- `test_datasource_driver_snowflake.py`: 5 hostile database / schema configs rejected, and nothing is executed.

## Commands and output
- `uv run --package pycaret-server pytest services/api/tests/test_datasource_driver_bigquery.py services/api/tests/test_datasource_driver_snowflake.py -q` -> 53 passed.
- `uv run --package pycaret-server pytest services/api/tests/test_sql_guard.py -q` -> 498 passed.
- `uv run ruff check` + `ruff format --check` on the 4 touched Python files -> clean (after `ruff format` on bigquery_driver.py).
- Web: `npx tsc --noEmit -p .` exit 0; `npx eslint --max-warnings 0 src/pages/Connections.tsx src/pages/Datasets.tsx` exit 0; `npx vitest run src/pages/ConnectionsMaturity.test.tsx` -> 2 passed. No existing test renders the Datasets or Connections pages, so there is no direct UI test for the message change.

## Residual risk
- The BigQuery paths are verified with fakes only. Project ids that break the documented rule (uppercase, underscores) are now rejected.

## Release-notes text (follow-up)
FIXED (security): BigQuery table data sources built a backtick-quoted table reference without checking the names, and table reads skipped the dry-run SELECT check. Project / dataset / table names are now validated, and table reads use the same guarded path as queries (one SELECT, bytes-billed cap). Snowflake table listing no longer interpolates unchecked database / schema names.
CHANGED: BigQuery table reads are subject to `sql_bigquery_max_bytes_billed`.
FIXED: the Datasets and Connections pages show the server's error message instead of a generic HTTP status text.
