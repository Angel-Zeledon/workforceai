"""Phase 7: Model registry routes.

Endpoints:

- ``GET    /workspaces/{ws}/registered-models``
- ``POST   /workspaces/{ws}/registered-models``         create
- ``GET    /registered-models/{id}``
- ``GET    /registered-models/{id}/versions``
- ``POST   /registered-models/{id}/versions``           promote a Run → new version
- ``POST   /registered-models/{id}/versions/{v}/promote``  → set status
- ``POST   /registered-models/{id}/versions/{v}/rollback`` → swap current_version
- ``DELETE /registered-models/{id}``

Promotion writes a new RegisteredModelVersion row (immutable bytes
pointer) and bumps the parent's ``current_version_id``. Rollback just
flips ``current_version_id`` back to an older row — no retraining.

Deployments reference the version via the FK added in the Phase 4-12
migration. Existing deployments keep working via the legacy
``pipeline_id`` column until each install migrates.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import authz, body_fields, validation
from pycaret_server.api.governance import min_production_approvals, requested_approvals
from pycaret_server.api.project_access import (
    is_workspace_admin,
    own_project_id,
    require_workspace_writer,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Deployment,
    RegisteredModel,
    RegisteredModelVersion,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.model_names import clean_model_name

router = APIRouter(tags=["registry"])


# ─────────────────────────────────────────────── serialisers


def _version_numbers(db: Session, models: list[RegisteredModel]) -> dict[str, int]:
    """Map ``current_version_id`` -> its version number for ``models`` (one query)."""
    ids = [m.current_version_id for m in models if m.current_version_id]
    if not ids:
        return {}
    rows = db.execute(
        select(RegisteredModelVersion.id, RegisteredModelVersion.version).where(
            RegisteredModelVersion.id.in_(ids)
        )
    ).all()
    return {vid: int(num) for vid, num in rows}


def _serialise_model(m: RegisteredModel, numbers: dict[str, int] | None = None) -> dict:
    return {
        "id": m.id,
        "workspace_id": m.workspace_id,
        "project_id": m.project_id,
        "name": m.name,
        "description": m.description,
        "current_version_id": m.current_version_id,
        "current_version": (numbers or {}).get(m.current_version_id or ""),
        "tags": list(m.tags or []),
        "owner_user_id": m.owner_user_id,
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "created_by": m.created_by,
    }


def _serialise_version(v: RegisteredModelVersion) -> dict:
    return {
        "id": v.id,
        "registered_model_id": v.registered_model_id,
        "version": v.version,
        "run_id": v.run_id,
        "trial_id": v.trial_id,
        "stored_path": v.stored_path,
        "sha256": v.sha256,
        "size_bytes": v.size_bytes,
        "params": dict(v.params or {}),
        "metrics": dict(v.metrics or {}),
        "status": v.status,
        "promoted_by": v.promoted_by,
        "promoted_at": v.promoted_at.isoformat() if v.promoted_at else None,
        "notes": v.notes,
        "created_at": v.created_at.isoformat() if v.created_at else None,
        # False for versions made from files logged from code: never loaded or served here.
        "deployable": bool(v.deployable) if v.deployable is not None else True,
        "logged_model_id": v.logged_model_id,
        "source": v.source,
        # Format / framework / task of a model imported from a file (``source == "upload"``).
        "kv_tags": dict(v.kv_tags or {}),
    }


def _model_access(model_id: str, user, db: Session) -> RegisteredModel:
    m = db.get(RegisteredModel, model_id)
    if m is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "registered_model_not_found", "registered model not found"
        )
    _require_access(user, db, m.workspace_id)
    return m


def _model_write(model_id: str, user, db: Session) -> RegisteredModel:
    """Like ``_model_access`` but refuses read-only workspace roles."""
    m = db.get(RegisteredModel, model_id)
    if m is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "registered_model_not_found", "registered model not found"
        )
    require_workspace_writer(user, db, m.workspace_id)
    return m


def _require_direct_promoter(user, db: Session, workspace_id: str) -> None:
    """Moving a version into production without an approval: admins only."""
    if not is_workspace_admin(db, user, workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "only_a_workspace_admin_can_move_a",
            "only a workspace admin can move a version to production directly; "
            "request a promotion instead",
        )


# ─────────────────────────────────────────────── list / create / get


@router.get("/workspaces/{workspace_id}/registered-models")
def list_models(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(RegisteredModel)
        .where(RegisteredModel.workspace_id == workspace_id)
        .order_by(RegisteredModel.created_at.desc())
    ).all()
    numbers = _version_numbers(db, list(rows))
    return [_serialise_model(m, numbers) for m in rows]


def _owner(db: Session, workspace_id: str, user_id: str | None) -> str | None:
    """``user_id`` when it is a member of the workspace (else 404)."""
    if not user_id:
        return None
    member = db.scalar(
        select(WorkspaceMember.user_id).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
        )
    )
    if member is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "user_not_found", "user not found")
    return member


@router.post(
    "/workspaces/{workspace_id}/registered-models",
    status_code=status.HTTP_201_CREATED,
)
def create_model(
    workspace_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{name, description?, project_id?, tags?}``."""
    require_workspace_writer(user, db, workspace_id)
    name = clean_model_name(payload.get("name"))
    if (
        db.scalar(
            select(RegisteredModel).where(
                RegisteredModel.workspace_id == workspace_id,
                RegisteredModel.name == name,
            )
        )
        is not None
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "registered_model_name_already_exists_in_workspac",
            f"registered model {name!r} already exists in workspace",
            name=name,
        )
    m = RegisteredModel(
        workspace_id=workspace_id,
        project_id=own_project_id(db, user, workspace_id, body_fields.text(payload, "project_id")),
        name=name,
        description=body_fields.text(payload, "description"),
        tags=body_fields.text_list(payload, "tags"),
        owner_user_id=_owner(db, workspace_id, body_fields.text(payload, "owner_user_id"))
        or user.id,
        created_by=user.id,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return _serialise_model(m)


@router.get("/registered-models/{model_id}")
def get_model(
    model_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    m = _model_access(model_id, user, db)
    return _serialise_model(m, _version_numbers(db, [m]))


@router.delete(
    "/registered-models/{model_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_model(
    model_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Delete a registered model. Refuses if any version is in
    ``production`` status — un-promote first."""
    m = _model_write(model_id, user, db)
    has_prod = db.scalar(
        select(RegisteredModelVersion).where(
            RegisteredModelVersion.registered_model_id == model_id,
            RegisteredModelVersion.status == "production",
        )
    )
    if has_prod is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "registered_model_has_a_version_in_production",
            "registered model has a version in production; archive it first",
        )
    in_use = db.scalar(
        select(func.count())
        .select_from(Deployment)
        .where(Deployment.registered_model_id == model_id)
    )
    if in_use:
        # ``deployments.registered_model_id`` is ON DELETE RESTRICT: without
        # this check the delete would surface as an opaque 500.
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "registered_model_has_deployments",
            "registered model has deployments; delete them first",
            count=int(in_use),
        )
    from pycaret_server.api.comments import delete_comments_for

    delete_comments_for(db, "registered_model", m.id)
    db.delete(m)
    db.commit()
    return None


# ─────────────────────────────────────────────── versions


@router.get("/registered-models/{model_id}/versions")
def list_versions(
    model_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _model_access(model_id, user, db)
    rows = db.scalars(
        select(RegisteredModelVersion)
        .where(RegisteredModelVersion.registered_model_id == model_id)
        .order_by(RegisteredModelVersion.version.desc())
    ).all()
    return [_serialise_version(v) for v in rows]


#
# NOTE — session-56: the old POST /registered-models/{model_id}/versions
# endpoint was removed. RegisteredModelVersion rows are now created
# automatically by the unified `POST /runs/{run_id}/trials/{trial_id}/promote`
# (see runs.py:promote_trial). The old endpoint was always-broken anyway —
# it read attributes off ``Run`` that live on ``Trial`` — and had zero test
# coverage, so removing it is forward-only.
#


@router.post("/registered-models/{model_id}/versions/{version_id}/promote")
def set_version_status(
    model_id: str,
    version_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Flip a version's status (``staging`` → ``production`` → ``archived``).

    Body: ``{status, set_current?}``. A move to ``production`` (or
    ``set_current``) bypasses the approval workflow, so it is reserved to
    workspace admins; other members use ``request-promotion``.
    """
    m = _model_write(model_id, user, db)
    v = db.get(RegisteredModelVersion, version_id)
    if v is None or v.registered_model_id != model_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    new_status = body_fields.text(payload, "status")
    if new_status not in ("staging", "production", "archived"):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "invalid_status", "invalid status")
    if new_status == "production" or payload.get("set_current"):
        _require_direct_promoter(user, db, m.workspace_id)
        # A custom role based on admin may still lack "move to production".
        authz.require(db, user, m.workspace_id, "model.production")
        validation.require_validated_for_version(
            db,
            v,
            m.workspace_id,
            actor=user,
            action="registry_production",
            override=validation.override_from(payload),
            label=m.name,
        )
    leaves_current = new_status != "production" and m.current_version_id == v.id
    if leaves_current:
        if payload.get("no_current") is True:
            # An admin's explicit choice: the model will have no current version.
            _require_direct_promoter(user, db, m.workspace_id)
        else:
            other = db.scalar(
                select(RegisteredModelVersion)
                .where(
                    RegisteredModelVersion.registered_model_id == model_id,
                    RegisteredModelVersion.id != v.id,
                )
                .order_by(RegisteredModelVersion.version.desc())
                .limit(1)
            )
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "current_version_cannot_leave",
                f"version {v.version} is the current version; make another version current first",
                version=v.version,
                suggested_version=other.version if other else None,
                suggested_version_id=other.id if other else None,
            )
    # Only one production version per model at a time — archive any
    # existing prod version when a new one moves in.
    if new_status == "production":
        existing = db.scalars(
            select(RegisteredModelVersion).where(
                RegisteredModelVersion.registered_model_id == model_id,
                RegisteredModelVersion.status == "production",
                RegisteredModelVersion.id != version_id,
            )
        ).all()
        for old in existing:
            old.status = "archived"
    v.status = new_status
    v.promoted_at = datetime.now(UTC)
    v.promoted_by = user.id
    if leaves_current:
        m.current_version_id = None
    elif payload.get("set_current", new_status == "production"):
        m.current_version_id = v.id
    db.commit()
    db.refresh(v)
    return _serialise_version(v)


@router.post(
    "/registered-models/{model_id}/versions/{version_id}/request-promotion",
    status_code=status.HTTP_201_CREATED,
)
def request_promotion(
    model_id: str,
    version_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Open an :class:`ApprovalWorkflow` to promote a version to production.

    The request starts ``pending`` with no signatures: the requester is
    never auto-signed. A workspace admin other than the requester must
    approve it (in a single-admin workspace that admin may approve their
    own request, with an explicit ``approve`` call); see
    ``governance.promotion_is_approved``. Then anyone with write access
    can ``execute`` it.

    Body (all optional):
      * ``required_approvals`` — N signatures needed (at least the
        workspace's ``min_production_approvals``). Default 1.
      * ``comment`` — free-form note stored with the request.
    """
    from pycaret_server.db import ApprovalWorkflow

    m = _model_write(model_id, user, db)
    v = db.get(RegisteredModelVersion, version_id)
    if v is None or v.registered_model_id != model_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    if v.status == "production":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "version_is_already_in_production_nothing_to",
            "version is already in production — nothing to approve",
        )

    pending = db.scalar(
        select(ApprovalWorkflow).where(
            ApprovalWorkflow.target_kind == "registered_model_version",
            ApprovalWorkflow.target_id == version_id,
            ApprovalWorkflow.action == "promote_to_production",
            ApprovalWorkflow.status == "pending",
        )
    )
    if pending is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "promotion_already_requested",
            "a promotion request for this version is already waiting for approval",
            approval_id=pending.id,
            version=v.version,
        )

    # The workspace sets the floor; the requester may only ask for more.
    required = max(
        requested_approvals((payload or {}).get("required_approvals")),
        min_production_approvals(db, m.workspace_id),
    )
    comment = (payload or {}).get("comment")

    wf = ApprovalWorkflow(
        workspace_id=m.workspace_id,
        target_kind="registered_model_version",
        target_id=version_id,
        action="promote_to_production",
        status="pending",
        required_approvals=required,
        approvals=[],
        request_payload={
            "registered_model_id": model_id,
            "version": v.version,
            "current_status": v.status,
            "model_id": v.run_id and v.trial_id,
            "comment": comment,
        },
        requested_by=user.id,
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    return {
        "id": wf.id,
        "status": wf.status,
        "required_approvals": wf.required_approvals,
        "approvals": list(wf.approvals or []),
        "target_kind": wf.target_kind,
        "target_id": wf.target_id,
        "action": wf.action,
    }


@router.post("/registered-models/{model_id}/versions/{version_id}/rollback")
def rollback_to_version(
    model_id: str,
    version_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    payload: Annotated[dict[str, Any] | None, Body()] = None,
) -> dict:
    """Flip the parent model's ``current_version_id`` back to this version.

    No retraining; no new bytes. The version becomes ``production`` and
    any prior production version is moved to ``archived``. Like a direct
    promotion it skips the approval workflow, so it needs a workspace admin.
    """
    m = _model_write(model_id, user, db)
    _require_direct_promoter(user, db, m.workspace_id)
    v = db.get(RegisteredModelVersion, version_id)
    if v is None or v.registered_model_id != model_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    validation.require_validated_for_version(
        db,
        v,
        m.workspace_id,
        actor=user,
        action="rollback",
        rollback=True,
        override=validation.override_from(payload),
        label=m.name,
    )
    # Mirror set_version_status semantics: only one prod version.
    others = db.scalars(
        select(RegisteredModelVersion).where(
            RegisteredModelVersion.registered_model_id == model_id,
            RegisteredModelVersion.status == "production",
            RegisteredModelVersion.id != version_id,
        )
    ).all()
    for old in others:
        old.status = "archived"
    v.status = "production"
    v.promoted_at = datetime.now(UTC)
    v.promoted_by = user.id
    m.current_version_id = v.id
    db.commit()
    db.refresh(v)
    return _serialise_version(v)
