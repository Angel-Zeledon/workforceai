"""API key CRUD — personal programmatic-access tokens.

Routes under ``/api/v1/auth/api-keys``:

  POST   /auth/api-keys         mint a new key (plaintext returned ONCE)
  GET    /auth/api-keys         list this user's active keys (no plaintext)
  DELETE /auth/api-keys/{id}    revoke a key

Keys belong to the issuing user and are sent in the ``X-API-Key`` header
(legacy alias ``X-PyCaret-Key``). ``scopes`` is any subset of ``read``,
``write`` (implies ``read`` + ``predict``), ``predict`` (deployment inference
only) and ``admin`` (installation-admin routes; superusers only). Omitting
``scopes`` mints a least-privilege ``["read"]`` key; an explicit empty list is
refused (422 ``api_key_scopes_required``) rather than widened to full access. The route -> scope table and its
enforcement live in ``auth.scopes``. Minting a key needs an interactive
session (``POST`` is session-only), so a leaked key cannot outlive its
revocation by minting a successor. ``workspace_id`` limits the key to one
workspace its owner belongs to (enforced by ``auth.workspace_binding``); such
a key never carries ``admin``. Revocation sets ``revoked_at`` (soft delete —
audit trail preserved).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.scopes import API_KEY_SCOPES
from pycaret_server.db import ApiKey, User, Workspace, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["api-keys"])
workspace_router = APIRouter(prefix="/workspaces/{workspace_id}/api-keys", tags=["api-keys"])

# Keys are 32 bytes of randomness url-safe-b64-encoded. That's ~43 chars
# plus the 4-char prefix = 47 chars. Recognisable `pck_` prefix so leaked
# keys are greppable in logs + GitHub secret scanners.
_KEY_PREFIX = "pck_"


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    workspace_id: str | None = Field(
        default=None,
        max_length=64,
        description="Limit the key to this workspace; None = every workspace of its owner",
    )
    expires_in_days: int | None = Field(
        default=None, ge=1, le=3650, description="Optional expiry; None = never"
    )
    scopes: list[str] | None = None

    @field_validator("scopes")
    @classmethod
    def _known_scopes(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        if not v:
            raise ValueError("api_key_scopes_required: pick at least one scope")
        unknown = sorted(set(v) - API_KEY_SCOPES)
        if unknown:
            raise ValueError(f"unknown scope(s) {unknown}; allowed: {sorted(API_KEY_SCOPES)}")
        return sorted(set(v))


class ApiKeyRead(BaseModel):
    id: str
    name: str
    prefix: str
    workspace_id: str | None
    scopes: list[str] | None
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class ApiKeyCreateResponse(ApiKeyRead):
    """Returned once on creation — includes the plaintext token.

    The UI must warn the user to copy it now; subsequent reads never expose
    the plaintext (only the prefix).
    """

    token: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _mint_token() -> tuple[str, str, str]:
    """Return `(plaintext, prefix_for_display, sha256_hash)`."""
    body = secrets.token_urlsafe(32)
    plaintext = f"{_KEY_PREFIX}{body}"
    # First 12 chars after the prefix are the public display prefix.
    prefix = plaintext[: len(_KEY_PREFIX) + 8]  # e.g. "pck_abcd1234"
    return plaintext, prefix, _hash(plaintext)


def _serialise(key: ApiKey) -> ApiKeyRead:
    return ApiKeyRead(
        id=key.id,
        name=key.name,
        prefix=key.prefix,
        workspace_id=key.workspace_id,
        scopes=list(key.scopes) if key.scopes else None,
        expires_at=key.expires_at,
        last_used_at=key.last_used_at,
        revoked_at=key.revoked_at,
        created_at=key.created_at,
    )


# ─────────────────────────────────────────────────────────── routes


@router.post(
    "/auth/api-keys",
    response_model=ApiKeyCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_api_key(
    payload: ApiKeyCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ApiKeyCreateResponse:
    """Mint a new API key. The plaintext is returned **once** in the response."""
    if payload.scopes and "admin" in payload.scopes and not user.is_superuser:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "scope_admin_can_only_be_granted_by",
            "scope 'admin' can only be granted by a platform superuser",
        )
    if payload.workspace_id is not None:
        if payload.scopes and "admin" in payload.scopes:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "workspace_bound_key_cannot_have_admin_scope",
                "an API key limited to one workspace cannot have the 'admin' scope",
            )
        # Any member may mint one: the key never exceeds the member's own role.
        _require_access(user, db, payload.workspace_id)
        if db.get(Workspace, payload.workspace_id) is None:  # superuser, unknown id
            raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    plaintext, prefix, token_hash = _mint_token()
    expires_at = (
        datetime.now(UTC) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None
    )
    key = ApiKey(
        name=payload.name,
        token_hash=token_hash,
        prefix=prefix,
        user_id=user.id,
        workspace_id=payload.workspace_id,
        expires_at=expires_at,
        # Least privilege: no scopes given -> read-only, never full access.
        scopes=list(payload.scopes) if payload.scopes else ["read"],
    )
    db.add(key)
    db.flush()
    audit.record_event(
        db,
        "api_key.create",
        request=request,
        user_id=user.id,
        workspace_id=payload.workspace_id,
        target_type="api_key",
        target_id=key.id,
        payload={
            "name": payload.name,
            "prefix": prefix,
            "scopes": key.scopes,
            "expires_at": expires_at.isoformat() if expires_at else None,
        },
    )
    db.commit()
    db.refresh(key)

    base = _serialise(key).model_dump()
    return ApiKeyCreateResponse(**base, token=plaintext)


@router.get(
    "/auth/api-keys",
    response_model=list[ApiKeyRead],
)
def list_api_keys(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[ApiKeyRead]:
    """List the caller's API keys. Plaintext is never exposed."""
    rows = db.scalars(
        select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at.desc())
    ).all()
    return [_serialise(k) for k in rows]


