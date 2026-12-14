"""Gains in plain words: who to act on first, and whether the probabilities hold.

  GET /runs/{run_id}/trials/{trial_id}/gains[?positive_class=]

The holdout (never training rows; the newest rows for an out-of-time run)
sorted from the highest score to the lowest and cut into ten equal groups.
For each group: how many rows, how many were really positive, what share of
all positives the groups so far caught, the lift over picking at random, and
the model's average probability next to the observed rate (calibration).
Aggregates only, never rows. Same access as viewing the trial.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["runs"])

#: Groups the sorted holdout is cut into (fewer when there are few rows).
GROUPS = 10
#: Rows per group at least, else fewer groups.
MIN_ROWS_PER_GROUP = 5


def gains_table(is_pos: Any, score: Any, groups: int = GROUPS) -> dict[str, Any]:
    """Cumulative gains, lift and calibration of ``score`` against ``is_pos``."""
    import numpy as np

    y = np.asarray(is_pos, dtype=bool)
    p = np.asarray(score, dtype=float)
    n = len(y)
    positives = int(y.sum())
    base_rate = positives / n if n else None
    k = max(1, min(groups, n // MIN_ROWS_PER_GROUP))
    order = np.argsort(-p, kind="mergesort")
    bounds = np.linspace(0, n, k + 1).round().astype(int)
    rows: list[dict[str, Any]] = []
    caught = 0
    gap = 0.0
    for i in range(k):
        idx = order[bounds[i] : bounds[i + 1]]
        if len(idx) == 0:
            continue
        hit = int(y[idx].sum())
        caught += hit
        rate = hit / len(idx)
        mean_score = float(p[idx].mean())
        gap += abs(mean_score - rate) * len(idx)
        rows.append(
            {
                "share_from": round(float(bounds[i] / n), 4),
                "share_to": round(float(bounds[i + 1] / n), 4),
                "rows": int(len(idx)),
                "positives": hit,
                "rate": rate,
                "mean_score": mean_score,
                "captured": caught / positives if positives else None,
                "lift": rate / base_rate if base_rate else None,
            }
        )
    return {
        "rows": n,
        "positives": positives,
        "base_rate": base_rate,
        "brier": float(np.mean((p - y) ** 2)) if n else None,
        # Average distance, in probability points, between what the model says
        # and what happens (expected calibration error over the groups).
        "calibration_gap": gap / n if n else None,
        "mean_score": float(p.mean()) if n else None,
        "groups": rows,
    }


@router.get("/runs/{run_id}/trials/{trial_id}/gains")
def trial_gains(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    positive_class: Annotated[
        str | None,
        Query(
            max_length=200,
            description=(
                "Class to find. Default: the class of the trial's saved decision, else "
                "the run's positive_class setting, else the rarer of two uneven classes."
            ),
        ),
    ] = None,
) -> dict[str, Any]:
    """Gains, lift and calibration of a classifier on its holdout, by tenth of the rows."""
    from pycaret_server.api.impact import (
        _holdout_frame,
        _load_pipe,
        holdout_scores,
        saved_positive,
    )
    from pycaret_server.api.plots import _resolve_run_task
    from pycaret_server.api.runs import _trial_access, _trial_stored_path
    from pycaret_server.runs.holdout import holdout_period

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    task = _resolve_run_task(run)
    if task != "classification":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "gains_classification_only",
            "gains and lift are for classification models",
        )
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    df, target, snap = _holdout_frame(run, db)
    preferred = None if positive_class else saved_positive(db, trial_id, snap)
    h = holdout_scores(_load_pipe(stored), df, target, snap, positive_class, preferred)
    return {
        "positive_class": h["positive"],
        "classes": h["classes"],
        "rows_scored": h["rows_scored"],
        "rows_total": h["rows_total"],
        "holdout_period": holdout_period(snap, df),
        **gains_table(h["is_pos"], h["score"]),
    }
