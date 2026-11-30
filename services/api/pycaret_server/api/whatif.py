"""What-if explorer: change a row's values and watch the prediction; find what would flip it.

  GET  /runs/{run}/trials/{trial}/whatif              features, ranges, holdout sample rows
  POST /runs/{run}/trials/{trial}/whatif/predict      prediction + top reasons for one row
  POST /runs/{run}/trials/{trial}/whatif/sensitivity  prediction against one feature
  POST /runs/{run}/trials/{trial}/whatif/changes      smallest changes that reach a goal

The same four under ``/deployments/{deployment_id}/whatif``. Access is the one
for predicting with the model (a viewer of the run; a member of the
deployment's workspace). Nothing is written: no prediction log, no counters.
Classification and regression only. Rate limited per user (less for demo
accounts); the search is also capped in time and in rows scored.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, Pipeline, Run, Trial, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.whatif import engine

router = APIRouter(tags=["whatif"])

CACHE_TTL_SECONDS = 600
CACHE_SIZE = 8
_cache: OrderedDict[str, tuple[float, engine.Context]] = OrderedDict()
_lock = threading.Lock()


def _cached(key: str) -> engine.Context | None:
    with _lock:
        hit = _cache.get(key)
        if hit is None or time.monotonic() - hit[0] > CACHE_TTL_SECONDS:
            _cache.pop(key, None)
            return None
        _cache.move_to_end(key)
        return hit[1]


def _store(key: str, ctx: engine.Context) -> None:
    with _lock:
        _cache[key] = (time.monotonic(), ctx)
        _cache.move_to_end(key)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _limit(request: Request, user: Any, *, search: bool) -> None:
    s = get_settings()
    is_demo = demo.is_demo(user)
    if search:
        limit = s.rate_limit_whatif_search_demo if is_demo else s.rate_limit_whatif_search
        scope = "whatif-search"
    else:
        limit = s.rate_limit_whatif_demo if is_demo else s.rate_limit_whatif
        scope = "whatif"
    enforce_limit(request, scope, str(user.id), limit, s.rate_limit_whatif_window_seconds)


def _task_or_error(run: Run | None) -> str:
    from pycaret_server.api.plots import _resolve_run_task

    if run is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "whatif_needs_training_data",
            "the data this model was trained on is no longer available",
        )
    task = _resolve_run_task(run)
    if task not in engine.TASKS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "whatif_not_available_for_task",
            f"the what-if explorer does not cover {task!r} models",
            task=task,
        )
    return task


def _build(run: Run, trial: Trial | None, pipe: Any, task: str, db: Session) -> engine.Context:
    from pycaret_server.api.impact import _classes, _holdout_frame, _split

    df, target, snap = _holdout_frame(run, db)
    _, X_test, _, y_test = _split(task, df, target, snap)
    classes = _classes(pipe, df[target]) if task == "classification" else None
    priority: list[str] = []
    imp = (trial.explain or {}).get("importance") if trial is not None else None
    if isinstance(imp, list):
        priority = [str(r.get("column")) for r in imp if isinstance(r, dict)]
    return engine.build_context(
        pipe=pipe,
        task=task,
        df=df,
        target=target,
        X_test=X_test,
        y_test=y_test,
        classes=classes,
        priority=priority,
    )


def _trial_context(
    run_id: str, trial_id: str, user: Any, db: Session, request: Request, *, search: bool
) -> engine.Context:
    from pycaret_server.api.impact import _load_pipe
    from pycaret_server.api.runs import _trial_access, _trial_stored_path

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    task = _task_or_error(run)
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    _limit(request, user, search=search)
    key = f"trial:{trial.id}:{trial.sha256 or stored}"
    ctx = _cached(key)
    if ctx is None:
        ctx = _build(run, trial, _load_pipe(stored), task, db)
        _store(key, ctx)
    return ctx


def _deployment_context(
    deployment_id: str, user: Any, db: Session, request: Request, *, search: bool
) -> engine.Context:
    from pycaret_server.api.deployments import _get_internal_deployment, _key_workspace_mismatch
    from pycaret_server.api.workspaces import _require_access
    from pycaret_server.serving import get_registry

    d: Deployment = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    if _key_workspace_mismatch(request, db, d.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "this_api_key_is_bound_to_another",
            "this API key is bound to another workspace",
        )
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )
    pipe_row = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    if pipe_row is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "underlying_pipeline_row_missing_deployment_is_or",
            "underlying pipeline row missing — deployment is orphaned",
        )
    trial = db.scalar(select(Trial).where(Trial.fitted_pipeline_id == pipe_row.id).limit(1))
    run_id = trial.run_id if trial is not None else pipe_row.origin_run_id
    run = db.get(Run, run_id) if run_id else None
    task = _task_or_error(run)
    _limit(request, user, search=search)
    key = f"pipeline:{pipe_row.id}:{pipe_row.sha256 or pipe_row.stored_path}"
    ctx = _cached(key)
    if ctx is None:
        pipe = get_registry().get(d.endpoint_slug, pipe_row.stored_path)
        assert run is not None
        ctx = _build(run, trial, pipe, task, db)
        _store(key, ctx)
    return ctx


# ───────────────────────────────────────────────────────────── shared handlers


def _predict(ctx: engine.Context, payload: dict) -> dict[str, Any]:
    row = engine.coerce_row(ctx, payload.get("row"))
    out = engine.predict_row(ctx, row)
    out["row"] = row
    return out


def _sensitivity(ctx: engine.Context, payload: dict) -> dict[str, Any]:
    row = engine.coerce_row(ctx, payload.get("row"))
    positive = payload.get("positive_class")
    return engine.sensitivity(
        ctx, row, payload.get("feature"), positive if isinstance(positive, str) else None
    )


def _changes(ctx: engine.Context, payload: dict) -> dict[str, Any]:
    row = engine.coerce_row(ctx, payload.get("row"))
    features = engine.validate_features(ctx, payload.get("features"))
    goal = engine.parse_goal(ctx, payload.get("goal"))
    s = get_settings()
    return engine.find_changes(
        ctx,
        row,
        features,
        goal,
        max_seconds=s.whatif_search_seconds,
        max_evals=s.whatif_search_max_evals,
    )


# ───────────────────────────────────────────────────────────── trial routes

_T = "/runs/{run_id}/trials/{trial_id}/whatif"


@router.get(_T, summary="What-if explorer: features and sample rows")
def trial_whatif_meta(
    run_id: str,
    trial_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Features (kind, observed range or choices, typical value, whether they may be
    suggested as changes) and up to 40 holdout rows to start from."""
    return engine.meta(_trial_context(run_id, trial_id, user, db, request, search=False))


