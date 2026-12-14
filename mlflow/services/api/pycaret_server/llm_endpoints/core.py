"""Synchronous side of a gateway call: who may call, budget, usage rows, concurrency.

Everything here runs in a worker thread with its own short database session.
Nothing holds a connection while a provider answers: the route copies what it
needs into a :class:`Plan` (plain data), closes the request session, and only
then talks to the network.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.billing.plans import effective_plan
from pycaret_server.config import get_settings
from pycaret_server.crypto import decrypt
from pycaret_server.db import ApiKey, User, Workspace
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints.models import LlmEndpoint, LlmPrice, LlmProvider, LlmUsage
from pycaret_server.llm_eval.models import LlmMonitorSetting
from pycaret_server.llm_endpoints import optimizer
from pycaret_server.llm_endpoints.prices import (
    Price,
    cost_micro,
    micro_to_usd,
    price_for,
)
from pycaret_server.llm_endpoints.providers import PRESETS
from pycaret_server.llm_endpoints.upstream import (
    MAX_TOKENS,
    ProviderRT,
    estimate_input_tokens,
    output_cap,
)

_log = logging.getLogger(__name__)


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
    #: ``primary`` (the endpoint's own models) or ``cheap`` (the optimizer's cheap-first model).
    tier: str = "primary"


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
    #: Stream time limit of this call (0 = the server default).
    max_stream_seconds: int = 0
    #: ``api`` for a gateway caller, ``internal`` for evaluation / LLM-vs runs (see LlmUsage.source).
    source: str = "api"
    #: Monitoring options of the endpoint (schema, sampling), or ``None`` when never set.
    monitor: dict[str, Any] | None = None
    #: ``(trace_id, parent_span_id)`` from the caller's W3C ``traceparent`` header: the call is
    #: then added to that trace as an ``llm`` span (metadata only, see genai).
    trace_parent: tuple[str, str] | None = None
    #: Normalized guardrail config of the endpoint (``ragops.guardrails``), ``None`` when none is on.
    guard: dict[str, Any] | None = None
    #: ``"<direction>:<rule>:<action>"`` of every guardrail that fired on this call (trace flags).
    guard_flags: list[str] = field(default_factory=list)
    #: Set when the call went through a deployed RAG pipeline: ``{"pipeline", "sources", ...}``.
    rag_meta: dict[str, Any] | None = None
    #: Active optimizer settings of the endpoint (``llm_endpoints.optimizer``), ``None`` when off.
    cache: dict[str, Any] | None = None
    route: dict[str, Any] | None = None
    cache_hit: bool = False
    #: Micro-USD the optimizer saved on this call (a cache hit's original cost, or cheap vs own model).
    saved_micro: int = 0
    #: Cost of cheap answers that were thrown away before the model that answered (billed to the call).
    extra_cost_micro: int = 0

    def cost_for(self, attempt: Attempt | None, tokens_in: int, tokens_out: int) -> int:
        if attempt is None or attempt.price is None:
            return 0
        return cost_micro(tokens_in, tokens_out, attempt.price)


def new_request_id() -> str:
    return "req_" + uuid.uuid4().hex[:24]


def workspace_of(db: Session, api_key_id: str | None, workspace_header: str | None) -> str:
    """The workspace of a gateway call: the key's own, else the ``X-Workspace-Id`` header."""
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
    return workspace_id


def new_request_id_hint(req: dict[str, Any]) -> str:
    """A stable-enough seed for the percentage roll-out of routing (the request id is created later)."""
    return uuid.uuid4().hex


