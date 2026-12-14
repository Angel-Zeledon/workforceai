"""Per-client usage: what to bill for, measured, never charged.

Per project of a client, for one UTC month: runs, trials, compute seconds and
predictions of that month, plus the storage the project's models take now.
Projects without a client are listed under an empty client so the totals
cover the whole workspace.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.agency import core
from pycaret_server.db import Client, Experiment, PredictionLog, Project, Run, Trial
from pycaret_server.errors import ApiError

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
COLUMNS = (
    "client",
    "project",
    "runs",
    "trials",
    "compute_seconds",
    "predictions",
    "storage_bytes",
)


def parse_month(month: str | None) -> tuple[str, datetime, datetime]:
    """``(label, first instant, first instant of the next month)`` in UTC; default: this month."""
    if month is None:
        now = datetime.now(UTC)
        month = now.strftime("%Y-%m")
    if not MONTH_RE.match(month) or int(month[:4]) < 2000:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "usage_month_invalid",
            "the month must look like 2026-12",
        )
    y, m = int(month[:4]), int(month[5:])
    start = datetime(y, m, 1, tzinfo=UTC)
    end = datetime(y + (m == 12), 1 if m == 12 else m + 1, 1, tzinfo=UTC)
    return month, start, end


def summary(db: Session, workspace_id: str, month: str | None = None) -> dict[str, Any]:
    label, start, end = parse_month(month)
    projects = list(db.scalars(select(Project).where(Project.workspace_id == workspace_id)).all())
    clients = {c.id: c for c in db.scalars(select(Client).where(Client.workspace_id == workspace_id))}
    ids = [p.id for p in projects]
    per: dict[str, dict[str, int | float]] = {
        p.id: {"runs": 0, "trials": 0, "compute_seconds": 0.0, "predictions": 0, "storage_bytes": 0}
        for p in projects
    }
    if ids:
        for pid, n in db.execute(
            select(Experiment.project_id, func.count(Run.id))
            .join(Run, Run.experiment_id == Experiment.id)
            .where(Experiment.project_id.in_(ids), Run.created_at >= start, Run.created_at < end)
            .group_by(Experiment.project_id)
        ).all():
            per[pid]["runs"] = int(n)
        for pid, n, ms in db.execute(
            select(
                Experiment.project_id,
                func.count(Trial.id),
                func.coalesce(func.sum(Trial.duration_ms), 0.0),
            )
            .join(Run, Run.id == Trial.run_id)
            .join(Experiment, Experiment.id == Run.experiment_id)
            .where(
                Experiment.project_id.in_(ids),
                Trial.started_at.is_not(None),
                Trial.started_at >= start,
                Trial.started_at < end,
            )
            .group_by(Experiment.project_id)
        ).all():
            per[pid]["trials"] = int(n)
            per[pid]["compute_seconds"] = round(float(ms) / 1000.0, 1)
        for pid, size in db.execute(
            select(Experiment.project_id, func.coalesce(func.sum(Trial.size_bytes), 0))
            .join(Run, Run.id == Trial.run_id)
            .join(Experiment, Experiment.id == Run.experiment_id)
            .where(Experiment.project_id.in_(ids))
            .group_by(Experiment.project_id)
        ).all():
            per[pid]["storage_bytes"] = int(size)
        dep_project = core.deployment_projects(db, workspace_id)
        if dep_project:
            for dep_id, rows in db.execute(
                select(PredictionLog.deployment_id, func.coalesce(func.sum(PredictionLog.n_rows), 0))
                .where(
                    PredictionLog.workspace_id == workspace_id,
                    PredictionLog.status == "ok",
                    PredictionLog.created_at >= start,
                    PredictionLog.created_at < end,
                )
                .group_by(PredictionLog.deployment_id)
            ).all():
                pid = dep_project.get(dep_id)
                if pid in per:
                    per[pid]["predictions"] += int(rows)

    def blank() -> dict[str, Any]:
        return {"runs": 0, "trials": 0, "compute_seconds": 0.0, "predictions": 0, "storage_bytes": 0}

    groups: dict[str | None, dict[str, Any]] = {}
    for p in sorted(projects, key=lambda x: x.name.lower()):
        cid = p.client_id if p.client_id in clients else None
        g = groups.setdefault(
            cid,
            {
                "client_id": cid,
                "client": clients[cid].name if cid else "",
                "projects": [],
                "totals": blank(),
            },
        )
        row = {"project_id": p.id, "project": p.name, **per[p.id]}
        g["projects"].append(row)
        for k in g["totals"]:
            g["totals"][k] += per[p.id][k]
    for cid, c in clients.items():  # a client with no project still gets a (zero) block
        groups.setdefault(
            cid, {"client_id": cid, "client": c.name, "projects": [], "totals": blank()}
        )
    out = sorted(groups.values(), key=lambda g: (g["client_id"] is None, g["client"].lower()))
    for g in out:
        g["totals"]["compute_seconds"] = round(g["totals"]["compute_seconds"], 1)
    return {"month": label, "clients": out}


def _cell(value: Any) -> Any:
    """A text cell safe to open in a spreadsheet: no leading formula characters."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def to_csv(data: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["month", *COLUMNS])
    for g in data["clients"]:
        for p in g["projects"]:
            w.writerow(
                [data["month"], _cell(g["client"]), _cell(p["project"])]
                + [p[k] for k in COLUMNS[2:]]
            )
        if g["client_id"] is not None:
            t = g["totals"]
            w.writerow(
                [data["month"], _cell(g["client"]), "(total)"] + [t[k] for k in COLUMNS[2:]]
            )
    return out.getvalue()
