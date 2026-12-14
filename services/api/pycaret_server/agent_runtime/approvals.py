"""Human approval of a tool call an agent asked for.

Approvers are the workspace's model approvers (``model_approvals.approver_ids``: admins plus
designated members who are not read-only). Nobody approves a call of a run they started
unless nobody else could. Deciding is idempotent: repeating the same decision is a no-op,
the opposite decision on a closed request is a coded 409. Approve and reject both put the run
back in the queue: an approved call runs, a rejected one is shown to the model with the reason.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.models import AgentRtApproval, AgentRtRun, AgentRtStep
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)


def can_decide(db: Session, user: Any, run: AgentRtRun) -> bool:
    from pycaret_server.model_approvals import approver_ids

    ids = approver_ids(db, run.workspace_id)
    if not (user.is_superuser or user.id in ids):
        return False
    if run.initiated_by == user.id:
        return not (ids - {user.id})  # only when nobody else could
    return True


def decide(
    db: Session, user: Any, ap: AgentRtApproval, *, approve: bool, reason: str | None
) -> tuple[AgentRtApproval, bool]:
    """Apply a decision. Returns ``(row, changed)``; ``changed`` means the run must be queued."""
    from pycaret_server.agent_runtime.executor import now

    wanted = "approved" if approve else "rejected"
    if ap.state == wanted:
        return ap, False
    if ap.state != "pending":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "agent_approval_closed",
            f"This request was already {ap.state}.",
            state=ap.state,
        )
    run = db.get(AgentRtRun, ap.run_id)
    if run is None or run.status != "waiting_approval":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "agent_approval_closed",
            f"This request was already {ap.state}.",
            state=ap.state,
        )
    if not can_decide(db, user, run):
        from pycaret_server.model_approvals import approver_ids

        is_approver = user.is_superuser or user.id in approver_ids(db, run.workspace_id)
        if is_approver and run.initiated_by == user.id:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "agent_self_approval",
                "Another approver must decide on a run you started.",
            )
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "agent_approval_forbidden",
            "Only workspace admins and designated approvers can decide on agent actions.",
        )
    step = db.get(AgentRtStep, ap.step_id)
    t = now()
    ap.state, ap.decided_by, ap.decided_at = wanted, user.id, t
    ap.decision_reason = (reason or "").strip()[:500] or None
    if step is not None:
        if approve:
            step.status = "approved"
        else:
            step.status, step.error_code, step.ended_at = "rejected", "agent_tool_rejected", t
            step.output = {"rejected_by_human": True, "reason": ap.decision_reason}
    run.status = "queued"
    db.add(
        _audit_row(run, user, "agent_approval." + wanted, {"approval_id": ap.id, "tool": ap.tool})
    )
    db.commit()
    return ap, True


def _audit_row(run: AgentRtRun, user: Any, action: str, payload: dict[str, Any]) -> Any:
    from pycaret_server.db import AuditLog

    return AuditLog(
        workspace_id=run.workspace_id,
        user_id=getattr(user, "id", None),
        action=action,
        method="EVENT",
        path=f"agent-runs/{run.id}"[:512],
        target_type="agent_run",
        target_id=run.id,
        status_code=200,
        payload=payload,
    )


def notify_pending(db: Session, run: AgentRtRun, step: AgentRtStep) -> None:
    """Fire the ``agent.approval_requested`` webhook event and inbox item (best effort)."""
    try:
        from pycaret_server import webhooks

        webhooks.fire_event_async(
            "agent.approval_requested",
            {
                "workspace_id": run.workspace_id,
                "run_id": run.id,
                "agent_id": run.agent_id,
                "tool": step.tool,
                "risk": step.risk,
            },  # fmt: skip
        )
    except Exception:  # noqa: BLE001
        _log.debug("agent approval webhook not sent", exc_info=True)
    # Inbox (inbox-activity): the approvers get an approval item; the inbox's approvals list
    # (activity.approvals) shows the pending call with its decide actions.
    try:
        from pycaret_server.activity import emit
        from pycaret_server.model_approvals import approver_ids

        notify = [u for u in approver_ids(db, run.workspace_id) if u != run.initiated_by]
        ws_id, agent_id, initiated_by, run_id = run.workspace_id, run.agent_id, run.initiated_by, run.id
        db.commit()  # end the read so emit's own write session never waits on this one (SQLite)
        emit(
            "agent.approval_requested",
            workspace_id=ws_id,
            entity_kind="agent",
            entity_id=agent_id,
            actor_id=initiated_by,
            summary=f"An agent wants to use {step.tool}"[:300],
            severity="warning" if step.risk in ("write", "destructive", "high") else "info",
            payload={"run_id": run_id, "tool": step.tool, "risk": step.risk},
            notify=notify,
            link=f"/workspaces/{ws_id}/agents/{agent_id}",
        )
    except Exception:  # noqa: BLE001
        _log.debug("agent approval inbox item not sent", exc_info=True)
