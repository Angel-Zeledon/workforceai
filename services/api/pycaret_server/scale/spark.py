"""Spark / Databricks through Spark Connect (``pyspark[connect]``, Apache-2.0).

A ``spark`` data source reads a table or one read-only ``SELECT`` (validated by
``sql_guard`` with the ``spark`` dialect: backticks, no ``$`` substitution, no
``reflect`` / ``java_method``) from a Spark Connect endpoint, Databricks
clusters included (``cluster_id``). It is also a batch-scoring target: the
predictions of a partitioned batch can be appended to a Spark table.

Spark has no read-only session the server can force: the token must belong to
a least-privilege identity (read on the source, write only on the target
schema), as for Snowflake and BigQuery. ``pyspark`` is an optional extra
(``pycaret-server[spark]``); without it the kind is listed as unavailable.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Any

from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.scale.errors import ScaleError

_CLUSTER_OK = re.compile(r"[A-Za-z0-9-]{1,64}")
_NAME_OK = re.compile(r"[A-Za-z0-9_]{1,128}")
DEFAULT_PORT = 15002

#: Tests replace this to run without a cluster: ``(connection_string) -> session``.
_session_factory: Callable[[str], Any] | None = None


def set_session_factory(factory: Callable[[str], Any] | None) -> None:
    global _session_factory  # noqa: PLW0603
    _session_factory = factory


def _names(value: Any, what: str) -> list[str]:
    """``a.b.c`` split into checked parts (letters, digits, underscore)."""
    from pycaret_server.datasources.sql_guard import InvalidNameError

    parts = str(value or "").split(".")
    if not 1 <= len(parts) <= 3 or not all(_NAME_OK.fullmatch(p) for p in parts):
        raise InvalidNameError(
            f"The {what} may only use letters, digits and _ (catalog.schema.table)."
        )
    return parts


def table_ref(value: Any, what: str = "table name") -> str:
    return ".".join(f"`{p}`" for p in _names(value, what))


def connection_string(config: dict[str, Any], secret_value: str | None) -> str:
    """``sc://host:port/;use_ssl=true;token=...;x-databricks-cluster-id=...`` from checked parts."""
    from pycaret_server.datasources._sql_common import checked_host, checked_port
    from pycaret_server.datasources.sql_guard import InvalidNameError

    host = checked_host(config.get("host") or "")
    port = checked_port(config.get("port") or DEFAULT_PORT)
    params = []
    if config.get("use_ssl", True):
        params.append("use_ssl=true")
    if secret_value:
        if any(c in secret_value for c in ";/") or any(
            ord(c) < 33 or ord(c) == 127 for c in secret_value
        ):
            raise InvalidNameError("The access token has characters a Spark connection cannot use.")
        params.append(f"token={secret_value}")
    cluster = config.get("cluster_id")
    if cluster:
        if not _CLUSTER_OK.fullmatch(str(cluster)):
            raise InvalidNameError("The cluster id may only use letters, digits and -.")
        params.append(f"x-databricks-cluster-id={cluster}")
    host_part = f"[{host}]" if ":" in host else host
    return f"sc://{host_part}:{port}/" + ("" if not params else ";" + ";".join(params))


def session(config: dict[str, Any], secret_value: str | None) -> Any:
    """A Spark Connect session (egress-checked host); the caller stops it."""
    url = connection_string(config, secret_value)
    if _session_factory is not None:
        return _session_factory(url)
    from pycaret_server.security.egress import check_host

    check_host(str(config.get("host")), int(config.get("port") or DEFAULT_PORT))
    try:
        from pyspark.sql import SparkSession
    except ImportError as exc:
        raise ScaleError(
            "spark_unavailable",
            "Spark connections need the Spark Connect client on this server "
            "(pycaret-server[spark]).",
            status=501,
        ) from exc
    return SparkSession.builder.remote(url).create()


