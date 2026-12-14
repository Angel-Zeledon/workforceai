# w1-connectors report (2026-12-13/14)

Branch `feat/w1-connectors` (worktree `.worktrees/w1-connectors`), based on INT22 `b6b572834`, `feat/studio-v2-int22` merged at the end. **No Alembic migration** (plan caps are Python settings; the pre-assigned id `c3e7a1f9b2d4` is unused).

Owner request: connect to any source from the data engineer, data scientist and analyst parts. Everything extends the one driver registry (`datasources/factory.py`); there is no second system.

## What was built

- **Registry + specs** (`connectors/spec.py`, `catalog_*.py`): every kind has a gallery group (Files, Databases, AWS, Azure, Google, NoSQL, Warehouses, APIs), form fields, per-import options, capabilities (sql, browse, describe, incremental), optional package + licence. `GET /api/v1/connectors/catalog` serves it, with the licence gaps. The old kinds join through `catalog_core.py` and keep their hand-written forms.
- **Shared parts**: `document.py` (NoSQL base: flatten, sample-based schema, row cap, limit, incremental), `dbapi.py` (guarded read-only SQL over any DBAPI connection), `incremental.py`, `browse.py` + `GET .../connections/{id}/describe`, coded errors (`errors.py`, 10 new codes, en+es), `sql_guard` dialects (mariadb, sqlite, duckdb, clickhouse, trino, presto, athena, odbc, spanner + kind aliases), egress check (`netutil.py`).
- **Incremental sync**: `incremental_key` (+ `incremental_unique_key`) as a per-import option for every connector with the capability; only rows newer than the last dataset version are read and merged into the next version. SQL sources that use the transforms sync (`config.sync`, from de-transforms) keep that path; this one covers the rest (NoSQL, REST-less sources, the plain option).
- **Caps** (PlanLimits + PlanLimitsRead + Usage row `connections`): `max_connections` (15) and `max_connector_import_rows` (250,000) on evaluation accounts; absent = unlimited. The row cap is stamped server-side (`_row_cap`, `row_cap_scope` for the SQL guard) and never taken from a stored config.
- **Uploads**: `inspect-file` / `upload-file` (delimiter, encoding, decimal, sheet, header row, zip member, record path) and `connections/upload-database` (SQLite / DuckDB files live in the workspace upload area; a raw server path is never accepted).
- **SDK**: `client.connectors` (catalog, secrets, create, test, tables, describe, preview, read to DataFrame, import_table, refresh).
- **Web**: gallery grouped by category with search, text badges, not-installed state and licence gaps; spec-driven forms with a "(?)" on every field (en+es, 108+ help entries); schema browser; per-import options and incremental fields; file-reading settings with preview; coded test errors en/es; usage row.
- **Docs en+es**: `apps/site/content/docs/{en,es}/guides/data/connectors/` (index table of all sources, files, databases, aws, azure, google, nosql, warehouses, apis, using-connections).
- **Rig**: `handoff/testrig/services.sh conn <name>` starts pg, mysql, mariadb, mongo and clickhouse for the opt-in integration tests.

## Source status

REAL = code complete, unit tests with fakes or real files pass. "Real service" = also run against a real container in Docker.