@router.delete("/auth/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_api_key(
    key_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Revoke (soft-delete) an API key. The row stays; ``revoked_at`` is set."""
    key = db.get(ApiKey, key_id)
    if key is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "api_key_not_found", "api key not found")
    if key.user_id != user.id and not user.is_superuser:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "can_only_revoke_your_own_api_keys",
            "can only revoke your own API keys",
        )
    _revoke(db, key, request, user)


def _revoke(db: Session, key: ApiKey, request: Request, user) -> None:
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        audit.record_event(
            db,
            "api_key.revoke",
            request=request,
            user_id=user.id,
            workspace_id=key.workspace_id,
            target_type="api_key",
            target_id=key.id,
            payload={"prefix": key.prefix, "owner_id": key.user_id},
        )
        db.commit()


# ------------------------------------------------- workspace admin view


class WorkspaceApiKeyRead(ApiKeyRead):
    owner_id: str | None
    owner_email: str | None = None


@workspace_router.get("", response_model=list[WorkspaceApiKeyRead])
def list_workspace_api_keys(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[WorkspaceApiKeyRead]:
    """Every API key limited to this workspace, whoever minted it (workspace admin)."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)
    rows = db.execute(
        select(ApiKey, User.email)
        .outerjoin(User, User.id == ApiKey.user_id)
        .where(ApiKey.workspace_id == workspace_id)
        .order_by(ApiKey.created_at.desc())
    ).all()
    return [
        WorkspaceApiKeyRead(**_serialise(k).model_dump(), owner_id=k.user_id, owner_email=email)
        for k, email in rows
    ]


@workspace_router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_workspace_api_key(
    workspace_id: str,
    key_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Revoke any key limited to this workspace (workspace admin)."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)
    key = db.get(ApiKey, key_id)
    if key is None or key.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "api_key_not_found", "api key not found")
    _revoke(db, key, request, user)
