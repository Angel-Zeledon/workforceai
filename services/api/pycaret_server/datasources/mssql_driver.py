"""SQL Server datasource driver.

Connects via SQLAlchemy's ``mssql+pyodbc://`` dialect — the standard way
to reach SQL Server from Python. Needs the optional ``pyodbc`` extra
(``pycaret-server[sqlserver]``) **and** a system ODBC driver manager with
the "ODBC Driver 18 for SQL Server" (or whichever ``config['driver']``
names) installed at deploy time — that system-level piece can't be
`pip install`-ed and is out of scope for this driver; document it at
the ops layer.

``config['driver']`` (the ODBC driver *name*, not a Python import) and
the TLS flags (``encrypt`` / ``trust_server_certificate``) ride in the
connection URL's querystring, URL-encoded since ODBC driver names
contain spaces (``"ODBC Driver 18 for SQL Server"``).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import (
    columns_from_dataframe,
    quote_userinfo,
    sample_rows_from_dataframe,
)
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)
from pycaret_server.datasources.sql_guard import resolve_user_query

_DEFAULT_ODBC_DRIVER = "ODBC Driver 18 for SQL Server"


def _build_url(config: dict[str, Any], secret_value: str | None) -> str:
    """Build the ``mssql+pyodbc://`` SQLAlchemy URL.

    ``user``/``secret_value`` are URL-encoded via ``quote_userinfo``
    since either can contain reserved characters (``@``, ``:``, ``/``,
    ``%``, ...) that would otherwise corrupt the connection URL.
    """
    host = config.get("host", "localhost")
    port = config.get("port", 1433)
    db = config.get("database")
    user = quote_userinfo(config.get("user", "sa"))
    if not db:
        raise DatasourceDriverError("sqlserver config missing 'database'")
    pw_part = f":{quote_userinfo(secret_value)}" if secret_value else ""
    driver = str(config.get("driver") or _DEFAULT_ODBC_DRIVER)
    encrypt = "yes" if config.get("encrypt", True) else "no"
    trust = "yes" if config.get("trust_server_certificate", False) else "no"
    query = f"driver={quote_plus(driver)}&Encrypt={encrypt}&TrustServerCertificate={trust}"
    return f"mssql+pyodbc://{user}{pw_part}@{host}:{port}/{db}?{query}"


def _quote_ident(name: str) -> str:
    """Quote a T-SQL identifier with brackets.

    Refuses anything with an embedded closing bracket or NUL byte."""
    if "]" in name or "\x00" in name:
        raise DatasourceDriverError(f"invalid identifier {name!r}")
    return "[" + name + "]"


def _resolve_query(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "sqlserver")
    if q:
        return q
    table = config.get("table")
    if not table:
        raise DatasourceDriverError("sqlserver config needs 'table' or 'query'")
    schema = config.get("schema") or "dbo"
    return f"SELECT * FROM {_quote_ident(schema)}.{_quote_ident(table)}"


class SqlServerDriver(DatasourceDriver):
    kind = "sqlserver"

    def test_connection(
        self, *, config: dict[str, Any], secret_value: str | None
    ) -> tuple[bool, str | None]:
        from sqlalchemy import create_engine, text

        try:
            eng = create_engine(_build_url(config, secret_value))
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        from sqlalchemy import create_engine, text

        schema = config.get("schema") or "dbo"
        eng = create_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT table_schema, table_name "
                    "FROM information_schema.tables "
                    "WHERE table_schema = :schema "
                    "ORDER BY table_name"
                ),
                {"schema": schema},
            ).all()
        return [f"{s}.{t}" for s, t in rows]

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        sample_rows: int = 20,
    ) -> SchemaDescription:
        import pandas as pd
        from sqlalchemy import create_engine

        eng = create_engine(_build_url(config, secret_value))
        query = _resolve_query(config)
        if config.get("query"):
            guarded = create_engine(
                _build_url(config, secret_value), connect_args=sql_guard.connect_args("sqlserver")
            )
            cols, rows, total = sql_guard.fetch_query_rows(
                guarded, "sqlserver", query, limit=int(sample_rows), with_count=True
            )
            qdf = sql_guard.frame_from_rows(cols, rows)
            return SchemaDescription(
                columns=columns_from_dataframe(qdf),
                row_count=total,
                byte_count=None,
                sample_rows=sample_rows_from_dataframe(qdf),
            )
        with eng.connect() as conn:
            # SQL Server has no LIMIT — TOP goes right after SELECT.
            sampled = _inject_top(query, int(sample_rows))
            df = pd.read_sql(sampled, conn)
            count = pd.read_sql(f"SELECT COUNT(*) AS c FROM ({query}) AS src", conn)
        return SchemaDescription(
            columns=columns_from_dataframe(df),
            row_count=int(count.iloc[0, 0]) if len(count) else None,
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(df),
        )

    def read_full(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
    ) -> Any:
        import pandas as pd
        from sqlalchemy import create_engine

        if config.get("query"):
            guarded = create_engine(
                _build_url(config, secret_value), connect_args=sql_guard.connect_args("sqlserver")
            )
            return sql_guard.read_capped_frame(guarded, "sqlserver", _resolve_query(config))
        eng = create_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            return pd.read_sql(_resolve_query(config), conn)


def _inject_top(query: str, n: int) -> str:
    """Rewrite ``SELECT ...`` into ``SELECT TOP n ...`` (T-SQL has no LIMIT).

    Only rewrites a leading ``SELECT`` (case-insensitive); anything else
    (a query starting with a CTE, e.g.) is returned unchanged rather than
    mangled — the row-count query keeps working either way, only the
    sample-row cap is best-effort for non-``SELECT``-leading queries.
    """
    stripped = query.lstrip()
    if stripped[:6].upper() == "SELECT":
        return "SELECT TOP " + str(n) + " " + stripped[6:].lstrip()
    return query
