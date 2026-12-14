"""Shared state behind the notebook tunnel broker when several API replicas run.

Two moving parts, both tiny: an *owner key* per server (which replica holds the agent's tunnel) and
*pub/sub channels* per replica (frames travel between the replica that serves the browser and the replica
that owns the tunnel). ``MemoryBus`` is a process-local fake used by tests; ``RedisBus`` is the real one.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

_log = logging.getLogger("pycaret.notebooks.tunnel")

Handler = Callable[[str], Awaitable[None]]

OWNER_KEY = "nbt:owner:{server_id}"
IN_CHANNEL = "nbt:in:{replica}"
OUT_CHANNEL = "nbt:out:{replica}"


class TunnelBus(Protocol):
    async def set_owner(self, server_id: str, replica: str, ttl: int) -> None: ...

    async def get_owner(self, server_id: str) -> str | None: ...

    async def refresh_owner(self, server_id: str, replica: str, ttl: int) -> bool:
        """Extend the key only while ``replica`` still owns it; False when another replica took over."""

    async def del_owner(self, server_id: str, replica: str) -> None: ...

    async def publish(self, channel: str, message: str) -> None: ...

    def listen(self, channel: str, handler: Handler) -> asyncio.Task[None]: ...


class MemoryBus:
    """Process-local bus: lets tests run two brokers (two 'replicas') against one shared state."""

    def __init__(self) -> None:
        self.owners: dict[str, str] = {}
        self._handlers: dict[str, list[Handler]] = {}

    async def set_owner(self, server_id: str, replica: str, ttl: int) -> None:
        self.owners[server_id] = replica

    async def get_owner(self, server_id: str) -> str | None:
        return self.owners.get(server_id)

    async def refresh_owner(self, server_id: str, replica: str, ttl: int) -> bool:
        return self.owners.get(server_id) == replica

    async def del_owner(self, server_id: str, replica: str) -> None:
        if self.owners.get(server_id) == replica:
            del self.owners[server_id]

    async def publish(self, channel: str, message: str) -> None:
        for h in list(self._handlers.get(channel, [])):
            await h(message)

    def listen(self, channel: str, handler: Handler) -> asyncio.Task[None]:
        self._handlers.setdefault(channel, []).append(handler)

        async def _idle() -> None:
            try:
                await asyncio.Event().wait()
            finally:
                if handler in self._handlers.get(channel, []):
                    self._handlers[channel].remove(handler)

        return asyncio.ensure_future(_idle())


_REFRESH_LUA = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('expire', KEYS[1], ARGV[2]) else return 0 end"
_DEL_LUA = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


class RedisBus:
    """Redis implementation (``pip install pycaret-server[redis]``); late-imported like the job queue."""

    def __init__(self, url: str) -> None:
        import redis.asyncio as aioredis

        self._r: Any = aioredis.from_url(url, decode_responses=True)

    async def set_owner(self, server_id: str, replica: str, ttl: int) -> None:
        await self._r.set(OWNER_KEY.format(server_id=server_id), replica, ex=ttl)

    async def get_owner(self, server_id: str) -> str | None:
        return await self._r.get(OWNER_KEY.format(server_id=server_id))

    async def refresh_owner(self, server_id: str, replica: str, ttl: int) -> bool:
        return bool(await self._r.eval(_REFRESH_LUA, 1, OWNER_KEY.format(server_id=server_id), replica, ttl))

    async def del_owner(self, server_id: str, replica: str) -> None:
        await self._r.eval(_DEL_LUA, 1, OWNER_KEY.format(server_id=server_id), replica)

    async def publish(self, channel: str, message: str) -> None:
        await self._r.publish(channel, message)

    def listen(self, channel: str, handler: Handler) -> asyncio.Task[None]:
        async def _loop() -> None:
            while True:
                try:
                    ps = self._r.pubsub()
                    await ps.subscribe(channel)
                    async for msg in ps.listen():
                        if msg.get("type") == "message":
                            await handler(msg["data"])
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - reconnect; in-flight streams time out
                    _log.warning("tunnel bus %s: %s; reconnecting", channel, exc)
                    await asyncio.sleep(1.0)

        return asyncio.ensure_future(_loop())
