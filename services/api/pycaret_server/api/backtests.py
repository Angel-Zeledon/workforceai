"""Check a model on new data (backtest): is it still as good as when it was trained?

  GET  /backtests/limits                                   minimum rows, margin, tasks
  POST /runs/{run_id}/trials/{trial_id}/backtests          check a trained model (202, background job)
  GET  /runs/{run_id}/trials/{trial_id}/backtests          its recent checks
  POST /deployments/{deployment_ref}/backtests             check the model a deployment serves
  GET  /deployments/{deployment_ref}/backtests             its recent checks
  GET  /backtests/{backtest_id}                            status and, when done, the result
  POST /backtests/{backtest_id}/retrain                    preview or start a retrain on the new data

The new data is a data source of the workspace with the same columns as the
training data plus the real outcome. Nothing is trained or stored but the
aggregate result. Editors start a check; viewers read it. Demo accounts cannot
start one. Retraining starts a new run through the pipeline's own recipe; it
never replaces a deployed model by itself.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pycaret.core.errors import ConfigurationError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.batch_predictions import _get_deployment
from pycaret_server.api.project_access import own_data_source_id, require_workspace_writer
from pycaret_server.api.runs import _run_access, _trial_access
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.backtest import service
from pycaret_server.db import Deployment, Job, Pipeline, PipelineSpec, Run, get_db
from pycaret_server.errors import ApiError, coded_params
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["backtests"])


class BacktestCreate(BaseModel):
    """Body of ``POST .../backtests``."""

    model_config = ConfigDict(extra="forbid")

    data_source_id: str = Field(
        description="The new data: a data source of this workspace with the model's input "
        "columns and the real outcome.",
        max_length=64,
    )
    target: str | None = Field(
        default=None,
        max_length=255,
        description="The column with the real outcome. Default: the model's own target.",
    )
    positive_class: str | None = Field(
        default=None,
        max_length=200,
        description="Classification: the class the model looks for. Default: the saved decision's.",
    )


class RetrainIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: bool = Field(
        default=False,
        description="false only describes what would run; true starts the retrain.",
    )
    mode: Literal["combined", "new_only"] = Field(
        default="combined",
        description="combined: the model's original training data plus the new rows "
        "(exact duplicates of new rows dropped; forecasts get the new periods appended). "
        "new_only: the new file alone.",
    )


def _checked_source(db: Session, user: Any, subject: service.Subject, data_source_id: str) -> str:
    from pycaret_server.api.connections import SQL_SOURCE_KINDS, _require_sql_role
    from pycaret_server.db import DataSource

    ds_id = own_data_source_id(db, subject.workspace_id, data_source_id)
    ds = db.get(DataSource, ds_id)
    if ds is not None and ds.kind in SQL_SOURCE_KINDS:
        _require_sql_role(user, db, ds.workspace_id)
    return ds_id


def _preflight(
    db: Session, user: Any, request: Request, subject: service.Subject, body: BacktestCreate
) -> dict[str, Any]:
    enforce_limit(request, "backtest_preflight", str(user.id), 60, 600)
    ds_id = _checked_source(db, user, subject, body.data_source_id)
    payload = {
        "workspace_id": subject.workspace_id,
        **subject.ids(),
        "data_source_id": ds_id,
        "target": (body.target or "").strip() or None,
    }
    return service.preflight(db, subject, payload)


def _start(
    db: Session,
    user: Any,
    request: Request,
    subject: service.Subject,
    body: BacktestCreate,
) -> dict[str, Any]:
    enforce_limit(request, "backtest", str(user.id), 20, 600)
    if subject.task not in service.TASKS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "backtest_not_supported_for_task",
            f"checking on new data does not cover {subject.task!r} models",
            task=subject.task,
        )
    if not subject.stored_path:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "backtest_no_model_file",
            "this model has no saved file to check",
        )
    ds_id = _checked_source(db, user, subject, body.data_source_id)
    if service.active_job(db, subject.workspace_id) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "backtest_already_running",
            "a check on new data is already running in this workspace; wait for it to finish",
        )
    job = service.new_job(
        db,
        {
            "workspace_id": subject.workspace_id,
            **subject.ids(),
            "data_source_id": ds_id,
            "target": (body.target or "").strip() or None,
            "positive_class": (body.positive_class or "").strip() or None,
            "progress": {"phase": "queued"},
            "created_by": str(user.id),
        },
    )
    service.submit(job.id)
    return service.serialise(job)


def _jobs_for(
    db: Session, workspace_id: str, key: str, value: str
) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Job)
        .where(Job.kind == service.JOB_KIND, Job.correlation_id == workspace_id)
        .order_by(Job.created_at.desc())
        .limit(200)
    ).all()
    mine = [j for j in rows if (j.payload or {}).get(key) == value][:20]
    return [service.serialise(j, with_result=False) for j in mine]


def _job(db: Session, user: Any, backtest_id: str, *, write: bool = False) -> Job:
    job = db.get(Job, backtest_id)
    if job is None or job.kind != service.JOB_KIND:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "backtest_not_found", "this check was not found"
        )
    p = job.payload or {}
    if p.get("run_id") and not p.get("deployment_id"):
        _run_access(p["run_id"], user, db, "editor" if write else "viewer")
    else:
        _require_access(user, db, p.get("workspace_id") or "")
        if write:
            require_workspace_writer(user, db, p.get("workspace_id") or "")
    return job


@router.get("/backtests/limits", summary="Limits of a check on new data")
def backtest_limits(user: CurrentUser) -> dict[str, Any]:  # noqa: ARG001
    """Minimum rows per kind of model, the margin used for the verdict and the tasks covered."""
    return service.limits()


@router.post(
    "/runs/{run_id}/trials/{trial_id}/backtests",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Check a trained model on new data",
)
def start_trial_backtest(
    run_id: str,
    trial_id: str,
    body: BacktestCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Score new, labelled data with a trained model and compare with its original numbers.

    Starts a background job (poll ``GET /backtests/{id}``). One check runs at a
    time per workspace (409 ``backtest_already_running``).
    """
    run, trial = _trial_access(run_id, trial_id, user, db, "editor", loads=True)
    return _start(db, user, request, service.subject_for_trial(db, run, trial), body)


