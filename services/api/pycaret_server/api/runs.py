"""Run lifecycle routes.

Two prefixes mounted from the same router:

- ``/api/v1/experiments/{experiment_id}/runs`` — submit + list runs for an experiment.
- ``/api/v1/runs/{run_id}``                    — fetch, cancel, events, WebSocket.

A ``POST`` to the experiments-nested path enqueues a `RunOrchestrator` job and
returns 202 with a Run row already persisted in ``status="queued"``. The
caller polls ``GET /api/v1/runs/{run_id}`` or opens the WebSocket for live
event fan-out.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, BinaryIO

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import FileResponse, Response, StreamingResponse
from pycaret.core.tasks import TaskType
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from pycaret_server import body_fields, idempotency
from pycaret_server.api.project_access import (
    ProjectRole,
    effective_roles,
    require_experiment_role,
    require_project_role,
    require_run_role,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.api.schemas import (
    EventResponse,
    ProjectRunItem,
    ProjectRunListResponse,
    RunCreate,
    RunResponse,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.deps import token_is_current
from pycaret_server.auth.tokens import decode_token
from pycaret_server.db import (
    DataSource,
    Event,
    Experiment,
    Job,
    Pipeline,
    PipelineSpec,
    Project,
    RegisteredModel,
    RegisteredModelVersion,
    Run,
    Trial,
    User,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.model_identity import model_block, suggest_trial_name
from pycaret_server.model_names import clean_model_name
from pycaret_server.retraining import pick_primary_metric
from pycaret_server.runs.broker import event_broker
from pycaret_server.runs import estimator
from pycaret_server.runs.dispatch import dispatch_run
from pycaret_server.runs.failure_codes import error_fields as failure_fields
from pycaret_server.runs.orchestrator import TrialActionSpec, get_orchestrator
from pycaret_server.runs.ranking import run_ranked_by
from pycaret_server.runs.run_diff import diff_runs
from pycaret_server.tuning_limits import (
    MAX_TUNING_FOLDS,
    MAX_TUNING_ITER,
    MIN_TUNING_FOLDS,
    MIN_TUNING_ITER,
)

router = APIRouter(tags=["runs"])


# ------------------------------------------------------------------- helpers


def _serialise_run(r: Run, db: Session | None = None) -> RunResponse:
    """Serialise a Run row.

    When ``db`` is provided we walk Experiment → Project to resolve
    ``project_id`` + ``workspace_id`` so deep-linked clients (the React
    sidebar's `/runs/:id` route) recover their context without a chain of
    extra requests.
    """
    project_id: str | None = None
    workspace_id: str | None = None
    if db is not None:
        exp = db.get(Experiment, r.experiment_id)
        if exp is not None:
            project_id = exp.project_id
            proj = db.get(Project, exp.project_id)
            if proj is not None:
                workspace_id = proj.workspace_id
    return RunResponse(
        id=r.id,
        experiment_id=r.experiment_id,
        project_id=project_id,
        workspace_id=workspace_id,
        status=r.status,
        started_at=r.started_at,
        finished_at=r.finished_at,
        duration_ms=r.duration_ms,
        error=r.error,
        **_run_failure_fields(r, db),
        leaderboard=r.leaderboard,
        metrics_summary=r.metrics_summary,
        snapshot=r.snapshot,
        created_at=r.created_at,
        created_by=r.created_by,
        pipeline_spec_id=r.pipeline_spec_id,
        pipeline_spec_version=r.pipeline_spec_version,
        ranked_by=run_ranked_by(r),
        source=r.source,
        tracking_name=_tracking_name(db, r),
    )


def _tracking_name(db: Session | None, r: Run) -> str | None:
    if db is None or r.source != "code":
        return None
    from pycaret_server.db import TrackingRun

    return db.scalar(select(TrackingRun.name).where(TrackingRun.run_id == r.id))


def _serialise_event(e: Event) -> EventResponse:
    return EventResponse(
        id=e.id,
        run_id=e.run_id,
        kind=e.kind,
        message=e.message,
        payload=e.payload,
        duration_ms=e.duration_ms,
        emitted_at=e.emitted_at,
    )


def _experiment_access(experiment_id: str, user, db: Session, min_role: ProjectRole) -> Experiment:
    """Resolve an experiment and enforce ``min_role`` on its project."""
    e, _p = require_experiment_role(db, user, experiment_id, min_role)
    return e


def _run_access(run_id: str, user, db: Session, min_role: ProjectRole) -> Run:
    """Resolve a run and enforce ``min_role`` on its experiment's project."""
    r, _e, _p = require_run_role(db, user, run_id, min_role)
    return r


# ------------------------------------------------------- submit + list


@router.post(
    "/experiments/{experiment_id}/runs",
    response_model=RunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def submit_run(
    experiment_id: str,
    payload: RunCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    request: Request,
    response: Response,
    idempotency_key: Annotated[str | None, Header(alias=idempotency.HEADER)] = None,
) -> RunResponse:
    """Enqueue a run. Returns 202 with a Run row in status='queued'.

    Send an ``Idempotency-Key`` header to make retries safe: a repeat with the
    same key and body returns the run the first call queued (current state,
    ``Idempotent-Replayed: true``) instead of queuing another.
    """
    e = _experiment_access(experiment_id, user, db, "editor")
    idem = idempotency.begin(
        request,
        user_id=user.id,
        route=f"runs:{experiment_id}",
        key=idempotency_key,
        fingerprint=payload.model_dump(mode="json"),
    )
    if idem.replay_id is not None:
        replayed = db.get(Run, idem.replay_id)
        if replayed is not None:
            response.headers[idempotency.REPLAYED_HEADER] = "true"
            return _serialise_run(replayed, db)
        idem.reclaim()  # the run it created was deleted: queue a new one
    try:
        run = dispatch_run(db, e, payload, user_id=user.id)
    except BaseException:
        idem.release()
        raise
    idem.complete(run.id)
    return _serialise_run(run, db)


class EstimateRequest(BaseModel):
    """Body of ``POST /runs/estimate``: the shape of a run about to be launched."""

    workspace_id: str
    task: str = "classification"
    n_rows: int = Field(ge=1, le=10_000_000_000)
    n_cols: int = Field(ge=1, le=1_000_000)
    models: list[str] | None = Field(
        default=None, max_length=500, description="Kinds: fit|compare|tune|ensemble|blend|stack."
    )
    n_models: int | None = Field(default=None, ge=1, le=5000)
    n_steps: int = Field(default=0, ge=0, le=500)


class EstimateResponse(BaseModel):
    low: float
    expected: float
    high: float
    basis: str
    n_samples: int


@router.post("/runs/estimate", response_model=EstimateResponse)
def estimate_run(
    payload: EstimateRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> EstimateResponse:
    """Read-only time estimate (seconds) for a run, from this workspace's history."""
    if db.get(Workspace, payload.workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, payload.workspace_id)
    if payload.task not in estimator.TASK_FACTOR:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "estimate_unknown_task",
            "Unknown task for an estimate.",
        )
    rows = db.execute(
        select(Run.duration_ms, Run.snapshot, Run.leaderboard)
        .join(Experiment, Experiment.id == Run.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .where(
            Project.workspace_id == payload.workspace_id,
            Run.status == "completed",
            Run.duration_ms.is_not(None),
            Experiment.task == payload.task,
        )
        .order_by(Run.created_at.desc())
        .limit(200)
    ).all()
    history = [h for h in (_history_sample(*r) for r in rows) if h is not None]
    est = estimator.estimate(
        n_rows=payload.n_rows,
        n_cols=payload.n_cols,
        task=payload.task,
        kinds=payload.models,
        n_models=payload.n_models,
        n_steps=payload.n_steps,
        history=history,
    )
    return EstimateResponse(**est.as_dict())


def _history_sample(duration_ms, snapshot, leaderboard) -> estimator.Sample | None:
    """Best-effort (rows, cols, models, seconds) of a finished run; None when unknown."""
    snap = snapshot or {}
    inline = snap.get("data_inline")
    n_rows = int(snap.get("data_inline_rows") or 0)
    n_cols = len(inline[0]) if inline and isinstance(inline[0], dict) else 0
    if not n_rows or not n_cols:
        return None
    n_models = len(leaderboard) if isinstance(leaderboard, list) and leaderboard else 1
    return estimator.Sample(n_rows, n_cols, n_models, float(duration_ms) / 1000.0)


@router.post("/runs/{run_id}/cancel", response_model=RunResponse)
def cancel_run(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RunResponse:
    """Cooperatively cancel a queued or running run.

    Signals the orchestrator's `threading.Event`; the worker picks it up at the
    next stage boundary. If the run is already in a terminal state, the current
    row is returned unchanged.
    """
    r = _run_access(run_id, user, db, "editor")
    if r.status in ("succeeded", "failed", "cancelled"):
        return _serialise_run(r, db)
    get_orchestrator().cancel(run_id)
    # Trial-based runs: stop queued / running trials now so they release
    # their plan concurrency slots; a worker skips a trial already cancelled.
    if _cancel_active_trials(db, run_id):
        from pycaret_server.runs.orchestrator import reconcile_run_status

        reconcile_run_status(db, run_id)
        db.refresh(r)
    return _serialise_run(r, db)


@router.post("/runs/{run_id}/trials/{trial_id}/cancel")
def cancel_trial(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Cancel one queued / running trial, releasing its concurrency slot.

    A queued trial is never started; a running in-process trial finishes its
    current fit but its slot is freed immediately.
    """
    _, t = _trial_access(run_id, trial_id, user, db, "editor")
    if _cancel_active_trials(db, run_id, trial_id=t.id):
        from pycaret_server.runs.orchestrator import reconcile_run_status

        reconcile_run_status(db, run_id)
        db.refresh(t)
    return _trial_response_dict(t)


def _cancel_active_trials(db: Session, run_id: str, trial_id: str | None = None) -> int:
    """Mark a run's queued / running trials (or one trial) and their Jobs cancelled."""
    from datetime import UTC, datetime

    q = select(Trial).where(Trial.run_id == run_id, Trial.status.in_(("queued", "running")))
    if trial_id is not None:
        q = q.where(Trial.id == trial_id)
    trials = list(db.scalars(q).all())
    now = datetime.now(UTC)
    for t in trials:
        t.status = "cancelled"
        t.finished_at = now
        t.error = t.error or "cancelled by user"
    ids = [t.id for t in trials]
    jobs = db.scalars(
        select(Job).where(Job.run_id == run_id, Job.status.in_(("queued", "running")))
    ).all()
    from pycaret_server.agents.service import purge_job_artifacts

    for j in jobs:
        if trial_id is None or j.correlation_id in ids:
            j.status = "cancelled"
            j.finished_at = now
            purge_job_artifacts(db, j.id)  # whatever an agent had already uploaded for it
    db.commit()
    return len(trials)


@router.get(
    "/experiments/{experiment_id}/runs",
    response_model=list[RunResponse],
)
def list_runs(
    experiment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[RunResponse]:
    _experiment_access(experiment_id, user, db, "viewer")
    rows = db.scalars(
        select(Run).where(Run.experiment_id == experiment_id).order_by(Run.created_at.desc())
    ).all()
    return [_serialise_run(r, db) for r in rows]


@router.get("/projects/{project_id}/runs", response_model=ProjectRunListResponse)
def list_project_runs(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    run_status: Annotated[str | None, Query(alias="status")] = None,
    experiment_id: str | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> ProjectRunListResponse:
    """Paginated runs across every experiment of a project, newest first.

    ``q`` is a case-insensitive substring match on the run id, the experiment
    or pipeline name, or a trial (best model) name / id, applied before paging
    so ``total`` and the pages reflect the filter.
    """
    require_project_role(db, user, project_id, "viewer")
    return _runs_page(
        db,
        [project_id],
        limit=limit,
        offset=offset,
        run_status=run_status,
        experiment_id=experiment_id,
        q=q,
    )


@router.get("/workspaces/{workspace_id}/runs", response_model=ProjectRunListResponse)
def list_workspace_runs(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    run_status: Annotated[str | None, Query(alias="status")] = None,
    project_id: str | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> ProjectRunListResponse:
    """Runs across every project of a workspace the caller can read, newest first.

    Same filters as the project list plus ``project_id``; projects the caller
    cannot read never appear (a ``project_id`` they cannot read gives an empty
    page, like an unknown one).
    """
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, workspace_id)
    projects = db.scalars(select(Project).where(Project.workspace_id == workspace_id)).all()
    roles = effective_roles(db, user, workspace_id, projects)
    readable = [p.id for p in projects if roles[p.id] is not None]
    if project_id is not None:
        readable = [pid for pid in readable if pid == project_id]
    return _runs_page(
        db, readable, limit=limit, offset=offset, run_status=run_status, experiment_id=None, q=q
    )


def _runs_page(
    db: Session,
    project_ids: list[str],
    *,
    limit: int,
    offset: int,
    run_status: str | None,
    experiment_id: str | None,
    q: str | None,
) -> ProjectRunListResponse:
    if not project_ids:
        return ProjectRunListResponse(items=[], total=0, limit=limit, offset=offset)
    from pycaret_server.db import TrackingRun as _TR

    cond = [
        Experiment.project_id.in_(project_ids),
        # Runs logged from code that were deleted (soft) stay out of the list.
        Run.id.notin_(select(_TR.run_id).where(_TR.deleted_at.is_not(None))),
    ]
    if run_status:
        cond.append(Run.status == run_status)
    if experiment_id:
        cond.append(Run.experiment_id == experiment_id)
    term = (q or "").strip().lower()
    if term:
        like = "%" + term.replace("\\", r"\\").replace("%", r"\%").replace("_", r"\_") + "%"
        spec_hit = select(PipelineSpec.id).where(
            func.lower(PipelineSpec.name).like(like, escape="\\")
        )
        trial_hit = select(Trial.run_id).where(
            or_(
                func.lower(func.coalesce(Trial.name, "")).like(like, escape="\\"),
                func.lower(Trial.model_id).like(like, escape="\\"),
            )
        )
        cond.append(
            or_(
                func.lower(Run.id).like(like, escape="\\"),
                func.lower(Experiment.name).like(like, escape="\\"),
                Run.pipeline_spec_id.in_(spec_hit),
                Run.id.in_(trial_hit),
            )
        )
    base = select(Run).join(Experiment, Experiment.id == Run.experiment_id).where(*cond)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(
        base.order_by(Run.created_at.desc(), Run.id).limit(limit).offset(offset)
    ).all()

    exp_names = dict(
        db.execute(
            select(Experiment.id, Experiment.name).where(
                Experiment.id.in_({r.experiment_id for r in rows})
            )
        ).all()
    )
    exp_projects = dict(
        db.execute(
            select(Experiment.id, Experiment.project_id).where(
                Experiment.id.in_({r.experiment_id for r in rows})
            )
        ).all()
    )
    proj_names = dict(
        db.execute(
            select(Project.id, Project.name).where(Project.id.in_(set(exp_projects.values())))
        ).all()
    )
    exp_tasks = dict(
        db.execute(
            select(Experiment.id, Experiment.task).where(
                Experiment.id.in_({r.experiment_id for r in rows})
            )
        ).all()
    )
    spec_ids = {r.pipeline_spec_id for r in rows if r.pipeline_spec_id}
    spec_names: dict[str, str] = {}
    if spec_ids:
        spec_names = dict(
            db.execute(
                select(PipelineSpec.id, PipelineSpec.name).where(PipelineSpec.id.in_(spec_ids))
            ).all()
        )

    def _rank_key(t: Trial) -> tuple[bool, int]:
        return (not t.is_best, t.rank if t.rank is not None else 10**9)

    best: dict[str, Trial] = {}
    for t in db.scalars(select(Trial).where(Trial.run_id.in_([r.id for r in rows]))):
        if t.status != "succeeded" and not t.is_best:
            continue
        cur = best.get(t.run_id)
        if cur is None or _rank_key(t) < _rank_key(cur):
            best[t.run_id] = t

    code_ids = [r.id for r in rows if r.source == "code"]
    code_info: dict[str, Any] = {}
    if code_ids:
        from pycaret_server.db import TrackingRun

        code_info = {
            tr.run_id: tr
            for tr in db.scalars(select(TrackingRun).where(TrackingRun.run_id.in_(code_ids)))
        }

    items: list[ProjectRunItem] = []
    for r in rows:
        t = best.get(r.id)
        tracked = code_info.get(r.id)
        metric: str | None = None
        value: float | None = None
        if t is not None:
            metrics = dict(t.metrics or {})
            metric = pick_primary_metric(
                run_ranked_by(r), metrics, task=exp_tasks.get(r.experiment_id)
            )
            raw = metrics.get(metric) if metric else None
            value = float(raw) if isinstance(raw, int | float) else None
        items.append(
            ProjectRunItem(
                id=r.id,
                experiment_id=r.experiment_id,
                project_id=exp_projects.get(r.experiment_id),
                project_name=proj_names.get(exp_projects.get(r.experiment_id, "")),
                experiment_name=exp_names.get(r.experiment_id),
                status=r.status,
                pipeline_spec_id=r.pipeline_spec_id,
                pipeline_name=spec_names.get(r.pipeline_spec_id) if r.pipeline_spec_id else None,
                pipeline_spec_version=r.pipeline_spec_version,
                best_model_id=t.model_id if t else None,
                best_model_name=(t.name or t.model_id) if t else None,
                primary_metric=tracked.last_metric_key if tracked else metric,
                primary_metric_value=tracked.last_metric_value if tracked else value,
                source=r.source,
                tracking_name=tracked.name if tracked else None,
                started_at=r.started_at,
                finished_at=r.finished_at,
                duration_ms=r.duration_ms,
                created_at=r.created_at,
            )
        )
    return ProjectRunListResponse(items=items, total=total, limit=limit, offset=offset)


# ---------------------------------------------------------------- fetch + events


@router.get("/runs/{run_id}", response_model=RunResponse)
def get_run(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RunResponse:
    return _serialise_run(_run_access(run_id, user, db, "viewer"), db)


def _run_view(run: Run, db: Session) -> dict[str, Any]:
    """Snapshot plus the best trial's metrics (run summary when none)."""
    trials = db.scalars(select(Trial).where(Trial.run_id == run.id)).all()
    ok = [t for t in trials if t.metrics]
    best = next((t for t in ok if t.is_best), None) or min(
        ok, key=lambda t: t.rank if t.rank is not None else 10**9, default=None
    )
    return {
        "snapshot": run.snapshot or {},
        "metrics": (best.metrics if best else None) or run.metrics_summary or {},
    }


@router.get("/runs/{run_id}/diff/{other_run_id}")
def diff_runs_endpoint(
    run_id: str,
    other_run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Read-only smart diff: what changed from ``run_id`` (base) to ``other_run_id``."""
    base = _run_access(run_id, user, db, "viewer")
    other = _run_access(other_run_id, user, db, "viewer")
    result = diff_runs(_run_view(base, db), _run_view(other, db))
    return {"run_id": base.id, "other_run_id": other.id, **result}


def _run_failure_fields(run: Run, db: Session | None) -> dict[str, Any]:
    """``error_code`` / ``error_params`` of a run.

    When every model failed for the same coded reason, that reason (it says what
    to change) is the run's; otherwise the code of the run's own text.
    """
    if run.status == "failed" and db is not None:
        codes = [
            (t.params or {}).get("_error")
            for t in db.scalars(select(Trial).where(Trial.run_id == run.id)).all()
            if t.status == "failed" and not t.is_baseline
        ]
        first = codes[0] if codes else None
        if isinstance(first, dict) and first.get("code"):
            same = all(isinstance(c, dict) and c.get("code") == first["code"] for c in codes)
            if same:
                return {"error_code": first["code"], "error_params": first.get("params") or {}}
    return failure_fields(run.error)


def _trial_failure_fields(trial: Trial) -> dict[str, Any]:
    """``error_code`` / ``error_params`` for a trial row.

    A code recorded by the engine at failure time (``params["_error"]``) wins;
    otherwise the code is derived from the stored text (``failure_codes``), which
    also covers rows written before engine codes existed.
    """
    recorded = (trial.params or {}).get("_error")
    if isinstance(recorded, dict) and recorded.get("code"):
        return {"error_code": recorded["code"], "error_params": recorded.get("params") or {}}
    return failure_fields(trial.error)


def _trial_recipe(trial: Trial) -> dict[str, Any]:
    """The recipe a trial was trained with (the base steps for rows that predate recipes)."""
    recorded = (trial.params or {}).get("_recipe")
    if isinstance(recorded, dict):
        return recorded
    steps: list[Any] = []
    try:
        steps = list(
            ((trial.run.snapshot if trial.run else None) or {}).get("pipeline_spec_steps") or []
        )
    except Exception:  # noqa: BLE001 - a detached row just shows no steps
        steps = []
    return {"mode": "base", "variant_id": None, "name": "Base", "steps": steps, "notes": []}


def _trial_response_dict(trial: Trial, rank_override: int | None = None) -> dict:
    """Serialise a Phase 0-v2 Trial row directly — no compat shim.

    Run owns Trials; each Trial carries its own metrics + artifact +
    status. The response matches the existing wire shape the UI uses
    (so the type-side change is minimal): adds ``status``,
    ``started_at``, ``finished_at``, ``duration_ms``, ``error``
    for the new per-Trial lifecycle.
    """
    return {
        "id": trial.id,
        "run_id": trial.run_id,
        "model_id": trial.model_id,
        "name": trial.name,
        "rank": rank_override if rank_override is not None else trial.rank,
        "metrics": dict(trial.metrics or {}),
        "is_best": bool(trial.is_best),
        "is_baseline": bool(trial.is_baseline),
        "status": trial.status,
        "started_at": trial.started_at.isoformat() if trial.started_at else None,
        "finished_at": trial.finished_at.isoformat() if trial.finished_at else None,
        "duration_ms": trial.duration_ms,
        "error": trial.error,
        **_trial_failure_fields(trial),
        "fitted_pipeline_id": trial.fitted_pipeline_id,
        "has_artifact": bool(trial.stored_path),
        # ``server`` or ``agent``: where it was trained. An agent's model is never loaded here.
        "origin": getattr(trial, "origin", None) or "server",
        "size_bytes": trial.size_bytes,
        "kind": trial.kind or "compare",
        "parent_trial_ids": trial.parent_trial_ids or [],
        "created_at": trial.created_at.isoformat() if trial.created_at else None,
        "recipe": _trial_recipe(trial),
        # Repairs and cautions recorded while training (``{"code", "params"}``).
        "notes": list((trial.params or {}).get("_notes") or []),
    }


@router.get("/runs/{run_id}/trials")
def list_trials(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Return the trials this Run contains.

    Phase 0-v2: trials are owned by the Run directly via
    ``Trial.run_id``. Sorted by ``rank`` when set (after Run finishes)
    and by ``created_at`` otherwise.
    """
    _run_access(run_id, user, db, "viewer")
    trials = db.scalars(
        select(Trial)
        .where(Trial.run_id == run_id)
        .order_by(
            Trial.rank.asc().nulls_last(),
            Trial.created_at.asc(),
        )
    ).all()
    # In flight (nothing ranked yet) show a positional placeholder rank. The
    # baseline and failed/cancelled trials are never ranked, so they must not
    # consume a position either.
    overrides: dict[str, int] = {}
    if not any(t.rank is not None for t in trials):
        pos = 0
        for t in trials:
            if t.is_baseline or t.status not in ("queued", "running", "succeeded"):
                continue
            pos += 1
            overrides[t.id] = pos
    return {
        "run_id": run_id,
        "items": [_trial_response_dict(t, rank_override=overrides.get(t.id)) for t in trials],
    }


def _trial_access(
    run_id: str, trial_id: str, user, db: Session, min_role: ProjectRole, *, loads: bool = False
) -> tuple[Run, Trial]:
    """Resolve (run, trial). The Trial must belong to the Run via ``run_id``.

    ``loads=True`` marks a route that would load the trained model on the server:
    a model trained on a compute agent is refused there (409
    ``agent_model_not_loadable``; see ``agents/trust.py``).
    """
    r = _run_access(run_id, user, db, min_role)
    t = db.get(Trial, trial_id)
    if t is None or t.run_id != run_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "trial_not_found", "trial not found")
    if loads:
        from pycaret_server.agents.trust import require_server_loadable

        require_server_loadable(t)
    return r, t


@router.get("/runs/{run_id}/trials/{trial_id}")
def get_trial(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Full detail for a single trial.

    Phase 0-v2: the Trial owns its artifact + metrics + params + status
    directly. No more Run-1 indirection.
    """
    r, t = _trial_access(run_id, trial_id, user, db, "viewer")

    stored_path = t.stored_path
    metrics = dict(t.metrics or {})
    params = dict(t.params or {})
    sha256 = t.sha256
    size_bytes = t.size_bytes

    pipeline_steps: list[dict] = []
    pipeline_tree: dict | None = None
    if stored_path:
        try:
            pipeline_steps = _extract_pipeline_steps(stored_path)
        except Exception:  # noqa: BLE001 — never let a bad pickle 500 the page
            pipeline_steps = []
        try:
            pipeline_tree = _extract_pipeline_tree(stored_path)
        except Exception:  # noqa: BLE001
            pipeline_tree = None

    snap = r.snapshot or {}
    task = (snap.get("task") or snap.get("task_type") or "").lower() or None
    available_plots: list[str] = []
    if task:
        try:
            from pycaret_server.api.plots import _PLOT_REGISTRY

            available_plots = list(_PLOT_REGISTRY.get(task, {}).keys())
        except Exception:  # noqa: BLE001
            available_plots = []

    # Input schema + a real sample row from the holdout dataset so the
    # Predict tab can prefill the textarea with something the pipeline
    # actually accepts. Cheap-ish — one CSV read per detail call.
    input_schema = _input_schema_for_run(r, db)

    return {
        "id": t.id,
        "run_id": t.run_id,
        "workspace_id": t.workspace_id,
        "model_id": t.model_id,
        "name": t.name,
        "rank": t.rank,
        "status": t.status,
        "started_at": t.started_at.isoformat() if t.started_at else None,
        "finished_at": t.finished_at.isoformat() if t.finished_at else None,
        "duration_ms": t.duration_ms,
        "error": t.error,
        **_trial_failure_fields(t),
        "metrics": metrics,
        "is_best": bool(t.is_best),
        "is_baseline": bool(t.is_baseline),
        "fitted_pipeline_id": t.fitted_pipeline_id,
        "params": dict(params),
        "recipe": _trial_recipe(t),
        "pipeline_steps": pipeline_steps,
        "pipeline_tree": pipeline_tree,
        "available_plots": available_plots,
        "task": task,
        "run_snapshot": snap or {},
        "notes": t.notes,
        "input_schema": input_schema,
        "stored_path": stored_path,
        "sha256": sha256,
        "size_bytes": size_bytes,
        "has_artifact": bool(stored_path),
        "kind": t.kind or "compare",
        "parent_trial_ids": t.parent_trial_ids or [],
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def _input_schema_for_run(run: Run, db: Session) -> dict | None:
    """Return ``{columns: [{name, dtype}], sample_row: {...}, target}``.

    Reads the run's holdout dataset, drops the target, and returns one
    real row plus column types. The Predict tab prefills its textarea
    from this so the user can run inference without knowing the schema.
    """
    from pycaret_server.api.plots import load_run_frame

    snap = run.snapshot or {}
    df = load_run_frame(run, db)
    if df is None:
        return None
    target = snap.get("target")
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            pass
    feature_df = df.drop(columns=[target]) if target and target in df.columns else df

    columns: list[dict] = []
    sample_row: dict = {}
    for col in feature_df.columns:
        s = feature_df[col]
        columns.append({"name": str(col), "dtype": str(s.dtype)})
        if len(s) > 0:
            v = s.dropna().iloc[0] if s.dropna().shape[0] else s.iloc[0]
            sample_row[str(col)] = _jsonable(v)
    return {
        "columns": columns,
        "sample_row": sample_row,
        "target": target if target else None,
    }


def _extract_pipeline_tree(stored_path: str) -> dict | None:
    """Recursively serialize the fitted pipeline as a tree the UI can render.

    The structure is intentionally typed so the React diagram knows what
    layout primitive to use:

    - ``type: "pipeline"`` — a sklearn ``Pipeline``: ``children`` holds its
      named steps in execution order.
    - ``type: "column_transformer"`` — sklearn ``ColumnTransformer``:
      ``branches`` holds parallel transformers, each tagged with the
      column list it operates on.
    - ``type: "feature_union"`` — sklearn ``FeatureUnion``: ``branches`` holds
      transformers concatenated horizontally.
    - ``type: "leaf"`` — any other estimator/transformer (terminal node).
    - ``type: "passthrough"`` — the literal strings ``"passthrough"`` /
      ``"drop"`` returned by ColumnTransformer's "remainder" knob.

    Always JSON-safe.
    """
    try:
        import joblib

        obj = joblib.load(_uri_to_local_path(stored_path))
    except Exception:  # noqa: BLE001
        return None
    return _serialise_estimator(name="root", est=obj, is_root=True)


def _safe_params(est) -> dict:
    """Return ``estimator.get_params(deep=False)`` filtered to JSON-safe values."""
    import json

    try:
        raw = est.get_params(deep=False)
    except Exception:  # noqa: BLE001
        return {}
    out: dict = {}
    for k, v in raw.items():
        try:
            json.dumps(v)
            out[k] = v
        except Exception:  # noqa: BLE001
            out[k] = repr(v)
    return out


def _serialise_estimator(name: str, est, *, is_root: bool = False) -> dict:
    """Recursive worker for :func:`_extract_pipeline_tree`."""
    # Passthrough / drop — ColumnTransformer's remainder slot can hold these
    # as bare strings, not estimator instances.
    if isinstance(est, str) and est in ("passthrough", "drop"):
        return {
            "type": "passthrough",
            "name": name,
            "class": est,
            "module": "",
            "params": {},
        }

    cls = type(est)
    base = {
        "name": name,
        "class": cls.__name__,
        "module": cls.__module__,
        "params": _safe_params(est),
    }

    # sklearn.pipeline.Pipeline (and FeatureUnion uses transformer_list).
    if hasattr(est, "steps") and isinstance(est.steps, list):
        children = [_serialise_estimator(n, sub) for n, sub in est.steps]
        if children:
            children[-1]["is_estimator"] = True
        return {
            **base,
            "type": "pipeline",
            "is_root": is_root,
            "children": children,
        }

    # sklearn.compose.ColumnTransformer — fitted has ``transformers_``;
    # unfitted falls back to ``transformers``.
    transformers = getattr(est, "transformers_", None) or getattr(est, "transformers", None)
    if transformers and isinstance(transformers, list):
        branches: list[dict] = []
        names_in = getattr(est, "feature_names_in_", None)
        names_in = [str(n) for n in names_in] if names_in is not None else None
        for entry in transformers:
            try:
                sub_name, sub_est, columns = entry
            except (TypeError, ValueError):
                continue
            if hasattr(columns, "tolist"):
                col_list = list(columns.tolist())
            elif isinstance(columns, slice):
                col_list = [str(columns)]
            else:
                try:
                    col_list = list(columns)
                except TypeError:
                    col_list = [str(columns)]
            # Filter to JSON-safe primitives.
            col_list = [c if isinstance(c, (str, int, float, bool)) else str(c) for c in col_list]
            # Fitted transformers address the "remainder" by position: show the
            # names the transformer was fitted on when it recorded them.
            if names_in:
                col_list = [
                    names_in[c]
                    if isinstance(c, int) and not isinstance(c, bool) and 0 <= c < len(names_in)
                    else c
                    for c in col_list
                ]
            branches.append(
                {
                    "name": sub_name,
                    "remainder": sub_name == "remainder",
                    "columns": col_list,
                    "transformer": _serialise_estimator(sub_name, sub_est),
                }
            )
        return {
            **base,
            "type": "column_transformer",
            "is_root": is_root,
            "branches": branches,
        }

    # sklearn.pipeline.FeatureUnion — has ``transformer_list``.
    tl = getattr(est, "transformer_list", None)
    if tl and isinstance(tl, list):
        branches = [
            {
                "name": sub_name,
                "transformer": _serialise_estimator(sub_name, sub_est),
            }
            for sub_name, sub_est in tl
            if sub_est is not None
        ]
        return {
            **base,
            "type": "feature_union",
            "is_root": is_root,
            "branches": branches,
        }

    return {**base, "type": "leaf", "is_root": is_root}


def _extract_pipeline_steps(stored_path: str) -> list[dict]:
    """Walk the fitted Pipeline and serialize each step.

    Returns a list ordered the way sklearn applied them. Final entry is
    flagged ``is_estimator=True``. Param values run through the same
    JSON-or-repr filter used at training time so the response stays
    serializable.
    """
    import json

    try:
        import joblib

        obj = joblib.load(_uri_to_local_path(stored_path))
    except Exception:  # noqa: BLE001
        return []

    raw_steps: list[tuple[str, object]] = []
    if hasattr(obj, "steps") and obj.steps:
        raw_steps = list(obj.steps)
    else:
        # Bare estimator (no Pipeline wrapper) — present it as a single step.
        raw_steps = [("model", obj)]

    out: list[dict] = []
    for idx, (name, step) in enumerate(raw_steps):
        cls = type(step)
        try:
            raw_params = step.get_params(deep=False)
        except Exception:  # noqa: BLE001
            raw_params = {}
        params: dict = {}
        for k, v in raw_params.items():
            try:
                json.dumps(v)
                params[k] = v
            except Exception:  # noqa: BLE001
                params[k] = repr(v)
        out.append(
            {
                "index": idx,
                "name": name,
                "class": cls.__name__,
                "module": cls.__module__,
                "params": params,
                "is_estimator": idx == len(raw_steps) - 1,
            }
        )
    return out


# Read size for proxying an object-store artifact back to the client. Big
# enough that a multi-MB pickle isn't chopped into thousands of writes,
# small enough that concurrent downloads don't each pin a huge buffer.
_STREAM_CHUNK_BYTES = 1024 * 1024


def _stream_object(fp: BinaryIO) -> Iterator[bytes]:
    """Yield an ObjectStore file-like in bounded chunks, closing it at the end.

    Iterating the file-like directly would split on newlines, which is
    meaningless for a pickle and yields unbounded chunk sizes.
    """
    try:
        while chunk := fp.read(_STREAM_CHUNK_BYTES):
            yield chunk
    finally:
        close = getattr(fp, "close", None)
        if close is not None:
            close()


@router.get("/runs/{run_id}/trials/{trial_id}/download")
def download_trial(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Stream the trial's pickled fitted Pipeline as ``<model_id>.pkl``.

    The baseline trial downloads as ``baseline.pkl`` so it never shares a
    filename with a user-selected ``dummy`` trial in the same run.

    ``stored_path`` is a URI (``file://`` or ``s3://``). Local-fs is served
    via FileResponse to keep auth + range-request behavior. For an object
    store we 302 to a presigned URL when one is available, and otherwise
    proxy the bytes ourselves — see ``storage.s3.resolve_signing_endpoint``
    for when presigning is refused. The proxy path is why this must not
    fall through to the filesystem branch: an ``s3://`` URI is not a path,
    so doing so would 410 an artifact that exists.
    """
    from pycaret_server.storage import get_object_store

    _, t = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    if not t.stored_path:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "trial_has_no_stored_pipeline_older_runs",
            "trial has no stored pipeline (older runs predate trial-level artifacts)",
        )
    store = get_object_store()
    stored_uri = t.stored_path
    file_stem = "baseline" if t.is_baseline else t.model_id
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in file_stem) or "trial"
    # Plain values from here on: free the connection before the bytes go out.
    db.close()
    if store.scheme != "file":
        presigned = store.presigned_url(stored_uri)
        if presigned:
            from fastapi.responses import RedirectResponse

            return RedirectResponse(presigned)
        try:
            fp = store.open(stored_uri)
        except Exception as exc:  # noqa: BLE001 — driver-specific "no such key"
            raise ApiError(
                status.HTTP_410_GONE,
                "trial_pipeline_object_no_longer_exists_in",
                "trial pipeline object no longer exists in the object store",
            ) from exc
        return StreamingResponse(
            _stream_object(fp),
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{safe}.pkl"'},
        )
    # Local-fs path — resolve URI to filesystem path and stream.
    if stored_uri.startswith("file://"):
        from urllib.parse import urlparse as _up

        raw = _up(stored_uri).path
        if raw.startswith("/") and len(raw) > 3 and raw[2] == ":":
            raw = raw[1:]
        p = Path(raw)
    else:
        p = Path(stored_uri)
    if not p.is_file():
        raise ApiError(
            status.HTTP_410_GONE,
            "trial_pipeline_file_no_longer_exists_on",
            "trial pipeline file no longer exists on disk",
        )
    return FileResponse(
        path=str(p),
        media_type="application/octet-stream",
        filename=f"{safe}.pkl",
    )


_EXPORT_FORMATS = (
    "python_script",
    "notebook",
    "training_notebook",
    "joblib",
    "pickle",
    "onnx",
    "mlflow",
    "bundle",
    "kit",
)

_EXPORT_MEDIA_TYPES = {
    "python_script": "text/x-python",
    "notebook": "application/x-ipynb+json",
    "training_notebook": "application/x-ipynb+json",
    "joblib": "application/octet-stream",
    "pickle": "application/octet-stream",
    "onnx": "application/octet-stream",
    "mlflow": "application/zip",
    "bundle": "application/zip",
    "kit": "application/zip",
}


def _export_filename(export_format: str, safe_model_id: str) -> str:
    """Per-format download filename (matches the design doc's §6 contract)."""
    return {
        "python_script": f"{safe_model_id}_export.py",
        "notebook": f"{safe_model_id}_export.ipynb",
        "training_notebook": f"{safe_model_id}_training.ipynb",
        "joblib": f"{safe_model_id}.joblib",
        "pickle": f"{safe_model_id}.pickle",
        "onnx": f"{safe_model_id}.onnx",
        "mlflow": f"{safe_model_id}_mlflow_model.zip",
        "bundle": f"{safe_model_id}_bundle.zip",
        "kit": f"{safe_model_id}_kit.zip",
    }[export_format]


@router.get("/runs/{run_id}/trials/{trial_id}/export/onnx/support")
def onnx_export_support(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Whether this trial can be downloaded as ONNX, and if not, why (coded).

    Cheap: it compiles the preprocessing and checks the model, without
    converting or running anything, so the download menu can disable the
    option with the reason instead of promising a file that answers 422.
    """
    from pycaret_server.errors import coded_params
    from pycaret_server.exports import OnnxNotSupportedError, build_export_context

    r, t = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    if not t.stored_path:
        return {"supported": False, "code": "trial_has_no_stored_pipeline_older_runs", "params": {}}
    try:
        ctx = build_export_context(r, t, db)
    except FileNotFoundError:
        return {"supported": False, "code": "trial_pipeline_file_no_longer_exists_on", "params": {}}
    db.close()
    from pycaret_server.exports import onnx_export

    try:
        onnx_export.support(ctx)
    except OnnxNotSupportedError as exc:
        code, params = coded_params(exc)
        return {"supported": False, "code": code or "invalid_request", "params": params}
    return {"supported": True, "code": None, "params": {}}


@router.get("/runs/{run_id}/trials/{trial_id}/export/{export_format}")
def export_trial(
    run_id: str,
    trial_id: str,
    export_format: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    target: str | None = None,
):
    """Export a trial's fitted pipeline in one of the additional formats.

    Additive alongside the pre-existing ``.../download`` endpoint (which
    keeps serving the raw cloudpickle artifact unchanged). ``export_format``:

    - ``python_script`` — standalone runnable inference script (``.py``)
    - ``notebook``      — Jupyter notebook with narrated cells (``.ipynb``);
      422 without the ``notebook`` extra
    - ``joblib``        — canonical ``joblib.dump`` bytes (``.joblib``)
    - ``onnx``          — best-effort ONNX conversion (422 if the model
      family isn't convertible, e.g. XGBoost/LightGBM/CatBoost/PyOD/sktime)
    - ``mlflow``        — MLflow model-directory format, zipped (see
      ``pycaret_server.exports.mlflow_export`` for why this doesn't import
      the ``mlflow`` package — it's on ``docs/revamp/KILL_LIST.md``)
    - ``bundle``        — the portable model bundle: pipeline + script +
      pinned requirements + input schema + ONNX (when convertible) +
      README, zipped. The single call that replaces reassembling the
      others by hand.
    - ``pickle``        — plain ``pickle`` bytes of the fitted pipeline
    - ``kit``           — deployment kit: the bundle plus a FastAPI serving
      app, Dockerfile and platform manifests. Requires ``?target=`` one of
      ``docker | aws-ecs | aws-sagemaker | azure-containerapps |
      gcp-cloudrun | kubernetes``.

    ``joblib`` / ``pickle`` / ``onnx`` / ``bundle`` are the "download the
    model as-is" formats.

    Trust warning: only load or deploy kits and models you trust --
    ``pipeline.joblib`` / the pickle execute code on load. The generated
    serving app has no authentication; the kit README says to put it behind
    an authenticating gateway.

    Optional-dependency failures answer 422 with the ``pip install`` hint,
    never 500: "this deployment can't produce that" is a different fact
    from "the server broke", and the caller can act on the first one.
    """
    from fastapi import Response

    from pycaret_server.exports import (
        ExportDependencyError,
        OnnxNotSupportedError,
        build_export_context,
    )

    if export_format not in _EXPORT_FORMATS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_export_format_export_format_must_be",
            f"unknown export_format {export_format!r}; must be one of {_EXPORT_FORMATS}",
            export_format=export_format,
            export_formats=_EXPORT_FORMATS,
        )

    r, t = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    if export_format == "kit":
        from pycaret_server.exports.kit import KIT_TARGETS

        if target not in KIT_TARGETS:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "format_kit_requires_target_one_of_kit",
                f"format=kit requires ?target= one of {KIT_TARGETS}; got {target!r}",
                kit_targets=KIT_TARGETS,
                target=target,
            )

    if not t.stored_path:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "trial_has_no_stored_pipeline_older_runs",
            "trial has no stored pipeline (older runs predate trial-level artifacts)",
        )

    try:
        ctx = build_export_context(r, t, db)
    except FileNotFoundError as exc:
        raise ApiError(
            status.HTTP_410_GONE,
            "trial_pipeline_file_no_longer_exists_on",
            "trial pipeline file no longer exists on disk",
        ) from exc

    # The context is self-contained: rendering and sending need no connection.
    model_id = t.model_id
    db.close()

    if export_format == "python_script":
        from pycaret_server.exports import python_script

        content: bytes | str = python_script.render(ctx)
    elif export_format == "notebook":
        from pycaret_server.exports import notebook

        try:
            content = notebook.render(ctx)
        except ExportDependencyError as exc:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_request", str(exc)
            ) from exc
    elif export_format == "training_notebook":
        from pycaret_server.exports import training_notebook

        try:
            content = training_notebook.render(ctx)
        except ExportDependencyError as exc:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_request", str(exc)
            ) from exc
    elif export_format == "joblib":
        from pycaret_server.exports import joblib_export

        content = joblib_export.render(ctx)
    elif export_format == "pickle":
        from pycaret_server.exports import joblib_export

        content = joblib_export.render_pickle(ctx)
    elif export_format == "kit":
        from pycaret_server.exports import kit

        content = kit.render(ctx, target or "")
    elif export_format == "onnx":
        from pycaret_server.exports import onnx_export

        try:
            content = onnx_export.render(ctx)
        except OnnxNotSupportedError as exc:
            raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc
    elif export_format == "mlflow":
        from pycaret_server.exports import mlflow_export

        content = mlflow_export.render(ctx)
    else:  # "bundle"
        from pycaret_server.exports import bundle

        content = bundle.render(ctx)

    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in model_id) or "trial"
    filename = _export_filename(export_format, safe)
    body = content.encode("utf-8") if isinstance(content, str) else content
    return Response(
        content=body,
        media_type=_EXPORT_MEDIA_TYPES[export_format],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/runs/{run_id}/trials/{trial_id}/promote-suggestion")
def promote_suggestion(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """The name to promote this trial under: project + algorithm (+ recipe), free of clashes."""
    r, t = _trial_access(run_id, trial_id, user, db, "viewer")
    block = model_block(db, pipeline=None, trial=t, run_id=run_id)
    return {"name": suggest_trial_name(db, r, t), "model": block}


@router.post(
    "/runs/{run_id}/trials/{trial_id}/promote",
    status_code=status.HTTP_201_CREATED,
)
def promote_trial(
    run_id: str,
    trial_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Promote a trial — unified Pipeline + RegisteredModel write.

    Pre-session-56 there were two promote paths (Pipeline only, and a
    separately-mounted "register as new version" form). The Phase-7 split
    was leaky: the registry form silently AttributeError'd on real data
    and the two parallel surfaces produced disjoint Pipelines / Registry
    tables. We now do both in one atomic transaction:

    1. Write a Pipeline row (legacy contract for serving + rollback).
    2. Find-or-create a RegisteredModel keyed by ``(workspace_id, name)``;
       write a new RegisteredModelVersion off the trial's bytes; bump the
       RegisteredModel.current_version_id.
    3. Drop a lineage edge run → registered_model_version.

    Pipeline.version and RegisteredModelVersion.version are kept in lock-
    step so the two tables read the same number for the same artifact —
    the user doesn't need to mentally map them.
    """
    r, t = _trial_access(run_id, trial_id, user, db, "editor", loads=True)
    name = clean_model_name(payload.get("name"))
    if t.is_baseline:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "the_baseline_trial_is_a_reference_model",
            "the baseline trial is a reference model and cannot be promoted",
        )
    if t.status != "succeeded":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_status_is_status_only_succeeded_trials",
            f"trial status is {t.status!r}; only succeeded trials can be promoted",
            status_=t.status,
        )
    if not t.stored_path or not t.sha256:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )

    description = body_fields.text(payload, "description")
    tags = body_fields.text_list(payload, "tags")
    notes = body_fields.text(payload, "notes")

    # ── Pipeline (legacy artifact pointer used by predict / rollback)
    prior = db.scalar(
        select(Pipeline)
        .where(
            Pipeline.workspace_id == t.workspace_id,
            Pipeline.name == str(name),
        )
        .order_by(Pipeline.version.desc())
        .limit(1)
    )
    if prior is None:
        family_id = str(uuid.uuid4())
        version = 1
    else:
        family_id = prior.family_id or prior.id
        version = (prior.version or 1) + 1

    pipe = Pipeline(
        workspace_id=t.workspace_id,
        name=str(name),
        description=description,
        tags=tags,
        model_id=t.model_id,
        origin_run_id=run_id,
        stored_path=t.stored_path,
        sha256=t.sha256,
        params=dict(t.params or {}),
        family_id=family_id,
        version=version,
        created_by=user.id,
        # Finding 4: carry the origin Run's PipelineSpec linkage (if any)
        # onto the promoted artifact so a deployed model traces back to
        # its recipe. Both stay None for promotions that didn't originate
        # from a PipelineSpec execution.
        pipeline_spec_id=r.pipeline_spec_id,
        pipeline_spec_version=r.pipeline_spec_version,
    )
    db.add(pipe)
    # Flush so SQLAlchemy generates ``pipe.id`` — the UUID default fires at
    # INSERT time, not at construction, so without this the back-link below
    # would persist NULL and the UI would never show the trial as promoted.
    db.flush()
    t.fitted_pipeline_id = pipe.id

    # ── RegisteredModel + RegisteredModelVersion (governance layer)
    rm = db.scalar(
        select(RegisteredModel).where(
            RegisteredModel.workspace_id == t.workspace_id,
            RegisteredModel.name == str(name),
        )
    )
    if rm is None:
        rm = RegisteredModel(
            workspace_id=t.workspace_id,
            name=str(name),
            description=description,
            tags=tags,
            created_by=user.id,
        )
        db.add(rm)
        db.flush()

    rmv = RegisteredModelVersion(
        registered_model_id=rm.id,
        version=version,  # kept in lock-step with Pipeline.version
        run_id=run_id,
        trial_id=trial_id,
        stored_path=t.stored_path,
        sha256=t.sha256,
        size_bytes=t.size_bytes,
        params=dict(t.params or {}),
        metrics=dict(t.metrics or {}),
        status="staging",
        promoted_by=user.id,
        promoted_at=datetime.now(UTC),
        notes=notes,
    )
    db.add(rmv)
    db.flush()
    from pycaret_server import validation

    # Same gate as every promotion: while independent validation is required a new
    # version (a promoted trial, an hpo best-params fit) is staged, not made current.
    if validation.may_become_current(
        db, workspace_id=t.workspace_id, version=rmv, actor_id=user.id, action="register", label=str(name),
    ):
        rm.current_version_id = rmv.id

    db.commit()
    db.refresh(pipe)
    db.refresh(rmv)

    # ── Lineage (best-effort; logs WARNING on failure, never raises)
    try:
        from pycaret_server.api.connections import record_lineage

        record_lineage(
            db,
            workspace_id=t.workspace_id,
            source_kind="run",
            source_id=run_id,
            target_kind="registered_model_version",
            target_id=rmv.id,
            relation="produced",
            metadata={"trial_id": trial_id, "version": version, "pipeline_id": pipe.id},
        )
    except Exception:  # noqa: BLE001 — defensive: lineage is decorative here
        pass

    return {
        "id": pipe.id,
        "workspace_id": pipe.workspace_id,
        "name": pipe.name,
        "model_id": pipe.model_id,
        "origin_run_id": pipe.origin_run_id,
        "version": pipe.version,
        "family_id": pipe.family_id,
        "stored_path": pipe.stored_path,
        "sha256": pipe.sha256,
        "params": dict(pipe.params or {}),
        "created_at": pipe.created_at,
        # Finding 4: same PipelineSpec linkage as the origin Run, if any.
        "pipeline_spec_id": pipe.pipeline_spec_id,
        "pipeline_spec_version": pipe.pipeline_spec_version,
        # New: registry IDs are surfaced so the UI doesn't need a follow-up call
        # to know where to send the user next ("View on Model registry →").
        "registered_model_id": rm.id,
        "registered_model_version_id": rmv.id,
    }


# ─────────────────────────────────────────────── un-promote


@router.delete(
    "/runs/{run_id}/trials/{trial_id}/promote",
    status_code=status.HTTP_204_NO_CONTENT,
)
def unpromote_trial(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Reverse a previous promote.

    Symmetric with the unified promote: clears the Trial back-link, deletes
    the Pipeline row, AND deletes the matching RegisteredModelVersion. The
    parent RegisteredModel is preserved (other versions may still exist; if
    not, the user can delete it explicitly).

    If a Deployment still references either the Pipeline or the version,
    returns 409 — the user must tear those down first.
    """
    from pycaret_server.db import Deployment

    _r, t = _trial_access(run_id, trial_id, user, db, "editor")
    pipe_id = t.fitted_pipeline_id
    if not pipe_id:
        # Already not promoted — idempotent 204.
        return None

    pipe = db.get(Pipeline, pipe_id)
    if pipe is not None:
        in_use = db.scalar(select(Deployment).where(Deployment.pipeline_id == pipe_id))
        if in_use is not None:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "pipeline_has_active_deployments_delete_those_fir",
                "pipeline has active deployments — delete those first, then withdraw the promotion",
            )

    # Matching RegisteredModelVersion was created off this same Trial.
    rmv = db.scalar(
        select(RegisteredModelVersion).where(RegisteredModelVersion.trial_id == trial_id)
    )
    if rmv is not None:
        in_use_rmv = db.scalar(
            select(Deployment).where(Deployment.registered_model_version_id == rmv.id)
        )
        if in_use_rmv is not None:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "registered_model_version_has_active_deployments",
                "registered model version has active deployments — delete "
                "those first, then withdraw the promotion",
            )

    t.fitted_pipeline_id = None
    if pipe is not None:
        db.delete(pipe)
    if rmv is not None:
        # If this was the parent's current_version_id, clear it first so the
        # FK doesn't dangle. (current_version_id uses ON DELETE SET NULL, but
        # being explicit avoids the post-delete reload weirdness.)
        rm = db.get(RegisteredModel, rmv.registered_model_id)
        if rm is not None and rm.current_version_id == rmv.id:
            rm.current_version_id = None
        db.delete(rmv)
    db.commit()
    return None


# ─────────────────────────────────────────────── follow-on actions
#
# Tune / Ensemble run against an existing trial and land their result as
# a *new trial* in the same Run with ``kind`` set and ``parent_trial_ids``
# back-linking the source (Blend / Stack: ``api/ensembles.py``). No new Run row is
# created — events stream into the source run's existing event channel so
# whatever drawer the user has open keeps updating.


def _spec_data_fields_from_run(run: Run, db: Session) -> dict:
    """Pull the data-resolution slice out of a Run's snapshot.

    The snapshot stores ``data_source_id`` (a FK to ``data_sources``) —
    not the absolute CSV path the orchestrator's ``_load_data`` needs.
    Resolve here so the follow-on worker can re-fit the experiment on the
    same dataset the source compare run used.
    """
    snap = run.snapshot or {}
    out: dict = {}
    if snap.get("sklearn_dataset"):
        out["sklearn_dataset"] = snap["sklearn_dataset"]
    if snap.get("data_inline"):
        out["data_inline"] = snap["data_inline"]
    # Direct path (rare — set explicitly by some tests).
    if snap.get("data_source_path"):
        out["data_source_path"] = snap["data_source_path"]
    # The common path: resolve the DataSource row's ``config.path``.
    elif snap.get("data_source_id"):
        ds = db.get(DataSource, snap["data_source_id"])
        if ds is None:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "data_source_referenced_by_this_run_no",
                "data source referenced by this run no longer exists — cannot "
                "tune or ensemble without the original dataset",
            )
        cfg = ds.config or {}
        path = cfg.get("path") or cfg.get("stored_path")
        if not path:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "data_source_id_has_no_on_disk",
                f"data source {ds.id!r} has no on-disk path",
                id=ds.id,
            )
        out["data_source_path"] = str(path)
    # A path from a snapshot or a row is only used for this run's own
    # workspace: a row forged before the location checks could name another
    # workspace's upload (sdc2).
    if out.get("data_source_path"):
        from pycaret_server.datasources.uploads import authorize_upload

        if not authorize_upload(out["data_source_path"], _workspace_id_for_run(run, db), db=db):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "the_dataset_of_this_run_could_not",
                "the dataset of this run could not be read; upload it again",
            )
    return out


def _experiment_setup(run: Run, db: Session) -> dict:
    """Lookup the source experiment's ``setup_params`` so the worker
    reconstructs the same preprocessing pipeline.

    Run-level overrides recorded on the snapshot (e.g. a Pipeline Studio
    forecast horizon) win over the experiment's own params.
    """
    exp = db.get(Experiment, run.experiment_id)
    base = dict(exp.setup_params or {}) if exp is not None else {}
    return {**base, **dict((run.snapshot or {}).get("setup_params") or {})}


def _workspace_id_for_run(run: Run, db: Session) -> str:
    exp = db.get(Experiment, run.experiment_id)
    if exp is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "experiment_row_missing_for_run",
            "experiment row missing for run",
        )
    proj = db.get(Project, exp.project_id)
    if proj is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "project_row_missing_for_experiment",
            "project row missing for experiment",
        )
    return proj.workspace_id


def _trial_stored_path(trial: Trial) -> str | None:
    """Phase 0-v2: Trial owns its artifact directly."""
    return trial.stored_path


def _uri_to_local_path(uri: str) -> str:
    """Phase 2 helper: turn a stored_path URI into a filesystem path joblib
    can read. Accepts ``file://`` URIs *and* bare absolute paths (for
    backwards-compat with pre-Phase-2 DB rows). For non-local URIs the
    caller is expected to use the ObjectStore directly.
    """
    from pycaret_server.agents.trust import refuse_quarantine

    refuse_quarantine(uri)  # an agent's upload is never read as a model
    if uri.startswith("file://"):
        from urllib.parse import urlparse

        raw = urlparse(uri).path
        if raw.startswith("/") and len(raw) > 3 and raw[2] == ":":
            # Windows: ``file:///C:/foo`` → urlparse path is ``/C:/foo``
            raw = raw[1:]
        return raw
    return uri


def _build_action_spec_from_trial(
    run: Run,
    trial: Trial,
    *,
    action: str,
    action_params: dict,
    db: Session,
) -> TrialActionSpec:
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_cannot_use",
            "trial has no stored pipeline — cannot use as source",
        )
    snap = run.snapshot or {}
    return TrialActionSpec(
        run_id=run.id,
        experiment_id=run.experiment_id,
        workspace_id=_workspace_id_for_run(run, db),
        task=TaskType(snap.get("task") or snap.get("task_type")),
        target=snap.get("target"),
        setup_params=_experiment_setup(run, db),
        action=action,
        action_params=action_params,
        source_stored_paths=[stored],
        source_trial_ids=[trial.id],
        source_model_id=trial.model_id,
        **_spec_data_fields_from_run(run, db),
    )


def _check_action_quota(db: Session, spec: TrialActionSpec, user_id: str) -> None:
    """A tune / bag / boost action is one trial of work: apply the evaluation caps.

    The result Trial row only exists once the action finishes, so admitted
    actions hold their slot through a ``trial_action`` Job until then.
    """
    from pycaret_server import demo
    from pycaret_server.billing.account_limits import admit_run
    from pycaret_server.billing.plans import check_trial_dispatch, reserve_action_slot
    from pycaret_server.config import get_settings

    check_trial_dispatch(
        db,
        spec.workspace_id,
        requested=1,
        use_gpu=bool((spec.setup_params or {}).get("use_gpu")),
    )
    admit_run(db, spec.workspace_id, user_id)
    # A demo workspace also holds a slot job, so its one-at-a-time rule sees
    # the action; the slot's commit persists the demo budget claim.
    is_demo_ws = demo.claim_training(db, spec.workspace_id)
    if get_settings().billing_enabled or is_demo_ws:
        spec.slot_job_id = reserve_action_slot(db, run_id=spec.run_id, requested_by=user_id)


#: Most folds a tune / bag action may ask for.
MAX_ACTION_FOLDS = 20


def _check_int_option(params: dict, name: str, low: int, high: int) -> None:
    """422 unless ``params[name]`` (when given) is a whole number in range."""
    value = params.get(name)
    if value is None:
        params.pop(name, None)
        return
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "run_option_out_of_range",
            f"{name} must be a whole number between {low} and {high}",
            name=name,
            low=low,
            high=high,
        )


def _submit_action(spec: TrialActionSpec) -> None:
    """Hand the action to the executor; release its slot if that fails."""
    try:
        get_orchestrator().submit_trial_action(spec)
    except Exception:
        from pycaret_server.runs.orchestrator import _set_slot_job

        _set_slot_job(spec.slot_job_id, "failed")
        raise


@router.post(
    "/runs/{run_id}/trials/{trial_id}/tune",
    status_code=status.HTTP_202_ACCEPTED,
)
def tune_trial(
    run_id: str,
    trial_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Spawn a hyperparameter-tuning action on a single trial.

    Body knobs:
      * ``n_iter``: search iterations (default 10)
      * ``optimize``: metric to optimise (e.g. ``"Accuracy"`` / ``"R2"``)
      * ``fold``: CV fold override

    Returns 202 immediately; the new trial lands when the worker finishes.
    """
    r, t = _trial_access(run_id, trial_id, user, db, "editor", loads=True)
    if r.status != "succeeded":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_status_is_status_only_succeeded_runs_2",
            f"run status is {r.status!r}; only succeeded runs can be tuned against",
            status_=r.status,
        )
    action_params = _tune_params(payload)
    spec = _build_action_spec_from_trial(r, t, action="tune", action_params=action_params, db=db)
    _check_action_quota(db, spec, user.id)
    _submit_action(spec)
    return {"action": "tune", "run_id": run_id, "source_trial_id": trial_id, "status": "queued"}


def _tune_params(payload: dict) -> dict[str, Any]:
    """The tune knobs of a request body, within the limits Studio specs have."""
    out: dict[str, Any] = {}
    for key, low, high in (
        ("n_iter", MIN_TUNING_ITER, MAX_TUNING_ITER),
        ("fold", MIN_TUNING_FOLDS, MAX_TUNING_FOLDS),
        ("round", 0, 10),
    ):
        value = body_fields.integer(payload, key, ge=low, le=high)
        if value is not None:
            out[key] = value
    optimize = body_fields.text(payload, "optimize", max_length=64)
    if optimize:
        out["optimize"] = optimize
    return out


#: Bounds of the Bagging / Boosting estimator count (mirrored by the web dialog).
MIN_ESTIMATORS = 2
MAX_ESTIMATORS = 200


@router.post(
    "/runs/{run_id}/trials/{trial_id}/ensemble",
    status_code=status.HTTP_202_ACCEPTED,
)
def ensemble_trial(
    run_id: str,
    trial_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Bag or Boost a single trial. Body: ``{method, n_estimators}``."""
    r, t = _trial_access(run_id, trial_id, user, db, "editor", loads=True)
    if r.status != "succeeded":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_status_is_status",
            f"run status is {r.status!r}",
            status_=r.status,
        )
    method = payload.get("method", "Bagging")
    if method not in ("Bagging", "Boosting"):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "method_must_be_bagging_or_boosting",
            "method must be 'Bagging' or 'Boosting'",
        )
    action_params = {"method": method}
    if "n_estimators" in payload:
        try:
            n_estimators = int(payload["n_estimators"])
        except (TypeError, ValueError, OverflowError):
            n_estimators = -1
        if not MIN_ESTIMATORS <= n_estimators <= MAX_ESTIMATORS:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "n_estimators_out_of_range",
                f"n_estimators must be a whole number between {MIN_ESTIMATORS} and {MAX_ESTIMATORS}.",
                min=MIN_ESTIMATORS,
                max=MAX_ESTIMATORS,
            )
        action_params["n_estimators"] = n_estimators
    fold = body_fields.integer(payload, "fold", ge=MIN_TUNING_FOLDS, le=MAX_TUNING_FOLDS)
    if fold is not None:
        action_params["fold"] = fold
    spec = _build_action_spec_from_trial(
        r, t, action="ensemble", action_params=action_params, db=db
    )
    _check_action_quota(db, spec, user.id)
    _submit_action(spec)
    return {
        "action": "ensemble",
        "run_id": run_id,
        "source_trial_id": trial_id,
        "status": "queued",
    }


#: Calibration methods (``sigmoid`` = Platt scaling, fine for small data;
#: ``isotonic`` bends freely and needs more rows).
CALIBRATION_METHODS = ("sigmoid", "isotonic")


@router.post(
    "/runs/{run_id}/trials/{trial_id}/calibrate",
    status_code=status.HTTP_202_ACCEPTED,
)
def calibrate_trial(
    run_id: str,
    trial_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Calibrate a classifier's probabilities as a new trial of the same run.

    A model's "70 %" often does not mean 7 in 10: trees and boosting are
    over- or under-confident. When a decision uses the probability (a
    threshold, an expected value, a "contact the top N" list), calibration
    re-maps it so it matches how often the event really happens. Body:
    ``{method: "sigmoid" | "isotonic"}`` (default ``sigmoid``). Classification
    only; same access, quota and queueing as tune / ensemble.
    """
    r, t = _trial_access(run_id, trial_id, user, db, "editor", loads=True)
    if r.status != "succeeded":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_status_is_status",
            f"run status is {r.status!r}",
            status_=r.status,
        )
    snap = r.snapshot or {}
    if (snap.get("task") or snap.get("task_type")) != "classification":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "calibrate_needs_classification",
            "only classification models give probabilities to calibrate",
        )
    method = payload.get("method", "sigmoid")
    if method not in CALIBRATION_METHODS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "calibrate_method_invalid",
            "method must be 'sigmoid' or 'isotonic'",
        )
    action_params: dict[str, Any] = {"method": method}
    fold = body_fields.integer(payload, "fold", ge=MIN_TUNING_FOLDS, le=MAX_TUNING_FOLDS)
    if fold is not None:
        action_params["fold"] = fold
    spec = _build_action_spec_from_trial(
        r, t, action="calibrate", action_params=action_params, db=db
    )
    _check_action_quota(db, spec, user.id)
    _submit_action(spec)
    return {
        "action": "calibrate",
        "run_id": run_id,
        "source_trial_id": trial_id,
        "status": "queued",
    }


# Blend / Stack across N trials live in ``api/ensembles.py``
# (``POST /runs/{run_id}/ensembles``).


# ─────────────────────────────────────────────── trial annotations


@router.patch("/runs/{run_id}/trials/{trial_id}")
def patch_trial(
    run_id: str,
    trial_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Mutate user-editable fields on a trial — currently just ``notes``.

    Empty string clears the notes; ``None`` (omitted key) leaves them
    unchanged. Returns the updated value so optimistic UIs can confirm.
    """
    _r, t = _trial_access(run_id, trial_id, user, db, "editor")
    if "notes" in payload:
        notes = payload["notes"]
        if notes is not None and not isinstance(notes, str):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "notes_must_be_a_string_or_null",
                "notes must be a string or null",
            )
        t.notes = notes if notes else None
    db.commit()
    db.refresh(t)
    return {"id": t.id, "notes": t.notes}


# ─────────────────────────────────────────────── predict against the trial


@router.post("/runs/{run_id}/trials/{trial_id}/predict")
def predict_trial(
    run_id: str,
    trial_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run inference using *this* trial's pickle — no promotion required.

    Body: ``{"rows": [{col: val, ...}]}``. We load the trial pipeline,
    coerce rows to a DataFrame, and call ``.predict`` (and ``.predict_proba``
    when the estimator supports it). Lets users sanity-check a candidate
    without going through the deploy → predict path.
    """
    _r, t = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    stored = _trial_stored_path(t)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )

    rows = payload.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "rows_must_be_a_non_empty_list",
            "rows must be a non-empty list of dicts",
        )

    try:
        import joblib
        import pandas as pd

        pipe = joblib.load(_uri_to_local_path(stored))
        frame = pd.DataFrame.from_records(rows)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "could_not_coerce_rows_to_dataframe_exc",
            f"could not coerce rows to DataFrame: {exc}",
            exc=exc,
        ) from exc

    from pycaret.core.errors import PredictSchemaError

    from pycaret_server.errors import from_exception
    from pycaret_server.serving import conform_input, predict_typed

    try:
        frame = conform_input(pipe, frame)
        preds = predict_typed(pipe, frame)
    except PredictSchemaError as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "pipeline_predict_failed_exc",
            f"pipeline.predict failed: {exc}",
            exc=exc,
        ) from exc

    out: dict = {"predictions": [_jsonable(v) for v in list(preds)]}
    if hasattr(pipe, "predict_proba"):
        try:
            proba = pipe.predict_proba(frame)
            out["probabilities"] = [[float(p) for p in row] for row in list(proba)]
            classes = getattr(pipe, "classes_", None)
            if classes is not None:
                out["classes"] = [_jsonable(c) for c in list(classes)]
        except Exception:  # noqa: BLE001
            pass
    if hasattr(pipe, "decision_function") and "probabilities" not in out:
        try:
            scores = pipe.decision_function(frame)
            out["scores"] = [_jsonable(v) for v in list(scores)]
        except Exception:  # noqa: BLE001
            pass
    return out


def _jsonable(v):
    """Coerce a single value to a JSON-safe primitive."""
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
        if isinstance(v, np.ndarray):
            return v.tolist()
    except Exception:  # noqa: BLE001
        pass
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


# ─────────────────────────────────────────────── per-fold metrics


@router.get("/runs/{run_id}/trials/{trial_id}/cv")
def trial_cv(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    folds: int = 5,
) -> dict:
    """Re-compute cross-validation scores for this trial on demand.

    Uses the fitted Pipeline + the run's holdout dataset + the snapshot's
    seed so results are repeatable. ``folds`` defaults to 5; capped at 10
    to keep the request bounded. Returns per-fold scores for the metrics
    sklearn knows for the task.
    """
    from pycaret_server.api.plots import _resolve_run_task, load_run_frame

    folds = max(2, min(folds, 10))

    r, t = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    stored = _trial_stored_path(t)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    task = _resolve_run_task(r)
    snap = r.snapshot or {}
    df = load_run_frame(r, db)
    if df is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "could_not_load_the_holdout_dataset_to",
            "could not load the holdout dataset to score",
        )
    target = snap.get("target")
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            pass
    if not target or target not in df.columns:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_snapshot_is_missing_the_target_column_2",
            "run snapshot is missing the target column",
        )

    try:
        import joblib
        import numpy as np
        from sklearn.model_selection import KFold, StratifiedKFold, cross_validate

        pipe = joblib.load(_uri_to_local_path(stored))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "could_not_reload_pipeline_exc",
            f"could not reload pipeline: {exc}",
            exc=exc,
        ) from exc

    y = df[target]
    X = df.drop(columns=[target])
    seed = int(snap.get("session_id") or 0)
    if task == "classification":
        scoring = ["accuracy", "f1_weighted", "precision_weighted", "recall_weighted"]
        cv = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
    elif task == "regression":
        scoring = ["r2", "neg_mean_absolute_error", "neg_root_mean_squared_error"]
        cv = KFold(n_splits=folds, shuffle=True, random_state=seed)
    else:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "per_fold_cv_not_supported_for_task",
            f"per-fold CV not supported for task {task!r}",
            task=task,
        )

    try:
        result = cross_validate(pipe, X, y, cv=cv, scoring=scoring, n_jobs=1)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "cross_validate_failed_exc",
            f"cross_validate failed: {exc}",
            exc=exc,
        ) from exc

    folds_out = []
    for i in range(folds):
        row: dict = {"fold": i + 1}
        for metric in scoring:
            arr = result.get(f"test_{metric}")
            if arr is not None and i < len(arr):
                # neg_* metrics → flip sign so callers see positive values
                v = float(arr[i])
                if metric.startswith("neg_"):
                    v = -v
                row[metric.replace("neg_", "")] = v
        folds_out.append(row)

    summary: dict = {}
    for metric in scoring:
        arr = result.get(f"test_{metric}")
        if arr is None or len(arr) == 0:
            continue
        v = np.array(arr, dtype=float)
        if metric.startswith("neg_"):
            v = -v
        summary[metric.replace("neg_", "")] = {
            "mean": float(v.mean()),
            "std": float(v.std()),
            "min": float(v.min()),
            "max": float(v.max()),
        }

    return {
        "task": task,
        "folds": folds,
        "scoring": [m.replace("neg_", "") for m in scoring],
        "rows": folds_out,
        "summary": summary,
    }


