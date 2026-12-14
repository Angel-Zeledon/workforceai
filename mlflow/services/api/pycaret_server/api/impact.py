"""What a model is worth: the holdout aggregated for the Impact calculator.

  GET /runs/{run_id}/trials/{trial_id}/impact[?positive_class=]

Returns counts per decision threshold (classification) or sums of over- and
under-estimation (regression, forecasting), never rows. The person's own
numbers (value of a catch, cost of a miss) are applied in the browser. Same
access as viewing the trial.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.db import Trial, get_db
from pycaret_server.errors import ApiError
from pycaret_server.runs import decision as dec
from pycaret_server.runs import impact as agg

router = APIRouter(tags=["runs"])

#: Tasks the calculator covers, by the shape of their answer.
_KINDS = {"classification": "classification", "regression": "regression", "time_series": "forecast"}


def _holdout_frame(run: Any, db: Session) -> tuple[Any, str, dict[str, Any]]:
    """The run's data frame, its target column and its snapshot."""
    from pycaret_server.api.plots import load_run_frame

    snap = run.snapshot or {}
    df = load_run_frame(run, db)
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
    return df, str(target), snap


def _split(task: str, df: Any, target: str, snap: dict[str, Any]) -> tuple[Any, Any, Any, Any]:
    """``X_train, X_test, y_train, y_test`` as the engine split them (random, group or
    out-of-time: the run's own validation settings)."""
    from pycaret_server.runs.holdout import holdout_split

    X_train, X_test, y_train, y_test, _period = holdout_split(df, target, task, snap)
    return X_train, X_test, y_train, y_test


def _load_pipe(stored: str) -> Any:
    from pycaret_server.api.runs import _uri_to_local_path

    try:
        import joblib

        return joblib.load(_uri_to_local_path(stored))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "could_not_reload_pipeline_exc",
            f"could not reload pipeline: {exc}",
            exc=exc,
        ) from exc


def _classes(pipe: Any, y_all: Any) -> list[str]:
    """Class names in the order of ``predict_proba`` columns, as text."""
    import numpy as np

    known = [str(c) for c in np.unique(y_all.dropna())]
    raw = getattr(pipe, "classes_", None)
    if raw is None:
        return known
    names = [str(c) for c in list(raw)]
    # A model saved before LabelPipeline lists the codes 0..n-1 of the sorted classes.
    if not set(known) <= set(names) and len(names) == len(known):
        return known
    return names


def _baseline_counts(run_id: str, db: Session, X_test: Any, is_pos: Any, positive: str) -> Any:
    """What the run's baseline (dummy) model does on the holdout: who it acts on."""
    from pycaret_server.api.runs import _trial_stored_path

    base = db.scalar(
        select(Trial).where(Trial.run_id == run_id, Trial.is_baseline.is_(True)).limit(1)
    )
    stored = _trial_stored_path(base) if base is not None else None
    if not stored:
        return None
    try:
        import numpy as np

        pred = np.asarray(_load_pipe(stored).predict(X_test)).astype(str)
        return agg.acted_counts(is_pos, pred == positive)
    except Exception:  # noqa: BLE001 - the baseline is a reference, not a requirement
        return None


def _no_probabilities() -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "impact_needs_probabilities",
        "this model gives no probabilities, so no threshold can be compared",
    )


#: Below this share of the rows the rarer of two classes is the default class to
#: find; closer to even, the second of the sorted labels ("yes", "1", "true").
MINORITY_SHARE = 0.4


def default_positive(classes: list[str], y: Any, preferred: str | None = None) -> str:
    """The class acted on when the request names none (audit H5).

    ``preferred`` is the one the person already chose (a saved decision, or the
    run's ``positive_class`` setting) when it is a class of the model; else the
    rarer of two clearly uneven classes, else the second sorted label; with
    more than two classes, the rarest.
    """
    if preferred is not None and str(preferred) in classes:
        return str(preferred)
    counts = y.astype(str).value_counts()
    rarest = min(classes, key=lambda c: int(counts.get(c, 0)))
    if len(classes) != 2:
        return rarest
    total = int(sum(int(counts.get(c, 0)) for c in classes)) or 1
    return rarest if int(counts.get(rarest, 0)) / total < MINORITY_SHARE else classes[-1]


def saved_positive(db: Session, trial_id: str, snap: dict[str, Any]) -> str | None:
    """The class the person acts on, if already chosen: the trial's saved
    decision, else the run's ``positive_class`` setting."""
    from pycaret_server.db import TrialDecision

    row = db.scalar(select(TrialDecision).where(TrialDecision.trial_id == trial_id))
    if row is not None and row.positive_class:
        return str(row.positive_class)
    value = (snap.get("setup_params") or {}).get("positive_class")
    return str(value) if value is not None else None