def _cheap_attempt(db: Session, route: dict[str, Any], workspace_id: str, overrides: dict[str, tuple[float, float]]) -> Attempt | None:
    prov = db.get(LlmProvider, route["cheap_provider_id"])
    if prov is None or not prov.enabled or prov.workspace_id != workspace_id:
        return None
    preset = PRESETS.get(prov.kind)
    key_plain = decrypt(prov.api_key_encrypted) if prov.api_key_encrypted else None
    return Attempt(
        ProviderRT(prov.id, prov.name, prov.kind, prov.protocol, prov.base_url, key_plain),
        route["cheap_model"],
        price_for(route["cheap_model"], overrides, local=bool(preset and preset.local)),
        tier="cheap",
    )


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
    ip: str | None = None,
) -> Plan:
    """Authorize the caller and resolve alias -> providers, prices and the reservation."""
    from pycaret_server.api.workspaces import _require_access

    key = db.get(ApiKey, api_key_id) if api_key_id else None
    workspace_id = workspace_of(db, api_key_id, workspace_header)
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
    if ep.monthly_budget_micro is not None:
        for a in attempts:
            if a.price is None:
                # A price was removed after the budget was set: without it every call
                # would cost 0 and the budget would never stop anything.
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "llm_price_required",
                    "add a price for this model before setting a budget",
                    model=a.model,
                )
    cache_cfg, route_cfg = optimizer.load(db, ep.id)
    if route_cfg is not None and kind == "chat":
        cheap = _cheap_attempt(db, route_cfg, workspace_id, overrides)
        if cheap is not None and optimizer.route_eligible(route_cfg, req, estimate_input_tokens(req), new_request_id_hint(req)):
            attempts.insert(0, cheap)
        else:
            route_cfg = None
    else:
        route_cfg = None
    mon = db.scalar(select(LlmMonitorSetting).where(LlmMonitorSetting.endpoint_id == ep.id))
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
        monitor=(
            {
                "json_schema": mon.json_schema,
                "sample_rate": mon.sample_rate,
                "sample_retention_days": mon.sample_retention_days,
            }
            if mon is not None
            else None
        ),
    )
    plan.cache = cache_cfg if kind == "chat" and not stream else None
    plan.route = route_cfg
    if kind == "chat" and get_settings().ragops_enabled:
        from pycaret_server.ragops import guardrails

        plan.guard = guardrails.load_for_endpoint(db, ep.id)
    s = get_settings()
    ws_row = db.get(Workspace, workspace_id)
    free = ws_row is not None and effective_plan(ws_row) in ("evaluation", "free")
    plan.max_stream_seconds = s.llm_ep_free_max_stream_seconds if free else 0
    plan.concurrency_keys = [
        ("total", s.llm_ep_max_concurrent_total),
        (
            f"ws:{workspace_id}",
            s.llm_ep_max_concurrent_workspace_free if free else s.llm_ep_max_concurrent_workspace,
        ),
        (f"user:{user.id}", s.llm_ep_max_concurrent_user),
    ]
    # Only with a trusted forwarded-for header: otherwise every caller shares the proxy's address
    # and this cap would throttle the whole server.
    if ip and s.trust_forwarded_for:
        plan.concurrency_keys.append((f"ip:{ip}", s.llm_ep_max_concurrent_ip))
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


def unreserve(plan: Plan) -> None:
    """Give a reservation back when the call never started (cancelled while admitting)."""
    if plan.budget_micro is None or not plan.reserved_micro:
        return
    with session_factory()() as db:
        db.execute(
            update(LlmEndpoint)
            .where(LlmEndpoint.id == plan.endpoint_id, LlmEndpoint.period_key == plan.period)
            .values(reserved_micro=LlmEndpoint.reserved_micro - plan.reserved_micro)
        )
        db.commit()


def budget_state(plan: Plan) -> dict[str, float]:
    with session_factory()() as db:
        ep = db.get(LlmEndpoint, plan.endpoint_id)
        spent = ep.spent_micro if ep and ep.period_key == plan.period else 0
        return {
            "spent_usd": micro_to_usd(spent),
            "budget_usd": micro_to_usd(plan.budget_micro or 0),
        }


def _write_settlement(
    plan: Plan,
    cost: int,
    user_id: str | None,
    key_id: str | None,
    release_reservation: bool,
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
    quality: dict[str, Any] | None = None,
) -> None:
    quality = quality or {}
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
                api_key_id=key_id,
                user_id=user_id,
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
                cache_hit=plan.cache_hit,
                routed=bool(plan.route) and attempt is not None and attempt.tier == "cheap" or plan.extra_cost_micro > 0,
                saved_micro=plan.saved_micro,
                source=plan.source,
                empty=quality.get("empty"),
                refusal=quality.get("refusal"),
                schema_failed=quality.get("schema_failed"),
                created_at=datetime.now(UTC),
            )
        )
        _keep_sample(db, plan, quality.get("sample"))
        db.commit()


def _keep_sample(db: Session, plan: Plan, sample: dict[str, Any] | None) -> None:
    """Store one redacted sample of a call (only when the endpoint turned sampling on)."""
    if not sample or plan.source != "api":
        return
    from sqlalchemy import func

    from pycaret_server.llm_eval.models import LlmCallSample

    held = db.scalar(
        select(func.count())
        .select_from(LlmCallSample)
        .where(LlmCallSample.endpoint_id == plan.endpoint_id)
    )
    if int(held or 0) >= get_settings().llm_monitor_max_samples:
        return
    db.add(LlmCallSample(workspace_id=plan.workspace_id, endpoint_id=plan.endpoint_id, **sample))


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
    quality: dict[str, Any] | None = None,
) -> int:
    """Release the reservation, add the real cost, write the usage row. Returns micro-USD."""
    tokens_in = max(0, min(int(tokens_in), MAX_TOKENS))
    tokens_out = max(0, min(int(tokens_out), MAX_TOKENS))
    cost = plan.cost_for(attempt, tokens_in, tokens_out) + plan.extra_cost_micro
    if attempt is not None and attempt.tier == "cheap" and not plan.cache_hit:
        own = next((a for a in plan.attempts if a.tier == "primary"), None)
        plan.saved_micro = max(0, plan.cost_for(own, tokens_in, tokens_out) - cost) if own is not None else 0
    # The user or key may have been deleted while the call ran (their FK is SET NULL):
    # keep the cost and the row, drop the pseudonymous ids.
    for user_id, key_id in ((plan.user_id, plan.api_key_id), (None, None)):
        try:
            _write_settlement(
                plan, cost, user_id, key_id, release_reservation,
                status_=status_, http_status=http_status, error_code=error_code,
                tokens_in=tokens_in, tokens_out=tokens_out, estimated=estimated,
                attempt=attempt, latency_ms=latency_ms, fallback_used=fallback_used,
                quality=quality,
            )  # fmt: skip
            break
        except IntegrityError:
            if user_id is None and key_id is None:
                raise
    if plan.trace_parent is not None:
        _trace_call(
            plan,
            status_,
            error_code,
            tokens_in,
            tokens_out,
            cost,
            attempt,
            latency_ms,
            fallback_used,
        )
    return cost


def _trace_call(
    plan: Plan,
    status_: str,
    error_code: str | None,
    tokens_in: int,
    tokens_out: int,
    cost: int,
    attempt: Attempt | None,
    latency_ms: int,
    fallback_used: bool,
) -> None:
    """Add this call to the caller's trace: model, tokens, cost, latency; never the text."""
    try:
        from pycaret_server.genai.ingest import ingest
        from pycaret_server.genai.otlp import RawSpan
        from pycaret_server.genai.tracer import new_span_id

        trace_id, parent = plan.trace_parent  # type: ignore[misc]
        end = time.time_ns()
        attrs: dict[str, Any] = {
            "mymlflow.span.kind": "embedding" if plan.kind == "embeddings" else "llm",
            "mymlflow.gateway.endpoint": plan.endpoint_name,
            "mymlflow.gateway.request_id": plan.request_id,
            "mymlflow.gateway.fallback_used": bool(fallback_used),
            "gen_ai.usage.input_tokens": int(tokens_in),
            "gen_ai.usage.output_tokens": int(tokens_out),
            "mymlflow.cost_usd": micro_to_usd(cost),
            "mymlflow.redacted": True,
        }
        if attempt is not None:
            attrs["gen_ai.request.model"] = attempt.model
        if plan.guard_flags:
            attrs["mymlflow.guardrail.flags"] = ",".join(plan.guard_flags)[:300]
            blocked = any(f.endswith(":block") for f in plan.guard_flags)
            attrs["mymlflow.tag.guardrail"] = "blocked" if blocked else "flagged"
        if plan.rag_meta:
            attrs["mymlflow.rag.pipeline"] = str(plan.rag_meta.get("pipeline", ""))[:64]
            attrs["mymlflow.rag.chunks"] = ",".join(plan.rag_meta.get("chunk_ids", []))[:300]
            attrs["mymlflow.tag.rag_pipeline"] = str(plan.rag_meta.get("pipeline", ""))[:64]
        span = RawSpan(
            trace_id=trace_id,
            span_id=new_span_id(),
            parent_span_id=parent,
            name=f"gateway {plan.endpoint_name}",
            start_ns=end - int(latency_ms) * 1_000_000,
            end_ns=end,
            attributes=attrs,
            status_code=1 if status_ == "ok" else 2,
            status_message="" if status_ == "ok" else (error_code or status_),
            resource={"service.name": "mymlflow-gateway"},
        )
        with session_factory()() as db:
            ingest(db, plan.workspace_id, [span], source="gateway")
    except Exception:  # noqa: BLE001 - tracing must never break a gateway call
        _log.exception("could not add a gateway call to its trace (%s)", plan.request_id)


# ------------------------------------------------------------ concurrency
#
# Slots are counted in this process, or in Redis when the Redis backend is on
# (several API processes then share one count). A Redis slot expires on its
# own, so a crashed process cannot hold one forever.

_lock = threading.Lock()
_inflight: dict[str, int] = {}

#: Take one slot on every key or none. KEYS = slot sets, ARGV = now, expiry, token, limits...
_LUA_ACQUIRE = """
local now = tonumber(ARGV[1])
for i, key in ipairs(KEYS) do
  redis.call('ZREMRANGEBYSCORE', key, '-inf', now)
  if redis.call('ZCARD', key) >= tonumber(ARGV[3 + i]) then return 0 end
end
for i, key in ipairs(KEYS) do
  redis.call('ZADD', key, tonumber(ARGV[2]), ARGV[3])
  redis.call('EXPIRE', key, math.ceil(tonumber(ARGV[2]) - now) + 1)
end
return 1
"""

_redis_client: Any = None
_redis_down_until = 0.0
_SLOT_PREFIX = "pycaret:llm:slots:"


