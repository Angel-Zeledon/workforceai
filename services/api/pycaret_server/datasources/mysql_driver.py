"""MySQL datasource driver.

Connects to a MySQL/MariaDB database described in ``config`` (host, port,
database, optional user) with the password in ``secret_value``. Reads
either a named table (``config['table']``) or a custom query
(``config['query']``) — same contract as ``postgres_driver.py``.

Uses ``pymysql`` (pure-Python DBAPI) via SQLAlchemy's
``mysql+pymysql://`` dialect. ``pymysql`` is an existing optional extra
(``pycaret-server[mysql]``) — it was declared in an earlier session but
had no driver consuming it until this one. Lazy-imported inside each
method (only ``sqlalchemy``/``pandas`` — both core deps — are imported;
``pymysql`` itself is discovered by SQLAlchemy's dialect loader when
``create_engine`` actually opens a connection).

MySQL has no separate "schema" concept — a "schema" IS a database, so
``list_tables`` filters ``information_schema.tables`` on
``table_schema = :database`` and returns ``"database.table"`` for
symmetry with the Postgres driver's ``"schema.table"`` shape.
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
    """Build the ``mysql+pymysql://`` SQLAlchemy URL.

    ``user``/``secret_value`` are URL-encoded via ``quote_userinfo``
    since either can contain reserved characters (``@``, ``:``, ``/``,
    ``%``, ...) that would otherwise corrupt the connection URL.
    """
    host = config.get("host", "localhost")
    port = config.get("port", 3306)
    db = config.get("database")
    user = quote_userinfo(config.get("user", "root"))
    if not db:
        raise DatasourceDriverError("mysql config missing 'database'")
    pw_part = f":{quote_userinfo(secret_value)}" if secret_value else ""
    return f"mysql+pymysql://{user}{pw_part}@{host}:{port}/{db}"


def _quote_ident(name: str) -> str:
    """Quote a MySQL identifier with backticks (not Postgres' double-quotes).

    Refuses anything with an embedded backtick or NUL byte."""
    if "`" in name or "\x00" in name:
        raise DatasourceDriverError(f"invalid identifier {name!r}")
    return "`" + name + "`"


def _resolve_query(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "mysql")
    if q:
        return q
    table = config.get("table")
    if not table:
        raise DatasourceDriverError("mysql config needs 'table' or 'query'")
    return f"SELECT * FROM {_quote_ident(table)}"


class MySQLDriver(DatasourceDriver):
    kind = "mysql"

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

        db = config.get("database")
        if not db:
            raise DatasourceDriverError("mysql config missing 'database'")
        eng = create_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT table_schema, table_name "
                    "FROM information_schema.tables "
                    "WHERE table_schema = :schema "
                    "ORDER BY table_name"
                ),
                {"schema": db},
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
                _build_url(config, secret_value), connect_args=sql_guard.connect_args("mysql")
            )
            cols, rows, total = sql_guard.fetch_query_rows(
                guarded, "mysql", query, limit=int(sample_rows), with_count=True
            )
            qdf = sql_guard.frame_from_rows(cols, rows)
            return SchemaDescription(
                columns=columns_from_dataframe(qdf),
                row_count=total,
                byte_count=None,
                sample_rows=sample_rows_from_dataframe(qdf),
            )
        with eng.connect() as conn:
            df = pd.read_sql(f"{query} LIMIT {int(sample_rows)}", conn)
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
                _build_url(config, secret_value), connect_args=sql_guard.connect_args("mysql")
            )
            return sql_guard.read_capped_frame(guarded, "mysql", _resolve_query(config))
        eng = create_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            return pd.read_sql(_resolve_query(config), conn)
