"""AutoML leaderboard insights, search log, blueprint, compare and challenger quick deploy.

Route surface (all under ``/api/v1``, tag ``automl``):

- ``GET  /automl/limits``                                what a run may ask for (modes, caps, search shape)
- ``GET  /runs/{id}/automl/insights?metric=``            leaderboard columns, frontiers, recommendations
- ``GET  /runs/{id}/automl/log``                         what the search tried and why it stopped
- ``GET  /runs/{id}/automl/compare?trial_ids=a,b,...``   2-6 trials side by side
- ``GET  /runs/{id}/trials/{tid}/blueprint``             the fitted pipeline as a step graph
- ``POST /runs/{id}/trials/{tid}/challenger``            promote (if needed) and add as a challenger

Reading needs the viewer role on the project; the challenger needs the editor role
and workspace write access, as the two routes it joins do.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.runs import _run_access, _trial_access
from pycaret_server.auth import CurrentUser
from pycaret_server.automl import blueprint as bp
from pycaret_server.automl import insights, modes, search
from pycaret_server.config import get_settings
from pycaret_server.db import Experiment, Project, Trial, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["automl"])

MIN_COMPARE, MAX_COMPARE = 2, 6


def _trials(db: Session, run_id: str) -> list[Trial]:
    return list(
        db.scalars(select(Trial).where(Trial.run_id == run_id).order_by(Trial.created_at, Trial.id))
    )


@router.get("/automl/limits", summary="What an AutoML run may ask for")
def automl_limits(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    experiment_id: Annotated[str | None, Query(max_length=36)] = None,
    workspace_id: Annotated[str | None, Query(max_length=36)] = None,
) -> dict[str, Any]:
    """Modes, the account caps on models and minutes, and the search shape.

    Pass ``experiment_id`` or ``workspace_id`` to get the caps of that workspace;
    without either only the install's search shape is returned (no caps).
    """
    from pycaret_server.api.project_access import require_project_role
    from pycaret_server.api.workspaces import _require_access
    from pycaret_server.runs.dispatch import automl_caps

    caps: tuple[int | None, int | None] = (None, None)
    if workspace_id and not experiment_id:
        _require_access(user, db, workspace_id)
        caps = automl_caps(db, workspace_id)
    if experiment_id:
        exp = db.get(Experiment, experiment_id)
        project = db.get(Project, exp.project_id) if exp is not None else None
        if exp is None or project is None:
            raise ApiError(404, "experiment_not_found", "experiment not found")
        require_project_role(db, user, project.id, "viewer")
        caps = automl_caps(db, project.workspace_id)
    return {
        "modes": list(modes.MODES),
        "max_models": {"min": 1, "max": modes.MAX_MODELS_CAP, "cap": caps[0]},
        "max_minutes": {"min": 1, "max": modes.MAX_MINUTES_CAP, "cap": caps[1]},
        "early_stopping": {"patience_min": modes.MIN_PATIENCE, "patience_max": modes.MAX_PATIENCE},
        "search": modes.server_defaults(),
        "quick_folds": modes.QUICK_FOLDS,
    }


@router.get("/runs/{run_id}/automl/insights", summary="Leaderboard insights of a run")
def automl_insights(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    metric: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """Cross-validation vs holdout, training time, latency, size, frontiers and recommendations."""
    run = _run_access(run_id, user, db, "viewer")
    return insights.build(run, _trials(db, run_id), metric)


@router.get("/runs/{run_id}/automl/log", summary="What the AutoML search tried")
def automl_log(
    run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Settings, then per stage each candidate with its score, time and why it stopped."""
    run = _run_access(run_id, user, db, "viewer")
    return search.search_log(run, _trials(db, run_id))