@router.get(
    "/runs/{run_id}/trials/{trial_id}/backtests",
    summary="Recent checks of a trained model on new data",
)
def list_trial_backtests(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    return _jobs_for(db, service.workspace_of_run(db, run), "trial_id", trial.id)


@router.post(
    "/runs/{run_id}/trials/{trial_id}/backtests/preflight",
    summary="Check that a file fits a trained model before checking it",
)
def preflight_trial_backtest(
    run_id: str,
    trial_id: str,
    body: BacktestCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Row count, missing and extra columns and whether the outcome column is there.

    Answers at once and stores nothing. ``errors`` carry the same codes the
    check would fail with; ``ok`` is true when it can start.
    """
    run, trial = _trial_access(run_id, trial_id, user, db, "editor", loads=True)
    return _preflight(db, user, request, service.subject_for_trial(db, run, trial), body)


@router.post(
    "/deployments/{deployment_ref}/backtests/preflight",
    summary="Check that a file fits a deployed model before checking it",
)
def preflight_deployment_backtest(
    deployment_ref: str,
    body: BacktestCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Like the trial pre-flight, for the model the deployment serves."""
    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    return _preflight(db, user, request, service.subject_for_deployment(db, d), body)


@router.post(
    "/deployments/{deployment_ref}/backtests",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Check a deployed model on new data",
)
def start_deployment_backtest(
    deployment_ref: str,
    body: BacktestCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Like the trial check, for the model the deployment serves now.

    The business view uses the deployment's own action rule.
    """
    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    return _start(db, user, request, service.subject_for_deployment(db, d), body)


@router.get(
    "/deployments/{deployment_ref}/backtests",
    summary="Recent checks of a deployed model on new data",
)
def list_deployment_backtests(
    deployment_ref: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    d = _get_deployment(db, deployment_ref)
    _require_access(user, db, d.workspace_id)
    return _jobs_for(db, d.workspace_id, "deployment_id", d.id)


@router.get("/backtests/{backtest_id}", summary="One check on new data")
def get_backtest(
    backtest_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Status and, once finished, the metrics next to the original ones, the verdict,
    the business view, the drift of the inputs and the warnings."""
    return service.serialise(_job(db, user, backtest_id))


def _spec_for(db: Session, p: dict[str, Any]) -> PipelineSpec | None:
    """Latest live version of the recipe behind the checked model."""
    spec_id: str | None = None
    run = db.get(Run, p.get("run_id")) if p.get("run_id") else None
    if p.get("deployment_id"):
        d = db.get(Deployment, p["deployment_id"])
        pipe = db.get(Pipeline, d.pipeline_id) if d is not None and d.pipeline_id else None
        spec_id = pipe.pipeline_spec_id if pipe is not None else None
    if not spec_id and run is not None:
        spec_id = run.pipeline_spec_id
    base = db.get(PipelineSpec, spec_id) if spec_id else None
    if base is None:
        return None
    return db.scalars(
        select(PipelineSpec)
        .where(PipelineSpec.family_id == base.family_id, PipelineSpec.deleted_at.is_(None))
        .order_by(PipelineSpec.version.desc())
        .limit(1)
    ).first()


@router.post("/backtests/{backtest_id}/retrain", summary="Retrain a model with the new data")
def retrain_with_new_data(
    backtest_id: str,
    body: RetrainIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Preview (``confirm=false``) or start (``confirm=true``) a retrain on the checked data.

    Runs the model's pipeline recipe on the new data as a new run, exactly like
    ``POST /pipeline-specs/{id}/execute``. Nothing is promoted or replaced: the
    new model appears in the run's results for you to compare and deploy.
    """
    from pycaret_server.api.pipeline_specs import execute_pipeline_spec
    from pycaret_server.api.schemas import PipelineSpecExecuteRequest

    job = _job(db, user, backtest_id, write=True)
    p = dict(job.payload or {})
    if job.status != "succeeded" or not p.get("result"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "backtest_not_finished",
            "the check has not finished; wait for it to complete",
        )
    spec = _spec_for(db, p)
    if spec is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "backtest_retrain_no_recipe",
            "this model has no saved pipeline recipe to retrain from",
        )
    result = p["result"]
    try:
        plan = service.retrain_plan(db, p, body.mode)
    except ConfigurationError as exc:
        code, params = coded_params(exc)
        if code == "backtest_target_missing":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "backtest_target_missing",
                str(exc),
                target=str(params.get("target", "")),
            ) from exc
        if code == "backtest_file_unreadable":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "backtest_file_unreadable",
                str(exc),
                reason=str(params.get("reason", "")),
            ) from exc
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "backtest_retrain_original_unavailable",
            "the data this model was trained on is not available to combine",
        ) from exc
    frame = plan.pop("frame", None)
    preview = {
        "status": "preview",
        "pipeline_spec_id": spec.id,
        "pipeline_name": spec.name,
        "data_source_id": p.get("data_source_id"),
        "target": result.get("target"),
        "promotes_automatically": False,
        "rows": plan["rows_used"],
        **{k: v for k, v in plan.items() if k != "rows_used"},
    }
    if not body.confirm:
        return preview
    if p.get("retrain"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "backtest_retrain_already_started",
            "a retrain was already started from this check",
            run_id=(p["retrain"] or {}).get("run_id"),
        )
    source_id = p["data_source_id"]
    if frame is not None:
        stamp = datetime.now(UTC).strftime("%Y-%m-%d %H%M%S")
        source_id = service.save_retrain_source(
            db, str(user.id), p["workspace_id"], frame, f"{spec.name} + new rows {stamp}"[:120]
        )
    run_resp = execute_pipeline_spec(
        spec.id, PipelineSpecExecuteRequest(data_source_id=source_id), user, db, request
    )
    run_id = str(getattr(run_resp, "id", "") or "")
    job = db.get(Job, backtest_id)
    job.payload = {
        **(job.payload or {}),
        "retrain": {
            "run_id": run_id,
            "mode": body.mode,
            "data_source_id": source_id,
            "rows": plan["rows_used"],
            "started_at": datetime.now(UTC).isoformat(),
            "started_by": str(user.id),
        },
    }
    db.commit()
    return {**preview, "status": "started", "run_id": run_id, "data_source_id": source_id}
