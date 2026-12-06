"""Bias and fairness analysis of one trained model, on its holdout only.

  GET  /runs/{run_id}/trials/{trial_id}/fairness   the stored analysis + columns to choose from
  POST /runs/{run_id}/trials/{trial_id}/fairness   analyse the chosen protected attributes and store it

The per-cohort quality table (``/cohorts``) stays as it is; this adds the
disparity measures, small-group and proxy warnings and mitigation hints.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.fairness import analysis as A
from pycaret_server.fairness import metrics as M
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["runs"])

TASKS = ("classification", "regression")


class FairnessColumn(BaseModel):
    column: str = Field(min_length=1, max_length=200, description="Protected attribute (a dataset column).")
    bins: list[float] | None = Field(
        None,
        max_length=11,
        description="Cut points to band a numeric column (e.g. [18, 30, 50]). "
        "Ages are banded automatically when this is empty.",
    )


class FairnessRequest(BaseModel):
    columns: list[FairnessColumn] = Field(
        min_length=1, max_length=A.MAX_ATTRIBUTES, description="One to five protected attributes."
    )
    positive_class: str | None = Field(
        None,
        max_length=200,
        description="Classification only: the outcome counted as the favourable / selected one.",
    )


def _context(run: Any, trial: Any, db: Session) -> tuple[Any, str, str, dict[str, Any], set[str]]:
    from pycaret_server.api.plots import _resolve_run_task, load_run_frame
    from pycaret_server.model_report import facts as report_facts
    from pycaret_server.model_report import facts_other

    task = _resolve_run_task(run)
    if task not in TASKS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fairness_not_available_for_task",
            f"the fairness analysis does not cover {task!r} models",
            task=task,
        )
    snap = run.snapshot or {}
    df = load_run_frame(run, db)
    if df is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "could_not_load_the_holdout_dataset",
            "could not load the holdout dataset",
        )
    target = report_facts._target_of(snap)
    if not target or target not in df.columns:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_snapshot_is_missing_the_target_column_2",
            "run snapshot is missing the target column",
        )
    gone = facts_other.dropped_columns(snap) | {
        str((snap.get("setup_params") or {}).get("_date_column") or "")
    }
    inputs = {str(c) for c in df.columns if c != target and str(c) not in gone}
    return df, target, task, snap, inputs


@router.get("/runs/{run_id}/trials/{trial_id}/fairness")
def get_fairness(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The last stored analysis (or null) and the columns that can be protected attributes."""
    from pycaret_server.api.runs import _trial_access

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    df, target, task, _snap, _inputs = _context(run, trial, db)
    out: dict[str, Any] = {
        "task": task,
        "target": target,
        "analysis": dict(trial.fairness) if trial.fairness else None,
        "candidates": A.candidates(df, target),
        "thresholds": {k: dict(v) for k, v in M.THRESHOLDS.items()},
        "min_group_rows": M.MIN_GROUP_ROWS,
        "max_attributes": A.MAX_ATTRIBUTES,
    }
    if task == "classification":
        classes = sorted({str(c) for c in df[target].dropna().unique()})
        out["classes"] = classes
        out["default_positive_class"] = A.default_positive(classes, df[target]) if classes else None
    return out


@router.post("/runs/{run_id}/trials/{trial_id}/fairness")
def run_fairness(
    run_id: str,
    trial_id: str,
    payload: FairnessRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Analyse the holdout for the chosen protected attributes and store the result.

    Replaces the previous analysis of this model. Nothing is changed in the model:
    the per-group threshold section only describes what a change would do.
    """
    from pycaret_server.api.runs import _trial_access, _trial_stored_path, _uri_to_local_path

    settings = get_settings()
    enforce_limit(
        request,
        "fairness",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_fairness,
        settings.rate_limit_fairness_window_seconds,
    )
    run, trial = _trial_access(run_id, trial_id, user, db, "editor")
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    df, target, task, snap, inputs = _context(run, trial, db)
    seen: set[str] = set()
    specs: list[dict[str, Any]] = []
    for c in payload.columns:
        if c.column == target:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "fairness_column_cannot_be_the_target",
                "the protected attribute cannot be the target column",
            )
        if c.column not in df.columns:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "unknown_column_column",
                f"unknown column {c.column!r}",
                column=c.column,
            )
        if c.column in seen:
            continue
        seen.add(c.column)
        specs.append({"column": c.column, "bins": c.bins})
    if payload.positive_class is not None and task == "classification":
        known = {str(v) for v in df[target].dropna().unique()}
        if payload.positive_class not in known:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "fairness_unknown_class",
                f"{payload.positive_class!r} is not a class of this model",
                positive_class=payload.positive_class,
            )
    try:
        import joblib

        pipe = joblib.load(_uri_to_local_path(stored))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "could_not_reload_pipeline_exc",
            f"could not reload pipeline: {exc}",
            exc=exc,
        ) from exc
    names = getattr(pipe, "feature_names_in_", None)
    if names is not None:  # what the fitted pipeline was given, minus columns it drops
        inputs = {str(c) for c in names}
        from pycaret_server.model_report.facts_other import dropped_columns

        inputs -= dropped_columns(snap)
    try:
        result = A.analyze(
            pipe,
            df,
            target,
            task,
            snap,
            specs,
            positive_class=payload.positive_class,
            inputs=inputs,
            explain=dict(trial.explain or {}),
            total_rows=int(len(df)),
        )
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "pipeline_predict_failed_exc",
            f"pipeline.predict failed: {exc}",
            exc=exc,
        ) from exc
    trial.fairness = result
    db.commit()
    return result
