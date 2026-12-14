"""Evaluation caps of the governance features (coded 402, same wording as the other caps)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.errors import ApiError
from pycaret_server.govern2.models import AuditSink, CatalogConnection, ModelTransfer


def _cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)
    return None if limits is None else getattr(limits, attr)


def check_audit_sinks(db: Session, workspace_id: str) -> None:
    cap = _cap(db, workspace_id, "max_audit_sinks")
    if cap is None:
        return
    used = int(
        db.scalar(select(func.count()).select_from(AuditSink).where(AuditSink.workspace_id == workspace_id)) or 0
    )
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "audit_sinks_limit_reached",
            f"This workspace already has {used} audit streams; the evaluation allows {cap}. "
            "Delete one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )


def check_catalog_connections(db: Session, workspace_id: str) -> None:
    cap = _cap(db, workspace_id, "max_catalog_connections")
    if cap is None:
        return
    used = int(
        db.scalar(
            select(func.count()).select_from(CatalogConnection).where(CatalogConnection.workspace_id == workspace_id)
        )
        or 0
    )
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "catalog_connections_limit_reached",
            f"This workspace already has {used} catalog connections; the evaluation allows {cap}. "
            "Delete one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )


def transfers_today(db: Session, workspace_id: str) -> int:
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(
        db.scalar(
            select(func.count())
            .select_from(ModelTransfer)
            .where(
                ModelTransfer.workspace_id == workspace_id,
                ModelTransfer.direction == "import",
                ModelTransfer.created_at >= start,
            )
        )
        or 0
    )


def check_transfers(db: Session, workspace_id: str) -> None:
    cap = _cap(db, workspace_id, "max_model_transfers_per_day")
    if cap is None:
        return
    used = transfers_today(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "model_transfers_limit_reached",
            f"{used} model versions came into this workspace today; the evaluation allows {cap} per day. "
            "Try again tomorrow, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )
