# Sub-project D — Additional data source connectors — implementation plan

Companion to `docs/superpowers/specs/2026-07-18-data-connectors-design.md`.
Read that first for the "why"; this is the "in what order, what file".

## Step 0 — refactor for reuse (no behavior change)

- `pycaret_server/datasources/postgres_driver.py`: extract
  `_build_url(config, secret_value, default_port=5432)` (already exists,
  just add the parameter) and `DEFAULT_PORT: int = 5432` class attribute
  on `PostgresDriver`; every call site in the class passes
  `default_port=self.DEFAULT_PORT`. Existing `kind="postgres"` behavior
  unchanged (default port stays 5432).
- Add a small shared helper module
  `pycaret_server/datasources/_sql_common.py` with:
  - `jsonable(v)` — the `_jsonable` coercion duplicated in csv/postgres
    drivers, deduplicated for the new SQL drivers.
  - `columns_from_dataframe(df)` — the "build the `columns` list with
    dtype/nullable/sample" loop duplicated across drivers.
  This is additive; csv/postgres drivers keep their own inline copies
  (not touching working code) but every *new* driver uses the shared one.

## Step 1 — Excel + Parquet upload drivers

1. `pycaret_server/datasources/excel_driver.py` — `ExcelUploadDriver`,
   `kind = "excel_upload"`. `_read_bytes` identical pattern to
   `csv_driver.py`. `introspect`/`read_full` call
   `pd.read_excel(io.BytesIO(blob), sheet_name=config.get("sheet_name", 0))`.
   `list_tables` opens `pd.ExcelFile(io.BytesIO(blob)).sheet_names`.
2. `pycaret_server/datasources/parquet_driver.py` — `ParquetUploadDriver`,
   `kind = "parquet_upload"`. `pd.read_parquet(io.BytesIO(blob))`.
   `list_tables` returns `[config.get("name") or config.get("path") or "parquet"]`
   (one file, like CSV).
3. Register both in `factory.py`.
4. `api/data_sources.py`: add `POST .../data-sources/upload-excel` and
   `POST .../data-sources/upload-parquet`, mirroring `upload_csv` (stream
   to disk with the same `_MAX_CSV_BYTES` cap — rename the constant's
   usage site, not its name, to avoid an unrelated diff — sample with
   pandas, store `config`). `dataset_profile()` needs NO changes — its
   existing generic (non-`csv_upload`) branch already calls
   `get_driver(ds.kind).read_full(...)`, which now resolves for these two
   kinds.
5. Tests: `services/api/tests/test_datasource_drivers_excel_parquet.py` —
   round-trip through the actual driver (write a small df to a temp
   file, then `introspect`/`read_full`/`list_tables`); skip cleanly via
   `pytest.importorskip("openpyxl")` / `pytest.importorskip("pyarrow")`
   if the extras aren't installed. Also an API-level test through the two
   new upload routes + `/profile`.

## Step 2 — MySQL + HTTP

1. `pycaret_server/datasources/mysql_driver.py` — `MySQLDriver`,
   `kind = "mysql"`. URL: `mysql+pymysql://user:pw@host:port/database`.
   `list_tables` queries `information_schema.tables` filtered by
   `table_schema = :database`, returns `f"{database}.{table}"`.
   `introspect`/`read_full` mirror Postgres's `_resolve_query` pattern
   (own copy — MySQL identifier quoting uses backticks, not double
   quotes, so it can't literally share Postgres's `_quote_ident`).
2. `pycaret_server/datasources/http_driver.py` — `HttpApiDriver`,
   `kind = "http"`. Lazy `import requests` inside each method. Header
   construction: `{**headers, auth_header: f"{auth_scheme} {secret}"}` if
   `auth_scheme` set, else `{**headers, auth_header: secret}` if
   `secret_value` and no scheme, else just `headers`. `records_path`
   dot-traversal helper `_extract_records`. `list_tables` returns
   `[config.get("name") or config["url"]]`. `test_connection` performs
   the GET and checks `response.ok`.
3. Register both in `factory.py`.
4. Tests:
   - `test_datasource_driver_mysql.py` — `_build_url` string test +
     monkeypatched-`create_engine` tests for `list_tables` (spy
     connection, assert exact SQL/params) and `introspect`/`read_full`
     (real in-memory SQLite wired in via the monkeypatch, portable
     `config["query"]`).
   - `test_datasource_driver_http.py` — monkeypatch `requests.request`;
     cover: happy path with `records_path`, happy path with no path (body
     already a list), missing-path error, non-list-at-path error, auth
     header construction with/without scheme.

## Step 3 — SQL Server + Redshift