# ─────────────────────────────────────────────── cohort / slice metrics


def _same_label_space(y: Any, y_test: Any, preds: Any) -> tuple[Any, Any]:
    """Truth and predictions as text labels.

    A model saved before ``LabelPipeline`` predicts the codes ``0..n-1`` of the
    sorted training classes; map those back when they are not classes themselves.
    """
    import numpy as np
    import pandas as pd

    classes = np.unique(y.dropna())
    out = np.asarray(preds)
    known = set(classes.tolist())
    if not set(np.unique(out).tolist()) <= known and out.dtype.kind in "iuf":
        codes = out.astype(int)
        if len(codes) and codes.min() >= 0 and codes.max() < len(classes):
            out = classes[codes]
    return pd.Series(y_test).astype(str), np.asarray([str(v) for v in out], dtype=object)


@router.get("/runs/{run_id}/trials/{trial_id}/cohorts")
def trial_cohorts(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    column: str | None = None,
    max_groups: int = 12,
) -> dict:
    """Compute per-cohort metrics by slicing the holdout on ``column``.

    Surfaces fairness / segment quality: e.g., "accuracy on Store=A vs B".
    Numeric columns are bucketed into quartiles. Requires the run's
    holdout to be re-loadable (CSV or sklearn dataset).

    Calling without a ``column`` returns just the list of available
    columns so the UI can populate a dropdown without a separate route.
    """
    from pycaret_server.api.plots import _resolve_run_task, load_run_frame

    r, t = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    stored = _trial_stored_path(t)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    task = _resolve_run_task(r)
    snap = r.snapshot or {}
    df = load_run_frame(r, db)
    if df is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "could_not_load_the_holdout_dataset",
            "could not load the holdout dataset",
        )
    target = snap.get("target")
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            pass
    if not target or target not in df.columns:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_snapshot_is_missing_the_target_column_2",
            "run snapshot is missing the target column",
        )

    available = [c for c in df.columns if c != target]
    if not column:
        # Discovery probe — the UI uses this to populate its dropdown.
        return {
            "task": task,
            "column": None,
            "rows": [],
            "available_columns": available,
        }
    if column == target:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "cohort_column_cannot_be_the_target",
            "cohort column cannot be the target",
        )
    if column not in df.columns:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_column_column",
            f"unknown column {column!r}",
            column=column,
        )

    try:
        import joblib
        import numpy as np
        import pandas as pd

        pipe = joblib.load(_uri_to_local_path(stored))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "could_not_reload_pipeline_exc",
            f"could not reload pipeline: {exc}",
            exc=exc,
        ) from exc

    # Re-derive the holdout with the run's own split settings so we score the
    # same rows the run did.
    from pycaret_server.runs.holdout import holdout_split

    y = df[target]
    X = df.drop(columns=[target])
    X_train, X_test, _y_train, y_test, _period = holdout_split(df, target, task, snap)

    # Bucketise numeric columns into quartiles for grouping.
    series = X_test[column]
    if pd.api.types.is_numeric_dtype(series) and series.nunique(dropna=True) > max_groups:
        try:
            buckets = pd.qcut(series, q=4, duplicates="drop")
            grouping = buckets.astype(str)
        except Exception:  # noqa: BLE001
            grouping = series.astype(str)
    else:
        grouping = series.astype(str).fillna("(missing)")

    preds = pipe.predict(X_test)
    if task == "classification":
        y_test, preds = _same_label_space(y, y_test, preds)
    cohorts: list[dict] = []
    if task == "classification":
        from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score

        for value, idx in grouping.groupby(grouping).groups.items():
            sub_y = y_test.loc[idx]
            sub_pred = pd.Series(preds, index=y_test.index).loc[idx]
            if len(sub_y) == 0:
                continue
            cohorts.append(
                {
                    "value": str(value),
                    "n": int(len(sub_y)),
                    "metrics": {
                        "accuracy": float(accuracy_score(sub_y, sub_pred)),
                        "f1": float(f1_score(sub_y, sub_pred, average="weighted", zero_division=0)),
                        "precision": float(
                            precision_score(sub_y, sub_pred, average="weighted", zero_division=0)
                        ),
                        "recall": float(
                            recall_score(sub_y, sub_pred, average="weighted", zero_division=0)
                        ),
                    },
                }
            )
    else:
        from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

        for value, idx in grouping.groupby(grouping).groups.items():
            sub_y = y_test.loc[idx]
            sub_pred = pd.Series(preds, index=y_test.index).loc[idx]
            if len(sub_y) == 0:
                continue
            cohorts.append(
                {
                    "value": str(value),
                    "n": int(len(sub_y)),
                    "metrics": {
                        # One row has no variance to explain.
                        "r2": float(r2_score(sub_y, sub_pred)) if len(sub_y) > 1 else None,
                        "mae": float(mean_absolute_error(sub_y, sub_pred)),
                        "rmse": float(np.sqrt(mean_squared_error(sub_y, sub_pred))),
                    },
                }
            )

    cohorts.sort(key=lambda c: c["n"], reverse=True)
    return {
        "task": task,
        "column": column,
        "rows": cohorts[:max_groups],
        "available_columns": [c for c in X.columns if c != target],
    }


