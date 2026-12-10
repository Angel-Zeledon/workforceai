"""Independent model validation: segregation of duties (SR 11-7 "effective challenge").

Per-workspace setting ``Workspace.config["validation"]``::

    {"required": bool, "project_ids": [project id, ...], "validator_ids": [user id, ...]}

While ``required`` is on (for the whole workspace, or only the models of
``project_ids``), a model can only reach live traffic after a validator who is
not its builder, and not the person promoting it, approved it. "Validator" is a
capability stored in ``validator_ids`` (not a role): any workspace member, for
example an external ``viewer``, can hold it. Routes live in
``api/model_validation.py``; the gate (:func:`require_validated`) is called by
every code path that changes what a deployment serves.

Everything that happens is an append-only, hash-chained :class:`ValidationEvent`
(plus an audit-log row); decided validations and finding content are frozen by
ORM guards.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi import status
from sqlalchemy import event, func, inspect, select
from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.api.workspaces import ADMIN_ROLES
from pycaret_server.db import (
    AuditLog,
    Deployment,
    ModelValidation,
    Pipeline,
    PipelineProjectLink,
    Project,
    RegisteredModelVersion,
    Run,
    Trial,
    User,
    ValidationEvent,
    ValidationFinding,
    Workspace,
    WorkspaceMember,
)
from pycaret_server.db.models import Experiment
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

SETTING_KEY = "validation"
MAX_VALIDATORS = 20
MAX_TEXT = 2000
MIN_RATIONALE = 10
MIN_TEXT = 3
MIN_OVERRIDE = 10
MAX_OVERRIDE = 500
SEVERITIES = ("high", "medium", "low")
OPEN_STATE = "open"
APPROVED_STATES = ("approved", "approved_conditions")
DECISIONS = {
    "approve": "approved",
    "approve_with_conditions": "approved_conditions",
    "reject": "rejected",
}
UNRESOLVED = ("open", "responded")
NOT_VALIDATORS = frozenset({"service_account"})


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- immutability


@event.listens_for(ValidationEvent, "before_update")
@event.listens_for(ValidationEvent, "before_delete")
def _events_are_append_only(_mapper, _conn, _target) -> None:
    raise ApiError(
        status.HTTP_409_CONFLICT,
        "validation_record_is_immutable",
        "validation records cannot be changed or deleted",
    )


@event.listens_for(ModelValidation, "before_delete")
@event.listens_for(ValidationFinding, "before_delete")
def _never_deleted(_mapper, _conn, _target) -> None:
    raise ApiError(
        status.HTTP_409_CONFLICT,
        "validation_record_is_immutable",
        "validation records cannot be changed or deleted",
    )


@event.listens_for(ModelValidation, "before_update")
def _decided_is_frozen(_mapper, _conn, target: ModelValidation) -> None:
    old = inspect(target).attrs.state.history.deleted
    was = old[0] if old else target.state
    if was != OPEN_STATE:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "validation_record_is_immutable",
            "validation records cannot be changed or deleted",
        )


_FINDING_FROZEN = ("severity", "text", "due_date", "owner_user_id", "created_by", "seq", "validation_id")


@event.listens_for(ValidationFinding, "before_update")
def _finding_content_is_frozen(_mapper, _conn, target: ValidationFinding) -> None:
    attrs = inspect(target).attrs
    if any(attrs[name].history.has_changes() for name in _FINDING_FROZEN):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "validation_record_is_immutable",
            "validation records cannot be changed or deleted",
        )


# ---------------------------------------------------------------- settings


def read_settings(ws: Workspace | None) -> dict[str, Any]:
    raw = (ws.config or {}).get(SETTING_KEY) if ws is not None else None
    raw = raw if isinstance(raw, dict) else {}
    ids = [i for i in raw.get("validator_ids") or [] if isinstance(i, str)]
    projects = [i for i in raw.get("project_ids") or [] if isinstance(i, str)]
    return {"required": raw.get("required") is True, "project_ids": projects, "validator_ids": ids}


def write_settings(
    db: Session,
    ws: Workspace,
    *,
    required: bool | None,
    project_ids: list[str] | None,
    validator_ids: list[str] | None,
) -> dict[str, Any]:
    cur = read_settings(ws)
    new_required = cur["required"] if required is None else required
    new_projects = cur["project_ids"] if project_ids is None else project_ids
    new_validators = cur["validator_ids"] if validator_ids is None else validator_ids
    if len(new_validators) > MAX_VALIDATORS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "too_many_validators",
            f"at most {MAX_VALIDATORS} validators",
            max=MAX_VALIDATORS,
        )
    members = {
        m.user_id: m.role
        for m in db.scalars(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws.id))
    }
    for uid in new_validators:
        if uid not in members or members[uid] in NOT_VALIDATORS:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "validator_must_be_member",
                "validators must be people who are members of this workspace",
            )
    for pid in new_projects:
        p = db.get(Project, pid)
        if p is None or p.workspace_id != ws.id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    cfg = dict(ws.config or {})
    cfg[SETTING_KEY] = {
        "required": bool(new_required),
        "project_ids": list(dict.fromkeys(new_projects)),
        "validator_ids": list(dict.fromkeys(new_validators)),
    }
    ws.config = cfg
    return read_settings(ws)


def validator_ids(db: Session, workspace_id: str) -> set[str]:
    ids = set(read_settings(db.get(Workspace, workspace_id))["validator_ids"])
    if not ids:
        return set()
    member_ids = set(
        db.scalars(
            select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id.in_(ids),
                WorkspaceMember.role.not_in(NOT_VALIDATORS),
            )
        )
    )
    return member_ids


def is_validator(db: Session, user: Any, workspace_id: str) -> bool:
    return user.id in validator_ids(db, workspace_id)


def is_owner(db: Session, user: Any, workspace_id: str) -> bool:
    if getattr(user, "is_superuser", False):
        return True
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    return m is not None and m.role == "owner"


# ---------------------------------------------------------------- the model


def resolve_subject(
    db: Session, *, pipeline_id: str | None = None, version_id: str | None = None
) -> tuple[str | None, str | None]:
    """``(pipeline_id, registered_model_version_id)`` of a model, filling in what can be found."""
    if version_id and not pipeline_id:
        v = db.get(RegisteredModelVersion, version_id)
        t = db.get(Trial, v.trial_id) if v is not None and v.trial_id else None
        pipeline_id = t.fitted_pipeline_id if t is not None else None
    if pipeline_id and not version_id:
        t_id = db.scalar(select(Trial.id).where(Trial.fitted_pipeline_id == pipeline_id).limit(1))
        if t_id:
            version_id = db.scalar(
                select(RegisteredModelVersion.id).where(RegisteredModelVersion.trial_id == t_id)
            )
    return pipeline_id, version_id


def builders_of(db: Session, pipeline_id: str | None, version_id: str | None = None) -> set[str]:
    """People who built the model: pipeline creator, creators of its run and of its trial's run."""
    out: set[str] = set()
    run_ids: set[str] = set()
    pipe = db.get(Pipeline, pipeline_id) if pipeline_id else None
    if pipe is not None:
        if pipe.created_by:
            out.add(pipe.created_by)
        if pipe.origin_run_id:
            run_ids.add(pipe.origin_run_id)
        for run_id in db.scalars(select(Trial.run_id).where(Trial.fitted_pipeline_id == pipe.id)):
            if run_id:
                run_ids.add(run_id)
    if version_id:
        v = db.get(RegisteredModelVersion, version_id)
        if v is not None and v.run_id:
            run_ids.add(v.run_id)
    for rid in run_ids:
        r = db.get(Run, rid)
        if r is not None and r.created_by:
            out.add(r.created_by)
    return out


