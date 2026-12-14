"""Evaluation caps of access groups and resource grants (``PlanLimits``); absent on a licensed install."""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.errors import ApiError
from pycaret_server.perms.models import PermGroup, ResourceGrant


def group_count(db: Session, workspace_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(PermGroup).where(PermGroup.workspace_id == workspace_id)) or 0)


def grant_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(ResourceGrant).where(ResourceGrant.workspace_id == workspace_id))
        or 0
    )


def check_group_quota(db: Session, workspace_id: str) -> None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    cap = None if limits is None else limits.max_access_groups
    used = group_count(db, workspace_id)
    if cap is not None and used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "access_group_limit_reached",
            f"this workspace already has {used} of the {cap} access groups it may keep; delete one you no longer use",
            used=used,
            cap=cap,
        )


def check_grant_quota(db: Session, workspace_id: str) -> None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    cap = None if limits is None else limits.max_resource_grants
    used = grant_count(db, workspace_id)
    if cap is not None and used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "resource_grant_limit_reached",
            f"this workspace already has {used} of the {cap} access grants it may keep; remove one you no longer need",
            used=used,
            cap=cap,
        )
