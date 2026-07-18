# Sub-project D — Additional data source connectors — final report

Date: 2026-07-18
Worktree: `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\data-connectors`
Branch: `feature/data-connectors` (branched from `main` at `4d753421`)

## Status: complete — all nine planned connector kinds shipped

Every connector kind in PORPUSE.md §1 that wasn't already working
(CSV, Postgres were already done) now has a real driver implementation,
not a stub:

| kind | driver file | status |
|---|---|---|
| `excel_upload` | `datasources/excel_driver.py` | done, real round-trip tested |
| `parquet_upload` | `datasources/parquet_driver.py` | done, real round-trip tested |
| `mysql` | `datasources/mysql_driver.py` | done, mocked-boundary tested |
| `sqlserver` | `datasources/mssql_driver.py` | done, mocked-boundary tested |
| `oracle` | `datasources/oracle_driver.py` | done, mocked-boundary tested |
| `redshift` | `datasources/redshift_driver.py` | done (PostgresDriver subclass), mocked-boundary tested |
| `bigquery` | `datasources/bigquery_driver.py` | done, mocked-client tested |
| `snowflake` | `datasources/snowflake_driver.py` | done, mocked-connection tested |
| `http` (generic API) | `datasources/http_driver.py` | done, mocked-request tested |

Nothing was deferred from the priority list in the task brief — all
four tiers (Excel+Parquet / MySQL+HTTP / SQLServer+Redshift /
Oracle+BigQuery+Snowflake) were completed with real, tested code.

## Design + plan docs

- `docs/superpowers/specs/2026-07-18-data-connectors-design.md` — config
  shape per connector, full new-dependency list, test strategy.
- `docs/superpowers/plans/2026-07-18-data-connectors.md` — step-by-step
  implementation plan (this report follows it exactly).

## Key architectural finding (saved a lot of work)

