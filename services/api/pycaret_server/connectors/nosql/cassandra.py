"""Apache Cassandra connector (cassandra-driver): a table becomes a flattened table.

CQL has no subqueries and a free-form ``WHERE`` would be an injection surface, so there is no
user filter: the statement is always ``SELECT * FROM "keyspace"."table" [WHERE "key" > ?] LIMIT n``
with checked identifiers and the incremental value bound as a parameter. ``ALLOW FILTERING`` is
added only when the connection sets ``allow_filtering``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from pycaret_server.connectors import common, netutil
from pycaret_server.connectors.document import DocumentDriver, Increment
from pycaret_server.datasources._sql_common import checked_port
from pycaret_server.datasources.sql_guard import InvalidNameError

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,47}")


def quote(name: Any, what: str = "name") -> str:
    """A CQL identifier: letters, digits and underscore only (CQL quoting would allow more)."""
    text = str(name or "").strip()
    if not _IDENT.fullmatch(text):
        raise InvalidNameError(f"The {what} may only contain letters, digits and _ (max 48).")
    return '"' + text + '"'


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "on") if v not in (None, "") else False


def select_statement(
    keyspace: str, table: str, limit: int, increment: Increment | None, allow_filtering: bool
) -> tuple[str, list[Any]]:
    """``(cql, params)``; the table name may be ``keyspace.table`` or just ``table``."""
    ks, _, tbl = table.rpartition(".")
    ks = ks or keyspace
    cql = f"SELECT * FROM {quote(ks, 'keyspace')}.{quote(tbl, 'table')}"
    params: list[Any] = []
    if increment is not None:
        cql += f" WHERE {quote(increment.key, 'incremental key')} > %s"
        params.append(increment.after)
    cql += f" LIMIT {int(limit)}"
    if allow_filtering and increment is not None:
        cql += " ALLOW FILTERING"
    return cql, params


class CassandraDriver(DocumentDriver):
    kind = "cassandra"
    target_key = "table"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        from cassandra.cluster import Cluster

        host = netutil.check_host_port(config.get("host"), config.get("port") or 9042)
        port = checked_port(config.get("port") or 9042)
        kwargs: dict[str, Any] = {
            "contact_points": [host],
            "port": port,
            "connect_timeout": common.connect_timeout_s(),
            "protocol_version": 4,
        }
        user = str(config.get("user") or "").strip()
        if user:
            from cassandra.auth import PlainTextAuthProvider

            kwargs["auth_provider"] = PlainTextAuthProvider(username=user, password=secret or "")
        dc = str(config.get("local_datacenter") or "").strip()
        if dc:
            from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy

            kwargs["load_balancing_policy"] = TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc=dc))
        try:  # Python 3.12 removed asyncore: use the asyncio reactor when it is there.
            from cassandra.io.asyncioreactor import AsyncioConnection

            kwargs["connection_class"] = AsyncioConnection
        except ImportError:
            pass
        cluster = Cluster(**kwargs)
        try:
            session = cluster.connect()
        except Exception:
            cluster.shutdown()
            raise
        session.default_timeout = common.query_timeout_s()
        return _Handle(cluster, session)

    def _close(self, client: Any) -> None:
        client.cluster.shutdown()

    def _keyspace(self, config: Mapping[str, Any]) -> str:
        return quote(config.get("keyspace"), "keyspace").strip('"')

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        ks = self._keyspace(config)
        rows = client.session.execute(
            "SELECT keyspace_name FROM system_schema.keyspaces WHERE keyspace_name = %s", [ks]
        )
        if not list(rows):
            from pycaret_server.connectors import errors as cerr

            raise cerr.coded(cerr.COLLECTION_NOT_FOUND)

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        ks = self._keyspace(config)
        rows = client.session.execute(
            "SELECT table_name FROM system_schema.tables WHERE keyspace_name = %s", [ks]
        )
        return [r.table_name if hasattr(r, "table_name") else r[0] for r in rows]

    def describe_table(
        self, *, config: dict[str, Any], secret_value: str | None, table: str
    ) -> list[dict[str, Any]]:
        client = self._open(config, secret_value)
        try:
            ks = self._keyspace(config)
            rows = client.session.execute(
                "SELECT column_name, type, kind FROM system_schema.columns "
                "WHERE keyspace_name = %s AND table_name = %s",
                [ks, table.rpartition(".")[2]],
            )
            return [
                {
                    "name": str(r.column_name),
                    "dtype": str(r.type),
                    "nullable": str(r.kind) not in ("partition_key", "clustering"),
                    "sample": None,
                }
                for r in rows
            ]
        finally:
            self._close(client)

    def _documents(
        self,
        client: Any,
        config: dict[str, Any],
        *,
        target: str,
        limit: int,
        increment: Increment | None,
    ) -> Iterator[Mapping[str, Any]]:
        cql, params = select_statement(
            self._keyspace(config), target, limit, increment, _truthy(config.get("allow_filtering"))
        )
        for row in client.session.execute(cql, params or None):
            yield row._asdict() if hasattr(row, "_asdict") else dict(row)


class _Handle:
    def __init__(self, cluster: Any, session: Any) -> None:
        self.cluster = cluster
        self.session = session
