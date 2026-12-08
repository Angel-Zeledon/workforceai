"""Decision optimizer: the money value of each outcome, the chosen threshold, the deployment rule.

  GET    /runs/{run_id}/trials/{trial_id}/decision       the saved decision (viewer)
  PUT    /runs/{run_id}/trials/{trial_id}/decision       save values and threshold (editor)
  DELETE /runs/{run_id}/trials/{trial_id}/decision       forget it (editor)
  PUT    /deployments/{deployment_id}/decision           opt a deployment in or out (workspace writer)

Only yes/no (two-class) models. Everything stored is computed on the model's
holdout, never on training rows. A deployment that opted in adds ``decision``
(``yes`` / ``no`` at the chosen threshold) next to each probability.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, Trial, TrialDecision, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.runs import decision as dec

router = APIRouter(tags=["runs"])


class DecisionValues(BaseModel):
    """The person's numbers, all per case unless said otherwise; blank means 0."""

    model_config = ConfigDict(extra="forbid")

    cases: float = Field(description="Cases the model scores per period (e.g. per week).")
    value: float = Field(0, description="Benefit of acting on a real positive (true positive).")
    act_cost: float = Field(0, description="Cost of acting on one case (a false alarm costs this).")
    miss_cost: float = Field(0, description="Cost of a real positive nobody acted on.")
    tn_value: float = Field(0, description="Value of correctly not acting on a negative.")
    success_pct: float = Field(100, description="Percent of acted-on positives where the action works.")
    capacity: float | None = Field(
        None, description="Most cases you can act on per period; blank or 0 means no limit."
    )


class DecisionIn(BaseModel):
    """Body of ``PUT .../decision``."""

    model_config = ConfigDict(extra="forbid")

    currency: str = Field(description="One of USD, EUR, GBP, MXN, COP, ARS, CLP, PEN, BRL.")
    values: DecisionValues
    threshold: float | None = Field(
        None,
        ge=0,
        le=dec.NOBODY,
        description="Probability from which the answer is yes. Omit to take the recommended one.",
    )


class DecisionOut(BaseModel):
    """A saved decision."""

    saved: bool
    trial_id: str | None = None
    positive_class: str | None = None
    currency: str | None = None
    threshold: float | None = None
    values: dict[str, Any] | None = None
    summary: dict[str, Any] | None = Field(
        None, description="Numbers computed on the holdout when it was saved."
    )
    updated_at: str | None = None


class DeploymentDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(description="Add a yes/no `decision` to every prediction row.")


def _out(row: TrialDecision | None) -> dict[str, Any]:
    if row is None:
        return {"saved": False}
    return {
        "saved": True,
        "trial_id": row.trial_id,
        "positive_class": row.positive_class,
        "currency": row.currency,
        "threshold": row.threshold,
        "values": row.values,
        "summary": row.summary,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def load(db: Session, trial_id: str) -> TrialDecision | None:
    """The saved decision of a trial, if any."""
    return db.scalar(select(TrialDecision).where(TrialDecision.trial_id == trial_id))


def _bad(field: str) -> ApiError:
    return ApiError(
        status.HTTP_400_BAD_REQUEST,
        "decision_bad_value",
        f"{field!r} is not a valid amount",
        field=field,
    )


@router.get(
    "/runs/{run_id}/trials/{trial_id}/decision",
    response_model=DecisionOut,
    response_model_exclude_none=True,
    summary="Saved decision of a yes/no model",
)
def get_decision(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The values and threshold saved for this model (`saved: false` when none)."""
    from pycaret_server.api.runs import _trial_access

    _trial_access(run_id, trial_id, user, db, "viewer")
    return _out(load(db, trial_id))


@router.put(
    "/runs/{run_id}/trials/{trial_id}/decision",
    response_model=DecisionOut,
    response_model_exclude_none=True,
    summary="Save the value of each outcome and the chosen threshold",
)
def put_decision(
    run_id: str,
    trial_id: str,
    body: DecisionIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Score the model's holdout, find the best threshold for your numbers and save them.

    Yes/no models only. When `threshold` is omitted the recommended one (highest
    expected profit that fits your capacity) is saved. Editors only.
    """
    from pycaret_server.api.impact import _holdout_frame, _load_pipe, holdout_scores
    from pycaret_server.api.plots import _resolve_run_task
    from pycaret_server.api.runs import _trial_access, _trial_stored_path

    settings = get_settings()
    enforce_limit(
        request,
        "decision",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_decision,
        settings.rate_limit_decision_window_seconds,
    )
    run, trial = _trial_access(run_id, trial_id, user, db, "editor")
    task = _resolve_run_task(run)
    if task != "classification":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "decision_needs_yes_no_model",
            "the decision optimizer is for yes/no models for now",
        )
    if body.currency not in dec.CURRENCIES:
        raise _bad("currency")
    try:
        values = dec.clean_values(body.values.model_dump())
    except ValueError as exc:
        raise _bad(str(exc)) from exc
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    df, target, snap = _holdout_frame(run, db)
    pipe = _load_pipe(stored)
    from pycaret_server.api.impact import saved_positive

    # A decision saved before keeps its class; else the run's setting or the default.
    h = holdout_scores(pipe, df, target, snap, None, saved_positive(db, trial_id, snap))
    if len(h["classes"]) != 2:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "decision_needs_yes_no_model",
            "the decision optimizer is for yes/no models for now",
        )
    counts = _counts(h)
    best = dec.recommend(counts, values)
    if best is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "decision_no_positives",
            "the holdout has no real positives, so no decision can be priced",
        )
    threshold = best["threshold"] if body.threshold is None else round(float(body.threshold), 4)
    tp, fp = dec.counts_at(h["is_pos"], h["score"], threshold)
    summary = dec.summarize(counts["n_pos"], counts["n_neg"], tp, fp, threshold, values, best)
    summary["rows_scored"] = h["rows_scored"]
    summary["rows_total"] = h["rows_total"]
    raw_values = body.values.model_dump()
    row = load(db, trial_id)
    if row is None:
        row = TrialDecision(trial_id=trial_id, run_id=run_id, workspace_id=trial.workspace_id)
        db.add(row)
    row.positive_class = h["positive"]
    row.currency = body.currency
    row.threshold = threshold
    row.values = raw_values
    row.summary = summary
    row.updated_by = getattr(user, "id", None)
    # Deployments that opted in follow the model's threshold.
    for d in db.scalars(select(Deployment).where(Deployment.decision_rule.is_not(None))):
        if (d.decision_rule or {}).get("trial_id") == trial_id:
            d.decision_rule = _rule(trial_id, h["positive"], threshold)
    db.commit()
    db.refresh(row)
    return _out(row)


