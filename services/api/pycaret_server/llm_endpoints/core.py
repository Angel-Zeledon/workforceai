"""Synchronous side of a gateway call: who may call, budget, usage rows, concurrency.

Everything here runs in a worker thread with its own short database session.
Nothing holds a connection while a provider answers: the route copies what it
needs into a :class:`Plan` (plain data), closes the request session, and only
then talks to the network.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.crypto import decrypt
from pycaret_server.db import ApiKey, User
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints.models import LlmEndpoint, LlmPrice, LlmProvider, LlmUsage
from pycaret_server.llm_endpoints.prices import (
    Price,
    cost_micro,
    micro_to_usd,
    price_for,
)
from pycaret_server.llm_endpoints.providers import PRESETS
from pycaret_server.llm_endpoints.upstream import (
    ProviderRT,
    estimate_input_tokens,
    output_cap,
)


def period_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def session_factory() -> Any:
    """The live session factory (looked up late so tests can swap the engine)."""
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory


# ------------------------------------------------------------------ plan


@dataclass
class Attempt:
    provider: ProviderRT
    model: str
    price: Price | None


@dataclass
class Plan:
    """Everything a call needs, as plain data (no ORM objects, no session)."""

    request_id: str
    workspace_id: str
    endpoint_id: str
    endpoint_name: str
    user_id: str | None
    api_key_id: str | None
    cap: int
    attempts: list[Attempt]
    kind: str  # chat | embeddings
    stream: bool
    budget_micro: int | None
    period: str
    reserved_micro: int = 0
    rate_limit_per_min: int | None = None
    concurrency_keys: list[tuple[str, int]] = field(default_factory=list)

    def cost_for(self, attempt: Attempt | None, tokens_in: int, tokens_out: int) -> int:
        if attempt is None or attempt.price is None:
            return 0
        return cost_micro(tokens_in, tokens_out, attempt.price)


def new_request_id() -> str:
    return "req_" + uuid.uuid4().hex[:24]


def prepare(
    db: Session,
    user: User,
    api_key_id: str | None,
    workspace_header: str | None,
    alias: str,
    *,
    kind: str,
    stream: bool,
    req: dict[str, Any],
) -> Plan:
    """Authorize the caller and resolve alias -> providers, prices and the reservation."""
    from pycaret_server.api.workspaces import _require_access

    key = db.get(ApiKey, api_key_id) if api_key_id else None
    if key is not None and key.workspace_id is not None:
        if workspace_header and workspace_header != key.workspace_id:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "llm_workspace_mismatch",
                "this API key belongs to a different workspace",
            )
        workspace_id: str | None = key.workspace_id
    else:
        workspace_id = workspace_header
    if not workspace_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "llm_workspace_required",
            "send the workspace id in the X-Workspace-Id header (or use a key bound to a workspace)",
        )
    member = _require_access(user, db, workspace_id)
    if member is not None and member.role == "viewer":
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_is_read_only",
            "your workspace role is read-only",
        )
    if member is not None and member.role == "service_account" and key is None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_is_read_only",
            "your workspace role is read-only",
        )

    ep = db.scalar(
        select(LlmEndpoint).where(
            LlmEndpoint.workspace_id == workspace_id,
            LlmEndpoint.name == alias,
            LlmEndpoint.enabled.is_(True),
        )
    )
    if ep is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "llm_endpoint_not_found",
            "no enabled LLM endpoint with that name in this workspace",
            name=alias[:64],
        )
    overrides = {
        r.model: (r.input_per_mtok, r.output_per_mtok)
        for r in db.scalars(select(LlmPrice).where(LlmPrice.workspace_id == workspace_id))
    }
    attempts: list[Attempt] = []
    for pid, model in (
        (ep.primary_provider_id, ep.primary_model),
        (ep.fallback_provider_id, ep.fallback_model),
    ):
        if not pid or not model:
            continue
        prov = db.get(LlmProvider, pid)
        if prov is None or not prov.enabled or prov.workspace_id != workspace_id:
            continue
        if kind == "chat" or prov.protocol != "anthropic":
            preset = PRESETS.get(prov.kind)
            key_plain = decrypt(prov.api_key_encrypted) if prov.api_key_encrypted else None
            attempts.append(
                Attempt(
                    ProviderRT(
                        prov.id, prov.name, prov.kind, prov.protocol, prov.base_url, key_plain
                    ),
                    model,
                    price_for(model, overrides, local=bool(preset and preset.local)),
                )
            )
    if (
        kind == "embeddings"
        and ep.primary_provider_id
        and not any(a.provider.id == ep.primary_provider_id for a in attempts)
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "llm_embeddings_unsupported",
            "embeddings need an OpenAI-compatible provider",
        )
    if not attempts:
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY,
            "llm_all_failed",
            "every provider of this endpoint failed",
            attempts=0,
            reason="no_provider",
        )
    cap = ep.max_output_tokens
    est_in = estimate_input_tokens(req)
    out = output_cap(req, cap) if kind == "chat" else 0
    reserve = max((a.price[0] * est_in + a.price[1] * out) if a.price else 0.0 for a in attempts)
    plan = Plan(
        request_id=new_request_id(),
        workspace_id=workspace_id,
        endpoint_id=ep.id,
        endpoint_name=ep.name,
        user_id=user.id,
        api_key_id=api_key_id,
        cap=cap,
        attempts=attempts,
        kind=kind,
        stream=stream,
        budget_micro=ep.monthly_budget_micro,
        period=period_now(),
        reserved_micro=int(-(-reserve // 1)) if ep.monthly_budget_micro is not None else 0,
        rate_limit_per_min=ep.rate_limit_per_min,
    )
    s = get_settings()
    plan.concurrency_keys = [(f"ws:{workspace_id}", s.llm_ep_max_concurrent_workspace)]
    if api_key_id:
        plan.concurrency_keys.append((f"key:{api_key_id}", s.llm_ep_max_concurrent_key))
    return plan


# ----------------------------------------------------------------- budget


def reserve(plan: Plan) -> bool:
    """Reserve the worst-case cost in one atomic statement; False = over budget."""
    if plan.budget_micro is None:
        return True
    with session_factory()() as db:
        db.execute(
            update(LlmEndpoint)
            .where(LlmEndpoint.id == plan.endpoint_id, LlmEndpoint.period_key != plan.period)
            .values(period_key=plan.period, spent_micro=0, reserved_micro=0)
        )
        res = db.execute(
            update(LlmEndpoint)
            .where(
                LlmEndpoint.id == plan.endpoint_id,
                LlmEndpoint.spent_micro + LlmEndpoint.reserved_micro + plan.reserved_micro
                <= plan.budget_micro,
            )
            .values(reserved_micro=LlmEndpoint.reserved_micro + plan.reserved_micro)
        )
        db.commit()
        return res.rowcount == 1


def budget_state(plan: Plan) -> dict[str, float]:
    with session_factory()() as db:
        ep = db.get(LlmEndpoint, plan.endpoint_id)
        spent = ep.spent_micro if ep and ep.period_key == plan.period else 0
        return {
            "spent_usd": micro_to_usd(spent),
            "budget_usd": micro_to_usd(plan.budget_micro or 0),
        }


def finalize(
    plan: Plan,
    *,
    status_: str,
    http_status: int,
    error_code: str | None,
    tokens_in: int,
    tokens_out: int,
    estimated: bool,
    attempt: Attempt | None,
    latency_ms: int,
    fallback_used: bool,
    release_reservation: bool = True,
) -> int:
    """Release the reservation, add the real cost, write the usage row. Returns micro-USD."""
    cost = plan.cost_for(attempt, tokens_in, tokens_out)
    with session_factory()() as db:
        if plan.budget_micro is not None and release_reservation:
            db.execute(
                update(LlmEndpoint)
                .where(LlmEndpoint.id == plan.endpoint_id, LlmEndpoint.period_key == plan.period)
                .values(
                    reserved_micro=LlmEndpoint.reserved_micro - plan.reserved_micro,
                    spent_micro=LlmEndpoint.spent_micro + cost,
                )
            )
        elif cost:
            db.execute(
                update(LlmEndpoint)
                .where(LlmEndpoint.id == plan.endpoint_id)
                .values(spent_micro=LlmEndpoint.spent_micro + cost)
            )
        db.add(
            LlmUsage(
                workspace_id=plan.workspace_id,
                endpoint_id=plan.endpoint_id,
                endpoint_name=plan.endpoint_name,
                api_key_id=plan.api_key_id,
                user_id=plan.user_id,
                request_id=plan.request_id,
                model=(attempt.model if attempt else "")[:160],
                kind=plan.kind,
                stream=plan.stream,
                status=status_,
                http_status=http_status,
                error_code=error_code,
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                estimated=estimated,
                cost_micro=cost,
                latency_ms=latency_ms,
                fallback_used=fallback_used,
                created_at=datetime.now(UTC),
            )
        )
        db.commit()
    return cost


# ------------------------------------------------------------ concurrency

_lock = threading.Lock()
_inflight: dict[str, int] = {}


def acquire(keys: list[tuple[str, int]]) -> Callable[[], None] | None:
    """Take one slot on every key, or none. Returns the release function, or ``None`` if full."""
    taken: list[str] = []
    with _lock:
        for key, limit in keys:
            if _inflight.get(key, 0) >= limit:
                for k in taken:
                    _inflight[k] -= 1
                return None
            _inflight[key] = _inflight.get(key, 0) + 1
            taken.append(key)
    done = False

    def release() -> None:
        nonlocal done
        if done:
            return
        done = True
        with _lock:
            for k in taken:
                _inflight[k] = max(_inflight.get(k, 1) - 1, 0)
                if not _inflight[k]:
                    _inflight.pop(k, None)

    return release


def reset_for_tests() -> None:
    with _lock:
        _inflight.clear()
