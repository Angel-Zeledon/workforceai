"""Science tools: statistics, symbolic maths, solvers, units, DoE, molecules, signals, fitting.

  GET    /science/catalog                                   every tool with typed, bilingual parameters
  GET    /workspaces/{ws}/science/limits                    caps of this account
  GET    /workspaces/{ws}/science/datasets/{id}/columns     columns of a dataset (for ``table`` parameters)
  POST   /workspaces/{ws}/science/run                       run one tool (a bounded child process) and keep the result
  GET    /workspaces/{ws}/science/runs                      history (``tool`` / ``area`` filters)
  GET    /workspaces/{ws}/science/runs/{id}                 one run with parameters and result
  PATCH  /workspaces/{ws}/science/runs/{id}                 rename
  DELETE /workspaces/{ws}/science/runs/{id}                 delete
  POST   /workspaces/{ws}/science/runs/{id}/track           save as a tracking run (params, metrics, result files)
  POST|GET /workspaces/{ws}/science/sweeps ...              parameter sweeps (local or on compute agents)
  POST|GET|PATCH|DELETE /workspaces/{ws}/science/reports ...  reports, with Markdown / LaTeX / HTML export
  POST   /workspaces/{ws}/science/latex                     LaTeX subset to MathML for previews

The API process never computes: every run goes through ``science.runner`` (child process with
memory / CPU / time limits). Formulas are read by ``science.expr``, never evaluated.
"""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.audit import record_event
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.science import catalog, datasets, latex, reports, service, sweeps, tracking_save
from pycaret_server.science.errors import ToolError
from pycaret_server.science.models import ScienceReport, ScienceRun, ScienceSweep, ScienceSweepPoint
from pycaret_server.science.runner import run_tool

router = APIRouter(tags=["science"])
Db = Annotated[Session, Depends(get_db)]


