"""White-label inputs of the model report PDF for a client's project."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.agency import core
from pycaret_server.db import Client, Project
from pycaret_server.model_report.pdfdoc import _Logo


def white_label_for_project(db: Session, project: Project | None) -> dict[str, Any] | None:
    """What ``model_report.text.build`` needs to brand a report, or ``None`` (the product's look).

    ``None`` too when the project has no client or the workspace plan does not include agency mode.
    """
    brand = core.brand_for_project(db, project)
    if brand is None:
        return None
    blob = (
        db.scalar(select(Client.logo).where(Client.id == brand.client_id))
        if brand.logo_version
        else None
    )
    return {
        "client_name": brand.client_name,
        "color": brand.color,
        "logo": _Logo.from_png(blob) if blob else None,
        "agency_name": brand.agency_name if brand.prepared_by else None,
    }
