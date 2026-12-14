"""Call the platform's own REST routes in-process, as the run's initiator.

Built-in tools never touch tables directly: they send an HTTP request through the ASGI app
with a short-lived access token of the person who started the run. The authorization is
therefore exactly the REST authorization (roles, project access, demo blocks, plan caps), and
the audit log names that person. Swapping identity (an agent key with its own scope) is one
change in :meth:`PlatformClient.token_for`.
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Any

from pycaret_server.agent_runtime.errors import AgentError

API = "/api/v1"
TOKEN_TTL_MINUTES = 5
_app: Any = None
_lock = threading.Lock()


def set_app(app: Any) -> None:
    """Called by ``create_app``: the app whose routes tools call."""
    global _app
    with _lock:
        _app = app


def get_app() -> Any:
    if _app is None:  # a worker process that never built the app
        from pycaret_server.app import app as default_app

        set_app(default_app)
    return _app


@dataclass
class Response:
    status: int
    body: Any


class PlatformClient:
    def __init__(self, user: Any, *, run_id: str, api_key: str | None = None) -> None:
        self.user = user
        self.run_id = run_id
        #: agents-ship: the agent's own API key (``run_as: "agent"``): its scopes apply.
        self.api_key = api_key

    def token_for(self) -> str:
        from pycaret_server.auth import create_access_token

        return create_access_token(
            user_id=self.user.id,
            email=self.user.email,
            is_superuser=bool(self.user.is_superuser),
            ttl_minutes=TOKEN_TTL_MINUTES,
            token_version=int(getattr(self.user, "token_version", 0) or 0),
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        idem_key: str | None = None,
        timeout: float = 120.0,
    ) -> Response:
        import httpx

        if self.api_key:
            headers = {"X-API-Key": self.api_key, "X-Agent-Run": self.run_id}
        else:
            headers = {"Authorization": f"Bearer {self.token_for()}", "X-Agent-Run": self.run_id}
        if idem_key:
            headers["Idempotency-Key"] = idem_key

        async def _go() -> Response:
            transport = httpx.ASGITransport(app=get_app())
            async with httpx.AsyncClient(
                transport=transport, base_url="http://agent-runtime.internal", timeout=timeout
            ) as c:
                r = await c.request(method, API + path, json=json, params=params, headers=headers)
            try:
                body = r.json()
            except ValueError:
                body = r.text[:2000]
            return Response(r.status_code, body)

        try:
            return asyncio.run(_go())
        except RuntimeError as exc:  # called from inside a running loop
            raise AgentError("agent_tool_failed", f"The tool {path} failed.", tool=path) from exc
