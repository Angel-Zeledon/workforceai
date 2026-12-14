"""Oracle datasource driver.

Connects via SQLAlchemy's ``oracle+oracledb://`` dialect using the
``python-oracledb`` client (needs the optional ``oracle`` extra —
``pycaret-server[oracle]``). ``oracledb`` was picked over the legacy
``cx_Oracle`` specifically because it has a **thin mode**: no Oracle
Instant Client install required on the server host, which matters a lot
for a self-hosted platform that shouldn't need bespoke system packages
per connector.

Oracle addresses a database with either a ``service_name`` (modern,
preferred — works with pluggable databases / RAC) or a ``sid`` (legacy).
``config`` takes either; ``service_name`` wins if both are given.

Oracle also has no separate "database" concept the way Postgres/MySQL
do — a connection reaches one *instance* and tables are owned by a
*schema* (== a user account). ``list_tables`` therefore queries
``all_tables`` filtered by ``owner``, defaulting to
``config['user'].upper()`` (Oracle identifiers are upper-cased unless
quoted, so this matches what ``CREATE TABLE`` produced by an
unquoted-identifier session actually stored).
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import (
    build_sql_url,
    checked_name,
    columns_from_dataframe,
    make_engine,
    sample_rows_from_dataframe,
)
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.datasources.sql_guard import resolve_user_query


def _build_url(config: dict[str, Any], secret_value: str | None) -> Any:
    """Build the ``oracle+oracledb://`` SQLAlchemy URL.

    Built with :func:`build_sql_url` (``URL.create``): user and password
    need no escaping, and host / database / port are validated so they
    cannot inject a query string or connection options.
    """
    raw_user = config.get("user")
    if not raw_user:
        raise DatasourceDriverError("oracle config missing 'user'")
    service_name = config.get("service_name")
    sid = config.get("sid")
    parts: dict[str, Any] = {
        "user": raw_user,
        "password": secret_value,
        "host": config.get("host", "localhost"),
        "port": config.get("port", 1521),
    }
    if service_name:
        svc = checked_name(service_name, "service name")
        return build_sql_url("oracle+oracledb", **parts, query={"service_name": svc})
    if sid:
        return build_sql_url("oracle+oracledb", **parts, database=checked_name(sid, "SID"))
    raise DatasourceDriverError("oracle config needs 'service_name' or 'sid'")


def _quote_ident(name: str) -> str:
    """Quote an Oracle identifier with double-quotes.

    Refuses anything with an embedded double-quote or NUL byte."""
    if '"' in name or "\x00" in name:
        raise sql_guard.InvalidNameError(
            f"The name {name!r} cannot be used: it contains a double quote or a NUL byte."
        )
    return '"' + name + '"'


def _resolve_query_base(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "oracle")
    if q:
        return q
    table = config.get("table")
    if not table:
        raise DatasourceDriverError("oracle config needs 'table' or 'query'")
    schema = config.get("schema")
    if schema:
        return f"SELECT * FROM {_quote_ident(schema)}.{_quote_ident(table)}"
    return f"SELECT * FROM {_quote_ident(table)}"


def _resolve_query(config: dict[str, Any]) -> str:
    """The query to run; an incremental key (see ``connectors.incremental``) narrows it to new rows."""
    from pycaret_server.connectors import incremental

    return incremental.wrap_query(_resolve_query_base(config), config, "oracle", _quote_ident)


def _paginate(query: str, n: int) -> str:
    """Append Oracle's row-limiting clause to ``query``.

    Oracle 12c+ supports ``FETCH FIRST``; older releases would need
    ``ROWNUM`` instead, but 12c is EOL-adjacent enough that this is the
    reasonable modern default. Factored out (like the SQL Server
    driver's ``_inject_top``) so tests can substitute a portable
    pagination clause without needing a real Oracle-dialect backend.
    """
    return f"{query} FETCH FIRST {int(n)} ROWS ONLY"


def _owner(config: dict[str, Any]) -> str:
    schema = config.get("schema")
    if schema:
        return str(schema)
    user = config.get("user")
    if not user:
        raise DatasourceDriverError("oracle config missing 'user'")
    return str(user).upper()


class OracleDriver(ProbedConnection, DatasourceDriver):
    kind = "oracle"

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        from sqlalchemy import text

        eng = make_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            conn.execute(text("SELECT 1 FROM dual"))

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        from sqlalchemy import text

        owner = _owner(config)
        eng = make_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT owner, table_name FROM all_tables "
                    "WHERE owner = :owner ORDER BY table_name"
                ),
                {"owner": owner},
            ).all()
        return [f"{o}.{t}" for o, t in rows]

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
                _build_url(config, secret_value),
                "oracle",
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
        eng = make_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            df = pd.read_sql(_paginate(query, sample_rows), conn)
            count = pd.read_sql(f"SELECT COUNT(*) AS c FROM ({query}) src", conn)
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
            _build_url(config, secret_value),
            "oracle",
            _resolve_query(config),
            limit=None,
            with_count=False,
        )
        return sql_guard.frame_from_rows(cols, rows)