@router.get("/runs/{run_id}/events", response_model=list[EventResponse])
def list_events(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 500,
    after_id: str | None = None,
    tail: bool = False,
) -> list[EventResponse]:
    """List events for a run in emission order.

    ``after_id`` lets a polling client fetch only events it hasn't seen yet.
    ``tail=true`` returns the *latest* ``limit`` events instead of the first
    ``limit`` — used by the live progress card so it always sees the most
    recent activity even if the run has emitted hundreds of events.
    Result is always returned in chronological (ascending) order.
    """
    _run_access(run_id, user, db, "viewer")
    bounded = max(1, min(limit, 5000))
    if tail:
        # Pull the latest N by emitted_at desc, then reverse so the response
        # stays in chronological order (consumers expect [..., latest]).
        q = (
            select(Event)
            .where(Event.run_id == run_id)
            .order_by(Event.emitted_at.desc())
            .limit(bounded)
        )
        rows = list(db.scalars(q).all())
        rows.reverse()
        return [_serialise_event(e) for e in rows]

    q = select(Event).where(Event.run_id == run_id).order_by(Event.emitted_at.asc())
    if after_id:
        anchor = db.get(Event, after_id)
        if anchor is not None:
            q = q.where(Event.emitted_at > anchor.emitted_at)
    q = q.limit(bounded)
    return [_serialise_event(e) for e in db.scalars(q).all()]