def _projects_of(db: Session, pipeline_id: str) -> set[str]:
    out = set(
        db.scalars(
            select(PipelineProjectLink.project_id).where(PipelineProjectLink.pipeline_id == pipeline_id)
        )
    )
    pipe = db.get(Pipeline, pipeline_id)
    if pipe is not None and pipe.origin_run_id:
        run = db.get(Run, pipe.origin_run_id)
        exp = db.get(Experiment, run.experiment_id) if run is not None else None
        if exp is not None:
            out.add(exp.project_id)
    return out


def is_active(db: Session, workspace_id: str, pipeline_id: str | None) -> bool:
    """True when validation is required for this model (workspace on, project in scope)."""
    cfg = read_settings(db.get(Workspace, workspace_id))
    if not cfg["required"]:
        return False
    if not cfg["project_ids"]:
        return True
    if not pipeline_id:
        return True
    return bool(_projects_of(db, pipeline_id) & set(cfg["project_ids"]))


def _validations_of(
    db: Session, workspace_id: str, pipeline_id: str | None, version_id: str | None
) -> list[ModelValidation]:
    conds = []
    if pipeline_id:
        conds.append(ModelValidation.pipeline_id == pipeline_id)
    if version_id:
        conds.append(ModelValidation.registered_model_version_id == version_id)
    if not conds:
        return []
    from sqlalchemy import or_

    return list(
        db.scalars(
            select(ModelValidation)
            .where(ModelValidation.workspace_id == workspace_id, or_(*conds))
            .order_by(ModelValidation.created_at.desc())
        )
    )


