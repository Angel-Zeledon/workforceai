"""Snowflake datasource driver.

Uses the official ``snowflake-connector-python`` client (needs the
optional ``snowflake`` extra — ``pycaret-server[snowflake]``, installed
with its ``[pandas]`` extra so ``cursor.fetch_pandas_all()`` — which
needs ``pyarrow`` under the hood — works out of the box). Like BigQuery,
this doesn't go through SQLAlchemy; the connector owns the whole
query → DataFrame path.

User queries run as one statement (``num_statements=1``), with a
statement timeout and a rolled-back transaction. Snowflake has no
read-only session the server can force, so the connection's role must
be read-only (least privilege): that is the only barrier against a
user-defined function with side effects.

Auth: password auth only for v1 (matching the single-secret-value model
every other driver in this package uses) — ``secret_value`` is the
Snowflake password. Key-pair / OAuth auth would need a richer secret
shape and is explicitly deferred (see the design doc's non-goals).

``_connect()`` is factored out (like BigQuery's ``_client()``)
specifically so tests can monkeypatch it with a fake connection/cursor,
without requiring the real ``snowflake-connector-python`` package.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)
from pycaret_server.datasources.sql_guard import resolve_user_query


def _connect(config: dict[str, Any], secret_value: str | None) -> Any:
    import snowflake.connector

    account = config.get("account")
    user = config.get("user")
    if not (account and user):
        raise DatasourceDriverError("snowflake config needs 'account' + 'user'")
    from pycaret_server.security.egress import snowflake_host

    # Egress: the connector only ever dials <account>.snowflakecomputing.com,
    # checked here and passed explicitly so no other host can be derived.
    kwargs: dict[str, Any] = {
        "account": account,
        "host": snowflake_host(account),
        "user": user,
        "password": secret_value,
    }
    for key in ("warehouse", "database", "schema", "role"):
        if config.get(key):
            kwargs[key] = config[key]
    kwargs["login_timeout"] = sql_guard.connect_timeout_s()
    kwargs["network_timeout"] = sql_guard.query_timeout_s()
    # Reads only: nothing is ever committed (user queries are rolled back).
    kwargs["autocommit"] = False
    return snowflake.connector.connect(**kwargs)


def _run_user_sql(cur: Any, sql: str) -> None:
    """Execute user SQL as exactly one statement with a client-side timeout.

    ``num_statements=1`` makes the connector (``MULTI_STATEMENT_COUNT``)
    reject a multi-statement string even if validation were bypassed.
    """
    cur.execute(sql, num_statements=1, timeout=sql_guard.query_timeout_s())


def _rollback(conn: Any) -> None:
    rb = getattr(conn, "rollback", None)
    if callable(rb):
        rb()


def _quote_ident(name: str) -> str:
    """Quote a Snowflake identifier with double-quotes.

    Refuses anything with an embedded double-quote or a control character."""
    if '"' in name or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise sql_guard.InvalidNameError(
            f"The name {name!r} cannot be used: it contains a double quote or a control character."
        )
    return '"' + name + '"'


def _resolve_query(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "snowflake")
    if q:
        return q
    table = config.get("table")
    if not table:
        raise DatasourceDriverError("snowflake config needs 'table' or 'query'")
    schema = config.get("schema")
    if schema:
        return f"SELECT * FROM {_quote_ident(schema)}.{_quote_ident(table)}"
    return f"SELECT * FROM {_quote_ident(table)}"


class SnowflakeDriver(DatasourceDriver):
    kind = "snowflake"

    def test_connection(
        self, *, config: dict[str, Any], secret_value: str | None
    ) -> tuple[bool, str | None]:
        conn = None
        try:
            conn = _connect(config, secret_value)
            cur = conn.cursor()
            try:
                cur.execute("SELECT 1")
            finally:
                cur.close()
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"
        finally:
            if conn is not None:
                conn.close()

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        database = config.get("database")
        if not database:
            raise DatasourceDriverError("snowflake config missing 'database'")
        # Quoted with the same checks as table names (no embedded '"'), before
        # any connection is opened.
        scope = (
            f"{_quote_ident(str(database))}.{_quote_ident(str(config['schema']))}"
            if config.get("schema")
            else _quote_ident(str(database))
        )
        conn = _connect(config, secret_value)
        try:
            cur = conn.cursor()
            try:
                cur.execute(f"SHOW TABLES IN {scope}")
                rows = cur.fetchall()
                # SHOW TABLES columns: (created_on, name, database_name,
                # schema_name, kind, ...) — indices 1 (name) and 3 (schema).
                cols = [c[0].lower() for c in cur.description]
                name_idx = cols.index("name")
                schema_idx = cols.index("schema_name")
                return [f"{r[schema_idx]}.{r[name_idx]}" for r in rows]
            finally:
                cur.close()
        finally:
            conn.close()

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        sample_rows: int = 20,
    ) -> SchemaDescription:
        from pycaret_server.datasources._sql_common import (
            columns_from_dataframe,
            sample_rows_from_dataframe,
        )

        conn = _connect(config, secret_value)
        try:
            query = _resolve_query(config)
            cur = conn.cursor()
            try:
                if config.get("query"):
                    try:
                        for stmt in sql_guard.session_guard_statements("snowflake"):
                            cur.execute(stmt)
                        _run_user_sql(
                            cur, sql_guard.limited_select("snowflake", query, int(sample_rows))
                        )
                        df = cur.fetch_pandas_all()
                        _rollback(conn)
                        _run_user_sql(cur, sql_guard.counted_select("snowflake", query))
                        count_row = cur.fetchone()
                    finally:
                        _rollback(conn)
                    return SchemaDescription(
                        columns=columns_from_dataframe(df),
                        row_count=int(count_row[0]) if count_row else None,
                        byte_count=None,
                        sample_rows=sample_rows_from_dataframe(df),
                    )
                cur.execute(f"{query} LIMIT {int(sample_rows)}")
                df = cur.fetch_pandas_all()
                cur.execute(f"SELECT COUNT(*) AS c FROM ({query})")
                count_row = cur.fetchone()
                row_count = int(count_row[0]) if count_row else None
            finally:
                cur.close()
        finally:
            conn.close()
        return SchemaDescription(
            columns=columns_from_dataframe(df),
            row_count=row_count,
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(df),
        )

    def read_full(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
    ) -> Any:
        conn = _connect(config, secret_value)
        try:
            cur = conn.cursor()
            try:
                if config.get("query"):
                    query = _resolve_query(config)
                    cap = sql_guard.max_rows()
                    try:
                        for stmt in sql_guard.session_guard_statements("snowflake"):
                            cur.execute(stmt)
                        _run_user_sql(cur, sql_guard.limited_select("snowflake", query, cap + 1))
                        df = cur.fetch_pandas_all()
                    finally:
                        _rollback(conn)
                    sql_guard.check_row_cap(len(df), cap)
                    return df
                cur.execute(_resolve_query(config))
                return cur.fetch_pandas_all()
            finally:
                cur.close()
        finally:
            conn.close()
