# Sub-project D — Additional data source connectors — design

Date: 2026-07-18
Branch: `feature/data-connectors`
Scope: PORPUSE.md §1 — CSV, Excel, Parquet, PostgreSQL, MySQL, SQL Server,
Oracle, BigQuery, Snowflake, Redshift, APIs, "cualquier conexión soportada
por PyCaret".

## 0. What already exists (read before this)

- `pycaret_server/datasources/base.py` — the `DatasourceDriver` Protocol:
  `kind`, `test_connection`, `list_tables`, `introspect`, `read_full`.
  Every new driver implements exactly this surface; nothing else is added
  to the protocol.
- `pycaret_server/datasources/factory.py` — a `{kind: driver_instance}`
  registry populated by `_bootstrap()`. Adding a driver = one new module +
  one `register(kind, Driver())` line.
- `pycaret_server/datasources/csv_driver.py` / `postgres_driver.py` — the
  two reference implementations. CSV reads bytes off the `ObjectStore`;
  Postgres opens a per-call SQLAlchemy engine (`postgresql+psycopg://`)
  and closes it in the same call.
- `db/models.py`: `DataSource` (the abstract pointer: name + kind +
  config JSON), `Connection` (host/port/database + `secret_id` FK — no
  inline credentials), `Secret` (Fernet-encrypted value, `crypto.py`).
- `api/connections.py` already implements, **generically for any
  registered driver kind** — no per-kind branching:
  - `POST /workspaces/{ws}/connections` — create a Connection (validates
    `kind in list_kinds()`).
  - `POST /workspaces/{ws}/connections/{id}/test` — calls
    `driver.test_connection(...)`.
  - `GET /workspaces/{ws}/connections/{id}/tables` — calls
    `driver.list_tables(...)`.
  - `POST /workspaces/{ws}/data-sources/from-connection` — calls neither
    driver method; just copies `Connection.config` + the picked table
    into a new `DataSource.config`, stamping `config.connection_id` so
    `resolve_datasource_secret()` can find the Secret later.
  - **Consequence for this project: every new *credentialed* connector
    (MySQL, SQL Server, Oracle, Redshift, BigQuery, Snowflake, HTTP) needs
    *zero* new API routes.** Registering the driver in `factory.py` is
    sufficient — the whole Connection → test → list-tables → register-as-
    DataSource → profile flow lights up automatically.
- `api/data_sources.py` — CSV-specific `POST .../data-sources/upload`
  (streams to disk, samples with `pd.read_csv`, stores
  `config={path, sha256, size_bytes, rows, columns, uploaded_at}`) plus a
  generic `POST .../data-sources` for non-upload kinds restricted to
  `_ALLOWED_KINDS = {csv_upload, s3, postgres}` (legacy pre-Connection
  path; untouched). `dataset_profile()` fast-paths `csv_upload` (file
  mtime cache) and falls back to `get_driver(ds.kind).read_full(...)` for
  everything else — **this generic branch already works, unmodified, for
  every driver added here.**
- **Excel and Parquet are uploads, not credentialed connections** — they
  don't fit the `Connection` model (no host/port/secret). They need their
  own upload routes mirroring `upload_csv`, one new route each.

## 1. Priority order actually built (all four tiers completed)

1. **Excel (`excel_upload`) + Parquet (`parquet_upload`)** — local-file
   uploads, same shape as `csv_upload`.
2. **MySQL (`mysql`) + generic HTTP API (`http`)**.
3. **SQL Server (`sqlserver`) + Redshift (`redshift`, reuses the Postgres
   driver over the wire-compatible protocol)**.
4. **Oracle (`oracle`) + BigQuery (`bigquery`) + Snowflake (`snowflake`)**.

All nine new `kind`s are implemented with real driver code (not stubs).
Testing depth differs by tier — see §4.

## 2. Config shape per connector

Every SQL-ish driver follows the Postgres template: `config` carries
non-secret connection params + `table`/`query`; `secret_value` (resolved
from the linked `Secret` by `resolve_datasource_secret`) carries the
password/token. None of them EVER put a credential in `config`.

