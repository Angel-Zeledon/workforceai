"""Caps, error conversion and history of the science tools (everything the API layer shares)."""

from __future__ import annotations

from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.science import catalog
from pycaret_server.science.errors import ToolError
from pycaret_server.science.models import ScienceReport, ScienceRun, ScienceSweep

#: Optional libraries the catalog reports on (tool.dependencies).
OPTIONAL = ("rdkit", "pint")


def api_error(exc: ToolError) -> ApiError:
    """A tool failure as a coded API error carrying the sentence in both languages.

    One literal ``ApiError`` per code (the error catalogue test scans for literals); the web shows
    ``params.detail`` / ``params.detail_es`` for all of them.
    """
    p = {k: v for k, v in exc.params.items() if k not in ("detail", "detail_es")}
    en, es = exc.en, exc.es
    c = exc.code
    if c == "science_bad_input":
        return ApiError(422, "science_bad_input", en, detail=en, detail_es=es, **p)
    if c == "science_expression_invalid":
        return ApiError(422, "science_expression_invalid", en, detail=en, detail_es=es, **p)
    if c == "science_numeric_failure":
        return ApiError(422, "science_numeric_failure", en, detail=en, detail_es=es, **p)
    if c == "science_unsupported":
        return ApiError(422, "science_unsupported", en, detail=en, detail_es=es, **p)
    if c == "science_missing_dependency":
        return ApiError(501, "science_missing_dependency", en, detail=en, detail_es=es, **p)
    if c == "science_too_large":
        return ApiError(413, "science_too_large", en, detail=en, detail_es=es, **p)
    if c == "science_timeout":
        return ApiError(422, "science_timeout", en, detail=en, detail_es=es, **p)
    if c == "science_memory":
        return ApiError(422, "science_memory", en, detail=en, detail_es=es, **p)
    if c == "science_busy":
        return ApiError(429, "science_busy", en, detail=en, detail_es=es, headers={"Retry-After": "5"}, **p)
    if c == "science_tool_not_found":
        return ApiError(404, "science_tool_not_found", en, detail=en, detail_es=es, **p)
    return ApiError(500, "science_tool_failed", en, detail=en, detail_es=es, **p)


def not_found(what: str = "item") -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "science_not_found", f"{what} not found", what=what)


def _limits(db: Session, workspace_id: str) -> Any:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return limits


def _cap(db: Session, workspace_id: str, field: str) -> int | None:
    lim = _limits(db, workspace_id)
    return getattr(lim, field, None) if lim is not None else None


def seconds_cap(db: Session, workspace_id: str) -> int:
    from pycaret_server.science.runner import effective_seconds

    return effective_seconds(_cap(db, workspace_id, "max_science_seconds"))


def sweep_point_cap(db: Session, workspace_id: str) -> int:
    ceiling = get_settings().science_sweep_points_ceiling
    cap = _cap(db, workspace_id, "max_science_sweep_points")
    return min(ceiling, cap) if cap else ceiling


def report_cap(db: Session, workspace_id: str) -> int:
    ceiling = get_settings().science_reports_ceiling
    cap = _cap(db, workspace_id, "max_saved_science_reports")
    return min(ceiling, cap) if cap is not None else ceiling


def report_count(db: Session, workspace_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(ScienceReport).where(ScienceReport.workspace_id == workspace_id)) or 0)


def cap_error(what: str, limit: int) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "science_cap_reached",
        f"this account allows {limit} {what}",
        what=what,
        limit=limit,
    )


def limits_view(db: Session, workspace_id: str) -> dict[str, Any]:
    s = get_settings()
    return {
        "seconds": seconds_cap(db, workspace_id),
        "max_seconds": s.science_max_seconds,
        "sweep_points": sweep_point_cap(db, workspace_id),
        "sweep_points_ceiling": s.science_sweep_points_ceiling,
        "saved_reports": report_cap(db, workspace_id),
        "saved_reports_used": report_count(db, workspace_id),
        "history_keep": s.science_history_keep,
        "max_input_mb": s.science_max_input_bytes // (1024 * 1024),
        "max_rows": s.science_max_rows,
    }


def catalog_view() -> dict[str, Any]:
    import importlib.util

    out = catalog.describe_all()
    out["optional"] = {name: importlib.util.find_spec(name) is not None for name in OPTIONAL}
    return out


def prune_history(db: Session, workspace_id: str) -> None:
    """Keep the newest ``science_history_keep`` runs of a workspace (saved-to-tracking runs stay)."""
    keep = get_settings().science_history_keep
    total = int(db.scalar(select(func.count()).select_from(ScienceRun).where(ScienceRun.workspace_id == workspace_id)) or 0)
    if total <= keep:
        return
    old = db.scalars(
        select(ScienceRun)
        .where(ScienceRun.workspace_id == workspace_id, ScienceRun.tracking_run_id.is_(None))
        .order_by(ScienceRun.created_at)
        .limit(total - keep)
    ).all()
    for r in old:
        db.delete(r)


def user_view(db: Session, user_id: str | None) -> dict[str, Any] | None:
    from pycaret_server.db import User

    u = db.get(User, user_id) if user_id else None
    return {"id": u.id, "name": u.display_name or u.email} if u else None


def run_summary(db: Session, r: ScienceRun) -> dict[str, Any]:
    return {
        "id": r.id, "workspace_id": r.workspace_id, "tool": r.tool, "area": r.area, "name": r.name,
        "metrics": r.metrics, "duration_ms": r.duration_ms, "tracking_run_id": r.tracking_run_id,
        "created_by": user_view(db, r.created_by), "created_at": r.created_at,
    }


def run_view(db: Session, r: ScienceRun) -> dict[str, Any]:
    return {**run_summary(db, r), "status": "succeeded", "params": r.params, "result": r.result}


def sweep_view(db: Session, s: ScienceSweep) -> dict[str, Any]:
    return {
        "id": s.id, "workspace_id": s.workspace_id, "name": s.name, "tool": s.tool, "status": s.status,
        "backend": s.backend, "method": s.method, "total": s.total, "done": s.done, "failed": s.failed,
        "axes": s.axes, "base_params": s.base_params, "output_metric": s.output_metric, "seed": s.seed,
        "tracking_run_id": s.tracking_run_id, "created_by": user_view(db, s.created_by),
        "created_at": s.created_at, "finished_at": s.finished_at,
    }
