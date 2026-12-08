"""Plan gate, colour rules and "which client does this belong to" lookups.

A client is a light label on a project (``projects.client_id``), not a
tenancy level: nothing here changes who may read or write a project.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.db import (
    AgencyProfile,
    Client,
    Deployment,
    Experiment,
    Pipeline,
    PipelineProjectLink,
    Project,
    Run,
)
from pycaret_server.errors import ApiError

COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_ACCENT = "#1d4ed8"


def agency_allowed(db: Session, workspace_id: str) -> bool:
    """Agency mode is on for self-hosted installs and for plans whose limits say so."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    return limits is None or bool(limits.agency)


def require_agency(db: Session, workspace_id: str) -> None:
    """402 unless the workspace's plan includes agency mode (Team)."""
    if not agency_allowed(db, workspace_id):
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "agency_requires_team",
            "Agency mode (clients, white-label reports and client links) is part of the "
            "Team plan, which this server no longer sells. Ask sales@mlflow.es for a license.",
        )


def clean_color(value: str | None) -> str | None:
    """A ``#rrggbb`` colour in lower case, ``None`` for blank; anything else is a 422."""
    if value is None or not value.strip():
        return None
    v = value.strip()
    if not COLOR_RE.match(v):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "client_color_invalid",
            "the brand colour must look like #1d4ed8",
        )
    return v.lower()


def get_client(db: Session, workspace_id: str, client_id: str) -> Client:
    c = db.get(Client, client_id)
    if c is None or c.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "client_not_found", "client not found")
    return c


def profile_of(db: Session, workspace_id: str) -> AgencyProfile | None:
    return db.scalar(select(AgencyProfile).where(AgencyProfile.workspace_id == workspace_id))


# ----------------------------------------------------- project of a thing


def project_of_run(db: Session, run_id: str | None) -> Project | None:
    if not run_id:
        return None
    pid = db.scalar(
        select(Experiment.project_id).join(Run, Run.experiment_id == Experiment.id).where(
            Run.id == run_id
        )
    )
    return db.get(Project, pid) if pid else None


def project_id_of_deployment(db: Session, dep: Deployment) -> str | None:
    """The project a deployment's model was trained in (run, else the pipeline's origin run, else a link)."""
    p = project_of_run(db, dep.run_id)
    if p is None and dep.pipeline_id:
        origin = db.scalar(select(Pipeline.origin_run_id).where(Pipeline.id == dep.pipeline_id))
        p = project_of_run(db, origin)
    if p is not None:
        return p.id
    if dep.pipeline_id:
        return db.scalar(
            select(PipelineProjectLink.project_id)
            .where(PipelineProjectLink.pipeline_id == dep.pipeline_id)
            .order_by(PipelineProjectLink.project_id)
            .limit(1)
        )
    return None


def deployment_projects(db: Session, workspace_id: str) -> dict[str, str]:
    """``{deployment id: project id}`` for the workspace's deployments that trace to a project."""
    run_project = dict(
        db.execute(
            select(Run.id, Experiment.project_id)
            .join(Experiment, Experiment.id == Run.experiment_id)
            .join(Project, Project.id == Experiment.project_id)
            .where(Project.workspace_id == workspace_id)
        ).all()
    )
    origin = dict(
        db.execute(
            select(Pipeline.id, Pipeline.origin_run_id).where(Pipeline.workspace_id == workspace_id)
        ).all()
    )
    link = {}
    for pid, proj in db.execute(
        select(PipelineProjectLink.pipeline_id, PipelineProjectLink.project_id)
        .join(Pipeline, Pipeline.id == PipelineProjectLink.pipeline_id)
        .where(Pipeline.workspace_id == workspace_id)
        .order_by(PipelineProjectLink.project_id.desc())
    ).all():
        link[pid] = proj  # the smallest project id wins (ordered descending, last write)
    out: dict[str, str] = {}
    for dep_id, run_id, pipeline_id in db.execute(
        select(Deployment.id, Deployment.run_id, Deployment.pipeline_id).where(
            Deployment.workspace_id == workspace_id
        )
    ).all():
        proj = run_project.get(run_id) or run_project.get(origin.get(pipeline_id)) or link.get(
            pipeline_id
        )
        if proj:
            out[dep_id] = proj
    return out


# ----------------------------------------------------------------- brand


@dataclass(frozen=True)
class Brand:
    """What a public page or a PDF shows for a client's project (white label)."""

    client_id: str
    client_name: str
    color: str | None
    logo_version: str | None
    agency_name: str | None
    agency_logo_version: str | None
    prepared_by: bool

    @property
    def accent(self) -> str:
        return self.color or DEFAULT_ACCENT

    def public(self) -> dict[str, Any]:
        return {
            "client_name": self.client_name,
            "color": self.color,
            "has_logo": self.logo_version is not None,
            "logo_version": self.logo_version,
            "prepared_by": self.agency_name if self.prepared_by else None,
            "has_agency_logo": self.prepared_by and self.agency_logo_version is not None,
            "agency_logo_version": self.agency_logo_version if self.prepared_by else None,
        }


def brand_for_client(db: Session, client: Client) -> Brand | None:
    """The brand of ``client`` (``None`` when the plan does not include agency mode)."""
    if not agency_allowed(db, client.workspace_id):
        return None
    prof = profile_of(db, client.workspace_id)
    show = bool(prof and prof.show_prepared_by and prof.name)
    return Brand(
        client_id=client.id,
        client_name=client.name,
        color=client.brand_color,
        logo_version=client.logo_etag,
        agency_name=prof.name if prof else None,
        agency_logo_version=prof.logo_etag if prof else None,
        prepared_by=show,
    )


def brand_for_project(db: Session, project: Project | None) -> Brand | None:
    if project is None or not project.client_id:
        return None
    client = db.get(Client, project.client_id)
    if client is None or client.workspace_id != project.workspace_id:
        return None
    return brand_for_client(db, client)
