"""Call an endpoint alias from inside the server, through the gateway's own path.

Same steps as ``POST /llm/v1/chat/completions`` (authorize, alias, rate limit,
concurrency slot, budget reservation, egress-guarded call, settlement, usage row);
only the HTTP request and response are left out. No new outbound path: the provider is
reached by :func:`upstream.make_client` exactly as the gateway reaches it, so budgets,
caps and usage logs apply to every call.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints import core, gateway


@dataclass
class ChatOutcome:
    content: str
    tokens_in: int
    tokens_out: int
    cost_micro: int
    latency_ms: float


def _prepare(user_id: str, workspace_id: str, alias: str, req: dict[str, Any]) -> core.Plan:
    from pycaret_server.db import User

    with core.session_factory()() as db:
        user = db.get(User, user_id)
        if user is None:
            raise ApiError(404, "user_not_found", "user not found")
        return core.prepare(
            db, user, None, workspace_id, alias, kind="chat", stream=False, req=req
        )


async def chat_once(
    app: Any,
    user_id: str,
    workspace_id: str,
    alias: str,
    messages: list[dict[str, str]],
    *,
    max_tokens: int,
    source: str = "internal",
    guard: bool = False,
    temperature: float = 0.0,
) -> ChatOutcome:
    """One non-streaming completion. Raises :class:`ApiError` exactly as the route would
    (402 budget, 429 caps, 502/504 provider failures)."""
    gateway._require_enabled()  # noqa: SLF001
    req: dict[str, Any] = {
        "model": alias,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    gateway._check_shape(req, "chat")  # noqa: SLF001
    started = time.perf_counter()
    plan = await gateway._thread(_prepare, user_id, workspace_id, alias, req)  # noqa: SLF001
    plan.source = source
    # Internal callers skip the endpoint's guardrails unless they ask for them (the playground
    # does, so people can try a policy); a judge call never recurses into guardrails.
    if not guard:
        plan.guard = None
    if guard:
        await gateway._guard_input(plan, req, app, False)  # noqa: SLF001
    release = await gateway._admit(SimpleNamespace(app=app), plan)  # noqa: SLF001
    resp = await gateway._run_plain(plan, req, release, app=app)  # noqa: SLF001
    latency = (time.perf_counter() - started) * 1000
    body = json.loads(resp.body)
    choice = (body.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content")
    usage = body.get("usage") or {}
    cost_usd = float(resp.headers.get("x-mlflow-cost-usd") or 0)
    return ChatOutcome(
        content=content if isinstance(content, str) else "",
        tokens_in=int(usage.get("prompt_tokens") or 0),
        tokens_out=int(usage.get("completion_tokens") or 0),
        cost_micro=int(round(cost_usd * 1_000_000)),
        latency_ms=latency,
    )


async def embed_once(
    app: Any, user_id: str, workspace_id: str, alias: str, texts: list[str], *, source: str = "internal"
) -> list[list[float]]:
    """Embeddings of ``texts`` through an endpoint alias (same gateway path as ``chat_once``)."""
    gateway._require_enabled()  # noqa: SLF001
    req: dict[str, Any] = {"model": alias, "input": texts}
    gateway._check_shape(req, "embeddings")  # noqa: SLF001

    def prepare() -> core.Plan:
        from pycaret_server.db import User

        with core.session_factory()() as db:
            user = db.get(User, user_id)
            if user is None:
                raise ApiError(404, "user_not_found", "user not found")
            return core.prepare(
                db, user, None, workspace_id, alias, kind="embeddings", stream=False, req=req
            )

    plan = await gateway._thread(prepare)  # noqa: SLF001
    plan.source = source
    plan.guard = None
    release = await gateway._admit(SimpleNamespace(app=app), plan)  # noqa: SLF001
    resp = await gateway._run_plain(plan, req, release, app=app)  # noqa: SLF001
    body = json.loads(resp.body)
    rows = sorted(body.get("data") or [], key=lambda r: int(r.get("index", 0)))
    return [[float(x) for x in (r.get("embedding") or [])] for r in rows]