# ---------------------------------------------------------------- event log


def _digest(row: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _event_digest(e: ValidationEvent) -> str:
    return _digest(
        {
            "id": e.id,
            "workspace_id": e.workspace_id,
            "validation_id": e.validation_id,
            "finding_id": e.finding_id,
            "deployment_id": e.deployment_id,
            "pipeline_id": e.pipeline_id,
            "kind": e.kind,
            "actor_id": e.actor_id,
            "payload": e.payload,
            "prev_hash": e.prev_hash,
        }
    )


def _chain_head(db: Session, workspace_id: str) -> str | None:
    rows = db.execute(
        select(ValidationEvent.hash, ValidationEvent.prev_hash).where(
            ValidationEvent.workspace_id == workspace_id
        )
    ).all()
    if not rows:
        return None
    pointed = {r[1] for r in rows if r[1]}
    heads = [r[0] for r in rows if r[0] not in pointed]
    return heads[0] if heads else None


def append_event(
    db: Session,
    workspace_id: str,
    kind: str,
    actor_id: str | None,
    *,
    validation_id: str | None = None,
    finding_id: str | None = None,
    deployment_id: str | None = None,
    pipeline_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> ValidationEvent:
    """Add one chained event and its audit-log row (the caller commits)."""
    payload = json.loads(json.dumps(payload or {}, default=str))
    ev = ValidationEvent(
        id=str(uuid.uuid4()),
        workspace_id=workspace_id,
        validation_id=validation_id,
        finding_id=finding_id,
        deployment_id=deployment_id,
        pipeline_id=pipeline_id,
        kind=kind,
        actor_id=actor_id,
        payload=payload,
        prev_hash=_chain_head(db, workspace_id),
        hash="",
    )
    ev.hash = _event_digest(ev)
    db.add(ev)
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            user_id=actor_id,
            action=f"validation.{kind}"[:64],
            method="EVENT",
            path=(f"validations/{validation_id}" if validation_id else "validations")[:512],
            target_type="model_validation" if validation_id else "workspace",
            target_id=validation_id or workspace_id,
            status_code=200,
            payload={**payload, "event_id": ev.id, "hash": ev.hash},
        )
    )
    db.flush()
    return ev


def _anchors(db: Session, workspace_id: str) -> dict[str, AuditLog]:
    """The audit-log row of each validation event (``payload.event_id`` -> row)."""
    out: dict[str, AuditLog] = {}
    for row in db.scalars(
        select(AuditLog).where(AuditLog.workspace_id == workspace_id, AuditLog.action.like("validation.%"))
    ):
        eid = (row.payload or {}).get("event_id") if isinstance(row.payload, dict) else None
        if isinstance(eid, str):
            out[eid] = row
    return out


def _anchor_ok(row: AuditLog | None, e: ValidationEvent) -> bool:
    """The event's audit row exists, carries the event hash and (when chained) is intact in the
    workspace's audit-log hash chain (``db.audit_chain``, the chain evidence packs verify)."""
    if row is None or (row.payload or {}).get("hash") != e.hash:
        return False
    if row.chain_seq is None:  # written before the audit chain existed
        return True
    from pycaret_server.db import audit_chain

    return row.entry_hash == audit_chain.entry_hash(row, row.chain_scope, int(row.chain_seq), row.prev_hash, row.chain_actor)


def chain_ok(db: Session, workspace_id: str) -> bool:
    """True when every event of the workspace is linked, its hash matches its content, and it is
    anchored in the workspace's audit-log hash chain (one chain for audit, evidence and validation)."""
    rows = list(
        db.scalars(select(ValidationEvent).where(ValidationEvent.workspace_id == workspace_id))
    )
    anchors = _anchors(db, workspace_id) if rows else {}
    # The audit retention window deletes the oldest audit rows: an event older than every
    # audit row left has lost its anchor legitimately (its own chain still covers it).
    oldest = (
        db.scalar(select(func.min(AuditLog.created_at)).where(AuditLog.workspace_id == workspace_id))
        if rows
        else None
    )
    by_prev: dict[str | None, list[ValidationEvent]] = {}
    for e in rows:
        if e.hash != _event_digest(e):
            return False
        anchor = anchors.get(e.id)
        purged = anchor is None and oldest is not None and e.created_at is not None and _aware(e.created_at) < _aware(oldest)
        if not purged and not _anchor_ok(anchor, e):
            return False
        by_prev.setdefault(e.prev_hash, []).append(e)
    seen = 0
    cur = by_prev.get(None, [])
    while cur:
        if len(cur) != 1:
            return False
        seen += 1
        cur = by_prev.get(cur[0].hash, [])
    return seen == len(rows)