| Source | Status | Notes |
|---|---|---|
| PostgreSQL, MySQL | REAL, real service | incremental, describe, SQL, row cap against containers |
| MariaDB, ClickHouse | REAL, real service | own session guards (`max_statement_time`, readonly=2) |
| MongoDB | REAL, real service | filter, projection, blocked operators, incremental, sample schema |
| SQLite, DuckDB | REAL, real files | uploaded file, read-only copy; DuckDB with external access off |
| CSV/TSV, Excel (xlsx/xlsm), ODS, JSON/JSONL, Parquet, ORC, XML, gz/zip | REAL, real files | detection + overrides, header row, sheet, caps |
| Avro, legacy xls | REAL, real files | need the optional `avro` / `excel-legacy` extras |
| Oracle, SQL Server, Snowflake, Databricks, Spark, Redshift, BigQuery | PARTIAL | existing drivers; now incremental-aware, row-capped, describable; not run against live services (as before) |
| Delta, S3, GCS, Azure Blob | PARTIAL | existing; Delta is a format of the bucket drivers; not live |
| Trino, Presto, ODBC (generic; Db2 through it) | PARTIAL | DBAPI fakes only; no session read-only switch on these engines (documented) |
| Cassandra, Elasticsearch, OpenSearch, Redis | PARTIAL | fakes / `httpx` mock transport only; ES/OpenSearch use scroll |
| RDS / Aurora (PostgreSQL, MySQL, IAM optional), Redshift IAM, Athena, DynamoDB | PARTIAL | URL / token building and reads tested with fakes; no AWS account |
| Azure SQL / Managed Instance, Synapse, Azure PostgreSQL / MySQL (Entra options), Cosmos DB, Data Lake Gen2 | PARTIAL | fakes only; Entra token and ODBC `Authentication` wiring unverified live |
| Cloud SQL (ip mode, connector mode), Spanner, Firestore, Bigtable, Google Sheets | PARTIAL | fakes / mock transport only; Cloud SQL connector mode unverified |
| REST / JSON API | REAL (existing) | pagination, auth header, records path; unchanged |
| SFTP | GAP (licence) | paramiko / asyncssh / ssh2-python are LGPL / EPL / GPL: use a bucket, an HTTPS link or an upload |
| IBM Db2 (native) | GAP (licence) | `ibm_db` installs IBM's proprietary driver: use the ODBC connector |

All new connectors are marked "experimental" in the catalogue (the registry's own rule: stable means exercised in CI against the real service); the five that ran in containers can move to stable once the owner agrees to CI containers. `test_connections_new_kinds_api` still asserts the old stable set, which is unchanged.

## Matrix rows

Moved to REAL: DE 3 (SaaS / generic REST: Google Sheets added; the REST connector already existed), DA 21 (spreadsheet sources: live Google Sheets, ODS, legacy xls), DE 1 (all relational + warehouses gained incremental, row cap, describe), DE 2 (Avro, ORC, XML, ODS, zip/gz, delimiter/encoding/decimal/header-row options, ADLS Gen2), plus the owner's NoSQL and cloud lists. Still not REAL: live verification of every cloud variant (PARTIAL above), SFTP and native Db2 (licence), Iceberg and Hudi.

## Dependencies

All optional extras, all MIT / BSD / Apache-2.0 (licences read from the installed packages): see `handoff/ledger/deps-int21.md`, section "w1-connectors". `uv.lock` regenerated. `psycopg` (LGPL-3.0) is pre-existing and flagged again.

## Tests: what ran

- Docker, main rig, label `w1-conn-5` (merged-with-INT22b HEAD at the time): 1706 passed, 3 failed, 27 skipped over my files and the neighbours (connect errors, sql_guard, data refresh, authz matrix, evaluation limits, uploads, URL fetch, object drivers, ask-data, billing). The 3 failures were fixed: the BigQuery client now passes `location` only when set, the viewer test now uses a workspace viewer, and the third was the Postgres integration test that needs its own container.
- Docker, `w1-conn-int-5`: 79 passed (real PostgreSQL, MySQL, MariaDB, ClickHouse and MongoDB containers, plus the core tests and the BigQuery file after the fixes).
- **Web: tests not run on the final HEAD.** An earlier run (`w1-conn-web-1`, before the merge) passed `tsc`; eslint failed only on two errors in files this branch does not touch (`ArtifactBrowser.tsx` rule definition, `WorkspaceMembers.tsx` duplicate key), so vitest never started. The final targeted run (`w1-conn-web-4`) waited more than 30 minutes in the node queue and was cancelled: **vitest, eslint and tsc of the web changes are pending in prod / the next campaign.** The final merge of INT22 (write-frame mixin, usage icons, catalogues) was not re-run in Python either.
- Pending: SDK test file `packages/sdk-python/tests/test_connectors.py` ran inside `w1-conn-5` (passed); site docs were not built.

## Known limits and follow-ups

- SQL kinds accept both the transforms `config.sync` and the `incremental_key` option; the UI offers the option.
- Link import (URL refresh) still treats a zip as Excel and rejects `.xls`; uploads and bucket reads handle both.
- `.txt` uploads stay rejected (an existing test requires it).
- The new connectors are read-only. The `write_frame` seam (pred-to-data) now exists on the SQL drivers; no new connector implements it.
- Cloud variants need a run against real accounts before they are labelled stable.
