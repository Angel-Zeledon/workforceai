"""Automatic feature engineering: ask the system for new columns and see which help.

  GET  /autofe/limits                          defaults, caps and candidate kinds
  POST /projects/{project_id}/autofe-jobs      start a search (background job, 202)
  GET  /projects/{project_id}/autofe-jobs      recent searches of the project
  GET  /autofe-jobs/{job_id}                   status, progress and, when done, the result
  POST /autofe-jobs/{job_id}/cancel            stop a queued or running search
  POST /autofe-jobs/{job_id}/keep              the pipeline steps of the candidates you tick

A search proposes a bounded set of new columns (date parts, ratios and
differences of the most relevant number pairs, group averages, frequency and
text counts, missing-value flags), then compares a quick cross-validated model
with and without each one on a sample. Every new column is a pipeline step
fitted inside the training part of each fold, so the measured gain has no
leakage. Nothing is saved by the search: ``keep`` only returns the steps.
Editors start, cancel and keep; viewers read. Demo accounts cannot start one.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import own_data_source_id, require_project_role
from pycaret_server.auth import CurrentUser
from pycaret_server.autofe import service
from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import Job, get_db
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["autofe"])


class AutoFeJobCreate(BaseModel):
    data_source_id: str = Field(description="The dataset to look for new columns in.")
    target: str = Field(description="The column the model will predict.")
    task: str | None = Field(
        default=None,
        description="classification or regression. Left out, it is guessed from the target.",
    )
    existing_steps: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=60,
        description="The pipeline steps you already have; they are part of the baseline.",
    )
    sample_rows: int | None = Field(default=None, ge=100, description="Rows to sample (capped).")
    max_candidates: int | None = Field(default=None, ge=1, description="Features to try (capped).")
    time_budget_seconds: float | None = Field(
        default=None, ge=5, description="Seconds before it stops measuring (capped by the plan)."
    )
    kinds: list[str] | None = Field(default=None, max_length=12, description="Only these kinds.")


class AutoFeKeep(BaseModel):
    candidate_ids: list[str] = Field(min_length=1, max_length=60)
    existing_steps: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


def _job(db: Session, user: Any, job_id: str, min_role: str) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.kind != service.JOB_KIND:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "autofe_job_not_found", "feature search not found"
        )
    require_project_role(
        db,
        user,
        (job.payload or {}).get("project_id"),
        min_role,  # type: ignore[arg-type]
        not_found="feature search not found",
    )
    return job


@router.get("/autofe/limits")
def autofe_limits(user: CurrentUser) -> dict[str, Any]:
    """Defaults and caps of a search, and the kinds of new column it tries."""
    from pycaret.steps.autofe_search import KINDS

    from pycaret_server.exports import autofe_onnx

    return {
        "limits": service.default_limits(),
        "kinds": [
            {"id": k, "onnx_supported": autofe_onnx.kind_supported(k)} for k in KINDS
        ],
        "tasks": ["classification", "regression"],
    }


@router.post("/projects/{project_id}/autofe-jobs", status_code=status.HTTP_202_ACCEPTED)
def start_search(
    project_id: str,
    body: AutoFeJobCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Queue a search for new columns. Poll ``GET /autofe-jobs/{id}``.

    One search runs at a time per workspace (409 ``autofe_already_running``);
    the rows, number of features and time are capped (see ``GET /autofe/limits``)
    and the time is also limited by the plan's per-model training time.
    """
    from pycaret.core.errors import ConfigurationError

    project = require_project_role(db, user, project_id, "editor")
    s = get_settings()
    enforce_limit(
        request, "autofe", str(user.id), s.rate_limit_autofe, s.rate_limit_autofe_window_seconds
    )
    ds_id = own_data_source_id(db, project.workspace_id, body.data_source_id)
    # Re-running a database source's query needs the role that may run SQL.
    from pycaret_server.api.connections import SQL_SOURCE_KINDS, _require_sql_role
    from pycaret_server.db import DataSource

    ds = db.get(DataSource, ds_id)
    if ds is not None and ds.kind in SQL_SOURCE_KINDS:
        _require_sql_role(user, db, ds.workspace_id)
    task = body.task
    if task is not None and task not in ("classification", "regression"):
        raise from_exception(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ConfigurationError(
                f"automatic feature engineering supports classification and regression, not {task!r}",
                code="autofe_task_unsupported",
                task=task,
            ),
        )
    if active := service.active_job(db, project.workspace_id):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "autofe_already_running",
            "a feature search is already running in this workspace; wait for it or stop it",
            job_id=active.id,
        )
    plans.check_trial_dispatch(db, project.workspace_id, requested=1)
    _, plan_limits = plans._workspace_limits(db, project.workspace_id)  # noqa: SLF001
    limits = service.resolve_limits(
        body.model_dump(), getattr(plan_limits, "max_trial_seconds", None)
    )
    job = service.new_job(
        db,
        {
            "project_id": project.id,
            "workspace_id": project.workspace_id,
            "data_source_id": ds_id,
            "target": body.target,
            "task": task,
            "existing_steps": body.existing_steps,
            "kinds": body.kinds,
            "limits": limits,
            "progress": {"done": 0, "total": 0, "phase": "queued"},
            "created_by": str(user.id),
        },
    )
    service.submit(job.id)
    return service.serialise(job)


