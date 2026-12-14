"""Redis connector (redis-py): keys become rows.

``key_pattern`` (default ``*``) is walked with ``SCAN`` (never ``KEYS``, which blocks the
server). Per key only ``TYPE``, ``GET`` and the matching read command run, pipelined in batches.
A string is one row ``{key, type, value}``; a hash is one row with its fields as columns;
lists, sets, sorted sets and streams put their content in ``value`` as JSON text.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from pycaret_server.connectors import common, netutil
from pycaret_server.connectors.document import DocumentDriver, Increment
from pycaret_server.datasources._sql_common import checked_port
from pycaret_server.datasources.sql_guard import InvalidNameError

_BATCH = 200
_PREFIX_SCAN = 2000
_MAX_PREFIXES = 50
_MAX_ELEMENTS = 1000


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "on") if v not in (None, "") else False


def _text(v: Any) -> Any:
    return v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else v


def _norm(v: Any) -> Any:
    if isinstance(v, Mapping):
        return {str(_text(k)): _norm(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [_norm(x) for x in v]
    return _text(v)


class RedisDriver(DocumentDriver):
    kind = "redis"
    target_key = "key_pattern"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        import redis

        host = netutil.check_host_port(config.get("host"), config.get("port") or 6379)
        try:
            db = int(config.get("db") or 0)
        except (TypeError, ValueError) as exc:
            raise InvalidNameError("The database number must be a whole number.") from exc
        user = str(config.get("user") or "").strip() or None
        return redis.Redis(
            host=host,
            port=checked_port(config.get("port") or 6379),
            db=db,
            username=user,
            password=secret or None,
            ssl=_truthy(config.get("tls")),
            socket_connect_timeout=common.connect_timeout_s(),
            socket_timeout=common.query_timeout_s(),
            decode_responses=False,
        )

    def _target(self, config: dict[str, Any]) -> str:
        t = config.get("key_pattern") or config.get("table")
        return str(t).strip() if t and str(t).strip() else "*"

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        client.ping()

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        prefixes: dict[str, None] = {}
        seen = 0
        for raw in client.scan_iter(match="*", count=500):
            seen += 1
            key = _text(raw)
            if ":" in key:
                prefixes.setdefault(key.split(":", 1)[0] + ":*", None)
            if seen >= _PREFIX_SCAN or len(prefixes) >= _MAX_PREFIXES:
                break
        return ["*", *sorted(prefixes)]

    def _estimate(self, client: Any, config: dict[str, Any], target: str) -> int | None:
        if target == "*":
            try:
                return int(client.dbsize())
            except Exception:  # noqa: BLE001
                return None
        return None

    def _read_batch(self, client: Any, keys: list[Any]) -> list[dict[str, Any]]:
        pipe = client.pipeline(transaction=False)
        for k in keys:
            pipe.type(k)
        types = [_text(t) for t in pipe.execute()]
        pipe = client.pipeline(transaction=False)
        for k, t in zip(keys, types):
            if t == "string":
                pipe.get(k)
            elif t == "hash":
                pipe.hgetall(k)
            elif t == "list":
                pipe.lrange(k, 0, _MAX_ELEMENTS - 1)
            elif t == "set":
                pipe.srandmember(k, _MAX_ELEMENTS)
            elif t == "zset":
                pipe.zrange(k, 0, _MAX_ELEMENTS - 1, withscores=True)
            elif t == "stream":
                pipe.xrange(k, count=_MAX_ELEMENTS)
            else:
                pipe.type(k)  # unknown type: keep the position, value is dropped
        values = pipe.execute()
        rows: list[dict[str, Any]] = []
        for k, t, v in zip(keys, types, values):
            row: dict[str, Any] = {"key": _text(k), "type": t}
            if t == "hash":
                row.update({str(_text(f)): _text(x) for f, x in dict(v).items()})
            elif t in ("string", "list", "set", "zset", "stream"):
                row["value"] = _norm(v)
            rows.append(row)
        return rows

    def _documents(
        self,
        client: Any,
        config: dict[str, Any],
        *,
        target: str,
        limit: int,
        increment: Increment | None,
    ) -> Iterator[Mapping[str, Any]]:
        sent = 0
        batch: list[Any] = []

        def flush() -> Iterator[Mapping[str, Any]]:
            nonlocal sent
            for row in self._read_batch(client, batch):
                if increment is not None and not _newer(row.get(increment.key), increment.after):
                    continue
                yield row
                sent += 1
            batch.clear()

        for key in client.scan_iter(match=target, count=_BATCH):
            batch.append(key)
            if len(batch) >= _BATCH:
                yield from flush()
                if sent >= limit:
                    return
        yield from flush()


def _newer(value: Any, after: Any) -> bool:
    """Redis has no query language: the incremental key is compared on the client."""
    if value is None:
        return False
    try:
        return float(value) > float(after)
    except (TypeError, ValueError):
        return str(value) > str(after)