# ---------------------------------------------------------------- notify


def _fire(event_name: str, payload: dict) -> None:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(event_name, payload)
    except Exception:  # noqa: BLE001
        _log.exception("webhook %s failed", event_name)


def _mail(db: Session, user_ids: set[str], subject: str, lines: list[str]) -> None:
    if not mailer.email_enabled():
        return
    base = mailer.web_base_url()
    link = f"{base}/approvals?tab=validation" if base else None
    for uid in user_ids:
        u = db.get(User, uid)
        if u is None or not u.email:
            continue
        try:
            text, page = mailer.notification_message(
                heading=subject, lines=lines, link=link, link_label="Open in mymlflow"
            )
            mailer.send_async(u.email, subject, text, page)
        except Exception:  # noqa: BLE001
            _log.exception("validation email failed")


def _admin_ids(db: Session, workspace_id: str, roles: frozenset[str] | set[str] = ADMIN_ROLES) -> set[str]:
    return set(
        db.scalars(
            select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.role.in_(roles)
            )
        )
    )


def _name(user: Any) -> str:
    return getattr(user, "display_name", None) or getattr(user, "email", None) or "Someone"


# ---------------------------------------------------------------- requests


def open_request(
    db: Session,
    workspace_id: str,
    pipeline_id: str | None,
    version_id: str | None,
    user: Any | None,
    *,
    note: str | None = None,
    label: str | None = None,
    commit: bool = True,
) -> ModelValidation:
    pipeline_id, version_id = resolve_subject(db, pipeline_id=pipeline_id, version_id=version_id)
    if not pipeline_id and not version_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "validation_model_required", "name the model to validate"
        )
    for v in _validations_of(db, workspace_id, pipeline_id, version_id):
        if v.state == OPEN_STATE:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "validation_already_open",
                "this model already has a validation in progress",
                validation_id=v.id,
            )
    pipe = db.get(Pipeline, pipeline_id) if pipeline_id else None
    row = ModelValidation(
        workspace_id=workspace_id,
        pipeline_id=pipeline_id,
        registered_model_version_id=version_id,
        model_label=((label or (f"{pipe.name} v{pipe.version}" if pipe else None)) or "model")[:160],
        requested_by=getattr(user, "id", None),
        request_note=note or None,
        state=OPEN_STATE,
        builder_ids=sorted(builders_of(db, pipeline_id, version_id)),
    )
    db.add(row)
    db.flush()
    append_event(
        db,
        workspace_id,
        "requested",
        row.requested_by,
        validation_id=row.id,
        pipeline_id=pipeline_id,
        payload={"model": row.model_label, "note": note},
    )
    if commit:
        db.commit()
        db.refresh(row)
    _fire(
        "validation.requested",
        {"workspace_id": workspace_id, "validation_id": row.id, "model": row.model_label},
    )
    who = _name(user) if user is not None else "mymlflow"
    _mail(
        db,
        validator_ids(db, workspace_id) - {row.requested_by} - set(row.builder_ids or []),
        "A model is waiting for independent validation",
        [f"{who} asked for a validation of {row.model_label}."]
        + ([f"Note: {note}"] if note else []),
    )
    return row


def check_independent(db: Session, user: Any, v: ModelValidation) -> None:
    """The caller holds the validator capability and neither built the model nor asked for the validation."""
    if not is_validator(db, user, v.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "not_a_validator",
            "only a validator of this workspace can do this",
        )
    if user.id in set(v.builder_ids or []) or user.id == v.requested_by:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "validator_not_independent",
            "a validator cannot validate a model they built or asked to have validated",
        )


def _clean_text(raw: Any, field: str, *, minimum: int = MIN_TEXT, maximum: int = MAX_TEXT) -> str:
    text = raw.strip() if isinstance(raw, str) else ""
    if len(text) > maximum:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "field_out_of_range",
            f"'{field}' is too long",
            field=field,
        )
    if len(text) < minimum:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "validation_text_required",
            f"'{field}' is required",
            field=field,
            min=minimum,
        )
    return text


