"""Postgres datasource driver.

Connects to a Postgres database described in ``config`` (host, port,
database, optional schema) with the password in ``secret_value``. Reads
either a named table (``config['table']``) or a custom query
(``config['query']``).

``psycopg`` / ``sqlalchemy`` are already deps for the server itself,
so this driver pulls in no new install-time cost. The connection is
opened per call and closed in a ``finally`` — for tight loops a
connection-pooled variant lands when we have a real workload to
benchmark against.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import (
    build_sql_url,
    checked_ssl_mode,
    make_engine,
)
from pycaret_server.datasources.write_frame import WriteFrameMixin
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.datasources.sql_guard import resolve_user_query


def _build_url(
    config: dict[str, Any], secret_value: str | None, *, default_port: int = 5432
) -> Any:
    """Build the ``postgresql+psycopg://`` SQLAlchemy URL.

    ``default_port`` lets :class:`~pycaret_server.datasources.redshift_driver.RedshiftDriver`
    reuse this exact function at 5439 instead of duplicating the driver —
    Redshift speaks the Postgres wire protocol for ordinary SQL.

    Built with :func:`build_sql_url` (``URL.create``): user and password
    need no escaping, and host / database / port are validated so they
    cannot inject a query string or connection options.
    """
    db = config.get("database")
    if not db:
        raise DatasourceDriverError("postgres config missing 'database'")
    return build_sql_url(
        "postgresql+psycopg",
        user=config.get("user", "postgres"),
        password=secret_value,
        host=config.get("host", "localhost"),
        port=config.get("port", default_port),
        database=db,
        query=_ssl_query(config),
    )


def _ssl_query(config: dict[str, Any]) -> dict[str, str]:
    """libpq SSL options for ``ssl_mode`` (``default`` leaves libpq's own ``prefer``)."""
    mode = checked_ssl_mode(config)
    if mode == "require":
        return {"sslmode": "require"}
    if mode == "verify":
        # libpq 16+: ``system`` = the operating system's trusted roots.
        return {"sslmode": "verify-full", "sslrootcert": "system"}
    return {}


def _quote_ident(name: str) -> str:
    """Quote a SQL identifier defensively. Refuses anything with
    embedded double-quotes since our use-case never legitimately needs
    one."""
    if '"' in name or "\x00" in name:
        raise sql_guard.InvalidNameError(
            f"The name {name!r} cannot be used: it contains a double quote or a NUL byte."
        )
    return '"' + name + '"'


def _resolve_query_base(config: dict[str, Any]) -> str:
    """Return the SELECT used by introspect / read_full.

    Prefers ``config['query']`` when provided; otherwise builds a
    ``SELECT * FROM "schema"."table"`` from the table fields. Names are
    quoted to dodge keyword collisions; embedded quotes are refused.
    """
    q = resolve_user_query(config, "postgres")
    if q:
        return q
    table = config.get("table")
    if not table:
        raise DatasourceDriverError("postgres config needs 'table' or 'query'")
    schema = config.get("schema")
    if schema:
        return f"SELECT * FROM {_quote_ident(schema)}.{_quote_ident(table)}"
    return f"SELECT * FROM {_quote_ident(table)}"


def _resolve_query(config: dict[str, Any]) -> str:
    """The query to run; an incremental key (see ``connectors.incremental``) narrows it to new rows."""
    from pycaret_server.connectors import incremental

    return incremental.wrap_query(_resolve_query_base(config), config, "postgres", _quote_ident)


class PostgresDriver(WriteFrameMixin, ProbedConnection, DatasourceDriver):
    kind = "postgres"

    # Overridden by ``RedshiftDriver`` (5439) — Redshift is wire-compatible
    # with Postgres so it reuses this whole class rather than duplicating it.
    DEFAULT_PORT: int = 5432

    def _url(self, config: dict[str, Any], secret_value: str | None) -> Any:
        return _build_url(config, secret_value, default_port=self.DEFAULT_PORT)

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        from sqlalchemy import text

        eng = make_engine(self._url(config, secret_value))
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        from sqlalchemy import text

        eng = make_engine(self._url(config, secret_value))
        schema = config.get("schema") or "public"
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
            return self._introspect_query(config, secret_value, query, sample_rows)
        eng = make_engine(self._url(config, secret_value))
        # LIMIT only the sample; row_count is a separate cheap query.
        with eng.connect() as conn:
            df = pd.read_sql(f"{query} LIMIT {int(sample_rows)}", conn)
            # ``SELECT COUNT(*)`` against the same source — wrap in a
            # subquery so it works for both raw tables and user queries.
            count = pd.read_sql(f"SELECT COUNT(*) AS c FROM ({query}) AS src", conn)
        columns = []
        for col in df.columns:
            s = df[col]
            sample = s.dropna().iloc[0] if s.dropna().shape[0] else None
            columns.append(
                {
                    "name": str(col),
                    "dtype": str(s.dtype),
                    "nullable": True,
                    "sample": _jsonable(sample),
                }
            )
        return SchemaDescription(
            columns=columns,
            row_count=int(count.iloc[0, 0]) if len(count) else None,
            byte_count=None,
            sample_rows=[
                {k: _jsonable(v) for k, v in row.items()} for row in df.to_dict(orient="records")
            ],
        )

    def _dialect(self) -> str:
        return self.kind

    def _introspect_query(
        self,
        config: dict[str, Any],
        secret_value: str | None,
        query: str,
        sample_rows: int,
    ) -> SchemaDescription:
        """Introspect a user-written query under the read-only / limit guards."""
        cols, rows, total = sql_guard.run_guarded_query(
            self._url(config, secret_value),
            self._dialect(),
            query,
            limit=int(sample_rows),
            with_count=not config.get("_no_count"),
        )
        df = sql_guard.frame_from_rows(cols, rows)
        columns = []
        for col in df.columns:
            s = df[col]
            sample = s.dropna().iloc[0] if s.dropna().shape[0] else None
            columns.append(
                {
                    "name": str(col),
                    "dtype": str(s.dtype),
                    "nullable": True,
                    "sample": _jsonable(sample),
                }
            )
        return SchemaDescription(
            columns=columns,
            row_count=total,
            byte_count=None,
            sample_rows=[
                {k: _jsonable(v) for k, v in row.items()} for row in df.to_dict(orient="records")
            ],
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
            self._dialect(),
            _resolve_query(config),
            limit=None,
            with_count=False,
        )
        return sql_guard.frame_from_rows(cols, rows)


def _jsonable(v: Any) -> Any:
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
    except Exception:  # noqa: BLE001
        pass
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)
