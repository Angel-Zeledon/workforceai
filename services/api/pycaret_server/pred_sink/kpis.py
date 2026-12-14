"""Live deployment KPIs for dashboard panels and scheduled reports (registered on import)."""

from __future__ import annotations

from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.api.workspaces import _require_access
from pycaret_server.dashboards import query_seam
from pycaret_server.db import Deployment
from pycaret_server.errors import ApiError
from pycaret_server.pred_sink import health


def deployment_for(db: Session, user: Any, workspace_id: str, deployment_id: Any) -> Deployment:
    d = db.get(Deployment, deployment_id) if isinstance(deployment_id, str) else None
    if d is None or d.workspace_id != workspace_id or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    _require_access(user, db, workspace_id)
    return d


def table_of(db: Session, d: Deployment, measure: str, days: int, *, series: bool) -> dict[str, Any]:
    k = health.kpi(db, d, measure, days)
    kind = "text" if measure == "drift_status" else "numeric"
    if not series:
        return {"columns": [measure], "kinds": {measure: kind}, "rows": [[k["value"]]]}
    return {
        "columns": ["date", measure],
        "kinds": {"date": "text", measure: kind},
        "rows": [[r["date"], r["value"]] for r in k["series"]],
    }


class _Runner:
    def run(self, db: Any, user: Any, workspace_id: str, source: dict[str, Any], *, series: bool) -> dict[str, Any]:
        d = deployment_for(db, user, workspace_id, source["deployment_id"])
        return table_of(db, d, source["measure"], int(source["days"]), series=series)


query_seam.register_kpi_runner(_Runner())