def add_finding(
    db: Session,
    v: ModelValidation,
    user: Any,
    *,
    severity: Any,
    text: Any,
    due_date: Any = None,
    owner_user_id: Any = None,
) -> ValidationFinding:
    check_independent(db, user, v)
    if v.state != OPEN_STATE:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "validation_not_open",
            "this validation is already decided",
            state=v.state,
        )
    if severity not in SEVERITIES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "field_out_of_range",
            "'severity' must be high, medium or low",
            field="severity",
        )
    body = _clean_text(text, "text")
    due: str | None = None
    if due_date not in (None, ""):
        try:
            due = date.fromisoformat(str(due_date)).isoformat()
        except ValueError as exc:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "field_out_of_range",
                "'due_date' must be a date like 2027-01-31",
                field="due_date",
            ) from exc
    if owner_user_id:
        member = db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == v.workspace_id,
                WorkspaceMember.user_id == owner_user_id,
            )
        )
        if member is None:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "finding_owner_must_be_member",
                "the owner of a finding must be a member of this workspace",
            )
    seq = (
        len(list(db.scalars(select(ValidationFinding.id).where(ValidationFinding.validation_id == v.id))))
        + 1
    )
    f = ValidationFinding(
        workspace_id=v.workspace_id,
        validation_id=v.id,
        seq=seq,
        severity=severity,
        text=body,
        due_date=due,
        owner_user_id=owner_user_id or None,
        created_by=user.id,
        status="open",
    )
    db.add(f)
    db.flush()
    append_event(
        db,
        v.workspace_id,
        "finding_added",
        user.id,
        validation_id=v.id,
        finding_id=f.id,
        pipeline_id=v.pipeline_id,
        payload={"seq": seq, "severity": severity, "text": body, "due_date": due, "owner": owner_user_id},
    )
    db.commit()
    db.refresh(f)
    targets = set(v.builder_ids or []) | ({v.requested_by} if v.requested_by else set())
    if owner_user_id:
        targets.add(owner_user_id)
    _mail(
        db,
        targets - {user.id},
        "A validator recorded a finding on your model",
        [f"{v.model_label}: {severity} finding #{seq}.", body],
    )
    return f


def can_respond(db: Session, user: Any, v: ModelValidation, f: ValidationFinding) -> bool:
    if user.id in set(v.builder_ids or []) or user.id == f.owner_user_id:
        return True
    if user.id == v.requested_by:
        return True
    return is_owner(db, user, v.workspace_id) or user.id in _admin_ids(db, v.workspace_id)


def respond(db: Session, v: ModelValidation, f: ValidationFinding, user: Any, response: Any) -> ValidationFinding:
    if v.state in ("rejected", "approved"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "validation_not_open",
            "this validation is already decided",
            state=v.state,
        )
    if not can_respond(db, user, v, f):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "not_the_builder",
            "only the builder of the model (or the owner of the finding) can respond",
        )
    if user.id in validator_ids(db, v.workspace_id) and user.id not in set(v.builder_ids or []):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "not_the_builder",
            "only the builder of the model (or the owner of the finding) can respond",
        )
    if f.status == "closed":
        raise ApiError(
            status.HTTP_409_CONFLICT, "finding_already_closed", "this finding is already closed"
        )
    text = _clean_text(response, "response")
    f.status = "responded"
    f.response = text
    append_event(
        db,
        v.workspace_id,
        "finding_responded",
        user.id,
        validation_id=v.id,
        finding_id=f.id,
        pipeline_id=v.pipeline_id,
        payload={"seq": f.seq, "response": text},
    )
    db.commit()
    db.refresh(f)
    if v.decided_by:
        _mail(
            db,
            {v.decided_by},
            "A finding has a response",
            [f"{v.model_label}: finding #{f.seq} was answered.", text],
        )
    else:
        _mail(
            db,
            validator_ids(db, v.workspace_id) - {user.id} - set(v.builder_ids or []),
            "A finding has a response",
            [f"{v.model_label}: finding #{f.seq} was answered.", text],
        )
    return f


def recheck(
    db: Session, v: ModelValidation, f: ValidationFinding, user: Any, outcome: Any, note: Any
) -> ValidationFinding:
    check_independent(db, user, v)
    if v.state in ("rejected", "approved"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "validation_not_open",
            "this validation is already decided",
            state=v.state,
        )
    if outcome not in ("close", "reopen"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "field_out_of_range",
            "'outcome' must be close or reopen",
            field="outcome",
        )
    if f.status == "closed":
        raise ApiError(
            status.HTTP_409_CONFLICT, "finding_already_closed", "this finding is already closed"
        )
    if outcome == "reopen":
        if f.status != "responded":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "finding_has_no_response",
                "only a finding the builder answered can be reopened",
            )
        text = _clean_text(note, "note")
        f.status = "open"
        append_event(
            db,
            v.workspace_id,
            "finding_reopened",
            user.id,
            validation_id=v.id,
            finding_id=f.id,
            pipeline_id=v.pipeline_id,
            payload={"seq": f.seq, "note": text},
        )
    else:
        text = (note.strip() if isinstance(note, str) else "") or None
        f.status = "closed"
        f.closed_by = user.id
        f.closed_at = _now()
        append_event(
            db,
            v.workspace_id,
            "finding_closed",
            user.id,
            validation_id=v.id,
            finding_id=f.id,
            pipeline_id=v.pipeline_id,
            payload={"seq": f.seq, "note": text},
        )
    db.commit()
    db.refresh(f)
    return f


