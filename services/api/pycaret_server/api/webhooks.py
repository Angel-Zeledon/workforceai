
from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.crypto import encrypt as _encrypt_secret
from pycaret_server.db import WebhookSubscription, get_db
from pycaret_server.errors import ApiError
from pycaret_server.security.destinations import require_public_destination

router = APIRouter(tags=["webhooks"])

VALID_EVENT_TYPES = {
    "run.succeeded",
    "run.failed",
    "run.cancelled",
    "deployment.created",
    "deployment.deleted",
    "deployment.rollback",
    "deployment.challenger_promoted",
    "approval.requested",
    "approval.approved",
    "approval.rejected",
    "validation.requested",
    "validation.decided",
    "validation.override",
    "deployment.decision_rule_recalibrated",
    "drift.alert",
    "fairness.flag",
    "llm.alert",
    "genai.alert",
    "retrain.decision",
    "schedule.failed",
    "prediction.completed",
    "prediction.failed",
    "report.delivered",
    "report.alert",
    "report.failed",
    "data_source.changed",
    "data_source.refresh_failed",
    "data_contract.breached",
    "data_contract.recovered",
    "transform.run_failed",
    "validation.monitoring",
    "data_validation.failed",
    "data_validation.warning",
    "deployment.slo_breached",
    "deployment.slo_recovered",
    "deployment.rollout_started",
    "deployment.rollout_completed",
    "deployment.rollout_rolled_back",
    "async_prediction.finished",
    "monitor.alert",
    "deploy_target.deployed",
    "deploy_target.failed",
    "deploy_target.rolled_back",
    "registry.version_created",
    "registry.version_imported",
    "registry.stage_changed",
    "registry.alias_moved",
    "registry.alias_removed",
    "registry.approval_requested",
    "registry.approval_decided",
    # agents-ship: AI agent runs and the tool calls they wait on.
    "agent.run_finished",
    "agent.approval_requested",
    "agent.published",
}


class WebhookCreate(BaseModel):
    url: str
    event_types: list[str]
    secret: str | None = Field(default=None, min_length=8)
    filters: dict | None = None
    enabled: bool = True


class WebhookPatch(BaseModel):
    url: str | None = None
    event_types: list[str] | None = None
    secret: str | None = None
    filters: dict | None = None
    enabled: bool | None = None


class WebhookRead(BaseModel):
    id: str
    workspace_id: str
    url: str
    event_types: list[str]
    has_secret: bool
    filters: dict | None
    enabled: bool
    last_fired_at: str | None
    last_status_code: int | None
    last_error: str | None
    #: Stable code for ``last_error`` (``webhook_http_error`` with ``status``,
    #: ``webhook_unreachable`` with ``error_type``); the text stays English.
    last_error_code: str | None = None
    last_error_params: dict = Field(default_factory=dict)


def classify_last_error(last_error: str | None) -> tuple[str | None, dict]:
    """Stable ``(code, params)`` for a delivery failure, or ``(None, {})``."""
    text = (last_error or "").strip()
    if not text:
        return None, {}
    if text.startswith("HTTP ") and text[5:].isdigit():
        return "webhook_http_error", {"status": int(text[5:])}
    head = text.split(":", 1)[0]
    return "webhook_unreachable", ({"error_type": head} if ":" in text else {})


