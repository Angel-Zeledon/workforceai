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
        query=_ssl_query(config),
    )


def _ssl_query(config: dict[str, Any]) -> dict[str, str]:
    """pymysql SSL options (via SQLAlchemy's ``ssl_*`` URL keys) for ``ssl_mode``.

    The server dials a validated IP address (egress guard), so the host name is
    never part of the TLS handshake: ``verify`` checks the certificate chain
    against the system's trusted roots, not the host name in it.
    """
    mode = checked_ssl_mode(config)
    if mode == "require":
        return {"ssl_check_hostname": "false"}
    if mode == "verify":
        import ssl

        cafile = ssl.get_default_verify_paths().cafile
        try:
            import certifi

            cafile = certifi.where()
        except ImportError:
            pass
        out = {"ssl_check_hostname": "false"}
        if cafile:
            out["ssl_ca"] = cafile
        return out
    return {}


def _quote_ident(name: str) -> str:
    """Quote a MySQL identifier with backticks (not Postgres' double-quotes).

    Refuses anything with an embedded backtick or NUL byte."""
    if "`" in name or "\x00" in name:
        raise sql_guard.InvalidNameError(
            f"The name {name!r} cannot be used: it contains a backtick (`) or a NUL byte."
        )
    return "`" + name + "`"


def _resolve_query_base(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "mysql")
    if q:
        return q
    table = config.get("table")
    if not table:
        raise DatasourceDriverError("mysql config needs 'table' or 'query'")
    return f"SELECT * FROM {_quote_ident(table)}"


def _resolve_query(config: dict[str, Any]) -> str:
    """The query to run; an incremental key (see ``connectors.incremental``) narrows it to new rows."""
    from pycaret_server.connectors import incremental

    return incremental.wrap_query(_resolve_query_base(config), config, "mysql", _quote_ident)


class MySQLDriver(WriteFrameMixin, ProbedConnection, DatasourceDriver):
    kind = "mysql"
    #: SQL dialect passed to ``sql_guard`` (the MariaDB subclass sets ``"mariadb"``).
    dialect = "mysql"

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

        db = config.get("database")
        if not db:
            raise DatasourceDriverError("mysql config missing 'database'")
        eng = make_engine(self._url(config, secret_value))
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
                self._url(config, secret_value),
                self.dialect,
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
        # Table mode too: the generated ``SELECT *`` runs in the read-only,
        # time-bounded session and is capped at ``sql_query_max_rows`` (DC-8).
        cols, rows, _ = sql_guard.run_guarded_query(
            self._url(config, secret_value),
            self.dialect,
            _resolve_query(config),
            limit=None,
            with_count=False,
        )
        return sql_guard.frame_from_rows(cols, rows)
