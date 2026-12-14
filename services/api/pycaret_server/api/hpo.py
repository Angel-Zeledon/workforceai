"""Hyperparameter optimization studies.

  GET    /workspaces/{id}/optimization/options             algorithms, pruners, metrics, limits
  GET    /runs/{run}/trials/{trial}/optimization-defaults  the model's default search space (editable)
  POST   /projects/{id}/optimization-studies               create (and start) a study
  GET    /projects/{id}/optimization-studies               list
  GET    /optimization-studies/{id}                        status, budget, best
  DELETE /optimization-studies/{id}                        remove a finished study
  GET    /optimization-studies/{id}/trials                 the trials table
  GET    /optimization-studies/{id}/analysis               history, importance, parallel coordinates, Pareto
  POST   /optimization-studies/{id}/start | cancel | resume
  POST   /optimization-studies/{id}/train-best             train the best configuration as a new trial
  POST   /optimization-studies/{id}/ask                    next candidate (external workers, scripts, agents)
  POST   /optimization-trials/{id}/report                  intermediate value; the answer says whether to stop
  POST   /optimization-trials/{id}/tell                    final value(s), or pruned / failed

A ``model`` study tunes the model of a trial of a run: the server evaluates the candidates by
cross-validation on that run's data. An ``external`` study is for anything that can launch a job
with hyperparameters and read back a metric (custom training jobs, scripts, compute agents): it
asks for candidates and tells the results over the three last routes, in parallel if it likes.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pycaret.core.hpo import study as engine
from pycaret.core.hpo.interface import LAUNCHERS
from pycaret.core.hpo.pruners import PRUNERS
from pycaret.core.hpo.space import HpoSpecError, space_from_registry
from pycaret.core.hpo.study import HARD_MAX_TRIALS, SAMPLERS
from pycaret.core.hpo.tabular import MEASURED, default_direction, metric_options
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import ProjectRole, require_project_role
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import HpoStudy, HpoTrial, Project, Run, Trial, get_db
from pycaret_server.errors import ApiError
from pycaret_server.hpo import limits, runner, service
from pycaret_server.hpo.errors import api_error
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.tuning_limits import DEFAULT_TUNING_FOLDS, MAX_TUNING_FOLDS, MIN_TUNING_FOLDS

router = APIRouter(tags=["optimization"])

_422 = status.HTTP_422_UNPROCESSABLE_CONTENT
TERMINAL = ("completed", "failed", "cancelled")


class StudyCreate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    source_trial_id: str | None = Field(
        default=None, max_length=64, description="Trial whose model is tuned. Omit for an external study."
    )
    spec: dict[str, Any] = Field(
        default_factory=dict,
        description="objectives, constraints, space, sampler, pruner, budget, cv, resource.",
    )
    start: bool = True
    train_best: bool = Field(
        default=False,
        description="Model study with one goal: train the best settings as a new model when the study completes.",
    )
    agent_id: str | None = Field(
        default=None, max_length=64, description="Model study only: run the trials on this compute agent."
    )
    launcher: dict[str, Any] | None = Field(
        default=None, description="External study only: {kind, config} of a registered job launcher."
    )


class ResumeBody(BaseModel):
    max_trials: int | None = Field(default=None, ge=1, le=HARD_MAX_TRIALS, description="New total of trials.")
    timeout_s: int | None = Field(default=None, ge=1, le=6 * 3600)


class ReportBody(BaseModel):
    step: int = Field(ge=0, le=10**9)
    value: float


class TellBody(BaseModel):
    state: Literal["complete", "pruned", "fail"] = "complete"
    values: Any = Field(default=None, description="A number, or one number per objective.")
    metrics: dict[str, float] | None = None
    error: str | None = Field(default=None, max_length=300)


class AskBody(BaseModel):
    worker: str | None = Field(default=None, max_length=64)


class TrainBestBody(BaseModel):
    trial_number: int | None = Field(default=None, ge=0, description="Needed with several objectives.")


# ------------------------------------------------------------------- helpers


def _project(db: Session, user: Any, project_id: str, role: ProjectRole) -> Project:
    return require_project_role(db, user, project_id, role)


def _study(db: Session, user: Any, study_id: str, role: ProjectRole) -> HpoStudy:
    study = db.get(HpoStudy, study_id)
    if study is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "hpo_study_not_found", "study not found")
    require_project_role(db, user, study.project_id, role, not_found="study not found")
    return study


def _trial(db: Session, user: Any, trial_id: str, role: ProjectRole) -> tuple[HpoTrial, HpoStudy]:
    row = db.get(HpoTrial, trial_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "hpo_trial_not_found", "trial not found")
    return row, _study(db, user, row.study_id, role)


def _final_trial(db: Session, study: HpoStudy) -> dict[str, Any] | None:
    if not study.source_run_id:
        return None
    rows = db.scalars(
        select(Trial).where(Trial.run_id == study.source_run_id, Trial.kind == "tuned").order_by(Trial.created_at.desc()).limit(50)
    ).all()
    for t in rows:
        if (t.params or {}).get("_hpo_study_id") == study.id:
            return {"id": t.id, "run_id": t.run_id, "model_id": t.model_id, "metrics": t.metrics or {}}
    return None


def _study_json(db: Session, study: HpoStudy, *, detail: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": study.id,
        "workspace_id": study.workspace_id,
        "project_id": study.project_id,
        "name": study.name,
        "kind": study.kind,
        "status": study.status,
        "stop_reason": study.stop_reason,
        "error_code": study.error_code,
        "error_detail": study.error_detail,
        "source_run_id": study.source_run_id,
        "source_trial_id": study.source_trial_id,
        "model_id": study.model_id,
        "task": study.task,
        "created_at": study.created_at,
        "started_at": service._aware(study.started_at),
        "finished_at": service._aware(study.finished_at),
        "counts": service.counts(db, study.id),
        "objectives": (study.spec or {}).get("objectives", []),
    }
    best = service.best_json(db, study)
    single = len(out["objectives"]) <= 1
    out["best"] = best[0] if single and best else None
    out["pareto_size"] = None if single else len(best)
    if detail:
        spec = {k: v for k, v in (study.spec or {}).items() if k not in ("launcher", "agent_id")}
        out["spec"] = spec
        out["best_trials"] = best
        out["final_trial"] = _final_trial(db, study)
        out["has_launcher"] = bool((study.spec or {}).get("launcher"))
        out["agent_id"] = (study.spec or {}).get("agent_id")
    return out


def _direction_of(metric: str, custom: dict[str, bool] | None) -> str:
    """Default direction: a custom metric's own, else the engine's."""
    if custom and metric in custom:
        return "maximize" if custom[metric] else "minimize"
    return default_direction(metric)


def _workspace_custom(db: Session, workspace_id: str, task: str) -> list[dict[str, Any]]:
    """Expression metrics of the workspace a study could optimise when its source run used them."""
    from pycaret_server.modelmetrics.models import ModelMetric

    rows = db.scalars(
        select(ModelMetric).where(
            ModelMetric.workspace_id == workspace_id,
            ModelMetric.archived_at.is_(None),
            ModelMetric.task.in_(("any", task)),
        )
    )
    return [
        {"metric": m.name, "direction": "maximize" if m.greater_is_better else "minimize", "kind": m.kind}
        for m in rows
    ]


def _run_custom(run: Run | None) -> dict[str, bool]:
    """``{name: greater_is_better}`` of the custom metrics a run was trained with (frozen in its snapshot)."""
    defs = ((run.snapshot or {}).get("custom_metrics") if run is not None else None) or []
    return {str(d["name"]): bool(d.get("greater_is_better", True)) for d in defs if isinstance(d, dict) and d.get("name")}


def _metric_names(task: str | None, extra: set[str] | None = None) -> set[str]:
    names = set(MEASURED) | set(extra or ())
    if task in ("classification", "regression"):
        names |= {m["metric"] for m in metric_options(task)}
        if task == "classification":
            names.add("auto")
    return names


def _default_space_for(task: str | None, model_id: str | None) -> list[dict[str, Any]]:
    if task not in ("classification", "regression") or not model_id:
        return []
    from pycaret.api import catalogue
    from pycaret.core.tasks import TaskType

    container = catalogue.model_containers(TaskType(task)).get(model_id)
    return space_from_registry(container)


def _task_of(run: Run) -> str | None:
    snap = run.snapshot or {}
    return snap.get("task") or snap.get("task_type")


def _source(db: Session, user: Any, project: Project, trial_id: str) -> tuple[Run, Trial]:
    from pycaret_server.agents.trust import require_server_loadable
    from pycaret_server.api.project_access import require_run_role

    t = db.get(Trial, trial_id)
    if t is None or not t.run_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "trial_not_found", "trial not found")
    run, _exp, proj = require_run_role(db, user, t.run_id, "editor")
    if proj.id != project.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "trial_not_found", "trial not found")
    if run.status != "succeeded":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "hpo_run_not_finished",
            "the run of this trial has not finished",
        )
    require_server_loadable(t)
    if _task_of(run) not in ("classification", "regression"):
        raise ApiError(
            _422, "hpo_task_unsupported", "optimization studies tune classification and regression models"
        )
    return run, t


def _complete_raw_spec(
    raw: dict[str, Any], *, task: str | None, space_default: list[dict[str, Any]], custom: dict[str, bool] | None = None
) -> dict[str, Any]:
    """Fill what a beginner leaves out: metric, space, sampler, folds, pruner knobs."""
    spec = dict(raw)
    if not spec.get("objectives") and not spec.get("objective"):
        metric = "auto" if task == "classification" else "R2"
        spec["objectives"] = [{"metric": metric, "direction": "maximize"}]
    else:
        objs = spec.get("objectives") or [spec.get("objective")]
        spec["objectives"] = [
            {**o, "direction": o.get("direction") or _direction_of(str(o.get("metric", "")), custom)}
            for o in objs
            if isinstance(o, dict)
        ]
        spec.pop("objective", None)
    if not spec.get("space"):
        spec["space"] = space_default
    sampler = spec.get("sampler") or {}
    if isinstance(sampler, str):
        sampler = {"name": sampler}
    sampler = dict(sampler)
    sampler.setdefault("name", "tpe" if engine.optuna_available() else "random")
    if len(spec["objectives"]) > 1 and sampler["name"] in ("cmaes", "tpe") and not (spec.get("sampler") or {}):
        sampler["name"] = "nsga2" if engine.optuna_available() else "random"
    elif len(spec["objectives"]) > 1 and sampler["name"] == "cmaes":
        sampler["name"] = "nsga2" if engine.optuna_available() else "random"
    spec["sampler"] = sampler
    if task:
        cv = dict(spec.get("cv") or {})
        cv.setdefault("folds", DEFAULT_TUNING_FOLDS)
        spec["cv"] = cv
        pr = spec.get("pruner")
        if isinstance(pr, str):
            pr = {"name": pr}
        if isinstance(pr, dict) and pr.get("name") == "hyperband":
            pr = dict(pr)
            iterations = spec.get("resource") == "iterations"
            pr.setdefault("min_resource", 10 if iterations else 1)
            pr.setdefault("max_resource", 200 if iterations else cv["folds"])
        if isinstance(pr, dict) and pr.get("name") == "asha" and spec.get("resource") == "iterations":
            pr = dict(pr)
            pr.setdefault("min_resource", 10)
        if pr is not None:
            spec["pruner"] = pr
    return spec


def _check_metrics(spec: engine.StudySpec, task: str | None, extra: set[str] | None = None) -> None:
    allowed = _metric_names(task, extra) if task else None
    for o in spec.objectives:
        if allowed is not None and o.metric not in allowed:
            raise ApiError(_422, "hpo_metric_unknown", f"unknown metric {o.metric[:40]!r}", metric=o.metric[:40])
    names = {o.metric for o in spec.objectives} | set(MEASURED)
    for c in spec.constraints:
        if c.metric not in names and task:
            raise ApiError(
                _422, "hpo_constraint_metric_unknown",
                "a constraint can only use an objective metric or one of fit_time_s, latency_ms, model_size_mb",
                metric=c.metric[:40],
            )
    if task and spec.folds is not None and not MIN_TUNING_FOLDS <= spec.folds <= MAX_TUNING_FOLDS:
        raise ApiError(
            _422, "run_option_out_of_range",
            f"folds must be a whole number between {MIN_TUNING_FOLDS} and {MAX_TUNING_FOLDS}",
            name="folds", low=MIN_TUNING_FOLDS, high=MAX_TUNING_FOLDS,
        )


# -------------------------------------------------------------------- options


@router.get(
    "/workspaces/{workspace_id}/optimization/options",
    summary="Options of optimization studies",
)
def options(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    task: Annotated[Literal["classification", "regression"], Query()] = "classification",
) -> dict[str, Any]:
    """Search algorithms (with availability), pruners, metrics and the account's caps."""
    _require_access(user, db, workspace_id)
    caps = limits.caps_for(db, workspace_id)
    available = set(engine.available_samplers())
    return {
        "samplers": [
            {"name": n, "available": n in available, "multi_objective": n != "cmaes"} for n in SAMPLERS
        ],
        "pruners": list(PRUNERS),
        "resources": list(engine.RESOURCES),
        "metrics": metric_options(task),
        "custom_metrics": _workspace_custom(db, workspace_id, task),
        "measured_metrics": list(MEASURED),
        "param_types": ["float", "int", "categorical", "bool"],
        "limits": {
            "max_trials": caps.max_trials,
            "parallelism": caps.parallelism,
            "timeout_s": caps.timeout_s,
            "active_studies": caps.active_studies,
            "studies": caps.studies,
            "folds": {"default": DEFAULT_TUNING_FOLDS, "min": MIN_TUNING_FOLDS, "max": MAX_TUNING_FOLDS},
            "max_params": 20,
            "max_objectives": engine.MAX_OBJECTIVES,
        },
        "launchers": sorted(LAUNCHERS),
        "defaults": {"max_trials": min(20, caps.max_trials), "parallelism": 1},
    }


