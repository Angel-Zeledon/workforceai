"""A busy database never freezes the whole API (production, 2026-12-20).

The audit row of every write was stored on the event loop: with no free
connection it waited there, and nothing else was answered meanwhile.
"""

from __future__ import annotations

import asyncio
import time

from pycaret_server.audit import AuditLogMiddleware


async def _ok(scope, receive, send):
    await receive()
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def test_slow_audit_write_does_not_stop_the_event_loop(monkeypatch) -> None:
    stored: list[str] = []

    def slow(self, scope, status, path, method, payload):
        time.sleep(0.6)
        stored.append(path)

    monkeypatch.setattr(AuditLogMiddleware, "_persist", slow)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/projects",
        "headers": [(b"content-type", b"application/json")],
        "client": ("1.2.3.4", 1),
    }

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(message):
        return None

    async def drive() -> float:
        worst, last, running = 0.0, time.monotonic(), True

        async def heartbeat():
            nonlocal worst, last
            while running:
                await asyncio.sleep(0.01)
                now = time.monotonic()
                worst, last = max(worst, now - last), now

        beat = asyncio.create_task(heartbeat())
        await asyncio.sleep(0.02)
        await AuditLogMiddleware(_ok)(scope, receive, send)
        running = False
        await beat
        return worst

    assert asyncio.run(drive()) < 0.4
    assert stored == ["/api/v1/projects"]


def test_pool_has_a_connection_for_every_request_thread() -> None:
    """Sync endpoints run in anyio's 40 threads; each holds one connection."""
    from pycaret_server.config import Settings
    from pycaret_server.db.session import postgres_pool_kwargs

    kw = postgres_pool_kwargs(Settings())
    assert kw["pool_size"] + kw["max_overflow"] > 40
    assert kw["pool_timeout"] <= 10

    small = postgres_pool_kwargs(Settings(db_pool_size=3, db_max_overflow=2))
    assert (small["pool_size"], small["max_overflow"]) == (3, 2)