def _validate_url(url: str) -> None:
    """Deliveries are HTTP POSTs: refuse anything that is not http(s) with a host."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "webhook_url_must_be_an_http_or_https_url",
            "webhook url must be an http:// or https:// URL",
        )
    require_public_destination(url)


def _serialise(row: WebhookSubscription) -> WebhookRead:
    code, params = classify_last_error(row.last_error)
    return WebhookRead(
        id=row.id,
        workspace_id=row.workspace_id,
        url=row.url,
        event_types=list(row.event_types or []),
        has_secret=bool(row.secret_encrypted),
        filters=dict(row.filters) if row.filters else None,
        enabled=row.enabled,
        last_fired_at=row.last_fired_at.isoformat() if row.last_fired_at else None,
        last_status_code=row.last_status_code,
        last_error=row.last_error,
        last_error_code=code,
        last_error_params=params,
    )


def _validate_events(events: list[str]) -> None:
    invalid = [e for e in events if e not in VALID_EVENT_TYPES]
    if invalid:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_event_types_invalid_valid_valid_event",
            f"unknown event types: {invalid}; valid: {sorted(VALID_EVENT_TYPES)}",
            invalid=invalid,
            valid_event_types=sorted(VALID_EVENT_TYPES),
        )


@router.get("/workspaces/{workspace_id}/webhooks")
def list_webhooks(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(WebhookSubscription)
        .where(WebhookSubscription.workspace_id == workspace_id)
        .order_by(WebhookSubscription.created_at.desc())
    ).all()
    return {"items": [_serialise(r).model_dump() for r in rows]}


@router.post(
    "/workspaces/{workspace_id}/webhooks",
    status_code=status.HTTP_201_CREATED,
)
def create_webhook(
    workspace_id: str,
    payload: WebhookCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WebhookRead:
    _require_admin(user, db, workspace_id)
    if not payload.event_types:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "event_types_must_be_non_empty",
            "event_types must be non-empty",
        )
    _validate_events(payload.event_types)
    _validate_url(payload.url)

    row = WebhookSubscription(
        workspace_id=workspace_id,
        url=payload.url.strip(),
        event_types=list(payload.event_types),
        secret_encrypted=_encrypt_secret(payload.secret) if payload.secret else None,
        filters=dict(payload.filters) if payload.filters else None,
        enabled=payload.enabled,
        created_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialise(row)


@router.get("/webhooks/{webhook_id}")
def get_webhook(
    webhook_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WebhookRead:
    row = db.get(WebhookSubscription, webhook_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "webhook_not_found", "webhook not found")
    _require_access(user, db, row.workspace_id)
    return _serialise(row)


@router.patch("/webhooks/{webhook_id}")
def patch_webhook(
    webhook_id: str,
    payload: WebhookPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WebhookRead:
    row = db.get(WebhookSubscription, webhook_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "webhook_not_found", "webhook not found")
    _require_admin(user, db, row.workspace_id)

    if payload.url is not None:
        _validate_url(payload.url)
        row.url = payload.url.strip()
    if payload.event_types is not None:
        _validate_events(payload.event_types)
        row.event_types = list(payload.event_types)
    if payload.secret is not None:
        row.secret_encrypted = _encrypt_secret(payload.secret) if payload.secret else None
    if payload.filters is not None:
        row.filters = dict(payload.filters) if payload.filters else None
    if payload.enabled is not None:
        row.enabled = payload.enabled

    db.commit()
    db.refresh(row)
    return _serialise(row)


@router.delete("/webhooks/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_webhook(
    webhook_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    row = db.get(WebhookSubscription, webhook_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "webhook_not_found", "webhook not found")
    _require_admin(user, db, row.workspace_id)
    db.delete(row)
    db.commit()


@router.post("/webhooks/{webhook_id}/test")
def test_webhook(
    webhook_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Fire a synthetic ``run.succeeded`` event to this subscription only."""
    row = db.get(WebhookSubscription, webhook_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "webhook_not_found", "webhook not found")
    _require_admin(user, db, row.workspace_id)

    # Build a single-target event by limiting filters to this row's id.
    payload = {
        "workspace_id": row.workspace_id,
        "test": True,
        "_target_webhook_id": row.id,
    }
    # Direct fire without going through fire_event's filter loop — we want
    # to deliver to *this row* even if it doesn't list the synthetic event.
    from pycaret_server.webhooks import _deliver

    _deliver(db, row, "test.ping", payload, attempts=1)
    db.commit()
    db.refresh(row)
    return _serialise(row).model_dump()
"""Webhook subscription CRUD.

Routes (under ``/api/v1``):

  GET    /workspaces/{ws_id}/webhooks
  POST   /workspaces/{ws_id}/webhooks
  GET    /webhooks/{id}
  PATCH  /webhooks/{id}
  DELETE /webhooks/{id}
  POST   /webhooks/{id}/test

Admin-only writes; member can read.

Supported event types (v1):
  - ``run.succeeded`` / ``run.failed`` / ``run.cancelled``
  - ``deployment.created`` / ``deployment.deleted`` / ``deployment.rollback``
  - ``drift.alert`` / ``retrain.decision``
  - ``monitor.alert`` (model monitoring v2 alert rules)
  - ``schedule.failed``
"""
