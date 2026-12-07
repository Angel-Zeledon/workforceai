"""Plan caps and abuse caps of actions (plan limits apply while hosted billing is on)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import ActionDelivery, ActionDestination, ActionRule
from pycaret_server.errors import ApiError


def _cap(db: Session, workspace_id: str, plan_attr: str, setting_cap: int | None):
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    plan_cap = getattr(limits, plan_attr, None) if limits else None
    caps = [(c, src) for c, src in ((plan_cap, True), (setting_cap, False)) if c is not None]
    if not caps:
        return None, False
    return min(caps, key=lambda x: x[0])


def check_rule_count(db: Session, workspace_id: str) -> None:
    cap, from_plan = _cap(
        db, workspace_id, "max_action_rules", get_settings().actions_max_rules_per_workspace
    )
    if cap is None:
        return
    n = db.scalar(
        select(func.count()).select_from(ActionRule).where(ActionRule.workspace_id == workspace_id)
    )
    if (n or 0) >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED if from_plan else status.HTTP_409_CONFLICT,
            "action_rule_limit",
            f"this workspace can have at most {cap} action rules",
            max=cap,
        )


def check_destination_count(db: Session, workspace_id: str) -> None:
    cap, from_plan = _cap(
        db,
        workspace_id,
        "max_action_destinations",
        get_settings().actions_max_destinations_per_workspace,
    )
    if cap is None:
        return
    n = db.scalar(
        select(func.count())
        .select_from(ActionDestination)
        .where(ActionDestination.workspace_id == workspace_id)
    )
    if (n or 0) >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED if from_plan else status.HTTP_409_CONFLICT,
            "action_destination_limit",
            f"this workspace can have at most {cap} destinations",
            max=cap,
        )


def _since(db: Session, since: datetime, *where, include_tests: bool = False) -> int:
    test_filter = () if include_tests else (ActionDelivery.is_test.is_(False),)
    return int(
        db.scalar(
            select(func.count())
            .select_from(ActionDelivery)
            .where(
                ActionDelivery.created_at >= since,
                *test_filter,
                ActionDelivery.status != "skipped",
                *where,
            )
        )
        or 0
    )


def hour_ago() -> datetime:
    return datetime.now(UTC) - timedelta(hours=1)


def workspace_hour_exhausted(db: Session, workspace_id: str, *, include_tests: bool = False) -> bool:
    cap = get_settings().actions_max_deliveries_per_hour
    return bool(cap) and (
        _since(db, hour_ago(), ActionDelivery.workspace_id == workspace_id, include_tests=include_tests) >= cap
    )


def rule_hour_exhausted(db: Session, rule_id: str, *, include_tests: bool = False) -> bool:
    cap = get_settings().actions_max_deliveries_per_hour_per_rule
    return bool(cap) and _since(db, hour_ago(), ActionDelivery.rule_id == rule_id, include_tests=include_tests) >= cap


def emails_exhausted(db: Session, workspace_id: str, *, include_tests: bool = False) -> bool:
    """Mail deliveries (each goes to all recipients of the destination) sent today."""
    cap = get_settings().actions_max_emails_per_day_per_workspace
    if not cap:
        return False
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    sent = _since(
        db,
        midnight,
        ActionDelivery.workspace_id == workspace_id,
        ActionDelivery.destination_kind == "email",
        ActionDelivery.status == "sent",
        include_tests=include_tests,
    )
    return sent >= cap