| kind | config fields | secret_value | notes |
|---|---|---|---|
| `excel_upload` | `path`/`stored_path`/`uri`, `sheet_name` (optional, default first sheet), `sha256`, `size_bytes`, `sheet_names`, `columns`, `uploaded_at` | unused | mirrors `csv_upload`; `list_tables` returns the workbook's sheet names |
| `parquet_upload` | `path`/`stored_path`/`uri`, `sha256`, `size_bytes`, `columns`, `uploaded_at` | unused | mirrors `csv_upload`; `list_tables` returns `[name or path]` (one file = one table, like CSV) |
| `mysql` | `host`, `port` (3306), `database`, `user`, `table`/`query` | password | `mysql+pymysql://` SQLAlchemy URL. `list_tables` queries `information_schema.tables WHERE table_schema=:database` |
| `sqlserver` | `host`, `port` (1433), `database`, `user`, `schema` ("dbo"), `table`/`query`, `driver` (ODBC driver name, default `"ODBC Driver 18 for SQL Server"`), `encrypt` (bool, default True), `trust_server_certificate` (bool, default False) | password | `mssql+pyodbc://` URL; ODBC driver name + TLS flags go in the querystring, URL-encoded |
| `oracle` | `host`, `port` (1521), `service_name` **or** `sid`, `user`, `schema` (defaults to `user.upper()`), `table`/`query` | password | `oracle+oracledb://` URL (python-oracledb **thin mode** — no Oracle Instant Client needed). `list_tables` queries `all_tables` filtered by owner |
| `redshift` | `host`, `port` (5439), `database`, `user`, `schema`, `table`/`query` | password | Redshift speaks the Postgres wire protocol — this is a **7-line subclass of `PostgresDriver`** overriding `kind` + `DEFAULT_PORT`. No new dependency; reuses the existing optional `postgres` extra (`psycopg[binary]`) |
| `bigquery` | `project_id`, `dataset` (optional — narrows `list_tables`), `location` (optional), `table`/`query` | full service-account JSON key (as one string) | Uses `google.cloud.bigquery.Client` with `service_account.Credentials.from_service_account_info(json.loads(secret_value))`; falls back to Application Default Credentials if no secret is linked (useful when the server itself runs on GCP) |
| `snowflake` | `account`, `user`, `warehouse`, `database`, `schema`, `role` (optional), `table`/`query` | password | `snowflake.connector.connect(...)` + `cursor.fetch_pandas_all()` (needs `pyarrow`, pulled in by the `snowflake[pandas]` extra) |
| `http` | `url`, `method` (default `GET`), `headers` (dict), `params` (dict), `records_path` (dot-path string, e.g. `"data.items"`; omit if the response body IS the array), `auth_header` (default `"Authorization"`), `auth_scheme` (e.g. `"Bearer"`; omit to send the secret raw in `auth_header`), `timeout` (default 30s) | bearer token / API key | Lazy-imports `requests` (already a transitive dep via `pycaret` core, and already imported directly elsewhere in this package — see `webhooks.py`). `records_path` is a minimal dot-separated JSONPath: each segment is a dict key; the final segment must resolve to a list. No path ⇒ the whole response body must already be a list. |

`PostgresDriver` itself gets one internal (behavior-preserving) refactor:
`_build_url(config, secret_value, default_port=5432)` gains the
`default_port` parameter so `RedshiftDriver` can reuse it at 5439 instead
of duplicating the whole driver. `kind="postgres"` callers are unaffected
(default unchanged).

## 3. New third-party dependencies (for a human to log in `docs/revamp/DECISIONS.md`)

I cannot edit `docs/revamp/DECISIONS.md` myself (protected path). Logging
this list there is a follow-up for whoever reviews this branch.