@router.get("/runs/{run_id}/automl/compare", summary="Compare 2 to 6 models of a run")
def automl_compare(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    trial_ids: Annotated[str, Query(description="Comma separated trial ids, 2 to 6")],
) -> dict[str, Any]:
    """Metrics, time, latency and size side by side, with the difference to the first."""
    run = _run_access(run_id, user, db, "viewer")
    ids = list(dict.fromkeys(i.strip() for i in trial_ids.split(",") if i.strip()))
    if not MIN_COMPARE <= len(ids) <= MAX_COMPARE:
        raise ApiError(
            422,
            "automl_compare_count",
            f"pick from {MIN_COMPARE} to {MAX_COMPARE} models to compare",
            min=MIN_COMPARE,
            max=MAX_COMPARE,
        )
    by_id = {t.id: t for t in _trials(db, run_id)}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise ApiError(404, "trial_not_found", "trial not found", trial_id=missing[0])
    task = (run.snapshot or {}).get("task")
    return insights.compare([by_id[i] for i in ids], task)


@router.get("/runs/{run_id}/trials/{trial_id}/blueprint", summary="Blueprint of a trained model")
def trial_blueprint(
    run_id: str,
    trial_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The fitted pipeline as a graph of steps, each with its parameters and columns."""
    settings = get_settings()
    enforce_limit(
        request,
        "automl-blueprint",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_model_report,
        settings.rate_limit_model_report_window_seconds,
    )
    _run, trial = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    if trial.status != "succeeded" or not trial.stored_path:
        raise ApiError(
            409,
            "blueprint_trial_not_ready",
            "the model has not finished training, so it has no blueprint yet",
        )
    from pycaret_server.api.plots import _load_pipeline_artifact

    stored = trial.stored_path
    db.close()
    try:
        pipeline = _load_pipeline_artifact(stored)
        return bp.describe(pipeline)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - an unreadable artifact is a coded 409, not a 500
        raise ApiError(
            409,
            "blueprint_unavailable",
            "the saved model could not be read, so its blueprint cannot be drawn",
        ) from exc


@router.post(
    "/runs/{run_id}/trials/{trial_id}/challenger",
    status_code=201,
    summary="Add a model as a challenger of a deployment",
)
def trial_challenger(
    run_id: str,
    trial_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Promote the trial when it is not promoted yet, then add it to a deployment as a challenger.

    Body: ``{deployment_id, mode?: shadow|split, split_percent?, name?, label?,
    emergency_override?}``. The challenger rules are the usual ones (same input columns,
    evaluation caps, approvals) and so is the independent-validation gate: the promotion
    registers a version through ``promote_trial`` (``validation.may_become_current``: staged,
    not current, while validation is required) and a ``split`` challenger passes
    ``validation.require_validated`` in ``add_challenger`` (an owner's ``emergency_override``
    is passed through). Promoting the challenger later is gated again.
    """
    from pycaret_server.api.challengers import add_challenger
    from pycaret_server.api.runs import promote_trial

    payload = payload or {}
    deployment_id = payload.get("deployment_id")
    if not isinstance(deployment_id, str) or not deployment_id:
        raise ApiError(422, "challenger_deployment_required", "choose the deployment to challenge")
    run, trial = _trial_access(run_id, trial_id, user, db, "editor")
    promoted = False
    if not trial.fitted_pipeline_id:
        from pycaret_server.model_identity import suggest_trial_name

        name = payload.get("name")
        if not isinstance(name, str) or not name.strip():
            name = suggest_trial_name(db, run, trial)
        promote_trial(run_id, trial_id, {"name": name}, user, db)
        db.refresh(trial)
        promoted = True
    body = {
        "pipeline_id": trial.fitted_pipeline_id,
        "mode": payload.get("mode", "shadow"),
        "split_percent": payload.get("split_percent"),
        "label": payload.get("label"),
    }
    if payload.get("emergency_override") not in (None, False):
        body["emergency_override"] = payload["emergency_override"]
    created = add_challenger(deployment_id, body, user, db)
    return {"challenger": created, "pipeline_id": trial.fitted_pipeline_id, "promoted": promoted}
