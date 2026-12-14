"""Actions after prediction: destinations, rules and the delivery log.

Routes (all under ``/api/v1``):

- ``GET  /actions/catalog``                                 - triggers, kinds, placeholders, limits, sample payloads.
- ``GET|POST /workspaces/{id}/action-destinations``         - where messages go (admins write).
- ``GET|PATCH|DELETE /action-destinations/{id}``
- ``POST /action-destinations/{id}/test``                   - send one test message, answer with the outcome.
- ``GET|POST /deployments/{ref}/action-rules``              - rules of a deployment (editors write).
- ``GET  /workspaces/{id}/action-rules``
- ``GET|PATCH|DELETE /action-rules/{id}``
- ``POST /action-rules/{id}/test``                          - send a made-up event of the trigger.
- ``GET  /action-rules/{id}/deliveries``, ``GET /deployments/{ref}/action-deliveries``
- ``POST /action-deliveries/{id}/retry``                    - send a stored message again.

Secrets (hook URLs, bot tokens, signing secrets) are encrypted at rest and never
returned: the API answers with a hint (the host, the end of the chat id). A signing
secret generated for a webhook is shown once, in the answer of the create call.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.actions import catalog, conditions, destinations, dispatch, limits, senders, templating
from pycaret_server.actions.errors import ActionError
from pycaret_server.api.batch_predictions import _get_deployment
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    ActionDelivery,
    ActionDestination,
    ActionRule,
    Deployment,
    PredictionSchedule,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["actions"])


# ------------------------------------------------------------------ schemas


class DestinationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="A name people recognise, e.g. 'Sales channel'.")
    kind: str = Field(
        description="webhook, zapier, make, n8n, slack, telegram or email.", examples=["slack"]
    )
    url: str | None = Field(
        default=None,
        description="webhook / zapier / make / n8n / slack: the address to POST to. Public addresses only.",
    )
    secret: str | None = Field(
        default=None,
        description="webhook / n8n: signing secret (8-200 characters). Left out: one is generated and returned once.",
    )
    bot_token: str | None = Field(default=None, description="telegram: the token BotFather gave you.")
    routing_key: str | None = Field(
        default=None, description="pagerduty: the integration (routing) key of an Events API v2 service."
    )
    chat_id: str | None = Field(
        default=None, description="telegram: the chat id (negative for groups) or @channelname."
    )
    user_ids: list[str] | None = Field(
        default=None, description="email: workspace members (verified address) that get the message."
    )
    enabled: bool = True


class DestinationPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    url: str | None = None
    secret: str | None = None
    bot_token: str | None = None
    routing_key: str | None = None
    chat_id: str | None = None
    user_ids: list[str] | None = None
    enabled: bool | None = None


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    trigger: str = Field(
        description="prediction.completed, drift.alert, retrain.finished or deployment.error."
    )
    condition: dict[str, Any] | None = Field(
        default=None,
        description=(
            'prediction.completed: {"schedule_id": optional, "column": "probability_churn", "op": ">=", '
            '"value": 0.7, "min_rows": 20} (fires when at least min_rows rows of the delivered result match). '
            'drift.alert: {"min_psi": 0.25}. retrain.finished: {"outcomes": ["promoted"]}.'
        ),
    )
    destination_id: str
    template: str | None = Field(
        default=None,
        description="Message text with {{rule}} {{deployment}} {{count}} {{threshold}} {{event}} {{link}} {{summary}}.",
    )
    sample_rows: int = Field(default=0, ge=0, le=catalog.MAX_SAMPLE_ROWS, description="Rows shown in webhook payloads.")
    cooldown_minutes: int = Field(default=0, ge=0, le=10080, description="Minimum minutes between two messages.")
    enabled: bool = True


class RulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    trigger: str | None = None
    condition: dict[str, Any] | None = None
    destination_id: str | None = None
    template: str | None = None
    sample_rows: int | None = Field(default=None, ge=0, le=catalog.MAX_SAMPLE_ROWS)
    cooldown_minutes: int | None = Field(default=None, ge=0, le=10080)
    enabled: bool | None = None


# ------------------------------------------------------------------ helpers


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def _destination(db: Session, destination_id: str) -> ActionDestination:
    d = db.get(ActionDestination, destination_id)
    if d is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "action_destination_not_found", "destination not found")
    return d


def _rule(db: Session, rule_id: str) -> ActionRule:
    r = db.get(ActionRule, rule_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "action_rule_not_found", "action rule not found")
    return r


def _serialise_destination(d: ActionDestination, *, signing_secret: str | None = None) -> dict[str, Any]:
    out = {
        "id": d.id,
        "workspace_id": d.workspace_id,
        "name": d.name,
        "kind": d.kind,
        "hint": destinations.hint(d),
        "has_secret": bool(d.secret_encrypted) and d.kind in catalog.JSON_KINDS,
        "enabled": d.enabled,
        "created_at": _iso(d.created_at),
        "created_by": d.created_by,
    }
    if signing_secret:
        out["signing_secret"] = signing_secret  # shown once
    return out


def _serialise_rule(db: Session, r: ActionRule) -> dict[str, Any]:
    dest = db.get(ActionDestination, r.destination_id)
    dep = db.get(Deployment, r.deployment_id)
    return {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "deployment_id": r.deployment_id,
        "deployment_slug": dep.endpoint_slug if dep else None,
        "name": r.name,
        "trigger": r.trigger,
        "condition": dict(r.condition or {}),
        "condition_text": conditions.describe(r.trigger, dict(r.condition or {})),
        "destination": (
            {"id": dest.id, "name": dest.name, "kind": dest.kind, "enabled": dest.enabled}
            if dest
            else None
        ),
        "template": r.template,
        "sample_rows": r.sample_rows,
        "cooldown_minutes": r.cooldown_minutes,
        "enabled": r.enabled,
        "last_fired_at": _iso(r.last_fired_at),
        "last_status": r.last_status,
        "created_at": _iso(r.created_at),
        "created_by": r.created_by,
    }


def _serialise_delivery(db: Session, x: ActionDelivery) -> dict[str, Any]:
    rule = db.get(ActionRule, x.rule_id)
    stored = x.payload or {}
    return {
        "id": x.id,
        "rule_id": x.rule_id,
        "rule_name": rule.name if rule else None,
        "deployment_id": x.deployment_id,
        "destination_kind": x.destination_kind,
        "event": x.event,
        "status": x.status,
        "attempts": x.attempts,
        "http_status": x.http_status,
        "error_code": x.error_code,
        "error_params": dict(x.error_params or {}),
        "is_test": x.is_test,
        # The message text only: sample rows stay in the payload and are not shown here.
        "message": (stored.get("text") or "")[:1500] or None,
        "created_at": _iso(x.created_at),
        "finished_at": _iso(x.finished_at),
        "retryable": x.status != "sent"
        and bool(stored.get("text"))
        and not (x.status == "skipped" and x.error_code in ("action_rate_limited", "action_email_limit")),
    }


def _check_rule_fields(
    db: Session,
    deployment: Deployment,
    trigger: str,
    condition: Any,
    destination_id: str,
    template: str | None,
) -> tuple[dict[str, Any], str | None]:
    cond = conditions.normalise(trigger, condition)
    sid = cond.get("schedule_id")
    if sid:
        sched = db.get(PredictionSchedule, sid)
        if sched is None or sched.deployment_id != deployment.id:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "action_schedule_missing",
                "that scheduled prediction is not on this deployment",
            )
    dest = db.get(ActionDestination, destination_id)
    if dest is None or dest.workspace_id != deployment.workspace_id:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "action_destination_missing",
            "that destination is not in this workspace",
        )
    return cond, templating.validate(template)


# ------------------------------------------------------------------ catalog


@router.get("/actions/catalog", summary="Triggers, destination kinds, placeholders and limits of actions")
def get_catalog(user: CurrentUser) -> dict:
    s = get_settings()
    return {
        "triggers": list(catalog.TRIGGERS),
        "events": dict(catalog.EVENT_TO_TRIGGER),
        "kinds": list(catalog.KINDS),
        "operators": list(catalog.OPS),
        "retrain_outcomes": list(catalog.RETRAIN_OUTCOMES),
        "placeholders": list(catalog.PLACEHOLDERS),
        "default_template": catalog.DEFAULT_TEMPLATE,
        "limits": {
            "template_chars": catalog.MAX_TEMPLATE_CHARS,
            "sample_rows": min(catalog.MAX_SAMPLE_ROWS, s.actions_max_sample_rows),
            "payload_bytes": s.actions_max_payload_bytes,
            "deliveries_per_hour": s.actions_max_deliveries_per_hour,
            "deliveries_per_hour_per_rule": s.actions_max_deliveries_per_hour_per_rule,
            "timeout_seconds": s.actions_timeout_seconds,
            "attempts": senders.MAX_ATTEMPTS,
        },
        "signature": {
            "algorithm": "HMAC-SHA256 of the raw request body, hex encoded",
            "header": "X-Mlflow-Signature",
            "other_headers": ["X-Mlflow-Event", "X-Mlflow-Delivery"],
        },
        "samples": {
            t: catalog.sample_data(t, rule_name="Example rule", deployment_id="dep_example", slug="churn-model")
            for t in catalog.TRIGGERS
        },
    }


# ------------------------------------------------------------- destinations


@router.get(
    "/workspaces/{workspace_id}/action-destinations",
    summary="Destinations of a workspace (no secrets)",
)
def list_destinations(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ActionDestination)
        .where(ActionDestination.workspace_id == workspace_id)
        .order_by(ActionDestination.created_at.desc())
    ).all()
    return {"items": [_serialise_destination(d) for d in rows]}


@router.post(
    "/workspaces/{workspace_id}/action-destinations",
    status_code=status.HTTP_201_CREATED,
    summary="Add a destination (admins)",
)
def create_destination(
    workspace_id: str,
    body: DestinationCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    _require_admin(user, db, workspace_id)
    limits.check_destination_count(db, workspace_id)
    cols, generated = destinations.build(
        db,
        workspace_id,
        body.kind,
        url=body.url,
        secret=body.secret,
        bot_token=body.bot_token,
        chat_id=body.chat_id,
        user_ids=body.user_ids,
        routing_key=body.routing_key,
    )
    d = ActionDestination(
        workspace_id=workspace_id,
        name=body.name.strip(),
        enabled=body.enabled,
        created_by=user.id,
        **cols,
    )
    db.add(d)
    db.commit()
    db.refresh(d)
    return _serialise_destination(d, signing_secret=generated)


@router.get("/action-destinations/{destination_id}", summary="One destination (no secrets)")
def get_destination(
    destination_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    d = _destination(db, destination_id)
    _require_access(user, db, d.workspace_id)
    return _serialise_destination(d)


@router.patch("/action-destinations/{destination_id}", summary="Change a destination (admins)")
def patch_destination(
    destination_id: str,
    body: DestinationPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    d = _destination(db, destination_id)
    _require_admin(user, db, d.workspace_id)
    touched = any(
        v is not None
        for v in (body.url, body.secret, body.bot_token, body.routing_key, body.chat_id, body.user_ids)
    )
    generated = None
    if touched:
        cols, generated = destinations.build(
            db,
            d.workspace_id,
            d.kind,
            url=body.url,
            secret=body.secret,
            bot_token=body.bot_token,
            chat_id=body.chat_id,
            user_ids=body.user_ids,
            routing_key=body.routing_key,
            previous=d,
        )
        cols.pop("kind", None)
        for k, v in cols.items():
            setattr(d, k, v)
    if body.name is not None:
        d.name = body.name.strip()
    if body.enabled is not None:
        d.enabled = body.enabled
    db.commit()
    db.refresh(d)
    return _serialise_destination(d, signing_secret=generated)


@router.delete(
    "/action-destinations/{destination_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a destination and the rules that use it (admins)",
)
def delete_destination(
    destination_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    d = _destination(db, destination_id)
    _require_admin(user, db, d.workspace_id)
    for r in db.scalars(select(ActionRule).where(ActionRule.destination_id == d.id)).all():
        db.delete(r)
    db.delete(d)
    db.commit()


@router.post(
    "/action-destinations/{destination_id}/test",
    summary="Send one test message to a destination (admins)",
)
def test_destination(
    destination_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    d = _destination(db, destination_id)
    _require_admin(user, db, d.workspace_id)
    s = get_settings()
    enforce_limit(
        request, "actions:test", user.id, s.rate_limit_actions_test_user, s.rate_limit_actions_test_window_seconds
    )
    text = "Test message from mymlflow: this destination works."
    data = {"test": True, "workspace_id": d.workspace_id, "title": "mymlflow test", "event": "test.ping"}
    try:
        out = senders.send(
            destinations.resolve(d),
            event="test.ping",
            delivery_id="test",
            fired_at=datetime.now(UTC).isoformat(),
            data=data,
            text=text,
            subject="mymlflow test",
            attempts=1,
        )
    except ActionError as exc:
        return {"ok": False, "error_code": exc.code, "error_params": dict(exc.params), "http_status": exc.params.get("status")}
    return {"ok": True, "error_code": None, "error_params": {}, "http_status": out.http_status}


# -------------------------------------------------------------------- rules


@router.get(
    "/deployments/{deployment_ref}/action-rules", summary="Action rules of a deployment"
)
def list_deployment_rules(
    deployment_ref: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    d = _get_deployment(db, deployment_ref)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(ActionRule).where(ActionRule.deployment_id == d.id).order_by(ActionRule.created_at.desc())
    ).all()
    return {"items": [_serialise_rule(db, r) for r in rows]}


@router.get("/workspaces/{workspace_id}/action-rules", summary="Action rules of a workspace")
def list_workspace_rules(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ActionRule)
        .where(ActionRule.workspace_id == workspace_id)
        .order_by(ActionRule.created_at.desc())
    ).all()
    return {"items": [_serialise_rule(db, r) for r in rows]}


@router.post(
    "/deployments/{deployment_ref}/action-rules",
    status_code=status.HTTP_201_CREATED,
    summary="Create an action rule on a deployment (editors)",
)
def create_rule(
    deployment_ref: str,
    body: RuleCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    cond, template = _check_rule_fields(
        db, d, body.trigger, body.condition, body.destination_id, body.template
    )
    limits.check_rule_count(db, d.workspace_id)
    r = ActionRule(
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        destination_id=body.destination_id,
        name=body.name.strip(),
        trigger=body.trigger,
        condition=cond,
        template=template,
        sample_rows=body.sample_rows,
        cooldown_minutes=body.cooldown_minutes,
        enabled=body.enabled,
        created_by=user.id,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return _serialise_rule(db, r)


@router.get("/action-rules/{rule_id}", summary="One action rule")
def get_rule(rule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    r = _rule(db, rule_id)
    _require_access(user, db, r.workspace_id)
    return _serialise_rule(db, r)


@router.patch("/action-rules/{rule_id}", summary="Change an action rule (editors)")
def patch_rule(
    rule_id: str,
    body: RulePatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    r = _rule(db, rule_id)
    require_workspace_writer(user, db, r.workspace_id)
    d = db.get(Deployment, r.deployment_id)
    trigger = body.trigger or r.trigger
    cond_in = body.condition if body.condition is not None else (
        r.condition if trigger == r.trigger else None
    )
    cond, template = _check_rule_fields(
        db,
        d,
        trigger,
        cond_in,
        body.destination_id or r.destination_id,
        body.template if body.template is not None else r.template,
    )
    r.trigger, r.condition, r.template = trigger, cond, template
    if body.destination_id:
        r.destination_id = body.destination_id
    if body.name is not None:
        r.name = body.name.strip()
    if body.sample_rows is not None:
        r.sample_rows = body.sample_rows
    if body.cooldown_minutes is not None:
        r.cooldown_minutes = body.cooldown_minutes
    if body.enabled is not None:
        r.enabled = body.enabled
    db.commit()
    db.refresh(r)
    return _serialise_rule(db, r)


@router.delete(
    "/action-rules/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an action rule and its delivery log (editors)",
)
def delete_rule(rule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    r = _rule(db, rule_id)
    require_workspace_writer(user, db, r.workspace_id)
    db.delete(r)
    db.commit()


def _manual_send_error(exc: ActionError, fallback: str) -> ApiError:
    """The coded HTTP error of a refused test / retry (turned off -> 409, a limit -> 429)."""
    if exc.code == "action_destination_disabled":
        return ApiError(status.HTTP_409_CONFLICT, "action_destination_disabled", "this destination is turned off")
    if exc.code == "action_rate_limited":
        return ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS, "action_rate_limited", "too many messages in the last hour"
        )
    if exc.code == "action_email_limit":
        return ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "action_email_limit",
            "the daily email limit of this workspace is reached",
        )
    if exc.code == "action_retry_capped":
        return ApiError(
            status.HTTP_409_CONFLICT, "action_retry_capped", "a message stopped by a limit is not sent again"
        )
    if fallback == "action_destination_gone":
        return ApiError(
            status.HTTP_409_CONFLICT, "action_destination_gone", "the destination of this rule is gone"
        )
    return ApiError(
        status.HTTP_409_CONFLICT,
        "action_retry_impossible",
        "this message cannot be sent again (the rule or its destination is gone)",
    )


@router.post("/action-rules/{rule_id}/test", summary="Send a test event through a rule (editors)")
def test_rule(
    rule_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    r = _rule(db, rule_id)
    require_workspace_writer(user, db, r.workspace_id)
    s = get_settings()
    enforce_limit(
        request, "actions:test", user.id, s.rate_limit_actions_test_user, s.rate_limit_actions_test_window_seconds
    )
    try:
        row = dispatch.send_test(db, r)
    except ActionError as exc:
        raise _manual_send_error(exc, "action_destination_gone") from exc
    return _serialise_delivery(db, row)


# --------------------------------------------------------------- deliveries


@router.get("/action-rules/{rule_id}/deliveries", summary="Delivery log of one rule")
def list_rule_deliveries(
    rule_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    r = _rule(db, rule_id)
    _require_access(user, db, r.workspace_id)
    rows = db.scalars(
        select(ActionDelivery)
        .where(ActionDelivery.rule_id == r.id)
        .order_by(ActionDelivery.created_at.desc())
        .limit(limit)
    ).all()
    return {"items": [_serialise_delivery(db, x) for x in rows]}


@router.get("/deployments/{deployment_ref}/action-deliveries", summary="Delivery log of a deployment")
def list_deployment_deliveries(
    deployment_ref: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    status_filter: Annotated[str | None, Query(alias="status", pattern="^(sent|failed|skipped)$")] = None,
) -> dict:
    d = _get_deployment(db, deployment_ref)
    _require_access(user, db, d.workspace_id)
    q = select(ActionDelivery).where(ActionDelivery.deployment_id == d.id)
    if status_filter:
        q = q.where(ActionDelivery.status == status_filter)
    rows = db.scalars(q.order_by(ActionDelivery.created_at.desc()).limit(limit)).all()
    return {"items": [_serialise_delivery(db, x) for x in rows]}


@router.post("/action-deliveries/{delivery_id}/retry", summary="Send a delivery again (editors)")
def retry_delivery(
    delivery_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    row = db.get(ActionDelivery, delivery_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "action_delivery_not_found", "delivery not found")
    require_workspace_writer(user, db, row.workspace_id)
    s = get_settings()
    enforce_limit(
        request, "actions:test", user.id, s.rate_limit_actions_test_user, s.rate_limit_actions_test_window_seconds
    )
    if row.status == "sent":
        raise ApiError(
            status.HTTP_409_CONFLICT, "action_already_sent", "this message was already delivered"
        )
    try:
        out = dispatch.retry(db, row)
    except ActionError as exc:
        raise _manual_send_error(exc, "action_retry_impossible") from exc
    return _serialise_delivery(db, out)