def holdout_scores(
    pipe: Any,
    df: Any,
    target: str,
    snap: dict[str, Any],
    positive: str | None,
    preferred: str | None = None,
) -> dict[str, Any]:
    """The holdout (never training rows) scored by ``pipe``: labels and P(positive).

    ``positive`` is the class asked for (checked); without it, ``preferred`` (a
    choice already saved) when it is a class, else :func:`default_positive`.
    At most ``agg.MAX_ROWS`` holdout rows are scored (sampled, and reported).
    """
    import numpy as np

    _, X_test, _, y_test = _split("classification", df, target, snap)
    if not hasattr(pipe, "predict_proba"):
        raise _no_probabilities()
    classes = _classes(pipe, df[target])
    if positive is None:
        positive = default_positive(classes, df[target], preferred)
    if positive not in classes:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "impact_unknown_class",
            f"{positive!r} is not a class of this model",
            positive_class=positive,
        )
    total = len(X_test)
    idx = agg.sample_indices(total)
    X_s, y_s = X_test.iloc[idx], y_test.iloc[idx]
    try:
        proba = np.asarray(pipe.predict_proba(X_s), dtype=float)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "pipeline_predict_failed_exc",
            f"pipeline.predict failed: {exc}",
            exc=exc,
        ) from exc
    if proba.ndim != 2 or proba.shape[1] != len(classes):
        raise _no_probabilities()
    return {
        "X": X_s,
        "is_pos": (y_s.astype(str) == positive).to_numpy(),
        "score": proba[:, classes.index(positive)],
        "classes": classes,
        "positive": positive,
        "rows_scored": len(idx),
        "rows_total": total,
    }


def _classification(
    run_id: str,
    db: Session,
    pipe: Any,
    df: Any,
    target: str,
    snap: dict[str, Any],
    positive: str | None,
    preferred: str | None = None,
) -> dict[str, Any]:
    h = holdout_scores(pipe, df, target, snap, positive, preferred)
    out = agg.threshold_counts(h["is_pos"], h["score"])
    out.update(
        classes=h["classes"],
        positive_class=h["positive"],
        baseline=_baseline_counts(run_id, db, h["X"], h["is_pos"], h["positive"]),
        rank=dec.rank_counts(h["is_pos"], h["score"]),
    )
    return {"rows_scored": h["rows_scored"], "rows_total": h["rows_total"], "classification": out}


def _regression(pipe: Any, df: Any, target: str, snap: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    _, X_test, y_train, y_test = _split("regression", df, target, snap)
    total = len(X_test)
    idx = agg.sample_indices(total)
    X_s, y_s = X_test.iloc[idx], y_test.iloc[idx]
    pred = np.asarray(pipe.predict(X_s), dtype=float)
    naive = np.full(len(y_s), float(np.nanmean(np.asarray(y_train, dtype=float))))
    return {
        "rows_scored": len(idx),
        "rows_total": total,
        "errors": {
            "model": agg.error_sums(y_s, pred),
            "baseline": agg.error_sums(y_s, naive),
            "baseline_kind": "mean",
        },
    }


def _forecast(pipe: Any, df: Any, target: str, snap: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    import pandas as pd

    from pycaret_server.api.model_selection import DEFAULT_FH, time_series_choices
    from pycaret_server.runs.time_series import TimeSeriesDataError, prepare_time_series_frame

    setup = snap.get("setup_params") or {}
    try:
        # The same series the run trained on (gap rule, calendar, total of many series).
        frame = prepare_time_series_frame(df, target, **time_series_choices(setup))
    except TimeSeriesDataError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc
    y = frame[target].astype(float)
    try:
        fh = int(setup.get("fh", DEFAULT_FH))
    except (TypeError, ValueError):
        fh = DEFAULT_FH
    if fh < 1 or len(y) <= fh + 1:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "the_series_is_too_short_for_this",
            "The series is too short for this forecast horizon.",
        )
    y_train, y_test = y.iloc[:-fh], y.iloc[-fh:]
    try:
        from sktime.forecasting.base import ForecastingHorizon

        horizon = ForecastingHorizon(list(range(1, fh + 1)), is_relative=True)
        kwargs: dict[str, Any] = {"fh": horizon}
        exog = frame.drop(columns=[target])
        if exog.shape[1] > 0:
            kwargs["X"] = exog.iloc[-fh:]
        pred = pipe.predict(**kwargs)
        if isinstance(pred, pd.DataFrame):
            pred = pred.iloc[:, 0]
        pred = np.asarray(pred, dtype=float)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "pipeline_predict_failed_exc",
            f"pipeline.predict failed: {exc}",
            exc=exc,
        ) from exc
    naive = np.full(len(y_test), float(y_train.iloc[-1]))
    return {
        "rows_scored": len(y_test),
        "rows_total": len(y_test),
        "errors": {
            "model": agg.error_sums(y_test, pred),
            "baseline": agg.error_sums(y_test, naive),
            "baseline_kind": "naive",
        },
    }


@router.get("/runs/{run_id}/trials/{trial_id}/impact")
def trial_impact(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    positive_class: Annotated[str | None, Query(max_length=200)] = None,
) -> dict[str, Any]:
    """The holdout of one trial, aggregated for the Impact calculator."""
    from pycaret_server.api.plots import _resolve_run_task
    from pycaret_server.api.runs import _trial_access, _trial_stored_path

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    task = _resolve_run_task(run)
    kind = _KINDS.get(task)
    if kind is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "impact_not_available_for_task",
            f"the impact calculator does not cover {task!r} models",
            task=task,
        )
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    df, target, snap = _holdout_frame(run, db)
    pipe = _load_pipe(stored)
    if kind == "classification":
        preferred = None if positive_class else saved_positive(db, trial_id, snap)
        body = _classification(run_id, db, pipe, df, target, snap, positive_class, preferred)
    elif kind == "regression":
        body = _regression(pipe, df, target, snap)
    else:
        body = _forecast(pipe, df, target, snap)
    from pycaret_server.runs.holdout import holdout_period

    # Out-of-time runs say which dates the numbers were measured on.
    return {"task": task, "kind": kind, "holdout_period": holdout_period(snap, df), **body}