1. `pycaret_server/datasources/mssql_driver.py` — `SqlServerDriver`,
   `kind = "sqlserver"`. URL built manually (pyodbc needs the driver name
   + TLS flags in the querystring, `urllib.parse.quote_plus`d). Schema
   defaults to `"dbo"`. `list_tables` queries
   `INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = :schema`.
2. `pycaret_server/datasources/redshift_driver.py` — `RedshiftDriver(PostgresDriver)`,
   `kind = "redshift"`, `DEFAULT_PORT = 5439`. That's the entire file
   modulo the module docstring explaining the reuse.
3. Register both in `factory.py`.
4. Tests:
   - `test_datasource_driver_mssql.py` — URL-builder test (assert driver
     name gets querystring-encoded, `Encrypt`/`TrustServerCertificate`
     flags appear) + monkeypatched-`create_engine` `list_tables` spy
     test.
   - `test_datasource_driver_redshift.py` — asserts `RedshiftDriver().kind
     == "redshift"`, default port is 5439 via `_build_url`, and that
     `list_tables`/`introspect` behave identically to Postgres's (same
     monkeypatch-`create_engine` technique, reusing the Postgres test's
     fake-engine helper).

## Step 4 — Oracle + BigQuery + Snowflake

1. `pycaret_server/datasources/oracle_driver.py` — `OracleDriver`,
   `kind = "oracle"`. URL: `oracle+oracledb://user:pw@host:port/?service_name=...`
   (or `/sid` path form if `sid` given instead of `service_name`).
   `list_tables` queries `all_tables` filtered by `owner = :schema`
   (`schema` defaults to `user.upper()`).
2. `pycaret_server/datasources/bigquery_driver.py` — `BigQueryDriver`,
   `kind = "bigquery"`. `_client(config, secret_value)` helper lazily
   imports `google.cloud.bigquery` + `google.oauth2.service_account`,
   builds a `Client` from the service-account JSON in `secret_value` (or
   falls back to ADC if no secret linked). `list_tables` lists datasets
   (or just `config["dataset"]`) then tables within, returns
   `f"{dataset}.{table}"`. `introspect`/`read_full` run
   `config.get("query")` or a `SELECT *` built from
   `` `project.dataset.table` `` and call `.to_dataframe()`.
3. `pycaret_server/datasources/snowflake_driver.py` — `SnowflakeDriver`,
   `kind = "snowflake"`. `_client(config, secret_value)` helper lazily
   imports `snowflake.connector`, calls `.connect(account=..., user=...,
   password=secret_value, warehouse=..., database=..., schema=...,
   role=...)`. `introspect`/`read_full` execute the query then
   `cursor.fetch_pandas_all()`. `list_tables` runs
   `SHOW TABLES IN DATABASE "{database}"` (or schema-scoped if given).
4. Register all three in `factory.py`.
5. Tests, all via the `_client`-monkeypatch technique (fake
   client/cursor returning canned rows — no real package import needed):
   - `test_datasource_driver_oracle.py` — URL-builder test (service_name
     vs sid forms) + monkeypatched-`create_engine` `list_tables` test.
   - `test_datasource_driver_bigquery.py` — monkeypatch `_client` to
     return a fake `Client` whose `.query(...).to_dataframe()` and
     `.list_datasets()`/`.list_tables()` return canned values; assert
     the driver builds the right fully-qualified table reference and
     shapes `SchemaDescription` correctly.
   - `test_datasource_driver_snowflake.py` — same idea with a fake
     connection/cursor; assert `fetch_pandas_all()`'s result flows
     through unchanged and `list_tables` parses `SHOW TABLES` rows.

## Step 5 — dependency declarations

Add the six new optional extras + `connectors` bundle to
`services/api/pyproject.toml` `[project.optional-dependencies]` (see
design doc §3 for exact table). Do NOT touch `version = ...`. Do NOT run
`uv sync --extra ...` for the heavy ones into the shared worktree venv
unless a quick sanity check is needed — tests must pass without them
installed (see §4 test strategy).

## Step 6 — full verification pass

1. `uv run --package pycaret-server pytest services/api/tests/ -q` —
   full server suite, confirms nothing existing broke.
2. `uv run ruff check services/api/pycaret_server/datasources/ services/api/pycaret_server/api/data_sources.py services/api/tests/` +
   `uv run ruff format --check` on the same paths.
3. Manual smoke: spin up the driver factory in a `python -c` one-liner
   and confirm `list_kinds()` includes all nine new kinds.

## Step 7 — commits

One commit per step above (0 through 5), plus a final commit for the
report file. All on `feature/data-connectors`. No merge/rebase onto
`main`, no push.

## Step 8 — final report

`.superpowers/sdd/data-connectors-report.md` — status, what shipped vs
deferred, test results, ruff results, dependency list for
`DECISIONS.md` follow-up.
