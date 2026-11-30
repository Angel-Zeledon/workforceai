"""Agent tokens: minting, hashing and the dependency that resolves a request.

A token is ``mlfa_`` + 256 random bits. Only its sha256 is stored, so a database
leak does not give anyone an agent. Unknown, revoked and rotated-away tokens all
answer the same 401, so the response says nothing about which tokens exist.
"""

from __future__ import annotations

import hashlib
import secrets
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


def _unauthorized() -> ApiError:
    return ApiError(
        status.HTTP_401_UNAUTHORIZED,
        "agent_token_invalid",
        "the agent token is not valid",
        headers={"WWW-Authenticate": "Bearer"},
    )


def authenticate_agent(request: Request) -> AgentPrincipal:
    """Resolve ``Authorization: Bearer mlfa_...`` to an agent, or raise 401 / 429."""
    settings = get_settings()
    ip = client_ip(request)
    # Failed attempts only are counted: a valid agent is never locked out by its own polling.
    check_limit(
        request,
        "agent-auth-fail",
        ip,
        settings.agent_auth_fail_limit,
        settings.agent_auth_fail_window_seconds,
    )
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    principal: AgentPrincipal | None = None
    if scheme.lower() == "bearer" and token.startswith(TOKEN_PREFIX) and len(token) < 200:
        with _session_mod.session_factory() as db:
            agent = db.scalar(select(ComputeAgent).where(ComputeAgent.token_hash == hash_token(token)))
            if agent is not None and agent.revoked_at is None:
                agent.last_seen_at = datetime.now(UTC)
                db.commit()
                principal = AgentPrincipal(agent.id, agent.workspace_id, agent.name)
    if principal is None:
        record_hit(
            request,
            "agent-auth-fail",
            ip,
            settings.agent_auth_fail_limit,
            settings.agent_auth_fail_window_seconds,
        )
        raise _unauthorized()
    enforce_limit(request, "agent", principal.id, settings.agent_rate_limit_per_minute, 60)
    return principal


CurrentAgent = Annotated[AgentPrincipal, Depends(authenticate_agent)]