def _counts(h: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.runs import impact as agg

    out = agg.threshold_counts(h["is_pos"], h["score"])
    out["rank"] = dec.rank_counts(h["is_pos"], h["score"])
    return out


def _rule(trial_id: str, positive: str, threshold: float) -> dict[str, Any]:
    return {"trial_id": trial_id, "positive_class": positive, "threshold": threshold}


@router.delete(
    "/runs/{run_id}/trials/{trial_id}/decision",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Forget the saved decision",
)
def delete_decision(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Delete the saved decision; deployments that used it stop adding `decision`."""
    from pycaret_server.api.runs import _trial_access

    _trial_access(run_id, trial_id, user, db, "editor")
    row = load(db, trial_id)
    if row is not None:
        db.delete(row)
    for d in db.scalars(select(Deployment).where(Deployment.decision_rule.is_not(None))):
        if (d.decision_rule or {}).get("trial_id") == trial_id:
            d.decision_rule = None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/deployments/{deployment_id}/decision",
    summary="Add a yes/no decision to this deployment's predictions",
)
def put_deployment_decision(
    deployment_id: str,
    body: DeploymentDecisionIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Opt in (or out) of `decision` in predictions, at the threshold saved for the model.

    Additive: with it on, each prediction row also has `decision` = `yes`/`no`
    and the response has `decision_rule`. Off by default.
    """
    from pycaret_server.api.deployments import _get_internal_deployment

    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    if not body.enabled:
        d.decision_rule = None
        db.commit()
        return {"enabled": False, "decision_rule": None}
    row = load(db, d.trial_id) if d.trial_id else None
    if row is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "decision_not_saved_for_model",
            "save a decision for this deployment's model first (Impact tab)",
        )
    d.decision_rule = _rule(row.trial_id, row.positive_class, row.threshold)
    db.commit()
    return {"enabled": True, "decision_rule": d.decision_rule}


def apply_rule(d: Deployment, preds: list[dict]) -> dict[str, Any] | None:
    """Add ``decision`` to each prediction row; the rule used, or ``None`` when off.

    Off when the deployment did not opt in, when it now serves a different
    model than the rule was saved for, or when the rows carry no probabilities.
    """
    rule = d.decision_rule
    if not rule or rule.get("trial_id") != d.trial_id:
        return None
    pos, thr = str(rule["positive_class"]), float(rule["threshold"])
    used = False
    for row in preds:
        probs = row.get("probabilities") if isinstance(row, dict) else None
        if isinstance(probs, dict) and pos in probs:
            row["decision"] = "yes" if float(probs[pos]) >= thr else "no"
            used = True
    return {"positive_class": pos, "threshold": thr} if used else None
