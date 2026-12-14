"""Evaluation caps of the transform layer (models, runs per day, backfill partitions)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.transforms.models import TransformModel, TransformModelRun, TransformRun


def _limits(db: Session, workspace_id: str):  # noqa: ANN202
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return limits


def cap(db: Session, workspace_id: str, name: str) -> int | None:
    lim = _limits(db, workspace_id)
    return getattr(lim, name, None) if lim is not None else None


def model_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(TransformModel).where(TransformModel.workspace_id == workspace_id))
        or 0
    )


def runs_today(db: Session, workspace_id: str) -> int:
    """Model executions (one per model per run) started since 00:00 UTC."""
    now = datetime.now(UTC)
    start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return int(
        db.scalar(
            select(func.count())
            .select_from(TransformModelRun)
            .join(TransformRun, TransformRun.id == TransformModelRun.run_id)
            .where(TransformRun.workspace_id == workspace_id, TransformModelRun.created_at >= start)
        )
        or 0
    )


def check_model_quota(db: Session, workspace_id: str) -> None:
    from pycaret_server.config import get_settings

    used = model_count(db, workspace_id)
    server = get_settings().transform_max_models
    limit = cap(db, workspace_id, "max_transform_models")
    limit = server if limit is None else min(limit, server)
    if used >= limit:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "transform_model_limit_reached",
            f"This workspace already has {used} of the {limit} SQL models the evaluation allows.",
            used=used,
            limit=limit,
        )


def check_run_quota(db: Session, workspace_id: str, models: int) -> None:
    limit = cap(db, workspace_id, "max_transform_runs_per_day")
    if limit is None:
        return
    used = runs_today(db, workspace_id)
    if used + models > limit:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "transform_runs_per_day_reached",
            f"This workspace ran {used} of the {limit} model runs the evaluation allows per day.",
            used=used,
            limit=limit,
        )


def backfill_partition_cap(db: Session, workspace_id: str) -> int:
    from pycaret_server.config import get_settings

    server = get_settings().transform_backfill_max_partitions
    limit = cap(db, workspace_id, "max_backfill_partitions")
    return server if limit is None else min(limit, server)


def usage(db: Session, workspace_id: str) -> dict[str, int | None]:
    return {
        "models": model_count(db, workspace_id),
        "models_max": cap(db, workspace_id, "max_transform_models"),
        "runs_today": runs_today(db, workspace_id),
        "runs_per_day_max": cap(db, workspace_id, "max_transform_runs_per_day"),
        "backfill_partitions_max": backfill_partition_cap(db, workspace_id),
    }