@router.post(_T + "/predict", summary="What-if: prediction and top reasons for one row")
def trial_whatif_predict(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row": {feature: value}}``. Missing features take their typical value."""
    return _predict(_trial_context(run_id, trial_id, user, db, request, search=False), payload)


@router.post(_T + "/sensitivity", summary="What-if: prediction against one feature")
def trial_whatif_sensitivity(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row", "feature", "positive_class"?}``: one line, all else fixed."""
    return _sensitivity(_trial_context(run_id, trial_id, user, db, request, search=False), payload)


@router.post(_T + "/changes", summary="What-if: what would have to change")
def trial_whatif_changes(
    run_id: str,
    trial_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row", "features": [1-3 names], "goal"}``. The goal is ``{"class": c}`` or
    ``{"op": "at_least"|"at_most"|"about", "value": n}``. Protected and id-like columns
    are refused. The search is bounded in time and rows; ``truncated`` says if it was cut."""
    return _changes(_trial_context(run_id, trial_id, user, db, request, search=True), payload)


# ───────────────────────────────────────────────────────── deployment routes

_D = "/deployments/{deployment_id}/whatif"


@router.get(_D, summary="What-if explorer for a deployment: features and sample rows")
def deployment_whatif_meta(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Same as the model page, for the model behind a deployment. Workspace members only."""
    return engine.meta(_deployment_context(deployment_id, user, db, request, search=False))


@router.post(_D + "/predict", summary="What-if (deployment): prediction and top reasons")
def deployment_whatif_predict(
    deployment_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row": {feature: value}}``. Nothing is logged."""
    return _predict(_deployment_context(deployment_id, user, db, request, search=False), payload)


@router.post(_D + "/sensitivity", summary="What-if (deployment): prediction against one feature")
def deployment_whatif_sensitivity(
    deployment_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row", "feature", "positive_class"?}``."""
    return _sensitivity(
        _deployment_context(deployment_id, user, db, request, search=False), payload
    )


@router.post(_D + "/changes", summary="What-if (deployment): what would have to change")
def deployment_whatif_changes(
    deployment_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"row", "features": [1-3 names], "goal"}``; see the model-page route."""
    return _changes(_deployment_context(deployment_id, user, db, request, search=True), payload)
