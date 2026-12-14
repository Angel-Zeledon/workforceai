"""Independent model validation: settings, requests, findings, decisions, status.

- ``GET/PUT /workspaces/{ws}/validation-settings``  require validation + validators
- ``GET/POST /workspaces/{ws}/validations``         inbox / ask for a validation
- ``GET /validations/{id}``                         one validation with findings and events
- ``POST /validations/{id}/findings``               record a finding (validators)
- ``POST /validation-findings/{id}/respond``        the builder answers
- ``POST /validation-findings/{id}/recheck``        the validator closes or reopens
- ``POST /validations/{id}/decision``               approve / approve with conditions / reject
- ``GET /deployments/{id}/validation``              status of the model an endpoint serves
- ``GET /workspaces/{ws}/validation-overrides``     emergency overrides (audit evidence)
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import body_fields, validation as svc
from pycaret_server.api.deployments import _get_internal_deployment
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_owner_or_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    ModelValidation,
    Pipeline,
    ValidationEvent,
    ValidationFinding,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["model-validation"])

STATES = ("open", "approved", "approved_conditions", "rejected")


def _workspace(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


def _settings_view(db: Session, ws: Workspace) -> dict:
    cfg = svc.read_settings(ws)
    validators = [
        p for p in (svc.person(db, i) for i in sorted(svc.validator_ids(db, ws.id))) if p
    ]
    return {**cfg, "validators": validators}


def _get(db: Session, user: Any, validation_id: str) -> ModelValidation:
    v = db.get(ModelValidation, validation_id)
    if v is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "validation_not_found", "validation not found"
        )
    _require_access(user, db, v.workspace_id)
    return v


def _get_finding(db: Session, user: Any, finding_id: str) -> tuple[ModelValidation, ValidationFinding]:
    f = db.get(ValidationFinding, finding_id)
    if f is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "finding_not_found", "finding not found")
    v = _get(db, user, f.validation_id)
    return v, f


@router.get("/workspaces/{workspace_id}/validation-settings", summary="Validation settings")
def get_settings(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    return _settings_view(db, _workspace(db, workspace_id))


@router.put(
    "/workspaces/{workspace_id}/validation-settings",
    summary="Require independent validation and choose the validators (owners and admins)",
)
def put_settings(
    workspace_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{required?: bool, project_ids?: [id], validator_ids?: [user id]}``.

    ``project_ids`` empty means every model of the workspace. A validator is a
    capability of a member (for example an external ``viewer``), not a role.
    """
    _require_owner_or_admin(user, db, workspace_id)
    ws = _workspace(db, workspace_id)
    payload = payload or {}
    required = payload.get("required")
    if required is not None and not isinstance(required, bool):
        raise body_fields.invalid("required")
    lists: dict[str, list[str] | None] = {}
    for key in ("project_ids", "validator_ids"):
        raw = payload.get(key)
        if raw is not None and not (isinstance(raw, list) and all(isinstance(i, str) for i in raw)):
            raise body_fields.invalid(key)
        lists[key] = raw
    before = svc.read_settings(ws)
    after = svc.write_settings(
        db,
        ws,
        required=required,
        project_ids=lists["project_ids"],
        validator_ids=lists["validator_ids"],
    )
    svc.append_event(
        db,
        ws.id,
        "settings_changed",
        user.id,
        payload={"before": before, "after": after},
    )
    db.commit()
    return _settings_view(db, ws)


@router.get("/workspaces/{workspace_id}/validations", summary="Validations of the workspace")
def list_validations(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    state: str | None = None,
    limit: int = 100,
) -> list[dict]:
    _require_access(user, db, workspace_id)
    q = select(ModelValidation).where(ModelValidation.workspace_id == workspace_id)
    if state in STATES:
        q = q.where(ModelValidation.state == state)
    rows = db.scalars(q.order_by(ModelValidation.created_at.desc()).limit(max(1, min(limit, 200))))
    return [svc.serialise(db, v, user) for v in rows]


