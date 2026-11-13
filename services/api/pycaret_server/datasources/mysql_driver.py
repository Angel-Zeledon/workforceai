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
    build_sql_url,
    columns_from_dataframe,
    make_engine,
    sample_rows_from_dataframe,
)
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)
from pycaret_server.datasources.sql_guard import resolve_user_query


def _build_url(config: dict[str, Any], secret_value: str | None) -> Any:
    """Build the ``mysql+pymysql://`` SQLAlchemy URL.

    Built with :func:`build_sql_url` (``URL.create``): user and password
    need no escaping, and host / database / port are validated so they
    cannot inject a query string or connection options.
    """
    db = config.get("database")
    if not db:
        raise DatasourceDriverError("mysql config missing 'database'")
    return build_sql_url(
        "mysql+pymysql",
        user=config.get("user", "root"),
        password=secret_value,
        host=config.get("host", "localhost"),
        port=config.get("port", 3306),
        database=db,
    )


def _quote_ident(name: str) -> str:
    """Quote a MySQL identifier with backticks (not Postgres' double-quotes).

    Refuses anything with an embedded backtick or NUL byte."""
    if "`" in name or "\x00" in name:
        raise sql_guard.InvalidNameError(
            f"The name {name!r} cannot be used: it contains a backtick (`) or a NUL byte."
        )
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
        from sqlalchemy import text

        try:
            eng = make_engine(_build_url(config, secret_value))
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        from sqlalchemy import text

        db = config.get("database")
        if not db:
            raise DatasourceDriverError("mysql config missing 'database'")
        eng = make_engine(_build_url(config, secret_value))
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

        query = _resolve_query(config)
        if config.get("query"):
            cols, rows, total = sql_guard.run_guarded_query(
                _build_url(config, secret_value),
                "mysql",
                query,
                limit=int(sample_rows),
                with_count=True,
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

        if config.get("query"):
            cols, rows, _ = sql_guard.run_guarded_query(
                _build_url(config, secret_value),
                "mysql",
                _resolve_query(config),
                limit=None,
                with_count=False,
            )
            return sql_guard.frame_from_rows(cols, rows)
        eng = make_engine(_build_url(config, secret_value))
        with eng.connect() as conn:
            return pd.read_sql(_resolve_query(config), conn)
