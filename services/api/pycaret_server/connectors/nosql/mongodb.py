"""MongoDB connector (pymongo): one collection becomes one flattened table.

The client is built from parts (host, port, user, ...), never from a user-supplied URI, so a
connection cannot smuggle options (``?tlsInsecure=true``) or other hosts. Reads only: ``find``,
``list_collection_names``, ``estimated_document_count``. Filters are JSON and may not run
server-side code (``$where``, ``$function``, ``$accumulator``) or write (``$out``, ``$merge``).
"""

from __future__ import annotations

import datetime as _dt
import re
from collections.abc import Iterator, Mapping
from typing import Any

from pycaret_server.connectors import common, errors as cerr, netutil
from pycaret_server.connectors.document import DocumentDriver, Increment
from pycaret_server.datasources._sql_common import checked_database, checked_port
from pycaret_server.datasources.sql_guard import InvalidNameError

BANNED_OPERATORS = frozenset(
    {"$where", "$function", "$accumulator", "$out", "$merge", "$eval", "$jsonschema_script"}
)
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$")
_BATCH = 1000


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "on") if v not in (None, "") else False


def _after_value(after: Any) -> Any:
    """The watermark as a datetime when it is an ISO timestamp (Mongo compares by BSON type)."""
    if isinstance(after, str) and _ISO.match(after.strip()):
        try:
            return _dt.datetime.fromisoformat(after.strip().replace("Z", "+00:00"))
        except ValueError:
            return after
    return after


def build_filter(config: Mapping[str, Any], increment: Increment | None) -> dict[str, Any]:
    """The reader's JSON filter AND the incremental ``key > after`` condition."""
    flt = common.json_option(config.get("filter"), what="filter") or {}
    if not isinstance(flt, dict):
        raise cerr.coded(cerr.INVALID_FILTER, "The filter must be a JSON object.", detail=True)
    common.reject_operators(flt, BANNED_OPERATORS)
    if increment is not None:
        cond = {increment.key: {"$gt": _after_value(increment.after)}}
        return {"$and": [flt, cond]} if flt else cond
    return flt


class MongoDriver(DocumentDriver):
    kind = "mongodb"
    target_key = "collection"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        import pymongo

        host = str(config.get("host") or "").strip()
        if not host:
            raise InvalidNameError("Enter the MongoDB host.")
        srv = _truthy(config.get("srv"))
        hosts = [h.strip() for h in host.split(",") if h.strip()]
        if srv and len(hosts) != 1:
            raise InvalidNameError("A mongodb+srv connection takes exactly one host name.")
        port = checked_port(config.get("port") or 27017)
        checked = [
            netutil.check_host_port(h, None if srv else port) for h in hosts
        ]
        checked_database(config.get("database") or "admin")
        kwargs: dict[str, Any] = {
            "serverSelectionTimeoutMS": common.connect_timeout_s() * 1000,
            "connectTimeoutMS": common.connect_timeout_s() * 1000,
            "socketTimeoutMS": common.query_timeout_s() * 1000,
            "appname": "mymlflow-connector",
            "tls": _truthy(config.get("tls")) or srv,
            "retryWrites": False,
        }
        user = str(config.get("user") or "").strip()
        if user:
            kwargs.update(
                username=user,
                password=secret or "",
                authSource=str(config.get("auth_source") or "admin"),
            )
        if srv:
            # pymongo builds the SRV lookup from the URI form only.
            return pymongo.MongoClient(f"mongodb+srv://{checked[0]}", **kwargs)
        return pymongo.MongoClient(
            host=[f"{h}:{port}" for h in checked], **kwargs
        )

    def _db(self, client: Any, config: Mapping[str, Any]) -> Any:
        return client[checked_database(config.get("database") or "admin")]

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        client.admin.command("ping")
        self._db(client, config).list_collection_names()

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        return [n for n in self._db(client, config).list_collection_names() if not n.startswith("system.")]

    def _estimate(self, client: Any, config: dict[str, Any], target: str) -> int | None:
        if config.get("filter") or config.get(common.INCREMENT_KEY):
            return None
        try:
            return int(self._db(client, config)[target].estimated_document_count())
        except Exception:  # noqa: BLE001 - a count is a nicety
            return None

    def _documents(
        self,
        client: Any,
        config: dict[str, Any],
        *,
        target: str,
        limit: int,
        increment: Increment | None,
    ) -> Iterator[Mapping[str, Any]]:
        coll = self._db(client, config)[target]
        projection = common.projection_list(config.get("projection"))
        proj = {name: 1 for name in projection} if projection else None
        cursor = coll.find(build_filter(config, increment), proj)
        cursor = cursor.limit(int(limit)).batch_size(_BATCH).max_time_ms(
            common.query_timeout_s() * 1000
        )
        for doc in cursor:
            yield doc