def _stop(spark: Any) -> None:
    try:
        spark.stop()
    except Exception:  # noqa: BLE001 - releasing a remote session is best effort
        pass


def resolve_query(config: dict[str, Any]) -> str:
    from pycaret_server.datasources.sql_guard import resolve_user_query

    q = resolve_user_query(config, "spark")
    if q:
        return q
    if not config.get("table"):
        raise DatasourceDriverError("spark config needs 'table' or 'query'")
    return f"SELECT * FROM {table_ref(config['table'])}"


def iter_tables(
    config: dict[str, Any], secret_value: str | None, query: str, *, chunk_rows: int
) -> Iterator[Any]:
    """Arrow tables of ``query``, ``chunk_rows`` rows at a time (partition by partition)."""
    from pycaret_server.scale.store import table_from_rows

    spark = session(config, secret_value)
    try:
        df = spark.sql(query)
        columns = [str(c) for c in df.columns]
        buf: list[tuple] = []
        for row in df.toLocalIterator():
            buf.append(tuple(row))
            if len(buf) >= chunk_rows:
                yield table_from_rows(columns, buf)
                buf = []
        if buf:
            yield table_from_rows(columns, buf)
    finally:
        _stop(spark)


def write_table(
    config: dict[str, Any], secret_value: str | None, table: str, frame: Any, *, mode: str
) -> int:
    """Append (or overwrite, first partition only) ``frame`` to a Spark table."""
    if mode not in ("append", "overwrite"):
        raise ScaleError("spark_write_mode_invalid", "The write mode must be append or overwrite.")
    ref = ".".join(_names(table, "target table"))
    spark = session(config, secret_value)
    try:
        sdf = spark.createDataFrame(frame)
        sdf.write.mode(mode).saveAsTable(ref)
        return int(len(frame))
    finally:
        _stop(spark)


class SparkDriver(ProbedConnection, DatasourceDriver):
    """Data source over Spark Connect (Databricks included)."""

    kind = "spark"

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        spark = session(config, secret_value)
        try:
            spark.sql("SELECT 1").collect()
        finally:
            _stop(spark)

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        spark = session(config, secret_value)
        try:
            schema = config.get("schema")
            if schema:
                _names(schema, "schema")
            tables = spark.catalog.listTables(schema) if schema else spark.catalog.listTables()
            out = []
            for t in tables:
                ns = getattr(t, "namespace", None) or []
                prefix = ".".join(ns) if isinstance(ns, (list, tuple)) else str(ns or "")
                out.append(f"{prefix}.{t.name}" if prefix else str(t.name))
            return out[:5000]
        finally:
            _stop(spark)

    def introspect(
        self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20
    ) -> SchemaDescription:
        from pycaret_server.datasources import sql_guard
        from pycaret_server.datasources._sql_common import (
            columns_from_dataframe,
            sample_rows_from_dataframe,
        )

        query = resolve_query(config)
        spark = session(config, secret_value)
        try:
            sample = spark.sql(sql_guard.limited_select("spark", query, int(sample_rows))).toPandas()
            count = spark.sql(sql_guard.counted_select("spark", query)).collect()
            total = int(count[0][0]) if count else None
        finally:
            _stop(spark)
        return SchemaDescription(
            columns=columns_from_dataframe(sample),
            row_count=total,
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(sample),
        )

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        """Capped at ``sql_query_max_rows`` like every SQL source; larger data goes
        through a partitioned extraction (``scale/extract.py``)."""
        import pandas as pd

        from pycaret_server.datasources import sql_guard

        cap = sql_guard.max_rows()
        tables = list(
            iter_tables(
                config,
                secret_value,
                sql_guard.limited_select("spark", resolve_query(config), cap + 1),
                chunk_rows=50_000,
            )
        )
        frame = (
            pd.concat([t.to_pandas() for t in tables], ignore_index=True)
            if tables
            else pd.DataFrame()
        )
        sql_guard.check_row_cap(len(frame), cap)
        return frame