@router.get(
    "/runs/{run_id}/trials/{trial_id}/optimization-defaults",
    summary="Default search space of a trial's model",
)
def trial_defaults(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The editable search space the model's registry defines, and sensible starting settings."""
    from pycaret_server.api.project_access import require_run_role

    run, _e, proj = require_run_role(db, user, run_id, "viewer")
    t = db.get(Trial, trial_id)
    if t is None or t.run_id != run_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "trial_not_found", "trial not found")
    task = _task_of(run)
    space = _default_space_for(task, t.model_id)
    metric = "auto" if task == "classification" else "R2"
    return {
        "task": task,
        "model_id": t.model_id,
        "supported": task in ("classification", "regression"),
        "space": space,
        "objectives": [{"metric": metric, "direction": "maximize"}],
        "sampler": "tpe" if engine.optuna_available() else "random",
        "folds": DEFAULT_TUNING_FOLDS,
        "max_trials": min(20, limits.caps_for(db, proj.workspace_id).max_trials),
    }


# -------------------------------------------------------------------- create


@router.post(
    "/projects/{project_id}/optimization-studies",
    status_code=status.HTTP_201_CREATED,
    summary="Create an optimization study",
)
def create_study(
    project_id: str,
    body: StudyCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Create a study that tunes the model of ``source_trial_id`` (or an external one) and start it."""
    project = _project(db, user, project_id, "editor")
    enforce_limit(request, "hpo_create", user.id, 20, 60)
    caps = limits.caps_for(db, project.workspace_id)
    limits.check_can_create(db, project.workspace_id, caps)

    run = trial = None
    task = model_id = None
    if body.source_trial_id:
        run, trial = _source(db, user, project, body.source_trial_id)
        task, model_id = _task_of(run), trial.model_id
        kind = "model"
        raw = _complete_raw_spec(
            body.spec, task=task, space_default=_default_space_for(task, model_id), custom=_run_custom(run)
        )
        if not raw.get("space"):
            raise ApiError(_422, "hpo_no_default_space", "this model has no tunable parameters; give a search space")
    else:
        kind = "external"
        raw = _complete_raw_spec(body.spec, task=None, space_default=[])
        if not raw.get("space"):
            raise ApiError(_422, "hpo_space_invalid", "the search space needs at least one parameter", reason="empty")
        if body.launcher is not None and str(body.launcher.get("kind")) not in LAUNCHERS:
            raise ApiError(_422, "hpo_launcher_unknown", "unknown job launcher", launcher=str(body.launcher.get("kind"))[:40])
        if body.launcher is not None and str(body.launcher.get("kind")) == "scale_backend":
            from pycaret_server.seams import check_scale_launcher_config

            check_scale_launcher_config(body.launcher.get("config") or {})
    try:
        spec = engine.parse_spec(raw)
    except HpoSpecError as exc:
        raise api_error(exc) from exc
    _check_metrics(spec, task, set(_run_custom(run)))
    limits.check_budget(caps, spec)

    stored = spec.to_json()
    if spec.pruner.get("name") == "hyperband":
        stored["pruner"] = dict(raw["pruner"])
    if kind == "external" and body.launcher:
        stored["launcher"] = {
            k: body.launcher[k] for k in ("kind", "config", "trial_timeout_s") if k in body.launcher
        }
    if body.train_best and kind == "model" and len(spec.objectives) == 1:
        stored["train_best"] = True
    if body.agent_id:
        if kind != "model":
            raise ApiError(_422, "hpo_agent_needs_model", "only a study that tunes a model can run on a compute agent")
        from pycaret_server.agents.service import resolve_agent_for_dispatch

        resolve_agent_for_dispatch(db, project.workspace_id, body.agent_id)
        stored["agent_id"] = body.agent_id
    study = HpoStudy(
        workspace_id=project.workspace_id,
        project_id=project.id,
        created_by=user.id,
        name=(body.name or f"{model_id or 'External'} study").strip()[:200] or "Study",
        kind=kind,
        status="created",
        source_run_id=run.id if run else None,
        source_trial_id=trial.id if trial else None,
        model_id=model_id,
        task=task,
        spec=stored,
    )
    db.add(study)
    db.commit()
    if body.start:
        _start(db, study, caps)
    return _study_json(db, study)


def _start(db: Session, study: HpoStudy, caps: limits.HpoCaps) -> None:
    limits.check_can_activate(db, study.workspace_id, caps, exclude_id=study.id)
    agent_id = (study.spec or {}).get("agent_id")
    if agent_id:
        from pycaret_server.agents.service import resolve_agent_for_dispatch

        resolve_agent_for_dispatch(db, study.workspace_id, agent_id)
        runner.enqueue_agent(db, study, agent_id)
    elif study.kind == "model" or (study.spec or {}).get("launcher"):
        runner.enqueue(db, study)
    else:
        study.status = "running"
        study.started_at = service.now()
        study.finished_at = None
        db.commit()


# ----------------------------------------------------------------------- read


@router.get(
    "/projects/{project_id}/optimization-studies",
    summary="List the optimization studies of a project",
)
def list_studies(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status", max_length=12)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
) -> dict[str, Any]:
    _project(db, user, project_id, "viewer")
    q = select(HpoStudy).where(HpoStudy.project_id == project_id)
    if status_filter:
        q = q.where(HpoStudy.status == status_filter)
    rows = db.scalars(q.order_by(HpoStudy.created_at.desc()).offset(offset).limit(limit)).all()
    return {"items": [_study_json(db, s, detail=False) for s in rows], "limit": limit, "offset": offset}


@router.get("/optimization-studies/{study_id}", summary="Get an optimization study")
def get_study(study_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    study = _study(db, user, study_id, "viewer")
    if study.status == "running":
        service.sweep_stale(db, study.id)
    return _study_json(db, study)


@router.get("/optimization-studies/{study_id}/trials", summary="Trials of an optimization study")
def list_trials(
    study_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    state: Annotated[Literal["running", "complete", "pruned", "fail"] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=HARD_MAX_TRIALS)] = 200,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
) -> dict[str, Any]:
    _study(db, user, study_id, "viewer")
    q = select(HpoTrial).where(HpoTrial.study_id == study_id)
    if state:
        q = q.where(HpoTrial.state == state)
    rows = db.scalars(q.order_by(HpoTrial.number).offset(offset).limit(limit)).all()
    return {"items": [service.trial_json(r) for r in rows], "limit": limit, "offset": offset}


@router.get("/optimization-studies/{study_id}/analysis", summary="Charts data of an optimization study")
def study_analysis(study_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Optimization history, parameter importance, parallel coordinates, intermediate curves and the best / Pareto trials."""
    study = _study(db, user, study_id, "viewer")
    return service.analysis(db, study)


# -------------------------------------------------------------------- control


def _guard_write(request: Request, user: Any) -> None:
    enforce_limit(request, "hpo_write", user.id, 60, 60)


@router.post("/optimization-studies/{study_id}/start", status_code=status.HTTP_202_ACCEPTED, summary="Start a created study")
def start_study(
    study_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    study = _study(db, user, study_id, "editor")
    _guard_write(request, user)
    if study.status != "created":
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_study_not_startable", "only a created study can be started")
    _start(db, study, limits.caps_for(db, study.workspace_id))
    return _study_json(db, study)


@router.post("/optimization-studies/{study_id}/cancel", summary="Stop an optimization study")
def cancel_study(
    study_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """No new trials are started; the ones running finish and keep their results."""
    study = _study(db, user, study_id, "editor")
    _guard_write(request, user)
    if study.status in TERMINAL:
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_study_finished", "the study already finished")
    study.status = "cancelled"
    study.stop_reason = "cancelled"
    study.finished_at = service.now()
    db.commit()
    return _study_json(db, study)


@router.post(
    "/optimization-studies/{study_id}/resume",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Continue a finished or stopped study",
)
def resume_study(
    study_id: str,
    body: ResumeBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Run more trials from where the study stopped. ``max_trials`` is the new total."""
    study = _study(db, user, study_id, "editor")
    _guard_write(request, user)
    if study.status not in TERMINAL:
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_study_not_finished", "the study is still running")
    caps = limits.caps_for(db, study.workspace_id)
    spec_json = dict(study.spec or {})
    budget = dict(spec_json.get("budget") or {})
    done = service.counts(db, study.id)["total"]
    new_total = body.max_trials or done + 10
    if new_total <= done:
        raise ApiError(
            _422, "hpo_resume_budget", f"max_trials must be above the {done} trials already run", done=done
        )
    budget["max_trials"] = new_total
    if body.timeout_s is not None:
        budget["timeout_s"] = body.timeout_s
    spec_json["budget"] = budget
    try:
        spec = engine.parse_spec({**spec_json, "pruner": spec_json.get("pruner") or {"name": "none"}})
    except HpoSpecError as exc:
        raise api_error(exc) from exc
    limits.check_budget(caps, spec)
    study.spec = spec_json
    service.sweep_stale(db, study.id)
    db.commit()
    _start(db, study, caps)
    return _study_json(db, study)


@router.delete("/optimization-studies/{study_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a study")
def delete_study(study_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    study = _study(db, user, study_id, "editor")
    if study.status in ("queued", "running"):
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_study_active", "stop the study before deleting it")
    db.execute(delete(HpoTrial).where(HpoTrial.study_id == study.id))
    db.delete(study)
    db.commit()


@router.post(
    "/optimization-studies/{study_id}/train-best",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Train the best configuration",
)
def train_best(
    study_id: str,
    body: TrainBestBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Fit the model with the study's best parameters; it lands as a new trial of the source run, ready to register."""
    study = _study(db, user, study_id, "editor")
    _guard_write(request, user)
    return train_best_of(db, study, user.id, body.trial_number)


def train_best_of(db: Session, study: HpoStudy, user_id: str, trial_number: int | None = None) -> dict[str, Any]:
    """Queue the fit of a study's best settings; shared by the endpoint and "train when finished"."""
    from pycaret_server.api.runs import _build_action_spec_from_trial, _check_action_quota, _submit_action

    if study.kind != "model" or not study.source_trial_id or not study.source_run_id:
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_study_not_trainable", "only a model study can train its best configuration")
    rows = {r.number: r for r in service.trial_rows(db, study.id)}
    best = service.best_json(db, study)
    if trial_number is not None:
        row = rows.get(trial_number)
        if row is None or row.state != "complete" or not row.feasible:
            raise ApiError(status.HTTP_409_CONFLICT, "hpo_no_best_trial", "that trial cannot be trained")
        params = dict(row.params)
    elif len(best) == 1:
        params = dict(best[0]["params"])
    elif not best:
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_no_best_trial", "the study has no finished feasible trial yet")
    else:
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_choose_trial", "this study has several best trials; choose one", count=len(best))
    run = db.get(Run, study.source_run_id)
    trial = db.get(Trial, study.source_trial_id)
    if run is None or trial is None:
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_source_missing", "the trial this study tunes no longer exists")
    folds = (study.spec or {}).get("cv", {}).get("folds")
    action_params: dict[str, Any] = {"params": params, "study_id": study.id}
    if folds:
        action_params["fold"] = int(folds)
    spec = _build_action_spec_from_trial(run, trial, action="hpo_fit", action_params=action_params, db=db)
    _check_action_quota(db, spec, user_id)
    _submit_action(spec)
    return {"action": "hpo_fit", "run_id": run.id, "source_trial_id": trial.id, "params": params, "status": "queued"}


# ------------------------------------------------------------ ask / report / tell


def _external_ok(study: HpoStudy) -> None:
    if study.status in ("failed",):
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_study_finished", "the study already finished")


@router.post("/optimization-studies/{study_id}/ask", summary="Ask for the next candidate")
def ask_trial(
    study_id: str,
    body: AskBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Returns ``{trial}`` with the hyperparameters to try, or ``{trial: null, stop_reason}``.

    Several workers may ask at once, up to the study's parallelism.
    """
    study = _study(db, user, study_id, "editor")
    enforce_limit(request, "hpo_ask", user.id, 600, 60)
    _external_ok(study)
    if study.status in ("completed", "cancelled"):
        return {"trial": None, "stop_reason": study.stop_reason or study.status}
    if study.status == "created":
        limits.check_can_activate(db, study.workspace_id, limits.caps_for(db, study.workspace_id), exclude_id=study.id)
    row, reason = service.ask(db, study, worker=body.worker or user.id[:8], enforce_parallelism=True)
    if row is None:
        service.maybe_complete(db, study)
        return {"trial": None, "stop_reason": reason}
    return {"trial": service.trial_json(row), "stop_reason": None}


@router.post("/optimization-trials/{trial_id}/report", summary="Report an intermediate value")
def report_trial(
    trial_id: str,
    body: ReportBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Store ``value`` at ``step``. ``should_prune`` true means: stop this job and tell ``pruned``."""
    row, _study_row = _trial(db, user, trial_id, "editor")
    enforce_limit(request, "hpo_report", user.id, 3000, 60)
    return {"should_prune": service.report(db, row, body.step, body.value)}


@router.post("/optimization-trials/{trial_id}/tell", summary="Report the result of a candidate")
def tell_trial(
    trial_id: str,
    body: TellBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    row, _study_row = _trial(db, user, trial_id, "editor")
    enforce_limit(request, "hpo_tell", user.id, 1200, 60)
    if body.state == "complete":
        if body.values is None:
            raise ApiError(_422, "hpo_values_invalid", "values are required for a finished trial", count=1)
        service.tell(db, row, body.values, body.metrics)
    elif body.state == "pruned":
        service.tell_pruned(db, row)
    else:
        service.tell_failed(db, row, body.error)
    db.refresh(row)
    return service.trial_json(row)

