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


def _build_url(config: dict[str, Any], secret_value: str | None) -> str:
    """Build the ``oracle+oracledb://`` SQLAlchemy URL.

    ``user``/``secret_value`` are URL-encoded via ``quote_userinfo``
    since either can contain reserved characters (``@``, ``:``, ``/``,
    ``%``, ...) that would otherwise corrupt the connection URL.
    """
    host = config.get("host", "localhost")
    port = config.get("port", 1521)
    raw_user = config.get("user")
    if not raw_user:
        raise DatasourceDriverError("oracle config missing 'user'")
    user = quote_userinfo(raw_user)
    pw_part = f":{quote_userinfo(secret_value)}" if secret_value else ""
    service_name = config.get("service_name")
    sid = config.get("sid")
    if service_name:
        return f"oracle+oracledb://{user}{pw_part}@{host}:{port}/?service_name={service_name}"
    if sid:
        return f"oracle+oracledb://{user}{pw_part}@{host}:{port}/{sid}"
    raise DatasourceDriverError("oracle config needs 'service_name' or 'sid'")


def _quote_ident(name: str) -> str:
    """Quote an Oracle identifier with double-quotes.

    Refuses anything with an embedded double-quote or NUL byte."""
    if '"' in name or "\x00" in name:
        raise DatasourceDriverError(f"invalid identifier {name!r}")
    return '"' + name + '"'


def _resolve_query(config: dict[str, Any]) -> str:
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


class OracleDriver(DatasourceDriver):
    kind = "oracle"

    def test_connection(
        self, *, config: dict[str, Any], secret_value: str | None
    ) -> tuple[bool, str | None]:
        from sqlalchemy import create_engine, text

        try:
            eng = create_engine(_build_url(config, secret_value))
            with eng.connect() as conn:
                conn.execute(text("SELECT 1 FROM dual"))
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        from sqlalchemy import create_engine, text

        owner = _owner(config)
        eng = create_engine(_build_url(config, secret_value))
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
        from sqlalchemy import create_engine

        eng = create_engine(_build_url(config, secret_value))
        query = _resolve_query(config)
        if config.get("query"):
            guarded = create_engine(
                _build_url(config, secret_value), connect_args=sql_guard.connect_args("oracle")
            )
            cols, rows, total = sql_guard.fetch_query_rows(
                guarded, "oracle", query, limit=int(sample_rows), with_count=True
            )
            qdf = sql_guard.frame_from_rows(cols, rows)
            return SchemaDescription(
                columns=columns_from_dataframe(qdf),
                row_count=total,
                byte_count=None,
                sample_rows=sample_rows_from_dataframe(qdf),
            )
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
        import pandas as pd
        from sqlalchemy import create_engine

        if config.get("query"):
            guarded = create_engine(
                _build_url(config, secret_value), connect_args=sql_guard.connect_args("oracle")
            )
            return sql_guard.read_capped_frame(guarded, "oracle", _resolve_query(config))
        eng = create_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            return pd.read_sql(_resolve_query(config), conn)
