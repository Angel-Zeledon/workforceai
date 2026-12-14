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

User SQL queries run as ``SELECT TOP (n) * FROM (<query>) AS _pc_src``
(so T-SQL cannot start a second statement), with the pyodbc per-statement
timeout and ``LOCK_TIMEOUT``, inside a transaction that is always rolled
back. SQL Server has no read-only session the server can force, so the
connection must use a least-privilege, read-only login (e.g. only
``db_datareader``): that is the only barrier against non-transactional
side effects of user-defined functions.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import (
    build_sql_url,
    checked_odbc_driver,
    checked_ssl_mode,
    columns_from_dataframe,
    make_engine,
    sample_rows_from_dataframe,
)
from pycaret_server.datasources.write_frame import WriteFrameMixin
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.datasources.sql_guard import resolve_user_query

_DEFAULT_ODBC_DRIVER = "ODBC Driver 18 for SQL Server"


def _build_url(config: dict[str, Any], secret_value: str | None) -> Any:
    """Build the ``mssql+pyodbc://`` SQLAlchemy URL.

    Built with :func:`build_sql_url` (``URL.create``): user and password
    need no escaping, and host / database / port are validated so they
    cannot inject a query string or connection options.
    """
    db = config.get("database")
    if not db:
        raise DatasourceDriverError("sqlserver config missing 'database'")
    driver = checked_odbc_driver(config.get("driver") or _DEFAULT_ODBC_DRIVER)
    encrypt = "yes" if config.get("encrypt", True) else "no"
    trust = "yes" if config.get("trust_server_certificate", False) else "no"
    mode = checked_ssl_mode(config)
    if mode == "require":
        encrypt, trust = "yes", "yes"
    elif mode == "verify":
        encrypt, trust = "yes", "no"
    return build_sql_url(
        "mssql+pyodbc",
        user=config.get("user", "sa"),
        password=secret_value,
        host=config.get("host", "localhost"),
        port=config.get("port", 1433),
        database=db,
        query={"driver": driver, "Encrypt": encrypt, "TrustServerCertificate": trust},
    )


def _quote_ident(name: str) -> str:
    """Quote a T-SQL identifier with brackets.

    Refuses anything with an embedded closing bracket or NUL byte."""
    if "]" in name or "\x00" in name:
        raise sql_guard.InvalidNameError(
            f"The name {name!r} cannot be used: it contains a closing bracket (]) or a NUL byte."
        )
    return "[" + name + "]"


def _resolve_query_base(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "sqlserver")
    if q:
        return q
    table = config.get("table")
    if not table:
        raise DatasourceDriverError("sqlserver config needs 'table' or 'query'")
    schema = config.get("schema") or "dbo"
    return f"SELECT * FROM {_quote_ident(schema)}.{_quote_ident(table)}"


def _resolve_query(config: dict[str, Any]) -> str:
    """The query to run; an incremental key (see ``connectors.incremental``) narrows it to new rows."""
    from pycaret_server.connectors import incremental

    return incremental.wrap_query(_resolve_query_base(config), config, "sqlserver", _quote_ident)


class SqlServerDriver(WriteFrameMixin, ProbedConnection, DatasourceDriver):
    kind = "sqlserver"

    def _url(self, config: dict[str, Any], secret_value: str | None) -> Any:
        """The SQLAlchemy URL; managed variants (``connectors``) override it to add their sign-in."""
        return _build_url(config, secret_value)

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        from sqlalchemy import text

        eng = make_engine(self._url(config, secret_value))
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        from sqlalchemy import text

        schema = config.get("schema") or "dbo"
        eng = make_engine(self._url(config, secret_value))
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

        query = _resolve_query(config)
        if config.get("query"):
            cols, rows, total = sql_guard.run_guarded_query(
                self._url(config, secret_value),
                "sqlserver",
                query,
                limit=int(sample_rows),
                with_count=not config.get("_no_count"),
            )
            qdf = sql_guard.frame_from_rows(cols, rows)
            return SchemaDescription(
                columns=columns_from_dataframe(qdf),
                row_count=total,
                byte_count=None,
                sample_rows=sample_rows_from_dataframe(qdf),
            )
        eng = make_engine(self._url(config, secret_value))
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
        # Table mode too: the generated ``SELECT *`` runs in the read-only,
        # time-bounded session and is capped at ``sql_query_max_rows`` (DC-8).
        cols, rows, _ = sql_guard.run_guarded_query(
            self._url(config, secret_value),
            "sqlserver",
            _resolve_query(config),
            limit=None,
            with_count=False,
        )
        return sql_guard.frame_from_rows(cols, rows)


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
