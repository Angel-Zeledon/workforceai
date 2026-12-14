"""One list of everything waiting for a decision, whatever kind of approval it is.

Each approval kind keeps its own table, rules and decision route; this module only *reads* them
into one shape and tells the caller which existing route decides each item, so no authorization is
duplicated here. A provider is a function ``(db, user, workspace_id) -> list[item]``; the built-in
ones cover what exists on this branch, and other packages add theirs with :func:`register_provider`
(agent tool approvals and deploy targets are picked up by a ``try`` import when present).

Item shape (stable, the web inbox renders it)::

    {id, kind, native_id, title, detail, state, severity, requested_by, requested_at,
     entity_kind, entity_id, link, can_decide, mine, actions: [{action, method, path, body, needs_reason}]}

``path`` is relative to the API root (``/model-approvals/{id}/approve``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    ApprovalWorkflow,
    Deployment,
    LLMConsultation,
    ModelApproval,
    ModelValidation,
    RegisteredModel,
    RegisteredModelVersion,
    User,
    Workspace,
    WorkspaceOwnershipTransfer,
)

_log = logging.getLogger(__name__)

Provider = Callable[[Session, Any, str], list[dict[str, Any]]]
_PROVIDERS: dict[str, Provider] = {}

#: Most items one provider returns (the inbox is a to-do list, not a history).
PER_KIND_LIMIT = 100
LLM_WINDOW_DAYS = 14


def register_provider(kind: str, fn: Provider) -> None:
    """Add (or replace) the provider of an approval kind. Other packages call this at import time."""
    _PROVIDERS[kind] = fn


#: The kinds of item the built-in providers produce (what ``?kind=`` filters on).
ITEM_KINDS = (
    "model_go_live",
    "deploy_canary",
    "pipeline_step",
    "model_validation",
    "registry_promotion",
    "ownership_transfer",
    "agent_tool_call",
    "llm_consultation",
    "fleet_action",
)


def kinds() -> list[str]:
    return list(ITEM_KINDS)


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def _person(db: Session, uid: str | None) -> dict[str, Any] | None:
    u = db.get(User, uid) if uid else None
    if u is None:
        return None
    return {"id": u.id, "name": u.display_name or u.email, "email": u.email}


def _item(
    kind: str,
    native_id: str,
    *,
    title: str,
    detail: str | None = None,
    state: str = "pending",
    severity: str = "info",
    requested_by: dict[str, Any] | None = None,
    requested_at: datetime | None = None,
    entity_kind: str | None = None,
    entity_id: str | None = None,
    link: str | None = None,
    can_decide: bool = False,
    mine: bool = False,
    actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": f"{kind}:{native_id}",
        "kind": kind,
        "native_id": native_id,
        "title": (title or "")[:200],
        "detail": (detail or None) and detail[:500],
        "state": state,
        "severity": severity,
        "requested_by": requested_by,
        "requested_at": _iso(requested_at),
        "entity_kind": entity_kind,
        "entity_id": entity_id,
        "link": link,
        "can_decide": can_decide,
        "mine": mine,
        "actions": actions or [],
    }


def _act(action: str, path: str, *, body: dict[str, Any] | None = None, needs_reason: bool = False) -> dict[str, Any]:
    return {"action": action, "method": "POST", "path": path, "body": body or {}, "needs_reason": needs_reason}


# ------------------------------------------------------------ model approvals


def _pipeline_waits(db: Session, workspace_id: str) -> dict[str, str]:
    """``approval id -> pipeline run id`` for approvals a pipeline ``approval`` step is waiting on."""
    try:
        from pycaret_server.pipedag.models import PipedagRun, PipedagStepRun
    except ImportError:
        return {}
    out: dict[str, str] = {}
    rows = db.execute(
        select(PipedagStepRun.run_id, PipedagStepRun.state)
        .join(PipedagRun, PipedagRun.id == PipedagStepRun.run_id)
        .where(
            PipedagRun.workspace_id == workspace_id,
            PipedagStepRun.type == "approval",
            PipedagStepRun.status.in_(("waiting", "running")),
        )
        .limit(500)
    ).all()
    for run_id, state in rows:
        aid = (state or {}).get("approval_id") if isinstance(state, dict) else None
        if aid:
            out[str(aid)] = run_id
    return out


def _model_approvals(db: Session, user: Any, workspace_id: str) -> list[dict[str, Any]]:
    from pycaret_server import model_approvals as svc

    rows = db.scalars(
        select(ModelApproval)
        .where(ModelApproval.workspace_id == workspace_id, ModelApproval.state == "pending")
        .order_by(ModelApproval.created_at.desc())
        .limit(PER_KIND_LIMIT)
    ).all()
    if not rows:
        return []
    waits = _pipeline_waits(db, workspace_id)
    others = svc.approver_ids(db, workspace_id) - {user.id}
    out = []
    for a in rows:
        dep = db.get(Deployment, a.deployment_id)
        slug = dep.endpoint_slug if dep else None
        can = bool(svc.can_decide(db, user, workspace_id) and (user.id != a.requested_by or not others))
        if a.id in waits:
            kind, what = "pipeline_step", "A pipeline waits for your approval"
        elif a.kind == svc.PROMOTE_CHALLENGER:
            kind, what = "deploy_canary", "Promote the challenger to live traffic"
        else:
            kind, what = "model_go_live", "Put a model in front of traffic"
        out.append(
            _item(
                kind,
                a.id,
                title=f"{what}: {a.model_label or slug or ''}".strip(": "),
                detail=a.request_note,
                requested_by=_person(db, a.requested_by),
                requested_at=a.created_at,
                entity_kind="deployment",
                entity_id=a.deployment_id,
                link=f"/deployments/{a.deployment_id}",
                can_decide=can,
                mine=a.requested_by == user.id,
                actions=[
                    _act("approve", f"/model-approvals/{a.id}/approve"),
                    _act("reject", f"/model-approvals/{a.id}/reject", needs_reason=True),
                ],
            )
        )
    return out


# ------------------------------------------------------------------ validation


def _validations(db: Session, user: Any, workspace_id: str) -> list[dict[str, Any]]:
    from pycaret_server import validation as svc

    rows = db.scalars(
        select(ModelValidation)
        .where(ModelValidation.workspace_id == workspace_id, ModelValidation.state == "open")
        .order_by(ModelValidation.created_at.desc())
        .limit(PER_KIND_LIMIT)
    ).all()
    out = []
    for v in rows:
        can = svc.is_validator(db, user, workspace_id) and user.id not in set(v.builder_ids or []) and user.id != v.requested_by
        out.append(
            _item(
                "model_validation",
                v.id,
                title=f"Independent validation: {v.model_label or ''}".strip(": "),
                detail=v.request_note,
                requested_by=_person(db, v.requested_by),
                requested_at=v.created_at,
                entity_kind="model_validation",
                entity_id=v.id,
                link=f"/workspaces/{workspace_id}/models?tab=approvals",
                can_decide=bool(can),
                mine=v.requested_by == user.id,
                actions=[
                    _act("approve", f"/validations/{v.id}/decision", body={"decision": "approve"}, needs_reason=True),
                    _act("reject", f"/validations/{v.id}/decision", body={"decision": "reject"}, needs_reason=True),
                ],
            )
        )
    return out


# ------------------------------------------------------------- registry promotion


def _registry(db: Session, user: Any, workspace_id: str) -> list[dict[str, Any]]:
    from pycaret_server.api.governance import PROMOTE_ACTIONS
    from pycaret_server.api.project_access import is_workspace_admin

    rows = db.scalars(
        select(ApprovalWorkflow)
        .where(ApprovalWorkflow.workspace_id == workspace_id, ApprovalWorkflow.status == "pending")
        .order_by(ApprovalWorkflow.created_at.desc())
        .limit(PER_KIND_LIMIT)
    ).all()
    admin = is_workspace_admin(db, user, workspace_id)
    out = []
    for w in rows:
        label = w.target_kind.replace("_", " ")
        entity_kind = entity_id = link = None
        if w.target_kind == "registered_model_version" and w.target_id:
            ver = db.get(RegisteredModelVersion, w.target_id)
            model = db.get(RegisteredModel, ver.registered_model_id) if ver else None
            if model is not None:
                label = f"{model.name} v{ver.version}"
                entity_kind, entity_id = "registered_model", model.id
                link = f"/workspaces/{workspace_id}/models/{model.id}"
        signed = {(s or {}).get("user_id") for s in (w.approvals or [])}
        promotion = (w.target_kind, w.action) in PROMOTE_ACTIONS
        can = (admin or user.is_superuser or not promotion) and user.id != w.requested_by and user.id not in signed
        out.append(
            _item(
                "registry_promotion",
                w.id,
                title=f"{w.action.replace('_', ' ').capitalize()}: {label}",
                detail=f"{len(signed)} of {w.required_approvals} signatures",
                requested_by=_person(db, w.requested_by),
                requested_at=w.created_at,
                entity_kind=entity_kind,
                entity_id=entity_id,
                link=link,
                can_decide=bool(can),
                mine=w.requested_by == user.id,
                actions=[
                    _act("approve", f"/approvals/{w.id}/approve"),
                    _act("reject", f"/approvals/{w.id}/reject", needs_reason=True),
                ],
            )
        )
    return out


# ------------------------------------------------------------ ownership transfer


def _transfers(db: Session, user: Any, workspace_id: str) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    rows = db.scalars(
        select(WorkspaceOwnershipTransfer)
        .where(
            WorkspaceOwnershipTransfer.workspace_id == workspace_id,
            WorkspaceOwnershipTransfer.status == "pending",
        )
        .limit(PER_KIND_LIMIT)
    ).all()
    out = []
    for t in rows:
        exp = t.expires_at if t.expires_at.tzinfo else t.expires_at.replace(tzinfo=UTC)
        if exp <= now:
            continue
        recipient = t.to_user_id == user.id or (
            bool(getattr(user, "email_verified_at", None)) and user.email.strip().lower() == t.to_email
        )
        mine = t.from_user_id == user.id
        if not (recipient or mine):
            continue  # a transfer is only for its two people
        ws = db.get(Workspace, workspace_id)
        out.append(
            _item(
                "ownership_transfer",
                t.id,
                title=f"Take ownership of {ws.name if ws else 'the workspace'}",
                detail=f"Offered to {t.to_email}",
                requested_by=_person(db, t.from_user_id),
                requested_at=t.created_at,
                entity_kind="workspace",
                entity_id=workspace_id,
                link=f"/workspace-transfers/{t.id}",
                can_decide=recipient,
                mine=mine,
                actions=[
                    _act("approve", f"/workspace-transfers/{t.id}/accept"),
                    _act("reject", f"/workspace-transfers/{t.id}/decline"),
                ],
            )
        )
    return out


# ------------------------------------------------------------- LLM consultations


def _consultations(db: Session, user: Any, workspace_id: str) -> list[dict[str, Any]]:
    """Suggestions of the assistant that wait for the person who asked: LLM output is advisory."""
    from datetime import timedelta

    since = datetime.now(UTC) - timedelta(days=LLM_WINDOW_DAYS)
    rows = db.scalars(
        select(LLMConsultation)
        .where(
            LLMConsultation.workspace_id == workspace_id,
            LLMConsultation.created_by == user.id,
            LLMConsultation.type.in_(("pipeline_recommendation", "copilot_proposal")),
            LLMConsultation.error.is_(None),
            LLMConsultation.created_at >= since,
        )
        .order_by(LLMConsultation.created_at.desc())
        .limit(PER_KIND_LIMIT)
    ).all()
    out = []
    for c in rows:
        body = c.response_json or {}
        if body.get("decision"):
            continue
        out.append(
            _item(
                "llm_consultation",
                c.id,
                title=("Pipeline suggestion" if c.type == "pipeline_recommendation" else "Assistant proposal")
                + " waiting for your decision",
                detail=str(body.get("reasoning_summary") or "")[:300] or None,
                requested_by=_person(db, c.created_by),
                requested_at=c.created_at,
                entity_kind="project" if c.project_id else None,
                entity_id=c.project_id,
                link=f"/workspaces/{workspace_id}/projects/{c.project_id}" if c.project_id else None,
                can_decide=True,
                mine=True,
                actions=[
                    _act("approve", f"/llm/consultations/{c.id}/decision", body={"decision": "accepted"}),
                    _act("reject", f"/llm/consultations/{c.id}/decision", body={"decision": "rejected"}),
                ],
            )
        )
    return out


# ------------------------------------------------------------------- seams


def _agent_tool_calls(db: Session, user: Any, workspace_id: str) -> list[dict[str, Any]]:
    """Tool calls an agent wants to make (``agent_runtime``, merged with agentcore / agents-ship)."""
    try:
        from pycaret_server.agent_runtime import approvals as rt_approvals
        from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtApproval, AgentRtRun
    except ImportError:
        return []
    rows = db.scalars(
        select(AgentRtApproval)
        .where(AgentRtApproval.workspace_id == workspace_id, AgentRtApproval.state == "pending")
        .order_by(AgentRtApproval.created_at.desc())
        .limit(PER_KIND_LIMIT)
    ).all()
    out = []
    for ap in rows:
        run = db.get(AgentRtRun, ap.run_id)
        agent = db.get(AgentRtAgent, run.agent_id) if run is not None else None
        can = bool(run is not None and rt_approvals.can_decide(db, user, run))
        out.append(
            _item(
                "agent_tool_call",
                ap.id,
                title=f"{agent.name if agent else 'Agent'} wants to use {ap.tool}",
                detail=ap.summary,
                severity="warning" if ap.risk in ("write", "destructive", "high") else "info",
                requested_by=_person(db, ap.requested_by),
                requested_at=ap.created_at,
                entity_kind="agent",
                entity_id=run.agent_id if run is not None else None,
                link=f"/workspaces/{workspace_id}/agents",
                can_decide=can,
                mine=bool(run is not None and run.initiated_by == user.id),
                actions=[
                    _act("approve", f"/workspaces/{workspace_id}/agent-approvals/{ap.id}/decision", body={"approve": True}),
                    _act(
                        "reject",
                        f"/workspaces/{workspace_id}/agent-approvals/{ap.id}/decision",
                        body={"approve": False},
                        needs_reason=True,
                    ),
                ],
            )
        )
    return out


def _external_providers(db: Session, user: Any, workspace_id: str) -> list[dict[str, Any]]:
    """Packages that merge later expose ``inbox_approvals(db, user, workspace_id)`` in these modules."""
    import importlib

    out: list[dict[str, Any]] = []
    for name in (
        "pycaret_server.deploytargets.approvals",
        "pycaret_server.agent_runtime.inbox",
        "pycaret_server.ops_fleet.approvals",
    ):
        try:
            mod = importlib.import_module(name)
        except ImportError:
            continue
        fn = getattr(mod, "inbox_approvals", None)
        if callable(fn):
            out.extend(fn(db, user, workspace_id) or [])
    return out


register_provider("model_approval", _model_approvals)
register_provider("model_validation", _validations)
register_provider("registry_promotion", _registry)
register_provider("ownership_transfer", _transfers)
register_provider("llm_consultation", _consultations)
register_provider("agent_tool_call", _agent_tool_calls)
register_provider("external", _external_providers)


def collect(db: Session, user: Any, workspace_id: str, *, kinds_filter: set[str] | None = None) -> dict[str, Any]:
    """Every pending item the caller can see in the workspace, newest first, with per-kind counts.

    A provider that fails is skipped and listed under ``errors``: one broken kind never empties
    the inbox.
    """
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    for name, fn in list(_PROVIDERS.items()):
        try:
            items.extend(fn(db, user, workspace_id))
        except Exception:  # noqa: BLE001
            _log.exception("approvals provider %s failed", name)
            db.rollback()
            errors.append(name)
    if kinds_filter:
        items = [i for i in items if i["kind"] in kinds_filter]
    items.sort(key=lambda i: i["requested_at"] or "", reverse=True)
    counts: dict[str, int] = {}
    for i in items:
        counts[i["kind"]] = counts.get(i["kind"], 0) + 1
    return {
        "items": items,
        "counts": counts,
        "to_decide": sum(1 for i in items if i["can_decide"]),
        "errors": errors,
    }