def findings_of(db: Session, validation_id: str) -> list[ValidationFinding]:
    return list(
        db.scalars(
            select(ValidationFinding)
            .where(ValidationFinding.validation_id == validation_id)
            .order_by(ValidationFinding.seq)
        )
    )


def decide(db: Session, v: ModelValidation, user: Any, decision: Any, rationale: Any) -> ModelValidation:
    check_independent(db, user, v)
    if v.state != OPEN_STATE:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "validation_not_open",
            "this validation is already decided",
            state=v.state,
        )
    if decision not in DECISIONS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "field_out_of_range",
            "'decision' must be approve, approve_with_conditions or reject",
            field="decision",
        )
    text = _clean_text(rationale, "rationale", minimum=MIN_RATIONALE)
    findings = findings_of(db, v.id)
    unresolved = [f for f in findings if f.status in UNRESOLVED]
    high = [f for f in unresolved if f.severity == "high"]
    if DECISIONS[decision] in APPROVED_STATES:
        if high:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "validation_high_findings_open",
                "a high-severity finding is still open: close it or reject the model",
                count=len(high),
            )
        if decision == "approve" and unresolved:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "validation_open_findings",
                "open findings remain: close them or approve with conditions",
                count=len(unresolved),
            )
    v.state = DECISIONS[decision]
    v.decided_by = user.id
    v.decided_at = _now()
    v.rationale = text
    v.conditions = (
        [
            {
                "finding_id": f.id,
                "seq": f.seq,
                "severity": f.severity,
                "text": f.text,
                "due_date": f.due_date,
                "owner_user_id": f.owner_user_id,
            }
            for f in unresolved
        ]
        if v.state == "approved_conditions"
        else None
    )
    append_event(
        db,
        v.workspace_id,
        "decided",
        user.id,
        validation_id=v.id,
        pipeline_id=v.pipeline_id,
        payload={"decision": decision, "rationale": text, "conditions": v.conditions},
    )
    db.commit()
    db.refresh(v)
    _fire(
        "validation.decided",
        {
            "workspace_id": v.workspace_id,
            "validation_id": v.id,
            "model": v.model_label,
            "state": v.state,
            "decided_by": v.decided_by,
        },
    )
    _mail(
        db,
        (set(v.builder_ids or []) | ({v.requested_by} if v.requested_by else set())) - {user.id},
        f"Validation of your model: {v.state.replace('_', ' ')}",
        [f"{v.model_label} was {v.state.replace('_', ' ')}.", f"Rationale: {text}"],
    )
    return v


# ---------------------------------------------------------------- override


def override_from(payload: Any) -> dict[str, Any] | None:
    """The ``emergency_override`` object of a request body (``None`` when absent)."""
    raw = payload.get("emergency_override") if isinstance(payload, dict) else None
    if raw is None or raw is False:
        return None
    return raw if isinstance(raw, dict) else {}


def _check_override(db: Session, user: Any, workspace_id: str, override: dict[str, Any]) -> str:
    if user is None or not is_owner(db, user, workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "validation_override_owner_only",
            "only a workspace owner can override validation in an emergency",
        )
    reason = override.get("reason")
    reason = reason.strip() if isinstance(reason, str) else ""
    if len(reason) < MIN_OVERRIDE or len(reason) > MAX_OVERRIDE:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "validation_override_reason_required",
            "an emergency override needs a written reason of at least 10 characters",
            min=MIN_OVERRIDE,
        )
    return reason


