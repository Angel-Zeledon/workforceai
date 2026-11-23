"""Refuse to delete a workspace or project that still serves predictions."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db.models import Deployment, RegisteredModel


def active_deployment_count(
    db: Session, *, workspace_id: str | None = None, project_id: str | None = None
) -> int:
    """Number of ``active`` deployments in a workspace, or of a project's models."""
    q = select(func.count(Deployment.id)).where(Deployment.status == "active")
    if workspace_id is not None:
        q = q.where(Deployment.workspace_id == workspace_id)
    if project_id is not None:
        q = q.join(RegisteredModel, RegisteredModel.id == Deployment.registered_model_id).where(
            RegisteredModel.project_id == project_id
        )
    return int(db.scalar(q) or 0)
