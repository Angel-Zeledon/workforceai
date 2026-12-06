"""Agent tokens: minting, hashing and the dependency that resolves a request.

A token is ``mlfa_`` + 256 random bits. Only its sha256 is stored, so a database
leak does not give anyone an agent. Unknown, revoked and rotated-away tokens all
answer the same 401, so the response says nothing about which tokens exist.
"""

from __future__ import annotations

import hashlib
import secrets
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request, status
from sqlalchemy import select

from pycaret_server.config import get_settings
from pycaret_server.db import ComputeAgent
from pycaret_server.db import session as _session_mod
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import check_limit, client_ip, enforce_limit, record_hit

TOKEN_PREFIX = "mlfa_"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def mint_token() -> tuple[str, str, str]:
    """``(plaintext, display prefix, sha256)``."""
    plaintext = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return plaintext, plaintext[: len(TOKEN_PREFIX) + 6], hash_token(plaintext)


@dataclass(frozen=True)
class AgentPrincipal:
    """Who is calling: a detached snapshot, so no DB session is held while it polls."""

    id: str
    workspace_id: str
    name: str


def status_of(agent: ComputeAgent, now: datetime | None = None) -> str:
    """``revoked`` | ``online`` | ``offline``."""
    if agent.revoked_at is not None:
        return "revoked"
    seen = agent.last_seen_at
    if seen is None:
        return "offline"
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=UTC)
    age = ((now or datetime.now(UTC)) - seen).total_seconds()
    return "online" if age <= get_settings().agent_offline_after_seconds else "offline"


_AUDIT_LRU_MAX = 1000
#: Most failed-token audit rows the whole server writes per minute, whatever the addresses.
_AUDIT_PER_MINUTE = 30
_last_failure_audit: "OrderedDict[str, float]" = OrderedDict()
_global_audit = {"window": 0.0, "count": 0}


def audit_auth_failure(ip: str) -> None:
    """At most one ``agent.auth_failed`` row per address per minute and 30 per minute overall.

    The per-address memory is a bounded LRU, so a scanner rotating addresses can neither
    grow it nor reset it, and the overall sample keeps the audit table from being flooded.
    """
    import time

    from pycaret_server.db import AuditLog

    now = time.monotonic()
    last = _last_failure_audit.get(ip)
    if last is not None and now - last < 60:
        _last_failure_audit.move_to_end(ip)
        return
    if now - _global_audit["window"] >= 60:
        _global_audit["window"], _global_audit["count"] = now, 0
    if _global_audit["count"] >= _AUDIT_PER_MINUTE:
        return
    _global_audit["count"] += 1
    _last_failure_audit[ip] = now
    _last_failure_audit.move_to_end(ip)
    while len(_last_failure_audit) > _AUDIT_LRU_MAX:
        _last_failure_audit.popitem(last=False)
    try:
        with _session_mod.session_factory() as db:
            db.add(
                AuditLog(
                    workspace_id=None, user_id=None, action="agent.auth_failed", method="AGENT",
                    path="agent/auth_failed", status_code=401, ip_address=ip[:64],
                )
            )
            db.commit()
    except Exception:  # noqa: BLE001 - never let auditing break the 401
        pass


def _unauthorized() -> ApiError:
    return ApiError(
        status.HTTP_401_UNAUTHORIZED,
        "agent_token_invalid",
        "the agent token is not valid",
        headers={"WWW-Authenticate": "Bearer"},
    )


def authenticate_agent(request: Request) -> AgentPrincipal:
    """Resolve ``Authorization: Bearer mlfa_...`` to an agent, or raise 401 / 429.

    The token is checked first: a valid agent is never throttled by the failed-token
    limiter (a scanner behind the same address cannot lock agents out). Only failures
    are counted, and ``last_seen_at`` is written at most every few seconds.
    """
    settings = get_settings()
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    principal: AgentPrincipal | None = None
    if scheme.lower() == "bearer" and token.startswith(TOKEN_PREFIX) and len(token) < 200:
        with _session_mod.session_factory() as db:
            agent = db.scalar(select(ComputeAgent).where(ComputeAgent.token_hash == hash_token(token)))
            if agent is not None and agent.revoked_at is None:
                now = datetime.now(UTC)
                seen = agent.last_seen_at
                if seen is not None and seen.tzinfo is None:
                    seen = seen.replace(tzinfo=UTC)
                if seen is None or (now - seen).total_seconds() >= settings.agent_touch_interval_seconds:
                    agent.last_seen_at = now
                    db.commit()
                principal = AgentPrincipal(agent.id, agent.workspace_id, agent.name)
    if principal is None:
        ip = client_ip(request)
        limit, window = settings.agent_auth_fail_limit, settings.agent_auth_fail_window_seconds
        check_limit(request, "agent-auth-fail", ip, limit, window)
        record_hit(request, "agent-auth-fail", ip, limit, window)
        audit_auth_failure(ip)
        raise _unauthorized()
    enforce_limit(request, "agent", principal.id, settings.agent_rate_limit_per_minute, 60)
    return principal


CurrentAgent = Annotated[AgentPrincipal, Depends(authenticate_agent)]