def require_validated(
    db: Session,
    *,
    workspace_id: str,
    pipeline_id: str | None,
    version_id: str | None = None,
    actor: Any | None = None,
    actor_id: str | None = None,
    deployment: Deployment | None = None,
    slug: str | None = None,
    action: str,
    rollback: bool = False,
    override: dict[str, Any] | None = None,
    override_since: datetime | None = None,
    label: str | None = None,
) -> dict[str, Any] | None:
    """Raise unless this model may go live now; ``None`` when passed, the override record when overridden.

    ``rollback``: returning to a model that was validated at any time needs no new
    validation. ``actor``/``actor_id``: the person promoting (never the validator).
    ``override_since``: accept an emergency override recorded at or after that instant
    for the same model (used when a request signed later applies the change).
    """
    if not is_active(db, workspace_id, pipeline_id):
        return None
    pipeline_id, version_id = resolve_subject(db, pipeline_id=pipeline_id, version_id=version_id)
    uid = actor_id or getattr(actor, "id", None)
    rows = _validations_of(db, workspace_id, pipeline_id, version_id)
    approved = next((r for r in rows if r.state in APPROVED_STATES), None)
    if approved is not None:
        if not rollback and uid and uid == approved.decided_by:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "validator_cannot_promote",
                "the validator of a model cannot also be the person who puts it live",
            )
        return None
    if override_since is not None and pipeline_id:
        prior = db.scalar(
            select(ValidationEvent.id).where(
                ValidationEvent.workspace_id == workspace_id,
                ValidationEvent.kind == "override",
                ValidationEvent.pipeline_id == pipeline_id,
                ValidationEvent.created_at >= override_since,
            )
        )
        if prior:
            return {"event_id": prior}
    if override is not None:
        reason = _check_override(db, actor, workspace_id, override)
        sdep = deployment.endpoint_slug if deployment is not None else slug
        ev = append_event(
            db,
            workspace_id,
            "override",
            uid,
            deployment_id=deployment.id if deployment is not None else None,
            pipeline_id=pipeline_id,
            payload={"action": action, "reason": reason, "slug": sdep, "model": label},
        )
        db.commit()
        _fire(
            "validation.override",
            {"workspace_id": workspace_id, "action": action, "reason": reason, "slug": sdep, "actor_id": uid},
        )
        _mail(
            db,
            _admin_ids(db, workspace_id) - {uid},
            "Emergency override of model validation",
            [
                f"{_name(actor)} put a model live without independent validation ({action}).",
                f"Reason: {reason}",
            ],
        )
        return {"event_id": ev.id, "reason": reason}
    latest = rows[0] if rows else None
    raise ApiError(
        status.HTTP_409_CONFLICT,
        "validation_required",
        "this workspace requires an independent validation before this model goes live",
        state=latest.state if latest is not None else "none",
        validation_id=latest.id if latest is not None else None,
        action=action,
    )


def require_validated_for_version(
    db: Session, version: RegisteredModelVersion, workspace_id: str, **kw: Any
) -> dict[str, Any] | None:
    pid, vid = resolve_subject(db, version_id=version.id)
    return require_validated(db, workspace_id=workspace_id, pipeline_id=pid, version_id=vid, **kw)


def may_become_current(
    db: Session,
    *,
    workspace_id: str,
    version: RegisteredModelVersion,
    actor_id: str | None,
    action: str,
    label: str | None = None,
    open_request_note: str | None = None,
) -> bool:
    """Registration paths (hpo fit, fine-tune, training jobs, imports): may this new version
    become the model's current one?

    Runs :func:`require_validated` (the same gate as every other promotion). A new version was
    never validated, so while validation is required it stays ``staging`` and not current; with
    ``open_request_note`` a validation request is opened for it (like a scheduled retrain).
    """
    try:
        require_validated(
            db, workspace_id=workspace_id, pipeline_id=None, version_id=version.id,
            actor_id=actor_id, action=action, label=label,
        )
        return True
    except ApiError as exc:
        if getattr(exc, "code", None) != "validation_required":
            raise
    if open_request_note:
        try:
            open_request(db, workspace_id, None, version.id, None, note=open_request_note, label=label, commit=False)
        except ApiError:
            _log.info("could not open a validation request for version %s", version.id, exc_info=True)
    return False


# ---------------------------------------------------------------- read models


def person(db: Session, uid: str | None) -> dict | None:
    u = db.get(User, uid) if uid else None
    if u is None:
        return None
    return {"id": u.id, "name": u.display_name or u.email, "email": u.email}


def serialise_finding(db: Session, f: ValidationFinding) -> dict:
    today = _now().date().isoformat()
    return {
        "id": f.id,
        "validation_id": f.validation_id,
        "seq": f.seq,
        "severity": f.severity,
        "text": f.text,
        "due_date": f.due_date,
        "overdue": bool(f.due_date and f.status != "closed" and f.due_date < today),
        "owner": person(db, f.owner_user_id),
        "created_by": person(db, f.created_by),
        "created_at": f.created_at.isoformat() if f.created_at else None,
        "status": f.status,
        "response": f.response,
        "closed_by": person(db, f.closed_by),
        "closed_at": f.closed_at.isoformat() if f.closed_at else None,
    }


