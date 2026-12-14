"""Google connectors: Cloud SQL, Spanner, Firestore, Bigtable and Google Sheets.

Cloud SQL has two modes. ``ip`` connects like any PostgreSQL / MySQL / SQL Server (the host goes
through the egress policy). ``connector`` uses Google's Cloud SQL connector with the instance
connection name (and optional IAM database sign-in); it needs the ``cloudsql`` extra and runs the
same read-only guards over a plain DBAPI connection (:class:`~connectors.dbapi.DbApiSqlDriver`).
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any
from urllib.parse import quote

from pycaret_server.connectors import common, errors as cerr
from pycaret_server.connectors.cloud import creds
from pycaret_server.connectors.dbapi import DbApiSqlDriver
from pycaret_server.connectors.document import DocumentDriver, Increment
from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import columns_from_dataframe, sample_rows_from_dataframe
from pycaret_server.datasources.base import ProbedConnection, SchemaDescription
from pycaret_server.datasources.mssql_driver import SqlServerDriver
from pycaret_server.datasources.mysql_driver import MySQLDriver
from pycaret_server.datasources.postgres_driver import PostgresDriver
from pycaret_server.datasources.sql_guard import InvalidNameError

_INSTANCE = re.compile(r"[a-z0-9][a-z0-9.:-]{0,60}:[a-z0-9-]{1,40}:[A-Za-z0-9_-]{1,98}")
_ID = re.compile(r"[A-Za-z0-9_.()-]{1,128}")
_SQLADMIN = "https://www.googleapis.com/auth/sqlservice.admin"


def _checked_id(value: Any, what: str) -> str:
    v = str(value or "").strip()
    if not _ID.fullmatch(v):
        raise InvalidNameError(f"The {what} is missing or contains characters that are not allowed.")
    return v


# ------------------------------------------------------------------- Cloud SQL


class _DbApiConn:
    """A connector connection that also closes the Cloud SQL connector (and its threads)."""

    def __init__(self, conn: Any, connector: Any) -> None:
        self._conn, self._connector = conn, connector

    def cursor(self) -> Any:
        return self._conn.cursor()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        try:
            self._conn.close()
        finally:
            self._connector.close()


class CloudSqlConnectorSql(DbApiSqlDriver):
    """Read-only SQL over the Cloud SQL connector for one engine."""

    _DRIVERS = {"postgres": "pg8000", "mysql": "pymysql", "sqlserver": "pytds"}

    def __init__(self, engine: str) -> None:
        self.dialect = engine
        self.kind = f"cloudsql_{engine}"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        instance = str(config.get("instance_connection_name") or "").strip()
        if not _INSTANCE.fullmatch(instance):
            raise InvalidNameError(
                "The instance connection name must look like project:region:instance."
            )
        from google.cloud.sql.connector import Connector, IPTypes

        credentials = creds.google_credentials(secret, scopes=[_SQLADMIN], scope_name=instance)
        ip = {"public": IPTypes.PUBLIC, "private": IPTypes.PRIVATE, "psc": IPTypes.PSC}.get(
            str(config.get("ip_type") or "public"), IPTypes.PUBLIC
        )
        connector = Connector(credentials=credentials, refresh_strategy="lazy")
        iam = config.get("iam_auth") in (True, "true", "1", 1)
        kw: dict[str, Any] = {
            "user": str(config.get("user") or ""),
            "db": str(config.get("database") or ""),
            "ip_type": ip,
            "timeout": common.connect_timeout_s(),
        }
        if iam:
            kw["enable_iam_auth"] = True
        else:
            kw["password"] = self._db_password(config)
        try:
            conn = connector.connect(instance, self._DRIVERS[self.dialect], **kw)
        except Exception:
            connector.close()
            raise
        return _DbApiConn(conn, connector)

    def _db_password(self, config: dict[str, Any]) -> str:
        # The database password rides in the connection config only for this call.
        return str(config.get("_db_password") or "")

    def _guard_statements(self) -> list[str]:
        return sql_guard.session_guard_statements(self.dialect)

    def _quote(self, name: str) -> str:
        if self.dialect == "mysql":
            if "`" in name or "\x00" in name:
                raise InvalidNameError(f"The name {name!r} cannot be used.")
            return "`" + name + "`"
        if self.dialect == "sqlserver":
            if "]" in name or "\x00" in name:
                raise InvalidNameError(f"The name {name!r} cannot be used.")
            return "[" + name + "]"
        return super()._quote(name)

    def _tables(self, conn: Any, config: dict[str, Any]) -> list[str]:
        schema = str(config.get("schema") or {"postgres": "public", "sqlserver": "dbo"}.get(self.dialect) or config.get("database") or "")
        if not _ID.fullmatch(schema):
            raise InvalidNameError("The schema contains characters that are not allowed.")
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                f"WHERE table_schema = '{schema}' ORDER BY table_name"
            )
            return [f"{s}.{t}" for s, t in cur.fetchall()]
        finally:
            cur.close()


class _CloudSqlMixin:
    """Chooses between the plain-IP path (inherited) and the connector path."""

    _engine = "postgres"
    _connector_sql: CloudSqlConnectorSql | None = None

    def _use_connector(self, config: dict[str, Any]) -> bool:
        return str(config.get("mode") or "ip") == "connector"

    def _conn_sql(self) -> CloudSqlConnectorSql:
        if self._connector_sql is None:
            self._connector_sql = CloudSqlConnectorSql(self._engine)
        return self._connector_sql

    def _with_pw(self, config: dict[str, Any], secret: str | None) -> dict[str, Any]:
        return {**config, "_db_password": secret or ""}

    def check_connection(self, *, config, secret_value):  # type: ignore[no-untyped-def]
        if self._use_connector(config):
            return self._conn_sql().check_connection(
                config=self._with_pw(config, secret_value), secret_value=self._sa_key(config, secret_value)
            )
        return super().check_connection(config=config, secret_value=secret_value)  # type: ignore[misc]

    def list_tables(self, *, config, secret_value):  # type: ignore[no-untyped-def]
        if self._use_connector(config):
            return self._conn_sql().list_tables(
                config=self._with_pw(config, secret_value), secret_value=self._sa_key(config, secret_value)
            )
        return super().list_tables(config=config, secret_value=secret_value)  # type: ignore[misc]

    def introspect(self, *, config, secret_value, sample_rows=20):  # type: ignore[no-untyped-def]
        if self._use_connector(config):
            return self._conn_sql().introspect(
                config=self._with_pw(config, secret_value),
                secret_value=self._sa_key(config, secret_value),
                sample_rows=sample_rows,
            )
        return super().introspect(config=config, secret_value=secret_value, sample_rows=sample_rows)  # type: ignore[misc]

    def read_full(self, *, config, secret_value):  # type: ignore[no-untyped-def]
        if self._use_connector(config):
            return self._conn_sql().read_full(
                config=self._with_pw(config, secret_value), secret_value=self._sa_key(config, secret_value)
            )
        return super().read_full(config=config, secret_value=secret_value)  # type: ignore[misc]

    def describe_table(self, *, config, secret_value, table):  # type: ignore[no-untyped-def]
        if self._use_connector(config):
            return self._conn_sql().describe_table(
                config=self._with_pw(config, secret_value),
                secret_value=self._sa_key(config, secret_value),
                table=table,
            )
        from pycaret_server.connectors import browse

        cols = browse._sqlalchemy_columns(self, config, secret_value, table)  # noqa: SLF001
        if cols:
            return cols
        return self.introspect(
            config={**config, "table": table}, secret_value=secret_value, sample_rows=3
        ).columns

    @staticmethod
    def _sa_key(config: dict[str, Any], secret: str | None) -> str | None:
        """In connector mode the secret is the service-account key (JSON) or the DB password."""
        return secret if secret and secret.lstrip().startswith("{") else None


class CloudSqlPostgresDriver(_CloudSqlMixin, PostgresDriver):
    kind = "cloudsql_postgres"
    _engine = "postgres"


class CloudSqlMySQLDriver(_CloudSqlMixin, MySQLDriver):
    kind = "cloudsql_mysql"
    _engine = "mysql"


class CloudSqlSqlServerDriver(_CloudSqlMixin, SqlServerDriver):
    kind = "cloudsql_sqlserver"
    _engine = "sqlserver"


# --------------------------------------------------------------------- Spanner


class _SpannerCursor:
    def __init__(self, database: Any, timeout: int) -> None:
        self._db, self._timeout = database, timeout
        self.description: list[tuple[str, ...]] | None = None
        self._rows: list[Any] = []
        self._pos = 0

    def execute(self, sql: str) -> None:
        with self._db.snapshot() as snap:  # a read-only snapshot: nothing can be written
            results = snap.execute_sql(sql, timeout=self._timeout)
            self._rows = [list(r) for r in results]
            fields = list(getattr(results, "fields", None) or [])
        self.description = [(str(f.name),) for f in fields]
        self._pos = 0

    def fetchmany(self, n: int) -> list[Any]:
        out = self._rows[self._pos : self._pos + n]
        self._pos += len(out)
        return out

    def fetchone(self) -> Any:
        got = self.fetchmany(1)
        return got[0] if got else None

    def fetchall(self) -> list[Any]:
        return self.fetchmany(len(self._rows))

    def close(self) -> None:
        self._rows = []


class _SpannerConn:
    def __init__(self, database: Any, client: Any) -> None:
        self._db, self._client = database, client

    def cursor(self) -> _SpannerCursor:
        return _SpannerCursor(self._db, common.query_timeout_s())

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        close = getattr(self._client, "close", None)
        if callable(close):
            close()


class SpannerDriver(DbApiSqlDriver):
    """Cloud Spanner (GoogleSQL) over read-only snapshots."""

    kind = "spanner"
    dialect = "spanner"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        from google.cloud import spanner

        instance = _checked_id(config.get("instance_id"), "instance id")
        database = _checked_id(config.get("database_id"), "database id")
        credentials = creds.google_credentials(
            secret, scopes=[creds.GOOGLE_READONLY], scope_name=instance
        )
        project = creds.google_project(config, secret)
        client = spanner.Client(project=project, credentials=credentials)
        return _SpannerConn(client.instance(instance).database(database), client)

    def _quote(self, name: str) -> str:
        if "`" in name or "\x00" in name:
            raise InvalidNameError(f"The name {name!r} cannot be used: it contains a backtick.")
        return "`" + name + "`"

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        conn = self._connect(config, secret_value)
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1")
        finally:
            self._close(conn)

    def _tables(self, conn: Any, config: dict[str, Any]) -> list[str]:
        cur = conn.cursor()
        cur.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = '' "
            "ORDER BY table_name"
        )
        return [str(r[0]) for r in cur.fetchall()]

    def _columns(self, conn: Any, config: dict[str, Any], table: str) -> list[dict[str, Any]] | None:
        if not _ID.fullmatch(table):
            return None
        cur = conn.cursor()
        cur.execute(
            "SELECT column_name, spanner_type, is_nullable FROM information_schema.columns "
            f"WHERE table_schema = '' AND table_name = '{table}' ORDER BY ordinal_position"
        )
        return [
            {"name": str(c), "dtype": str(t), "nullable": str(n).upper() != "NO", "sample": None}
            for c, t, n in cur.fetchall()
        ]


# ------------------------------------------------------------------- Firestore

_FS_OPS = {"==", "!=", "<", "<=", ">", ">=", "in", "array-contains"}


def _firestore_filters(raw: Any) -> list[dict[str, Any]]:
    parsed = common.json_option(raw, what="filter")
    if parsed is None:
        return []
    if not isinstance(parsed, list):
        raise cerr.coded(cerr.INVALID_FILTER, "The filter must be a list of {field, op, value}.", detail=True)
    out = []
    for f in parsed:
        if not isinstance(f, dict) or str(f.get("op")) not in _FS_OPS or not f.get("field"):
            raise cerr.coded(
                cerr.INVALID_FILTER,
                f"Each filter needs a field and an op in: {', '.join(sorted(_FS_OPS))}.",
                detail=True,
            )
        out.append({"field": str(f["field"]), "op": str(f["op"]), "value": f.get("value")})
    return out


class FirestoreDriver(DocumentDriver):
    kind = "firestore"
    target_key = "collection"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        from google.cloud import firestore

        credentials = creds.google_credentials(
            secret, scopes=[creds.GOOGLE_READONLY], scope_name=str(config.get("project_id") or "firestore")
        )
        project = creds.google_project(config, secret)
        db = str(config.get("database") or "(default)")
        return firestore.Client(project=project, credentials=credentials, database=db)

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        next(iter(client.collections()), None)

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        return [c.id for c in client.collections()]

    def _documents(
        self, client: Any, config: dict[str, Any], *, target: str, limit: int, increment: Increment | None
    ) -> Iterator[Mapping[str, Any]]:
        from google.cloud.firestore_v1.base_query import FieldFilter

        if target.count("/") % 2 == 1 or target.startswith("/") or ".." in target:
            raise InvalidNameError("The collection path is not valid.")
        query: Any = client.collection(target)
        filters = _firestore_filters(config.get("filter"))
        if increment is not None:
            filters.append({"field": increment.key, "op": ">", "value": increment.after})
        for f in filters:
            query = query.where(filter=FieldFilter(f["field"], f["op"], f["value"]))
        for doc in query.limit(int(limit)).stream(timeout=common.query_timeout_s()):
            data = doc.to_dict() or {}
            yield {"_id": doc.id, **data}


# -------------------------------------------------------------------- Bigtable


def _prefix_end(prefix: bytes) -> bytes | None:
    """The smallest key greater than every key that starts with ``prefix``."""
    b = bytearray(prefix)
    while b and b[-1] == 0xFF:
        b.pop()
    if not b:
        return None
    b[-1] += 1
    return bytes(b)


class BigtableDriver(DocumentDriver):
    """Bigtable rows (latest cell of each ``family:qualifier``) as a flattened table."""

    kind = "bigtable"
    target_key = "table_id"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        from google.cloud import bigtable

        credentials = creds.google_credentials(
            secret, scopes=[creds.GOOGLE_READONLY], scope_name=str(config.get("instance_id") or "bigtable")
        )
        project = creds.google_project(config, secret)
        client = bigtable.Client(project=project, credentials=credentials, admin=True)
        return client.instance(_checked_id(config.get("instance_id"), "instance id"))

    def _close(self, client: Any) -> None:
        return None

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        client.list_tables()

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        return [t.table_id for t in client.list_tables()]

    def _documents(
        self, client: Any, config: dict[str, Any], *, target: str, limit: int, increment: Increment | None
    ) -> Iterator[Mapping[str, Any]]:
        from google.cloud.bigtable import row_filters

        table = client.table(_checked_id(target, "table id"))
        families = common.projection_list(config.get("families"))
        flt: Any = row_filters.CellsColumnLimitFilter(1)
        if families:
            names = "|".join(re.escape(f) for f in families)
            flt = row_filters.RowFilterChain(
                filters=[row_filters.FamilyNameRegexFilter(f"^({names})$"), flt]
            )
        start = str(config.get("start_key") or "").encode() or None
        end = str(config.get("end_key") or "").encode() or None
        prefix = str(config.get("row_prefix") or "").encode()
        if prefix:
            start, end = prefix, _prefix_end(prefix)
        for row in table.read_rows(start_key=start, end_key=end, limit=int(limit), filter_=flt):
            doc: dict[str, Any] = {"_row_key": common.jsonable_cell(row.row_key)}
            for family, quals in row.cells.items():
                for qualifier, cells in quals.items():
                    if cells:
                        q = qualifier.decode("utf-8", "replace") if isinstance(qualifier, bytes) else str(qualifier)
                        doc[f"{family}:{q}"] = common.jsonable_cell(cells[0].value)
            yield doc


# ---------------------------------------------------------------- Google Sheets

_SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
_SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
_SHEET_URL = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]{10,})")
_SHEET_ID = re.compile(r"[A-Za-z0-9_-]{10,}")


def spreadsheet_id(value: Any) -> str:
    """The id of a spreadsheet given as an id or as any of its Google Sheets URLs."""
    text = str(value or "").strip()
    m = _SHEET_URL.search(text)
    if m:
        return m.group(1)
    if _SHEET_ID.fullmatch(text):
        return text
    raise InvalidNameError("Paste the spreadsheet link or its id.")


def _http_client() -> Any:
    """The HTTP client (replaced by tests). Hosts are fixed to Google, so no egress pinning."""
    import httpx

    return httpx.Client(timeout=float(common.query_timeout_s()))


def _raise_for(resp: Any) -> None:
    status = int(resp.status_code)
    if status < 400:
        return
    text = ""
    try:
        text = str(resp.text)[:2000].lower()
    except Exception:  # noqa: BLE001
        pass
    if status == 401:
        raise cerr.coded("auth_failed")
    if status == 429 or "quota" in text and status != 403:
        raise cerr.coded(cerr.QUOTA_EXCEEDED)
    if status == 403 and ("service_disabled" in text or "has not been used" in text):
        raise cerr.coded(cerr.API_NOT_ENABLED)
    if status == 403 and "rate" in text and "limit" in text:
        raise cerr.coded(cerr.QUOTA_EXCEEDED)
    if status in (403, 404):
        raise cerr.coded(cerr.SHEET_NOT_SHARED)
    raise cerr.coded("unknown", "The Google Sheets API refused the request.", detail=True)


def _column_names(header: list[Any], width: int) -> list[str]:
    names: list[str] = []
    seen: dict[str, int] = {}
    for i in range(width):
        raw = str(header[i]).strip() if i < len(header) and header[i] is not None else ""
        name = raw or f"column_{i + 1}"
        n = seen.get(name, 0)
        seen[name] = n + 1
        names.append(name if n == 0 else f"{name}_{n + 1}")
    return names


class GoogleSheetsDriver(ProbedConnection):
    """A sheet (tab) of a spreadsheet as a table; the first row (or ``header_row``) names columns."""

    kind = "google_sheets"

    def _token(self, secret: str | None, config: dict[str, Any]) -> str:
        credentials = creds.google_credentials(
            secret, scopes=[_SHEETS_SCOPE], scope_name=spreadsheet_id(config.get("spreadsheet"))
        )
        from google.auth.transport.requests import Request

        credentials.refresh(Request())
        return str(credentials.token)

    def _get(self, config: dict[str, Any], secret: str | None, path: str, params: dict[str, Any]) -> dict[str, Any]:
        token = self._token(secret, config)
        client = _http_client()
        try:
            resp = client.get(
                f"{_SHEETS}/{spreadsheet_id(config.get('spreadsheet'))}{path}",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                close()
        _raise_for(resp)
        return dict(resp.json())

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        self._get(config, secret_value, "", {"fields": "spreadsheetId"})

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        body = self._get(config, secret_value, "", {"fields": "sheets.properties.title"})
        return [str(s["properties"]["title"]) for s in body.get("sheets", [])]

    def _range(self, config: dict[str, Any], header_row: int, last_row: int | None) -> str:
        title = str(config.get("table") or config.get("sheet_name") or "").strip()
        if not title:
            raise InvalidNameError("Choose a sheet to read.")
        title = "'" + title.replace("'", "''") + "'"
        cell_range = str(config.get("cell_range") or "").strip()
        if cell_range:
            if not re.fullmatch(r"[A-Za-z]{1,3}\d{0,7}(:[A-Za-z]{1,3}\d{0,7})?", cell_range):
                raise InvalidNameError("The cell range must look like A1:F200.")
            return f"{title}!{cell_range}"
        end = f"ZZ{last_row}" if last_row else "ZZ"
        return f"{title}!A{header_row}:{end}"

    def _read(self, config: dict[str, Any], secret: str | None, *, sample: int | None) -> tuple[Any, bool]:
        import pandas as pd

        try:
            header_row = max(int(config.get("header_row") or 1), 1)
        except (TypeError, ValueError) as exc:
            raise InvalidNameError("The header row must be a whole number.") from exc
        last = header_row + sample if sample else None
        rng = self._range(config, header_row, last)
        render = "UNFORMATTED_VALUE" if str(config.get("value_render")) == "unformatted" else "FORMATTED_VALUE"
        body = self._get(
            config,
            secret,
            f"/values/{quote(rng, safe='')}",
            {"majorDimension": "ROWS", "valueRenderOption": render, "dateTimeRenderOption": "FORMATTED_STRING"},
        )
        values = body.get("values") or []
        if not values:
            return pd.DataFrame(), False
        width = max(len(r) for r in values)
        names = _column_names(list(values[0]), width)
        rows = [list(r) + [None] * (width - len(r)) for r in values[1:]]
        cap = common.row_cap(config)
        user = common.user_limit(config)
        if sample is None:
            if user is None:
                common.check_cap(len(rows), cap)
            else:
                rows = rows[: min(user, cap)]
        df = pd.DataFrame(rows, columns=names)
        truncated = bool(sample and len(rows) >= sample)
        return df, truncated

    def introspect(self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20) -> SchemaDescription:
        df, truncated = self._read(config, secret_value, sample=int(sample_rows))
        return SchemaDescription(
            columns=columns_from_dataframe(df),
            row_count=None if truncated else len(df),
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(df.head(int(sample_rows))),
        )

    def describe_table(self, *, config: dict[str, Any], secret_value: str | None, table: str) -> list[dict[str, Any]]:
        return self.introspect(config={**config, "table": table}, secret_value=secret_value, sample_rows=5).columns

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        df, _ = self._read(config, secret_value, sample=None)
        return df