| dependency | new extra | why | already resolvable in this venv today? |
|---|---|---|---|
| `openpyxl>=3.1` | `excel` | `pandas.read_excel` needs an engine for `.xlsx` | no — new install |
| `pyarrow>=17` | `parquet` | `pandas.read_parquet` needs an engine | no — new install |
| `pyodbc>=5.1` | `sqlserver` | SQLAlchemy `mssql+pyodbc` dialect; the de-facto standard ODBC driver for SQL Server from Python | no — new install (also needs a system ODBC driver manager + Microsoft ODBC Driver 18 at deploy time; documented in the driver's docstring) |
| `oracledb>=2.4` | `oracle` | SQLAlchemy `oracle+oracledb` dialect; picked over legacy `cx_Oracle` specifically because it has a **thin mode** requiring no Oracle Instant Client install | no — new install |
| `google-cloud-bigquery>=3.25` + `db-dtypes>=1.3` | `bigquery` | official BigQuery client; `db-dtypes` is required for `.to_dataframe()` to map BigQuery's `DATE`/`TIME` types into pandas | no — new install |
| `snowflake-connector-python[pandas]>=3.12` | `snowflake` | official Snowflake client; the `[pandas]` extra pulls `pyarrow` for `fetch_pandas_all()` | no — new install |

Already-declared, no action needed:
- `pymysql>=1.1` — already an extra (`mysql`) in `services/api/pyproject.toml` from an earlier session, already installed in this venv (confirmed `import pymysql` succeeds, v1.4.6 resolved). It was declared but had **no driver consuming it** until this project.
- `psycopg[binary]>=3.2` — already the `postgres` extra; reused as-is for `redshift`.
- `requests>=2.32` — not a direct `pycaret-server` dependency, but transitively guaranteed (it's a core dependency of `pycaret`, which `pycaret-server` always depends on) and already imported directly at module scope in `pycaret_server/webhooks.py`. The `http` driver lazy-imports it the same way. Worth promoting to an explicit direct dependency of `pycaret-server` at some point since two modules now rely on it directly — flagging for the DECISIONS.md follow-up, not doing it here since it's not strictly a *new* dependency.

Proposed new optional-dependency extras in `services/api/pyproject.toml`:

```toml
excel = ["openpyxl>=3.1"]
parquet = ["pyarrow>=17"]
sqlserver = ["pyodbc>=5.1"]
oracle = ["oracledb>=2.4"]
bigquery = ["google-cloud-bigquery>=3.25", "db-dtypes>=1.3"]
snowflake = ["snowflake-connector-python[pandas]>=3.12"]
# Convenience bundle, mirrors the existing `llm = [...]` bundling pattern.
connectors = [
  "pycaret-server[mysql,sqlserver,oracle,bigquery,snowflake,excel,parquet,s3]",
]
```

None of these are installed into the shared worktree venv by this branch
(no `uv sync --extra ...` was run for the heavy ones) — they're declared
so `pip install pycaret-server[snowflake]` etc. works, and so CI/reviewers
know exactly what a real deployment needs per connector. Tests for the
drivers that need these heavy libraries mock the client library boundary
(see §4) so the test suite passes without them installed, matching how
`test_connection`/driver tests already work for the two existing drivers.

## 4. Test strategy per tier

- **Excel / Parquet**: real file round-trip tests (write a small
  `DataFrame` to a temp `.xlsx`/`.parquet`, drive it through the actual
  driver code) — these run for real once `openpyxl`/`pyarrow` are
  installed via the test extras; if not installed, tests are skipped
  with a clear reason (`pytest.importorskip`).
- **MySQL / Redshift**: `pymysql` and `psycopg` are already installed
  (mysql/postgres extras present in this venv). Connection-string
  construction (`_build_url`) is tested directly (pure string
  assertions). `list_tables` / `introspect` / `read_full` are tested by
  monkeypatching `sqlalchemy.create_engine` — the driver's lazy
  `from sqlalchemy import create_engine` re-resolves the patched
  attribute at call time — so no live database is needed. Two flavors:
  a fake engine/connection spy (asserts the *exact* SQL text + params
  sent to `list_tables`'s `conn.execute`) and a real in-memory SQLite
  engine wired in for `introspect`/`read_full` (asserts DataFrame shape)
  when the query is portable SQL (`config["query"]`).
- **SQL Server / Oracle**: same monkeypatch-`create_engine` technique.
  `pyodbc` / `oracledb` are NOT installed in this venv, but since
  `create_engine` itself is replaced before the driver calls it, the
  real DBAPI module is never imported during the test. URL-builder
  functions are tested directly. This is explicitly a
  **connection-string + query-shape** test, not a live-database test —
  it needs a real SQL Server / Oracle instance + real credentials to
  fully verify end-to-end.
- **BigQuery / Snowflake**: these don't go through SQLAlchemy at all —
  each driver factors client construction into a small `_client(...)`
  function that tests monkeypatch directly with a fake client/cursor
  object returning canned rows, verifying the driver builds the right
  query/table reference and shapes the DataFrame correctly. Like SQL
  Server/Oracle, this needs a real warehouse + real credentials to fully
  verify end-to-end; that's explicitly out of scope for this session
  (no real cloud credentials should ever be used in this repo's tests).
- **HTTP**: `requests` is available; tests monkeypatch
  `requests.request` (module-level, same lazy-resolves-at-call-time
  trick) to return a canned `Response`-like object, verifying header
  construction, `records_path` resolution, and DataFrame shaping —
  including the JSONPath-lite dot-traversal, and its error path when the
  path doesn't resolve to a list.

## 5. Non-goals / explicitly deferred

- Streaming reads (`read_stream`) — protocol note already flags this as
  post-v1; none of the new drivers change that.
- Key-pair / OAuth auth for Snowflake/BigQuery (password / service-
  account-JSON only, matching Postgres's single-secret-value model).
- A dedicated "Excel multi-sheet DataSource per sheet" UX — one
  `excel_upload` DataSource currently reads one sheet (`config
  ["sheet_name"]`, default first); `list_tables` surfaces all sheet
  names so the UI *could* let a user register one DataSource per sheet
  later by setting `sheet_name` at `from-connection`-equivalent time,
  but there's no upload-time "register all sheets at once" flow.
- New frontend (`apps/web`) screens for connector-specific config
  forms — out of scope for this backend-only sub-project; the existing
  generic `Connection.config` JSON editor + `/datasource-kinds` picker
  already work for these new kinds without any React changes needed.
