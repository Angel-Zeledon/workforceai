"""Audit streams: ship a workspace's audit log to syslog, an HTTP endpoint or S3 with Object Lock."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.workspaces import _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.crypto import decrypt, encrypt
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.govern2 import limits, sinks
from pycaret_server.govern2.models import AuditSink

router = APIRouter(tags=["audit-streams"])
Db = Annotated[Session, Depends(get_db)]


class SinkIn(BaseModel):
    kind: str
    name: str = Field(min_length=1, max_length=80)
    config: dict[str, Any]
    # A bearer / HEC token for ``http``; ``{"access_key_id", "secret_access_key"}`` for ``s3``.
    secret: str | dict[str, str] | None = None
    #: ``now`` streams only new rows; ``beginning`` sends the existing log first.
    start: str = "now"
    enabled: bool = True


class SinkPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    config: dict[str, Any] | None = None
    secret: str | dict[str, str] | None = None
    enabled: bool | None = None


def _json(s: AuditSink) -> dict[str, Any]:
    return {
        "id": s.id,
        "workspace_id": s.workspace_id,
        "kind": s.kind,
        "name": s.name,
        "config": dict(s.config or {}),
        "has_secret": bool(s.secret_encrypted),
        "enabled": s.enabled,
        "cursor_at": s.cursor_at.isoformat() if s.cursor_at else None,
        "last_ship_at": s.last_ship_at.isoformat() if s.last_ship_at else None,
        "last_status": s.last_status,
        "last_error": s.last_error,
        "shipped_total": int(s.shipped_total or 0),
    }


def _sink(db: Session, sink_id: str) -> AuditSink:
    s = db.get(AuditSink, sink_id)
    if s is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "audit_sink_not_found", "audit stream not found")
    return s


def _store_secret(kind: str, secret_json: str | None) -> str | None:
    return encrypt(secret_json) if secret_json else None


@router.get("/workspaces/{workspace_id}/audit-sinks", summary="Audit streams of a workspace")
def list_sinks(workspace_id: str, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    _require_admin(user, db, workspace_id)
    rows = db.scalars(select(AuditSink).where(AuditSink.workspace_id == workspace_id).order_by(AuditSink.created_at)).all()
    return [_json(s) for s in rows]


@router.post("/workspaces/{workspace_id}/audit-sinks", status_code=status.HTTP_201_CREATED, summary="Stream the audit log to a SIEM or write-once storage")
def create_sink(workspace_id: str, payload: SinkIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_admin(user, db, workspace_id)
    cfg, secret = sinks.clean_config(payload.kind, payload.config, payload.secret)
    limits.check_audit_sinks(db, workspace_id)
    name = payload.name.strip()
    if db.scalar(select(AuditSink.id).where(AuditSink.workspace_id == workspace_id, AuditSink.name == name)):
        raise ApiError(status.HTTP_409_CONFLICT, "audit_sink_name_taken", "a stream with this name already exists", name=name)
    row = AuditSink(
        workspace_id=workspace_id, kind=payload.kind, name=name, config=cfg,
        secret_encrypted=_store_secret(payload.kind, secret), enabled=payload.enabled, created_by=user.id,
    )
    if payload.start != "beginning":
        row.cursor_at = datetime.now(UTC)
        row.cursor_id = "\U0010ffff"
    db.add(row)
    audit.record_event(
        db, "audit.sink.create", user_id=user.id, workspace_id=workspace_id, target_type="workspace",
        target_id=workspace_id, payload={"kind": payload.kind, "name": name},
    )
    db.commit()
    db.refresh(row)
    return _json(row)


@router.patch("/audit-sinks/{sink_id}", summary="Change an audit stream")
def patch_sink(sink_id: str, payload: SinkPatch, user: CurrentUser, db: Db) -> dict[str, Any]:
    s = _sink(db, sink_id)
    _require_admin(user, db, s.workspace_id)
    if payload.name is not None:
        s.name = payload.name.strip()
    if payload.config is not None or payload.secret is not None:
        existing: Any = None
        if s.secret_encrypted:
            raw = decrypt(s.secret_encrypted)
            existing = json.loads(raw) if s.kind == "s3" else raw
        cfg, secret = sinks.clean_config(
            s.kind, {**(s.config or {}), **(payload.config or {})}, payload.secret if payload.secret is not None else existing
        )
        s.config = cfg
        s.secret_encrypted = _store_secret(s.kind, secret) if payload.secret is not None else s.secret_encrypted
    if payload.enabled is not None:
        s.enabled = payload.enabled
    db.commit()
    return _json(s)


@router.delete("/audit-sinks/{sink_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an audit stream")
def delete_sink(sink_id: str, user: CurrentUser, db: Db) -> None:
    s = _sink(db, sink_id)
    _require_admin(user, db, s.workspace_id)
    audit.record_event(
        db, "audit.sink.delete", user_id=user.id, workspace_id=s.workspace_id, target_type="workspace",
        target_id=s.workspace_id, payload={"kind": s.kind, "name": s.name},
    )
    db.delete(s)
    db.commit()


@router.post("/audit-sinks/{sink_id}/test", summary="Send a test record to the destination")
def test_sink(sink_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    s = _sink(db, sink_id)
    _require_admin(user, db, s.workspace_id)
    try:
        sinks.check_delivery(s)
    except sinks.SinkError as exc:
        return {"ok": False, "error": str(exc)[:500]}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    return {"ok": True, "error": None}


@router.post("/audit-sinks/{sink_id}/ship", summary="Ship the pending audit rows now")
def ship_sink(sink_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    s = _sink(db, sink_id)
    _require_admin(user, db, s.workspace_id)
    return sinks.ship(db, s)