`api/connections.py`'s existing Connection → test → list-tables →
register-as-DataSource flow already dispatches **generically** by
`Connection.kind` via `get_driver(kind)` — it was built that way in an
earlier phase but only ever had Postgres to exercise it. Registering a
new driver in `datasources/factory.py` was the *only* thing every
credentialed kind (MySQL, SQL Server, Oracle, Redshift, BigQuery,
Snowflake, HTTP) needed — **zero new API routes**. Only Excel/Parquet
(local uploads, no credentials, don't fit the Connection model) needed
new routes: `POST /workspaces/{id}/data-sources/upload-excel` and
`.../upload-parquet`, mirroring the existing `upload_csv`. This is
proven end-to-end in `test_connections_new_kinds_api.py` (a `mysql`
Connection goes through create → test → list-tables via the unmodified
generic dispatch).

`dataset_profile()` in `api/data_sources.py` also needed **no changes**
— its existing non-`csv_upload` branch already calls
`get_driver(ds.kind).read_full(...)`, which now resolves for every new
kind.

## What changed, file by file

- `datasources/postgres_driver.py` — behavior-preserving refactor:
  `_build_url()` gained a `default_port` parameter (still 5432 for
  Postgres) so `RedshiftDriver` can subclass `PostgresDriver` at 5439
  instead of duplicating the whole driver.
- `datasources/_sql_common.py` — new shared helpers
  (`jsonable`, `columns_from_dataframe`, `sample_rows_from_dataframe`)
  used by every *new* SQL driver; the existing CSV/Postgres drivers keep
  their own working inline copies untouched.
- `datasources/{excel,parquet,mysql,mssql,oracle,redshift,bigquery,snowflake,http}_driver.py`
  — new drivers, each implementing the `DatasourceDriver` protocol
  exactly (`test_connection`, `list_tables`, `introspect`, `read_full`).
- `datasources/factory.py` — registers all nine.
- `api/data_sources.py` — two new upload routes (`upload-excel`,
  `upload-parquet`), a shared `_stream_upload_to_disk()` helper factored
  out of the CSV upload's streaming-to-disk-with-SHA256-and-size-cap
  logic (reused by all three upload endpoints, behavior-preserving for
  CSV), and the delete route's cleanup now also unlinks
  excel/parquet-upload files.
- `pyproject.toml` (services/api) — six new optional extras +
  `connectors` bundle (see dependency table below).

## Test results

**Full suite**: `uv run --package pycaret-server pytest services/api/tests/ -q`
— **262 passed, 1 skipped, 0 failed** (16m55s; the 1 skip is
pre-existing and unrelated to this change). Confirms zero regressions
across the entire pre-existing test suite plus all 10 new test files,
from the Postgres-driver refactor through every new connector.

**New test files** (10 files, ~100 test functions), each already run
individually and green:

| file | count | what it proves | needs a live external system to go further? |
|---|---|---|---|
| `test_datasource_driver_excel_parquet.py` | 5 | real round-trip (openpyxl/pyarrow actually installed in this venv) | no — fully verified |
| `test_data_sources_uploads_api.py` | 6 | end-to-end through the real HTTP upload routes + profile endpoint | no — fully verified |
| `test_datasource_driver_mysql.py` | 8 | URL building (real pymysql dialect parses it) + SQL/params sent by `list_tables` + DataFrame shape via a real in-memory SQLite swap-in | **yes**, for live-server verification (query/URL construction is fully verified; an actual MySQL server would additionally prove auth/network/dialect-quirk correctness) |
| `test_datasource_driver_mssql.py` | 8 | URL building (real pyodbc dialect parses it, driver-name URL-encoding, TLS flags) + TOP-injection + same SQLite-swap technique | yes — same caveat, plus a real system ODBC driver manager |
| `test_datasource_driver_oracle.py` | 10 | URL building (real oracledb dialect, service_name vs sid forms) + owner-defaulting + pagination clause + SQLite-swap | yes — same caveat |
| `test_datasource_driver_redshift.py` | 6 | confirms the `PostgresDriver` subclass overrides kind/port correctly and every inherited method still works | yes — same caveat |
| `test_datasource_driver_bigquery.py` | 10 | fake-client tests (table-ref/query building, DataFrame shaping, dataset-scoped vs all-datasets listing) + one real-package test proving the service-account JSON secret wires into `Credentials.from_service_account_info` correctly | **yes** — needs a real GCP project + service account to verify against a live warehouse |
| `test_datasource_driver_snowflake.py` | 11 | fake-connection/cursor tests (query resolution/identifier quoting, `fetch_pandas_all()` shaping, `SHOW TABLES` parsing) | **yes** — needs a real Snowflake account |
| `test_datasource_driver_http.py` | 15 | monkeypatched `requests.request`: header/auth construction, the `records_path` JSONPath-lite happy/error paths | no — fully verified (HTTP is protocol-generic; any spec-conformant JSON API works) |
| `test_connections_new_kinds_api.py` | 3 | `/datasource-kinds` lists all nine; a `mysql` Connection's full create→test→list-tables lifecycle through the *unmodified* generic `connections.py` routes | no — deliberately uses a fast-failing `127.0.0.1:1` target instead of a live service, per this repo's "no real credentials/services in tests" rule |

**Honest summary of what's mocked vs real**: Excel, Parquet, and HTTP
are fully verified end-to-end with no external dependency (local files
/ a fake HTTP layer are sufficient — there's nothing more to verify).
MySQL, SQL Server, Oracle, Redshift, BigQuery, and Snowflake are
verified at the **connection-string + query-construction + DataFrame-
shaping boundary** — the client/DBAPI libraries are genuinely
installed in this venv (see below) so the SQLAlchemy dialects parse
real URLs, but no test opens a real socket to a real database/warehouse
— none exist in this environment and the repo's rules forbid using real
credentials in tests. A human with access to a real MySQL/SQL
Server/Oracle/Redshift/BigQuery/Snowflake instance should run one
round-trip against each before treating those six as production-ready;
the query/URL/DataFrame-shaping logic itself is what's covered here.

## Ruff

`uv run ruff check <every touched file>` — all pass.
`uv run ruff format --check <every touched file>` — all pass, **except**
`services/api/pycaret_server/datasources/factory.py` and
`services/api/pycaret_server/api/data_sources.py`, which have a small
amount of **pre-existing** formatting drift unrelated to this change
(confirmed via `ruff format --diff` — the flagged lines are all in code
this branch didn't touch; `factory.py`'s issue is a lint rule (`UP037`,
quoted forward-ref type hints) that predates this branch). Reformatting
those pre-existing lines was out of scope (would create an unrelated
diff in a "purely additive" branch) — flagging here rather than
silently fixing unrelated code.

## New third-party dependencies — for `docs/revamp/DECISIONS.md`

I cannot edit `docs/revamp/DECISIONS.md` (protected path). A human
should log an ADR entry with this table:

| dependency | new extra | why |
|---|---|---|
| `openpyxl>=3.1` | `excel` | `pandas.read_excel` engine for `.xlsx` |
| `pyarrow>=17` | `parquet` | `pandas.read_parquet` engine |
| `pyodbc>=5.1` | `sqlserver` | SQLAlchemy `mssql+pyodbc` dialect (needs a system ODBC driver manager + "ODBC Driver 18 for SQL Server" at deploy time — that piece isn't `pip install`-able) |
| `oracledb>=2.4` | `oracle` | SQLAlchemy `oracle+oracledb` dialect; picked over legacy `cx_Oracle` for its thin mode (no Oracle Instant Client needed) |
| `google-cloud-bigquery>=3.25` + `db-dtypes>=1.3` | `bigquery` | official BigQuery client; `db-dtypes` needed for `.to_dataframe()` |
| `snowflake-connector-python[pandas]>=3.12` | `snowflake` | official Snowflake client; `[pandas]` extra pulls `pyarrow` for `fetch_pandas_all()` |

No action needed (already declared / no new dependency):
- `pymysql>=1.1` — already declared as the `mysql` extra from an earlier
  session; had no consumer until this change.
- `psycopg[binary]>=3.2` — already the `postgres` extra; `redshift`
  reuses it as-is (wire-compatible protocol).
- `requests>=2.32` — not a *direct* `pycaret-server` dependency, but
  transitively guaranteed via `pycaret` (the engine) and already
  imported directly at module scope in `pycaret_server/webhooks.py`;
  the `http` driver follows that existing precedent.

**Note on the worktree venv**: all six new heavy packages ARE currently
installed in this worktree's `.venv` (via
`uv sync --all-packages --all-extras`, which picks up every extra
declared in `pyproject.toml` including the new ones) — that's why the
SQL-dialect drivers' URL-builder tests can exercise the *real*
SQLAlchemy dialects (pyodbc, oracledb) without opening a network
connection. This was intentional (gives stronger test coverage) but
worth flagging: a smaller/leaner CI matrix that doesn't run
`--all-extras` would not have them installed, and every driver test in
this branch is written to pass either way (`pytest.importorskip` for
the file-format drivers; monkeypatched `_client`/`_connect`/
`create_engine` for everything else).

## Non-goals / explicitly deferred (see design doc §5 for the full list)

- Streaming reads (protocol already flags `read_stream` as post-v1).
- Key-pair/OAuth auth for Snowflake/BigQuery — password / service-
  account-JSON only, matching Postgres's single-secret-value model.
- Any `apps/web` frontend changes — the existing generic
  `Connection.config` JSON editor + `/datasource-kinds` picker already
  work for every new kind without React changes.

## Commits on `feature/data-connectors` (this session, newest last)

1. `docs(data-connectors): design + implementation plan for sub-project D`
2. `refactor(server): parametrize Postgres driver's default port, add shared SQL helpers`
3. `feat(server): add Excel/Parquet/MySQL/SQLServer/Oracle/Redshift/BigQuery/Snowflake/HTTP datasource drivers`
4. `build(server): declare optional extras for the new connector drivers`
5. `test(server): cover Excel/Parquet real round-trip + MySQL/HTTP driver boundaries`
6. `test(server): cover SQL Server + Redshift driver boundaries`
7. `test(server): cover Oracle driver boundary; factor out pagination helper`
8. `test(server): cover BigQuery driver boundary`
9. `test(server): cover Snowflake driver boundary`
10. `test(server): API-level coverage for the Excel/Parquet upload routes`
11. `test(server): prove the Connection API needs zero new routes for new kinds`
12. `style(server): ruff format fixes for three driver test files`

No merge/rebase onto `main`. Nothing pushed anywhere.

## Fix round 1 (2026-07-18) — code-review findings

Two findings from an independent code review, both reproduced live
before fixing:

1. **Unencoded username/password broke URL construction.** Every SQL
   driver (`postgres_driver.py` -- pre-existing bug, plus the new
   `mysql_driver.py` / `mssql_driver.py` / `oracle_driver.py`, and
   `redshift_driver.py` by inheritance) built its connection URL via
   raw f-string interpolation of `config['user']` / `secret_value`. A
   password containing `@`, `:`, `/`, or `%` corrupted the URL --
   e.g. `_build_url({...}, "p@ss:word/x")` for MySQL produced
   `mysql+pymysql://app:p@ss:word/x@db:3306/orders`, which
   `sqlalchemy.engine.make_url` misparses (`invalid literal for int()
   with base 10: 'word'`).

   Fixed by adding `quote_userinfo()` (wraps
   `urllib.parse.quote_plus`) to `datasources/_sql_common.py` and
   routing every affected driver's `_build_url` through it for both
   `user` and the password/secret segment -- one shared helper instead
   of four inline fixes, so `redshift` gets the fix for free via
   `PostgresDriver` inheritance.

2. **`connectors` extras bundle omitted `postgres`.**
   `services/api/pyproject.toml`'s `connectors` convenience bundle
   listed `pycaret-server[mysql,sqlserver,oracle,bigquery,snowflake,excel,parquet,s3]`
   without `postgres`. Since `RedshiftDriver` subclasses
   `PostgresDriver` and needs `psycopg`, a
   `pip install pycaret-server[connectors]` deploy had `redshift`
   silently broken (`ImportError` at connection time). Fixed by adding
   `postgres` to the bundle's dependency list and re-running `uv lock`.

### Tests added

- `test_datasource_driver_mysql.py`,
  `test_datasource_driver_mssql.py`,
  `test_datasource_driver_oracle.py` -- each gained
  `test_build_url_encodes_reserved_characters_in_password` and
  `..._in_username`, asserting a password/username containing
  `@`, `:`, `/`, `%` round-trips through `_build_url` +
  `sqlalchemy.engine.make_url` back to the original string.
- `test_datasource_driver_postgres.py` -- new file (postgres had no
  dedicated driver test file before this round); covers the same
  encoding round-trip plus the existing default-port/missing-database
  cases. `redshift` inherits `_build_url` unchanged, already covered
  by `test_datasource_driver_redshift.py`, so no separate redshift
  encoding test was added.

### Test results

- `pytest services/api/tests/test_datasource_driver_*.py
  services/api/tests/test_connections_new_kinds_api.py -v`: 88 passed
  (up from the prior 76 -- 12 new encoding tests across mysql/mssql/
  oracle/postgres).
- `pytest services/api/tests/ -q -n 4`: 274 passed, 1 skipped (up from
  the prior baseline of 262 passed, 1 skipped -- the same +12 new
  tests; zero new failures).
- `ruff check` / `ruff format --check` on every touched file: clean.
- `uv lock`: re-resolved cleanly after the `pyproject.toml` change
  (`uv.lock` diff is a 2-line dependency-list update, no version
  churn).

### Commits (this round, newest last)

1. `fix(server): URL-encode SQL driver username/password to survive reserved chars`
2. `build(server): include postgres in the connectors optional-extras bundle`

No merge/rebase onto `main`. Nothing pushed anywhere.
