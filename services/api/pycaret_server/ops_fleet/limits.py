"""Evaluation caps of ops-fleet (batch actions per day, targets per batch, runbooks, workflows, policies)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.ops_fleet.models import FleetAction, FleetRunbook, RuntimeAutoscale


def cap(db: Session, workspace_id: str, name: str) -> int | None:
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, name, None) if limits is not None else None


def _count(db: Session, model: type, workspace_id: str, *extra) -> int:  # noqa: ANN002
    return int(
        db.scalar(
            select(func.count())
            .select_from(model)
            .where(model.workspace_id == workspace_id, *extra)
        )
        or 0
    )


def workflow_count(db: Session, workspace_id: str) -> int:
    """Pipeline triggers that react to a monitor alert or an SLO breach (``pipedag_triggers``)."""
    from pycaret_server.pipedag.models import PipedagTrigger

    return _count(
        db, PipedagTrigger, workspace_id, PipedagTrigger.kind.in_(("monitor_alert", "slo_breach"))
    )


def actions_today(db: Session, workspace_id: str) -> int:
    now = datetime.now(UTC)
    start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return _count(db, FleetAction, workspace_id, FleetAction.created_at >= start)


def usage_counts(db: Session, workspace_id: str) -> dict[str, int]:
    return {
        "fleet_actions_today": actions_today(db, workspace_id),
        "runbooks": _count(db, FleetRunbook, workspace_id),
        "breach_workflows": workflow_count(db, workspace_id),
        "autoscale_policies": _count(
            db, RuntimeAutoscale, workspace_id, RuntimeAutoscale.enabled.is_(True)
        ),
    }


def check_action_quota(db: Session, workspace_id: str, targets: int) -> None:
    per_batch = cap(db, workspace_id, "max_fleet_action_targets")
    if per_batch is not None and targets > per_batch:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "fleet_action_targets_limit",
            f"One batch may hold {per_batch} targets in this evaluation; you picked {targets}.",
            used=targets,
            limit=per_batch,
        )
    per_day = cap(db, workspace_id, "max_fleet_actions_per_day")
    if per_day is not None:
        used = actions_today(db, workspace_id)
        if used >= per_day:
            raise ApiError(
                status.HTTP_402_PAYMENT_REQUIRED,
                "fleet_actions_per_day_reached",
                f"This workspace started {used} of the {per_day} batch actions the evaluation allows per day.",
                used=used,
                limit=per_day,
            )


def check_runbook_quota(db: Session, workspace_id: str) -> None:
    limit = cap(db, workspace_id, "max_runbooks")
    used = _count(db, FleetRunbook, workspace_id)
    if limit is not None and used >= limit:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "runbook_limit_reached",
            f"This workspace has {used} of the {limit} runbooks the evaluation allows.",
            used=used,
            limit=limit,
        )


def check_workflow_quota(db: Session, workspace_id: str) -> None:
    limit = cap(db, workspace_id, "max_breach_workflows")
    used = workflow_count(db, workspace_id)
    if limit is not None and used >= limit:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "breach_workflow_limit_reached",
            f"This workspace has {used} of the {limit} breach workflows the evaluation allows.",
            used=used,
            limit=limit,
        )


def check_policy_quota(db: Session, workspace_id: str, runtime_id: str) -> None:
    limit = cap(db, workspace_id, "max_autoscale_policies")
    if limit is None:
        return
    used = _count(
        db,
        RuntimeAutoscale,
        workspace_id,
        RuntimeAutoscale.enabled.is_(True),
        RuntimeAutoscale.runtime_id != runtime_id,
    )
    if used >= limit:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "autoscale_policy_limit_reached",
            f"This workspace has {used} of the {limit} autoscaled runtimes the evaluation allows.",
            used=used,
            limit=limit,
        )
