"""Authentication routes: login, refresh, logout, me."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.schemas import (
    AuthConfigResponse,
    LoginRequest,
    RefreshRequest,
    SignupRequest,
    TokenPairResponse,
    UserResponse,
)
from pycaret_server.auth import (
    CurrentUser,
    create_access_token,
    create_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Session as UserSession,
)
from pycaret_server.db import (
    User,
    Workspace,
    WorkspaceMember,
    get_db,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/config", response_model=AuthConfigResponse)
def auth_config() -> AuthConfigResponse:
    """Public: whether sign-up is open and which terms version applies."""
    settings = get_settings()
    return AuthConfigResponse(
        allow_public_signup=settings.allow_public_signup,
        terms_version=settings.terms_version,
    )


def _personal_workspace_name(db: Session, display_name: str | None, email: str) -> str:
    """Pick a unique ``<name>'s workspace`` (workspace names are globally unique)."""
    suffix = "'s workspace"
    base = ((display_name or "").strip() or email.split("@", 1)[0])[: 128 - len(suffix) - 6]
    name = f"{base}{suffix}"
    n = 1
    while db.scalar(select(Workspace.id).where(Workspace.name == name)) is not None:
        n += 1
        name = f"{base}{suffix} {n}"
    return name


def _create_personal_workspace(
    db: Session, display_name: str | None, email: str, user_id: str
) -> Workspace:
    """Insert the personal workspace, surviving a concurrent name collision.

    The name pick is read-then-insert, so two sign-ups can race to the same
    name; each attempt runs in a savepoint and retries with a random suffix.
    """
    name = _personal_workspace_name(db, display_name, email)
    for _ in range(5):
        workspace = Workspace(name=name, created_by=user_id)
        try:
            with db.begin_nested():
                db.add(workspace)
                db.flush()
        except IntegrityError:
            name = f"{_personal_workspace_name(db, display_name, email)} {secrets.token_hex(2)}"
            continue
        return workspace
    raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "could not allocate a workspace")


@router.post("/signup", response_model=TokenPairResponse, status_code=status.HTTP_201_CREATED)
def signup(
    payload: SignupRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenPairResponse:
    """Public self-service sign-up.

    Creates a regular (non-superuser) user who accepted the current terms, a
    personal workspace they administer, and returns the same token pair as
    ``/auth/login``. The audit middleware scrubs ``password`` from the logged
    body, so the secret never reaches the audit log.
    """
    settings = get_settings()
    if not settings.allow_public_signup:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "public sign-up is disabled")
    if not payload.accept_terms:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "terms must be accepted")

    email = str(payload.email).lower()
    # One generic message regardless of how the existing address was cased.
    conflict = HTTPException(status.HTTP_409_CONFLICT, "an account with this email already exists")
    if db.scalar(select(User.id).where(func.lower(User.email) == email)) is not None:
        raise conflict

    display_name = (payload.display_name or "").strip() or None
    user = User(
        email=email,
        display_name=display_name,
        password_hash=hash_password(payload.password),
        is_active=True,
        is_superuser=False,
        terms_accepted_at=datetime.now(UTC),
        terms_version=settings.terms_version,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:  # lost a race with a concurrent sign-up
        db.rollback()
        raise conflict from None

    workspace = _create_personal_workspace(db, display_name, email, user.id)
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="admin"))

    access_token = create_access_token(user_id=user.id, email=user.email, is_superuser=False)
    refresh_plain, refresh_hash, expires_at = create_refresh_token()
    db.add(UserSession(user_id=user.id, refresh_token_hash=refresh_hash, expires_at=expires_at))
    db.commit()

    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_plain,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


@router.post("/login", response_model=TokenPairResponse)
def login(
    payload: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenPairResponse:
    """Email + password login. Returns access + refresh tokens."""
    settings = get_settings()

    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if user is None or user.password_hash is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "user inactive")

    access_token = create_access_token(
        user_id=user.id, email=user.email, is_superuser=user.is_superuser
    )
    refresh_plain, refresh_hash, expires_at = create_refresh_token()
    db.add(
        UserSession(
            user_id=user.id,
            refresh_token_hash=refresh_hash,
            expires_at=expires_at,
        )
    )
    db.commit()

    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_plain,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


@router.post("/refresh", response_model=TokenPairResponse)
def refresh(
    payload: RefreshRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenPairResponse:
    """Exchange a refresh token for a new access + rotated refresh pair."""
    settings = get_settings()
    rt_hash = hash_refresh_token(payload.refresh_token)

    session: UserSession | None = db.scalar(
        select(UserSession).where(UserSession.refresh_token_hash == rt_hash)
    )
    now = datetime.now(UTC)
    # SQLite strips tz info when reading DateTime(timezone=True); coerce both
    # sides to naive-UTC for comparison so this works against every backend.
    expires = session.expires_at if session else None
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    now_naive_safe = now.replace(tzinfo=now.tzinfo) if expires is None else now
    if session is None or session.revoked_at is not None or expires <= now_naive_safe:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid refresh token")

    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found")

    # Rotate — invalidate the old row and mint a fresh one.
    session.revoked_at = now
    new_plain, new_hash, new_expires = create_refresh_token()
    db.add(
        UserSession(
            user_id=user.id,
            refresh_token_hash=new_hash,
            expires_at=new_expires,
        )
    )
    db.commit()

    return TokenPairResponse(
        access_token=create_access_token(
            user_id=user.id, email=user.email, is_superuser=user.is_superuser
        ),
        refresh_token=new_plain,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    payload: RefreshRequest,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Revoke a refresh token. The access token expires on its own."""
    rt_hash = hash_refresh_token(payload.refresh_token)
    session = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == rt_hash))
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        db.commit()


@router.get("/me", response_model=UserResponse)
def me(user: CurrentUser) -> UserResponse:
    """Return the authenticated user."""
    return UserResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        created_at=user.created_at,
        terms_accepted_at=user.terms_accepted_at,
        terms_version=user.terms_version,
    )