def serialise(db: Session, v: ModelValidation, viewer: Any = None, *, detail: bool = False) -> dict:
    findings = findings_of(db, v.id)
    unresolved = [f for f in findings if f.status in UNRESOLVED]
    can_validate = False
    if viewer is not None and v.state == OPEN_STATE:
        can_validate = is_validator(db, viewer, v.workspace_id) and viewer.id not in set(
            v.builder_ids or []
        ) and viewer.id != v.requested_by
    out = {
        "id": v.id,
        "workspace_id": v.workspace_id,
        "pipeline_id": v.pipeline_id,
        "registered_model_version_id": v.registered_model_version_id,
        "model_label": v.model_label,
        "state": v.state,
        "requested_by": person(db, v.requested_by),
        "request_note": v.request_note,
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "decided_by": person(db, v.decided_by),
        "decided_at": v.decided_at.isoformat() if v.decided_at else None,
        "rationale": v.rationale,
        "conditions": v.conditions,
        "builders": [p for p in (person(db, b) for b in v.builder_ids or []) if p],
        "counts": {
            "findings": len(findings),
            "open": len(unresolved),
            "open_high": sum(1 for f in unresolved if f.severity == "high"),
        },
        "can_validate": can_validate,
        "is_builder": bool(viewer is not None and viewer.id in set(v.builder_ids or [])),
    }
    if detail:
        out["findings"] = [serialise_finding(db, f) for f in findings]
        evs = db.scalars(
            select(ValidationEvent)
            .where(ValidationEvent.validation_id == v.id)
            .order_by(ValidationEvent.created_at)
        )
        out["events"] = [
            {
                "id": e.id,
                "kind": e.kind,
                "actor": person(db, e.actor_id),
                "at": e.created_at.isoformat() if e.created_at else None,
                "payload": e.payload,
                "hash": e.hash,
            }
            for e in evs
        ]
        out["chain_ok"] = chain_ok(db, v.workspace_id)
    return out


def serialise_override(db: Session, e: ValidationEvent) -> dict:
    p = e.payload or {}
    return {
        "id": e.id,
        "action": p.get("action"),
        "reason": p.get("reason"),
        "slug": p.get("slug"),
        "model": p.get("model"),
        "pipeline_id": e.pipeline_id,
        "deployment_id": e.deployment_id,
        "by": person(db, e.actor_id),
        "at": e.created_at.isoformat() if e.created_at else None,
    }


def override_of_deployment(db: Session, d: Deployment) -> dict | None:
    """The emergency override still flagging this deployment (``None`` once a validation approved the served model)."""
    if not d.pipeline_id:
        return None
    evs = db.scalars(
        select(ValidationEvent)
        .where(
            ValidationEvent.workspace_id == d.workspace_id,
            ValidationEvent.kind == "override",
            ValidationEvent.pipeline_id == d.pipeline_id,
        )
        .order_by(ValidationEvent.created_at.desc())
    ).all()
    for e in evs:
        if e.deployment_id == d.id or (
            e.deployment_id is None and (e.payload or {}).get("slug") == d.endpoint_slug
        ):
            approved = next(
                (
                    r
                    for r in _validations_of(db, d.workspace_id, d.pipeline_id, d.registered_model_version_id)
                    if r.state in APPROVED_STATES and r.decided_at and e.created_at
                    and _aware(r.decided_at) > _aware(e.created_at)
                ),
                None,
            )
            return None if approved is not None else serialise_override(db, e)
    return None


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def deployment_summary(db: Session, d: Deployment, viewer: Any = None) -> dict:
    """Status of the model a deployment serves, for the Validation panel, the card and the MCP tool."""
    active = is_active(db, d.workspace_id, d.pipeline_id)
    rows = _validations_of(db, d.workspace_id, d.pipeline_id, d.registered_model_version_id)
    latest = rows[0] if rows else None
    approved = next((r for r in rows if r.state in APPROVED_STATES), None)
    state = "not_required"
    shown = approved or latest
    if shown is not None:
        state = shown.state
    elif active:
        state = "none"
    override = override_of_deployment(db, d)
    cfg = read_settings(db.get(Workspace, d.workspace_id))
    return {
        "required": active,
        "status": state,
        "validation": serialise(db, shown, viewer, detail=True) if shown is not None else None,
        "open_validation_id": next((r.id for r in rows if r.state == OPEN_STATE), None),
        "override": override,
        "is_validator": bool(viewer is not None and is_validator(db, viewer, d.workspace_id)),
        "validators": [p for p in (person(db, i) for i in sorted(validator_ids(db, d.workspace_id))) if p],
        "project_scoped": bool(cfg["project_ids"]),
    }