class RunBody(BaseModel):
    tool: str = Field(min_length=3, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    name: str | None = Field(default=None, max_length=120)


class RenameBody(BaseModel):
    name: str = Field(min_length=0, max_length=120)


class TrackBody(BaseModel):
    project_id: str
    name: str | None = Field(default=None, max_length=120)


class SweepBody(BaseModel):
    name: str = Field(default="", max_length=120)
    tool: str = Field(min_length=3, max_length=64)
    base_params: dict[str, Any] = Field(default_factory=dict)
    axes: list[dict[str, Any]] = Field(default_factory=list, max_length=6)
    method: str = "grid"
    samples: int | None = Field(default=None, ge=2, le=100_000)
    seed: int = 0
    output_metric: str | None = Field(default=None, max_length=120)
    backend: str = "local"


class ReportBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    blocks: list[dict[str, Any]] = Field(default_factory=list)


class ReportPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    blocks: list[dict[str, Any]] | None = None


class LatexBody(BaseModel):
    latex: str = Field(max_length=8000)
    display: bool = False


# ------------------------------------------------------------------ helpers


def _rate(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(request, "science", user.id, s.rate_limit_science_user, s.rate_limit_science_window_seconds)


def _read(user: Any, db: Session, ws: str) -> None:
    _require_access(user, db, ws)


def _write(user: Any, db: Session, ws: str) -> None:
    require_workspace_writer(user, db, ws)


def _run(db: Session, ws: str, run_id: str) -> ScienceRun:
    r = db.get(ScienceRun, run_id)
    if r is None or r.workspace_id != ws:
        raise service.not_found("run")
    return r


def _sweep(db: Session, ws: str, sweep_id: str) -> ScienceSweep:
    s = db.get(ScienceSweep, sweep_id)
    if s is None or s.workspace_id != ws:
        raise service.not_found("sweep")
    return s


def _report(db: Session, ws: str, report_id: str) -> ScienceReport:
    r = db.get(ScienceReport, report_id)
    if r is None or r.workspace_id != ws:
        raise service.not_found("report")
    return r


def _is_admin(db: Session, user: Any, ws: str) -> bool:
    m = _require_access(user, db, ws)
    return m is None or m.role in ADMIN_ROLES


def _owner_or_admin(db: Session, user: Any, ws: str, owner_id: str | None) -> None:
    if owner_id == user.id or _is_admin(db, user, ws):
        return
    raise ApiError(status.HTTP_403_FORBIDDEN, "science_not_yours", "only its creator or a workspace admin can change this")


def _tool(tool_id: str) -> catalog.Tool:
    t = catalog.get(tool_id)
    if t is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "science_tool_not_found", "that tool does not exist",
            detail="That tool does not exist.", detail_es="Esa herramienta no existe.",
        )
    return t


# ------------------------------------------------------------------ catalog, limits, data


@router.get("/science/catalog")
def get_catalog(user: CurrentUser) -> dict[str, Any]:
    """Every tool with typed, bilingual parameters, examples and which optional libraries exist."""
    return service.catalog_view()


@router.get("/workspaces/{workspace_id}/science/limits")
def get_limits(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _read(user, db, workspace_id)
    return service.limits_view(db, workspace_id)


@router.get("/workspaces/{workspace_id}/science/datasets/{data_source_id}/columns")
def dataset_columns(workspace_id: str, data_source_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    return datasets.dataset_columns(db, user, workspace_id, data_source_id)


# ------------------------------------------------------------------ runs


@router.post("/workspaces/{workspace_id}/science/run")
def run_one(workspace_id: str, body: RunBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Run one tool in a bounded child process; the result is kept in the workspace history."""
    _write(user, db, workspace_id)
    _rate(request, user)
    tool = _tool(body.tool)
    params = datasets.resolve(db, user, workspace_id, tool.id, body.params)
    seconds = service.seconds_cap(db, workspace_id)
    db.rollback()  # no database connection is held while the child computes
    t0 = time.monotonic()
    try:
        result = run_tool(tool.id, params, seconds=seconds)
    except ToolError as exc:
        raise service.api_error(exc) from None
    ms = int((time.monotonic() - t0) * 1000)
    row = ScienceRun(
        workspace_id=workspace_id, tool=tool.id, area=tool.area, name=(body.name or "")[:120],
        params=body.params, result=result, metrics=result["metrics"], duration_ms=ms, created_by=user.id,
    )
    db.add(row)
    db.flush()
    service.prune_history(db, workspace_id)
    record_event(db, "science.run", request=request, user_id=user.id, workspace_id=workspace_id,
                 target_type="science_run", target_id=row.id, payload={"tool": tool.id, "ms": ms})
    db.commit()
    db.refresh(row)
    return service.run_view(db, row)


@router.get("/workspaces/{workspace_id}/science/runs")
def list_runs(
    workspace_id: str, user: CurrentUser, db: Db,
    tool: Annotated[str | None, Query(max_length=64)] = None,
    area: Annotated[str | None, Query(max_length=24)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    _read(user, db, workspace_id)
    q = select(ScienceRun).where(ScienceRun.workspace_id == workspace_id)
    if tool:
        q = q.where(ScienceRun.tool == tool)
    if area:
        q = q.where(ScienceRun.area == area)
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(q.order_by(ScienceRun.created_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [service.run_summary(db, r) for r in rows], "total": total}


@router.get("/workspaces/{workspace_id}/science/runs/{run_id}")
def get_run(workspace_id: str, run_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _read(user, db, workspace_id)
    return service.run_view(db, _run(db, workspace_id, run_id))


@router.patch("/workspaces/{workspace_id}/science/runs/{run_id}")
def rename_run(workspace_id: str, run_id: str, body: RenameBody, user: CurrentUser, db: Db) -> dict[str, Any]:
    _write(user, db, workspace_id)
    r = _run(db, workspace_id, run_id)
    r.name = body.name
    db.commit()
    return service.run_summary(db, r)


@router.delete("/workspaces/{workspace_id}/science/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run(workspace_id: str, run_id: str, user: CurrentUser, db: Db) -> Response:
    _write(user, db, workspace_id)
    r = _run(db, workspace_id, run_id)
    _owner_or_admin(db, user, workspace_id, r.created_by)
    db.delete(r)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/workspaces/{workspace_id}/science/runs/{run_id}/track")
def track_run(workspace_id: str, run_id: str, body: TrackBody, request: Request, user: CurrentUser, db: Db) -> dict[str, str]:
    """Keep this run as a tracking run of a project (params, metrics, tags, ``result.json``, ``result.tex``)."""
    _write(user, db, workspace_id)
    r = _run(db, workspace_id, run_id)
    out = tracking_save.save_run(db, user, r, body.project_id, body.name)
    record_event(db, "science.track", request=request, user_id=user.id, workspace_id=workspace_id,
                 target_type="science_run", target_id=r.id, payload={"tracking_run_id": out["tracking_run_id"]})
    db.commit()
    return out


# ------------------------------------------------------------------ sweeps


@router.post("/workspaces/{workspace_id}/science/sweeps", status_code=status.HTTP_201_CREATED)
def create_sweep(workspace_id: str, body: SweepBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Expand the axes into points (capped by the account) and start them (local children or compute agents)."""
    _write(user, db, workspace_id)
    _rate(request, user)
    tool = _tool(body.tool)
    base = datasets.resolve(db, user, workspace_id, tool.id, body.base_params)
    sw = sweeps.create(db, user, workspace_id, body.model_dump(), base)
    record_event(db, "science.sweep", request=request, user_id=user.id, workspace_id=workspace_id,
                 target_type="science_sweep", target_id=sw.id, payload={"tool": tool.id, "points": sw.total, "backend": sw.backend})
    db.commit()
    if sw.backend == "local":
        sweeps.start_local(sw.id, service.seconds_cap(db, workspace_id))
    return service.sweep_view(db, sw)


@router.get("/workspaces/{workspace_id}/science/sweeps")
def list_sweeps(
    workspace_id: str, user: CurrentUser, db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    _read(user, db, workspace_id)
    q = select(ScienceSweep).where(ScienceSweep.workspace_id == workspace_id)
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(q.order_by(ScienceSweep.created_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [service.sweep_view(db, s) for s in rows], "total": total}


@router.get("/workspaces/{workspace_id}/science/sweeps/{sweep_id}")
def get_sweep(workspace_id: str, sweep_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _read(user, db, workspace_id)
    s = _sweep(db, workspace_id, sweep_id)
    return {**service.sweep_view(db, s), "points": sweeps.points_view(db, s.id)}


@router.post("/workspaces/{workspace_id}/science/sweeps/{sweep_id}/cancel")
def cancel_sweep(workspace_id: str, sweep_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _write(user, db, workspace_id)
    s = _sweep(db, workspace_id, sweep_id)
    _owner_or_admin(db, user, workspace_id, s.created_by)
    sweeps.cancel(db, s)
    return service.sweep_view(db, s)


@router.delete("/workspaces/{workspace_id}/science/sweeps/{sweep_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sweep(workspace_id: str, sweep_id: str, user: CurrentUser, db: Db) -> Response:
    _write(user, db, workspace_id)
    s = _sweep(db, workspace_id, sweep_id)
    _owner_or_admin(db, user, workspace_id, s.created_by)
    if s.status in ("queued", "running"):
        sweeps.cancel(db, s)
    for p in db.scalars(select(ScienceSweepPoint).where(ScienceSweepPoint.sweep_id == s.id)).all():
        db.delete(p)
    db.delete(s)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/workspaces/{workspace_id}/science/sweeps/{sweep_id}/track")
def track_sweep(workspace_id: str, sweep_id: str, body: TrackBody, user: CurrentUser, db: Db) -> dict[str, str]:
    _write(user, db, workspace_id)
    s = _sweep(db, workspace_id, sweep_id)
    return tracking_save.save_sweep(db, user, s, sweeps.points_view(db, s.id), body.project_id)


# ------------------------------------------------------------------ reports


def _report_view(r: ScienceReport) -> dict[str, Any]:
    return {"id": r.id, "workspace_id": r.workspace_id, "name": r.name, "blocks": r.blocks,
            "created_at": r.created_at, "updated_at": r.updated_at}


@router.post("/workspaces/{workspace_id}/science/reports", status_code=status.HTTP_201_CREATED)
def create_report(workspace_id: str, body: ReportBody, user: CurrentUser, db: Db) -> dict[str, Any]:
    _write(user, db, workspace_id)
    cap = service.report_cap(db, workspace_id)
    if service.report_count(db, workspace_id) >= cap:
        raise service.cap_error("saved science reports", cap)
    r = ScienceReport(workspace_id=workspace_id, name=body.name, blocks=reports.clean_blocks(body.blocks), created_by=user.id)
    db.add(r)
    db.commit()
    db.refresh(r)
    return _report_view(r)


@router.get("/workspaces/{workspace_id}/science/reports")
def list_reports(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _read(user, db, workspace_id)
    rows = db.scalars(select(ScienceReport).where(ScienceReport.workspace_id == workspace_id).order_by(ScienceReport.updated_at.desc())).all()
    return {"items": [{"id": r.id, "name": r.name, "updated_at": r.updated_at, "blocks_count": len(r.blocks or [])} for r in rows],
            "total": len(rows)}


@router.get("/workspaces/{workspace_id}/science/reports/{report_id}")
def get_report(workspace_id: str, report_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _read(user, db, workspace_id)
    return _report_view(_report(db, workspace_id, report_id))


@router.patch("/workspaces/{workspace_id}/science/reports/{report_id}")
def patch_report(workspace_id: str, report_id: str, body: ReportPatch, user: CurrentUser, db: Db) -> dict[str, Any]:
    _write(user, db, workspace_id)
    r = _report(db, workspace_id, report_id)
    if body.name is not None:
        r.name = body.name
    if body.blocks is not None:
        r.blocks = reports.clean_blocks(body.blocks)
    db.commit()
    db.refresh(r)
    return _report_view(r)


@router.delete("/workspaces/{workspace_id}/science/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(workspace_id: str, report_id: str, user: CurrentUser, db: Db) -> Response:
    _write(user, db, workspace_id)
    r = _report(db, workspace_id, report_id)
    _owner_or_admin(db, user, workspace_id, r.created_by)
    db.delete(r)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


_MEDIA = {"md": "text/markdown; charset=utf-8", "tex": "application/x-tex; charset=utf-8", "html": "text/html; charset=utf-8"}


@router.get("/workspaces/{workspace_id}/science/reports/{report_id}/export")
def export_report(
    workspace_id: str, report_id: str, user: CurrentUser, db: Db,
    format: Annotated[str, Query(max_length=8)] = "md",
    lang: Annotated[str, Query(max_length=2)] = "en",
) -> Response:
    """Download the report as Markdown, LaTeX (``amsmath``) or self-contained HTML with MathML."""
    _read(user, db, workspace_id)
    r = _report(db, workspace_id, report_id)
    ids = reports.run_ids(r.blocks)
    runs = {x.id: x for x in db.scalars(select(ScienceRun).where(ScienceRun.workspace_id == workspace_id, ScienceRun.id.in_(ids))).all()} if ids else {}
    body = reports.export(r.name, r.blocks, runs, format, lang)
    fname = "".join(c if c.isalnum() or c in "-_" else "_" for c in r.name)[:60] or "report"
    return Response(
        body.encode(), media_type=_MEDIA[format],
        headers={"Content-Disposition": f'attachment; filename="{fname}.{format}"', "X-Content-Type-Options": "nosniff",
                 "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"},
    )


@router.post("/workspaces/{workspace_id}/science/latex")
def render_latex(workspace_id: str, body: LatexBody, user: CurrentUser, db: Db) -> dict[str, str]:
    """LaTeX subset to MathML for live previews (pure string work, nothing is stored)."""
    _read(user, db, workspace_id)
    return {"mathml": latex.to_mathml(body.latex, display=body.display)}