@router.post("/runs/{run_id}/wait", response_model=RunResponse)
def wait_for_run(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    timeout_s: float = 30.0,
) -> RunResponse:
    """Block until the run finishes (or timeout). Useful in notebooks + tests;
    the UI uses the WebSocket to stay async."""
    r = _run_access(run_id, user, db, "viewer")
    if r.status in ("succeeded", "failed", "cancelled"):
        return _serialise_run(r, db)
    try:
        get_orchestrator().wait_for(run_id, timeout=timeout_s)
    except Exception:
        # Propagate the run row as-is; status will reflect what actually happened.
        pass
    db.refresh(r)
    return _serialise_run(r, db)


# ---------------------------------------------------------------- WebSocket


@router.websocket("/runs/{run_id}/events/ws")
async def ws_events(websocket: WebSocket, run_id: str) -> None:
    """Live event stream for a run.

    Auth: we accept the token as a query param ``?token=<access_token>`` since
    most browser WebSocket APIs can't set headers. The client fetches the token
    via the normal login/refresh flow and appends it to the URL.

    Protocol: each engine Event is sent as a JSON object. The server sends a
    final ``{"kind": "run.closed"}`` before closing once the run reaches a
    terminal state.
    """
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4401)  # unauthorised
        return
    try:
        payload = decode_token(token)
    except Exception:
        await websocket.close(code=4401)
        return

    # Authorise against the DB. Use a scoped session since WebSocket handlers
    # don't run inside the normal Depends(get_db) lifecycle.
    from pycaret_server.db import get_session

    session = get_session()
    try:
        user = session.get(User, payload.sub)
        if (
            user is None
            or not user.is_active
            or payload.typ != "access"
            or not token_is_current(user, payload)
        ):
            await websocket.close(code=4401)
            return
        from pycaret_server.email_verification import is_pending

        if is_pending(user):
            await websocket.close(code=4403)  # same gate as get_current_user
            return
        from pycaret_server import demo

        if demo.is_expired(user):
            await websocket.close(code=4401, reason=demo.EXPIRED_CODE)
            return
        try:
            _run_access(run_id, user, session, "viewer")
        except HTTPException:
            await websocket.close(code=4403)  # forbidden
            return
    finally:
        session.close()

    await websocket.accept()

    # Redis backend: bridge the worker pods' events into this process BEFORE the
    # stored events are read, so nothing published in between is lost.
    from starlette.concurrency import run_in_threadpool

    from pycaret_server.runs.pubsub import ensure_subscribed

    await run_in_threadpool(ensure_subscribed, run_id)

    # If the run already reached a terminal state before the client subscribed,
    # replay the stored events then close. Otherwise subscribe for live fan-out.
    session = get_session()
    try:
        run = session.get(Run, run_id)
        terminal = run is not None and run.status in ("succeeded", "failed", "cancelled")
        # Always replay stored events first so the client has full history.
        stored = (
            session.scalars(
                select(Event).where(Event.run_id == run_id).order_by(Event.emitted_at.asc())
            ).all()
            if run is not None
            else []
        )
    finally:
        session.close()

    for e in stored:
        await websocket.send_json(
            {
                "kind": e.kind,
                "message": e.message or "",
                "payload": e.payload or {},
                "duration_ms": e.duration_ms,
                "timestamp": e.emitted_at.timestamp(),
                "experiment_id": None,
            }
        )

    if terminal:
        await websocket.send_json({"kind": "run.closed"})
        await websocket.close()
        return

    queue = event_broker.subscribe(run_id)
    try:
        while True:
            item = await queue.get()
            if item is event_broker.END:
                await websocket.send_json({"kind": "run.closed"})
                break
            await websocket.send_json(item)
    except WebSocketDisconnect:
        pass
    finally:
        event_broker.unsubscribe(run_id, queue)
        try:
            await websocket.close()
        except Exception:
            pass
