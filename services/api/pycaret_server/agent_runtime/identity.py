"""An agent's own identity (owner decision pending: the default stays "as the initiator").

Creating one makes three rows: a service user (no password, cannot sign in), a workspace
membership with a chosen role, and a workspace-bound API key with chosen scopes. The key is
kept encrypted (``crypto.encrypt``) because runs must present it; it is never shown to anyone.
A version whose spec says ``run_as: "agent"`` calls tools with that key, so:

* the audit log names the agent, not the person who happened to start it;
* the key's scopes (``read`` / ``predict`` / ``write``) and the role bound what tools can do;
* write and destructive tools still wait for a human approver, as for any run.

The role can never be above the creator's own role, and only workspace admins create, change
or remove an identity (it mints a key: ``apikey.manage``). Removing it revokes the key and
deactivates the service user.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.errors import AgentError
from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtIdentity, AgentRtRun
from pycaret_server.agent_runtime.platform import PlatformClient
from pycaret_server.errors import ApiError

ROLES = ("service_account", "viewer", "member")
SCOPES = ("read", "predict", "write")
KEY_PREFIX = "pck_"
EMAIL_DOMAIN = "agents.invalid"


def _now() -> datetime:
    return datetime.now(UTC)


def _role_rank(role: str | None) -> int:
    from pycaret_server.authz import ROLE_RANK

    return ROLE_RANK.get(role or "", 0)


def get(db: Session, agent_id: str) -> AgentRtIdentity | None:
    return db.scalar(select(AgentRtIdentity).where(AgentRtIdentity.agent_id == agent_id))


def _check(role: str, scopes: list[str], creator_role: str | None, superuser: bool) -> list[str]:
    if role not in ROLES:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "agent_identity_invalid",
                       "The role must be service_account, viewer or member.", field="role")  # fmt: skip
    clean = sorted({s for s in scopes if s in SCOPES})
    if not clean or len(clean) != len(set(scopes)):
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "agent_identity_invalid",
                       "Scopes must be read, predict or write.", field="scopes")  # fmt: skip
    if not superuser and _role_rank(role) > _role_rank(creator_role):
        raise ApiError(status.HTTP_403_FORBIDDEN, "agent_identity_role_too_high",
                       "An agent cannot get a role above yours.", role=role)  # fmt: skip
    return clean


def create_or_update(
    db: Session, agent: AgentRtAgent, creator: Any, creator_role: str | None,
    *, role: str, scopes: list[str],
) -> AgentRtIdentity:  # fmt: skip
    """Make the identity (or change its role / scopes: the key is re-minted)."""
    from pycaret_server.crypto import encrypt
    from pycaret_server.db import ApiKey, User, WorkspaceMember

    clean = _check(role, scopes, creator_role, bool(creator.is_superuser))
    ident = get(db, agent.id)
    if ident is None:
        user = User(
            email=f"agent-{agent.id}@{EMAIL_DOMAIN}",
            display_name=f"Agent: {agent.name}"[:128],
            password_hash=None,
            is_active=True,
            is_superuser=False,
            email_verified_at=_now(),
        )
        db.add(user)
        db.flush()
        db.add(WorkspaceMember(workspace_id=agent.workspace_id, user_id=user.id, role=role))
        ident = AgentRtIdentity(workspace_id=agent.workspace_id, agent_id=agent.id,
                                user_id=user.id, role=role, scopes=clean,
                                created_by=creator.id)  # fmt: skip
        db.add(ident)
    else:
        user = db.get(User, ident.user_id)
        if user is not None:
            user.is_active = True
        m = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == agent.workspace_id,
                                                    WorkspaceMember.user_id == ident.user_id))  # fmt: skip
        if m is None:
            db.add(
                WorkspaceMember(workspace_id=agent.workspace_id, user_id=ident.user_id, role=role)
            )
        else:
            m.role = role
        _revoke(db, ident)
        ident.role, ident.scopes = role, clean
    plaintext = KEY_PREFIX + secrets.token_urlsafe(32)
    key = ApiKey(
        name=f"agent {agent.name}"[:128],
        token_hash=hashlib.sha256(plaintext.encode("utf-8")).hexdigest(),
        prefix=plaintext[: len(KEY_PREFIX) + 8],
        user_id=ident.user_id,
        workspace_id=agent.workspace_id,
        scopes=clean,
    )
    db.add(key)
    db.flush()
    ident.api_key_id = key.id
    ident.key_encrypted = encrypt(plaintext)
    db.flush()
    return ident


def _revoke(db: Session, ident: AgentRtIdentity) -> None:
    from pycaret_server.db import ApiKey

    if ident.api_key_id:
        key = db.get(ApiKey, ident.api_key_id)
        if key is not None and key.revoked_at is None:
            key.revoked_at = _now()
    ident.api_key_id = None
    ident.key_encrypted = None


def remove(db: Session, ident: AgentRtIdentity) -> None:
    """Revoke the key, drop the membership, deactivate the service user, delete the row."""
    from pycaret_server.db import User, WorkspaceMember

    _revoke(db, ident)
    m = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ident.workspace_id,
                                                WorkspaceMember.user_id == ident.user_id))  # fmt: skip
    if m is not None:
        db.delete(m)
    user = db.get(User, ident.user_id)
    if user is not None:
        user.is_active = False
    db.delete(ident)
    db.flush()


def client_for(db: Session, run: AgentRtRun) -> PlatformClient:
    """A platform client that presents the agent's key (``agent_identity_missing`` otherwise)."""
    from pycaret_server.crypto import decrypt
    from pycaret_server.db import User

    ident = get(db, run.agent_id)
    user = db.get(User, ident.user_id) if ident is not None else None
    if ident is None or user is None or not user.is_active or not ident.key_encrypted:
        raise AgentError("agent_identity_missing",
                         "This version runs as the agent, but the agent has no identity.")  # fmt: skip
    return PlatformClient(user, run_id=run.id, api_key=decrypt(ident.key_encrypted))


def as_dict(ident: AgentRtIdentity | None) -> dict[str, Any] | None:
    if ident is None:
        return None
    return {"user_id": ident.user_id, "role": ident.role, "scopes": list(ident.scopes or []),
            "api_key_id": ident.api_key_id, "created_at": ident.created_at,
            "created_by": ident.created_by}  # fmt: skip


def user_ids(db: Session) -> Any:
    """Subquery of service users behind agent identities (not counted as seats)."""
    return select(AgentRtIdentity.user_id)