def _redis() -> Any:
    """The shared Redis client, or ``None`` (memory mode, or Redis recently failed)."""
    global _redis_client
    if time.monotonic() < _redis_down_until:
        return None
    if _redis_client is None:
        s = get_settings()
        if s.runs_backend != "redis" or not s.redis_url:
            return None
        try:
            import redis

            _redis_client = redis.Redis.from_url(
                s.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5
            )
        except Exception:  # noqa: BLE001 - missing package / bad URL: memory mode
            _log.warning("llm concurrency: redis unavailable, using memory", exc_info=True)
            return None
    return _redis_client


def _redis_failed() -> None:
    global _redis_down_until
    _redis_down_until = time.monotonic() + 30.0
    _log.warning("llm concurrency: redis error, using memory for 30 s", exc_info=True)


def _acquire_redis(client: Any, keys: list[tuple[str, int]]) -> Callable[[], None] | None:
    token = uuid.uuid4().hex
    now = time.time()
    # A slot outlives the longest call (stream cap or timeout) plus a margin.
    s = get_settings()
    ttl = max(s.llm_ep_max_stream_seconds, s.llm_ep_timeout_seconds) + 120
    names = [_SLOT_PREFIX + k for k, _ in keys]
    got = client.eval(
        _LUA_ACQUIRE, len(names), *names, now, now + ttl, token, *[n for _, n in keys]
    )
    if not int(got):
        return None
    done = False

    def release() -> None:
        nonlocal done
        if done:
            return
        done = True
        try:
            pipe = client.pipeline()
            for n in names:
                pipe.zrem(n, token)
            pipe.execute()
        except Exception:  # noqa: BLE001 - the slot expires on its own
            _log.warning("llm concurrency: could not release a redis slot", exc_info=True)

    release.blocking = True  # type: ignore[attr-defined]
    return release


def _acquire_memory(keys: list[tuple[str, int]]) -> Callable[[], None] | None:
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


def acquire(keys: list[tuple[str, int]]) -> Callable[[], None] | None:
    """Take one slot on every key, or none. Returns the release function, or ``None`` if full.

    Blocking (Redis): call it from a worker thread. ``release`` is idempotent.
    """
    client = _redis()
    if client is not None:
        try:
            return _acquire_redis(client, keys)
        except Exception:  # noqa: BLE001 - degrade to this process's own count
            _redis_failed()
    return _acquire_memory(keys)


def reset_for_tests() -> None:
    global _redis_client, _redis_down_until
    with _lock:
        _inflight.clear()
    _redis_client, _redis_down_until = None, 0.0


# ------------------------------------------------------------ maintenance


def sweep_stale_reservations() -> int:
    """Release reservations nothing can still hold. Returns the endpoints repaired.

    A call that dies without settling (a crash, a failed database write) leaves
    its worst-case cost in ``reserved_micro``. Every reserve and settle touches
    ``updated_at``, and no call outlives the stream cap, so an endpoint that holds
    a reservation and has not been touched for longer than that has none in flight.
    """
    s = get_settings()
    limit = max(s.llm_ep_max_stream_seconds, s.llm_ep_timeout_seconds) + 300
    cutoff = datetime.now(UTC) - timedelta(seconds=limit)
    with session_factory()() as db:
        res = db.execute(
            update(LlmEndpoint)
            .where(LlmEndpoint.reserved_micro > 0, LlmEndpoint.updated_at < cutoff)
            .values(reserved_micro=0)
        )
        db.commit()
        return int(res.rowcount or 0)


def purge_old_usage(batch: int = 5000, max_batches: int = 200) -> int:
    """Delete usage rows past the retention window, in small batches. Returns rows deleted."""
    cutoff = datetime.now(UTC) - timedelta(days=get_settings().llm_ep_usage_retention_days)
    total = 0
    for _ in range(max_batches):
        with session_factory()() as db:
            ids = db.scalars(
                select(LlmUsage.id)
                .where(LlmUsage.created_at < cutoff)
                .order_by(LlmUsage.id)
                .limit(batch)
            ).all()
            if not ids:
                break
            db.execute(delete(LlmUsage).where(LlmUsage.id.in_(ids)))
            db.commit()
            total += len(ids)
        if len(ids) < batch:
            break
    return total


def run_maintenance() -> None:
    """Scheduler entry: sweep stale reservations, then prune old usage rows."""
    from pycaret_server.llm_eval import alerts

    for fn in (
        sweep_stale_reservations,
        purge_old_usage,
        alerts.purge_expired_samples,
        alerts.evaluate_if_due,
        optimizer.purge_expired,
    ):
        try:
            fn()
        except Exception:  # noqa: BLE001 - the next tick retries
            _log.exception("llm endpoints maintenance step failed: %s", fn.__name__)