@router.get("/projects/{project_id}/autofe-jobs")
def list_searches(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """The project's 20 most recent searches (without their candidate lists)."""
    project = require_project_role(db, user, project_id, "viewer")
    rows = db.scalars(
        select(Job)
        .where(Job.kind == service.JOB_KIND, Job.correlation_id == project.workspace_id)
        .order_by(Job.created_at.desc())
        .limit(100)
    ).all()
    mine = [j for j in rows if (j.payload or {}).get("project_id") == project.id][:20]
    return [service.serialise(j, with_result=False) for j in mine]


@router.get("/autofe-jobs/{job_id}")
def get_search(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Status, progress and, once finished, the baseline score and every candidate."""
    return service.serialise(_job(db, user, job_id, "viewer"))


@router.post("/autofe-jobs/{job_id}/cancel")
def cancel_search(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Stop a queued or running search. A finished one is returned unchanged."""
    job = _job(db, user, job_id, "editor")
    if job.status in service.ACTIVE:
        job.status = "cancelled"
        job.locked_by = None
        from datetime import UTC, datetime

        job.finished_at = datetime.now(UTC)
        db.commit()
        db.refresh(job)
    return service.serialise(job)


@router.post("/autofe-jobs/{job_id}/keep")
def keep_candidates(
    job_id: str,
    body: AutoFeKeep,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The pipeline steps for the candidates you chose, ready to append.

    Ids are made unique against ``existing_steps``. Nothing is saved: add the
    steps to the pipeline and save it as usual. ``onnx`` lists the chosen
    steps a downloaded ONNX model cannot contain.
    """
    from pycaret.steps.compiler import simulate_schema
    from pycaret.steps.validation import StepValidationError

    job = _job(db, user, job_id, "editor")
    result = (job.payload or {}).get("result")
    if job.status != "succeeded" or not result:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "autofe_not_finished",
            "the search has not finished; wait for it to complete",
        )
    by_id = {c["candidate"]["id"]: c["candidate"] for c in result["candidates"]}
    unknown = [c for c in body.candidate_ids if c not in by_id]
    if unknown:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "autofe_unknown_candidate",
            f"this search has no candidate {unknown[0]!r}",
            candidate=unknown[0],
        )
    chosen = [by_id[c] for c in dict.fromkeys(body.candidate_ids)]
    taken = service.step_names(body.existing_steps)
    steps = service.unique_step_ids([s for c in chosen for s in c["steps"]], taken)
    try:
        simulate_schema(
            [*body.existing_steps, *steps], list(result.get("feature_columns") or [])
        )
    except StepValidationError as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
    return {
        "steps": steps,
        "candidates": [c["id"] for c in chosen],
        "new_columns": [n for c in chosen for n in c["new_columns"]],
        "onnx": [
            {"id": c["id"], "reason": c["onnx_reason"]} for c in chosen if not c["onnx_supported"]
        ],
    }
