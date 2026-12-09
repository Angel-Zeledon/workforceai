"""CLI sign-in (device flow) for ``mymlflow login`` and local IDEs.

  POST /auth/device/code      the CLI asks for a device code + a short user code to type in the browser
  POST /auth/device/approve   a signed-in user approves (or denies) that user code (interactive session only)
  POST /auth/device/token     the CLI polls; once approved it receives a personal API key (30 days)

The device code never leaves the CLI; only its hash is stored. The user code is short-lived and every
guess is rate limited.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import ApiKey, DeviceAuthorization, User, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import client_ip, enforce_limit

router = APIRouter(prefix="/auth/device", tags=["cli-auth"])
DbDep = Annotated[Session, Depends(get_db)]

#: No 0/O/1/I/L: a code read aloud or typed from a screen.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CLI_KEY_DAYS = 30


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def new_user_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def normalise_user_code(code: str) -> str:
    raw = "".join(ch for ch in code.upper() if ch.isalnum())
    return f"{raw[:4]}-{raw[4:8]}" if len(raw) == 8 else code.upper()


class CodeRequest(BaseModel):
    client_name: str = Field(default="mymlflow-cli", max_length=64)


class ApproveRequest(BaseModel):
    user_code: str = Field(min_length=4, max_length=16)
    approve: bool = True


class TokenRequest(BaseModel):
    device_code: str = Field(min_length=20, max_length=128)


@router.post("/code", status_code=status.HTTP_201_CREATED, summary="Start a CLI sign-in")
def request_code(payload: CodeRequest, request: Request, db: DbDep) -> dict:
    s = get_settings()
    enforce_limit(request, "device-code", client_ip(request), 10, 600)
    device_code = secrets.token_urlsafe(32)
    row = None
    for _ in range(5):
        code = new_user_code()
        if db.scalar(select(DeviceAuthorization.id).where(DeviceAuthorization.user_code == code)) is None:
            row = DeviceAuthorization(
                device_hash=_hash(device_code), user_code=code, status="pending",
                client_name="".join(c for c in payload.client_name if c.isprintable())[:64] or "mymlflow-cli",
                expires_at=_now() + timedelta(seconds=s.device_code_ttl_seconds),
            )
            break
    if row is None:  # pragma: no cover - 31^8 codes
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "device_code_unavailable", "try again")
    db.add(row)
    db.commit()
    base = (s.public_base_url or s.public_url or "").rstrip("/")
    return {
        "device_code": device_code,
        "user_code": row.user_code,
        "verification_uri": f"{base}/device" if base else "/device",
        "expires_in": s.device_code_ttl_seconds,
        "interval": s.device_poll_interval_seconds,
    }


@router.post("/approve", summary="Approve a CLI sign-in")
def approve(payload: ApproveRequest, request: Request, user: CurrentUser, db: DbDep) -> dict:
    enforce_limit(request, "device-approve", user.id, 10, 300)
    row = db.scalar(
        select(DeviceAuthorization).where(DeviceAuthorization.user_code == normalise_user_code(payload.user_code))
    )
    if row is None or row.status != "pending":
        raise ApiError(status.HTTP_404_NOT_FOUND, "device_code_invalid", "that code is not valid")
    if _aware(row.expires_at) < _now():
        raise ApiError(status.HTTP_410_GONE, "device_code_expired", "that code expired; start again in the terminal")
    row.status = "approved" if payload.approve else "denied"
    row.user_id = user.id
    audit.record_event(
        db, "auth.device.approve" if payload.approve else "auth.device.deny", request=request,
        user_id=user.id, target_type="device_authorization", target_id=row.id,
        payload={"client": row.client_name},
    )
    db.commit()
    return {"status": row.status, "client_name": row.client_name}


@router.post("/token", summary="Poll a CLI sign-in")
def poll(payload: TokenRequest, request: Request, db: DbDep) -> dict:
    row = db.scalar(select(DeviceAuthorization).where(DeviceAuthorization.device_hash == _hash(payload.device_code)))
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "device_code_invalid", "that code is not valid")
    now = _now()
    if _aware(row.expires_at) < now or row.status == "consumed":
        raise ApiError(status.HTTP_410_GONE, "device_code_expired", "that code expired; start again in the terminal")
    interval = get_settings().device_poll_interval_seconds
    last = row.last_polled_at
    row.last_polled_at = now
    if row.status == "pending":
        db.commit()
        if last is not None and (now - _aware(last)).total_seconds() < interval - 0.5:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS, "device_slow_down", "poll less often",
                headers={"Retry-After": str(interval)},
            )
        raise ApiError(status.HTTP_400_BAD_REQUEST, "device_authorization_pending", "waiting for approval in the browser")
    if row.status == "denied":
        raise ApiError(status.HTTP_403_FORBIDDEN, "device_access_denied", "the sign-in was denied in the browser")
    user = db.get(User, row.user_id) if row.user_id else None
    if user is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "device_code_invalid", "that code is not valid")
    plaintext = "pck_" + secrets.token_urlsafe(32)
    expires = now + timedelta(days=CLI_KEY_DAYS)
    key = ApiKey(
        name=f"cli:{row.client_name}"[:128], token_hash=hashlib.sha256(plaintext.encode("utf-8")).hexdigest(),
        prefix=plaintext[:12], user_id=user.id, workspace_id=None, expires_at=expires, scopes=["write", "track"],
    )
    db.add(key)
    row.status = "consumed"
    audit.record_event(
        db, "auth.device.token", request=request, user_id=user.id, target_type="api_key",
        payload={"client": row.client_name},
    )
    db.commit()
    return {
        "api_key": plaintext, "expires_at": expires.isoformat(), "scopes": key.scopes,
        "user": {"id": user.id, "email": getattr(user, "email", None)},
    }