@router.post(
    "/workspaces/{workspace_id}/validations",
    status_code=status.HTTP_201_CREATED,
    summary="Ask for an independent validation of a model",
)
def request_validation(
    workspace_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{pipeline_id?, registered_model_version_id?, note?}`` (one of the two ids)."""
    require_workspace_writer(user, db, workspace_id)
    payload = payload or {}
    pid = payload.get("pipeline_id")
    vid = payload.get("registered_model_version_id")
    for val in (pid, vid):
        if val is not None and not isinstance(val, str):
            raise body_fields.invalid("pipeline_id")
    if pid:
        p = db.get(Pipeline, pid)
        if p is None or p.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    if vid:
        from pycaret_server.db import RegisteredModel, RegisteredModelVersion

        rv = db.get(RegisteredModelVersion, vid)
        rm = db.get(RegisteredModel, rv.registered_model_id) if rv is not None else None
        if rv is None or rm is None or rm.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    note = body_fields.text(payload, "note", max_length=500)
    row = svc.open_request(db, workspace_id, pid, vid, user, note=note)
    return svc.serialise(db, row, user, detail=True)


@router.get("/validations/{validation_id}", summary="One validation with findings and history")
def get_validation(
    validation_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    return svc.serialise(db, _get(db, user, validation_id), user, detail=True)


@router.post(
    "/validations/{validation_id}/findings",
    status_code=status.HTTP_201_CREATED,
    summary="Record a finding (validators)",
)
def add_finding(
    validation_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{severity: high|medium|low, text, due_date?, owner_user_id?}``."""
    v = _get(db, user, validation_id)
    payload = payload or {}
    f = svc.add_finding(
        db,
        v,
        user,
        severity=payload.get("severity"),
        text=payload.get("text"),
        due_date=payload.get("due_date"),
        owner_user_id=payload.get("owner_user_id"),
    )
    return svc.serialise_finding(db, f)


@router.post("/validation-findings/{finding_id}/respond", summary="Answer a finding (the builder)")
def respond(
    finding_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{response}`` (3 to 2000 characters). The finding waits for the validator's re-check."""
    v, f = _get_finding(db, user, finding_id)
    return svc.serialise_finding(db, svc.respond(db, v, f, user, (payload or {}).get("response")))


@router.post("/validation-findings/{finding_id}/recheck", summary="Close or reopen a finding (validators)")
def recheck(
    finding_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{outcome: close|reopen, note?}`` (a note is required to reopen)."""
    v, f = _get_finding(db, user, finding_id)
    payload = payload or {}
    return svc.serialise_finding(
        db, svc.recheck(db, v, f, user, payload.get("outcome"), payload.get("note"))
    )


@router.post("/validations/{validation_id}/decision", summary="Decide a validation (validators)")
def decide(
    validation_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{decision: approve|approve_with_conditions|reject, rationale}`` (10 to 2000 characters).

    High-severity findings that are still open block both approvals. A decision cannot be changed.
    """
    v = _get(db, user, validation_id)
    payload = payload or {}
    svc.decide(db, v, user, payload.get("decision"), payload.get("rationale"))
    return svc.serialise(db, v, user, detail=True)


@router.get("/deployments/{deployment_id}/validation", summary="Validation status of an endpoint")
def deployment_validation(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    return {
        "deployment_id": d.id,
        "endpoint_slug": d.endpoint_slug,
        "pipeline_id": d.pipeline_id,
        "registered_model_version_id": d.registered_model_version_id,
        **svc.deployment_summary(db, d, user),
    }


@router.get("/workspaces/{workspace_id}/validation-overrides", summary="Emergency overrides")
def list_overrides(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)], limit: int = 100
) -> list[dict]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ValidationEvent)
        .where(ValidationEvent.workspace_id == workspace_id, ValidationEvent.kind == "override")
        .order_by(ValidationEvent.created_at.desc())
        .limit(max(1, min(limit, 200)))
    )
    return [svc.serialise_override(db, e) for e in rows]
