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
    h, counts, best = _price(db, run, stored, values, None, trial_id)
    threshold = best["threshold"] if body.threshold is None else round(float(body.threshold), 4)
    summary = _summary(h, counts, best, values, threshold)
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
    # Deployments that opted in follow the model's threshold. A rule held for
    # review after a model change is confirmed by saving a decision for the
    # model the deployment serves now.
    for d in db.scalars(select(Deployment).where(Deployment.decision_rule.is_not(None))):
        rule = d.decision_rule or {}
        if rule.get("trial_id") == trial_id or (
            rule.get("needs_review") and d.trial_id == trial_id
        ):
            d.decision_rule = _rule(trial_id, h["positive"], threshold, mode_of(row))
    db.commit()
    db.refresh(row)
    return _out(row)


def _counts(h: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.runs import impact as agg

    out = agg.threshold_counts(h["is_pos"], h["score"])
    out["rank"] = dec.rank_counts(h["is_pos"], h["score"])
    return out


def _price(
    db: Session,
    run: Any,
    stored: str,
    values: dec.Values,
    positive: str | None,
    trial_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Score ``stored`` on the run's holdout: ``(scores, counts, best)`` for ``values``.

    Raises the coded ``ApiError`` of the cause when it cannot be priced.
    """
    from pycaret_server.api.impact import _holdout_frame, _load_pipe, holdout_scores

    df, target, snap = _holdout_frame(run, db)
    pipe = _load_pipe(stored)
    from pycaret_server.api.impact import saved_positive

    # An explicit class wins; else a decision saved before keeps its class, else
    # the run's ``positive_class`` setting, else the default.
    preferred = saved_positive(db, trial_id, snap) if positive is None and trial_id else None
    h = holdout_scores(pipe, df, target, snap, positive, preferred)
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
    return h, counts, best


def _summary(
    h: dict[str, Any],
    counts: dict[str, Any],
    best: dict[str, Any],
    values: dec.Values,
    threshold: float,
) -> dict[str, Any]:
    tp, fp = dec.counts_at(h["is_pos"], h["score"], threshold)
    summary = dec.summarize(counts["n_pos"], counts["n_neg"], tp, fp, threshold, values, best)
    summary["rows_scored"] = h["rows_scored"]
    summary["rows_total"] = h["rows_total"]
    return summary


#: How a rule follows a new model: the most profitable cut-off for the same numbers, or
#: the same share of cases acted on (the person picked their own cut-off).
RULE_MODES = ("recommended", "share")


def mode_of(row: TrialDecision) -> str:
    """``recommended`` when the saved cut-off is the optimizer's, else ``share``."""
    rec = ((row.summary or {}).get("recommended") or {}).get("threshold")
    if rec is not None and abs(float(rec) - float(row.threshold)) < 1e-9:
        return "recommended"
    return "share"


def _rule(
    trial_id: str, positive: str, threshold: float, mode: str = "recommended", **extra: Any
) -> dict[str, Any]:
    out = {
        "trial_id": trial_id,
        "positive_class": positive,
        "threshold": threshold,
        "mode": mode,
    }
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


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
    d.decision_rule = _rule(row.trial_id, row.positive_class, row.threshold, mode_of(row))
    db.commit()
    return {"enabled": True, "decision_rule": d.decision_rule}


def active_rule(d: Deployment) -> dict[str, Any] | None:
    """The deployment's action rule when it applies to the model it serves now, else ``None``.

    Off when the deployment did not opt in, when the rule was saved for another
    model and could not be recalculated (``needs_review``), or is malformed.
    """
    rule = d.decision_rule
    if not rule or rule.get("needs_review") or rule.get("trial_id") != d.trial_id:
        return None
    if rule.get("positive_class") is None or rule.get("threshold") is None:
        return None
    return rule


def apply_rule(d: Deployment, preds: list[dict]) -> dict[str, Any] | None:
    """Add ``decision`` to each prediction row; the rule used, or ``None`` when off.

    Off when the deployment did not opt in, when it now serves a different
    model than the rule was saved for, or when the rows carry no probabilities.
    """
    rule = active_rule(d)
    if rule is None:
        return None
    pos, thr = str(rule["positive_class"]), float(rule["threshold"])
    used = False
    for row in preds:
        probs = row.get("probabilities") if isinstance(row, dict) else None
        if isinstance(probs, dict) and pos in probs:
            row["decision"] = "yes" if float(probs[pos]) >= thr else "no"
            used = True
    return {"positive_class": pos, "threshold": thr} if used else None


def _free_name(df: Any, name: str) -> str:
    while name in df.columns:
        name = f"{name}_predicted"
    return name


def apply_rule_frame(d: Deployment, scored: Any) -> dict[str, str] | None:
    """Add ``decision`` (yes/no) and ``rank`` (1 = most likely) to a scored table, in place.

    The same rule as the online endpoint, for batch files and scheduled lists.
    ``scored`` has ``probability_<class>`` columns (``serving.predict_frame``).
    Returns ``{"decision", "rank", "score"}``: the column names used (a name
    already taken by the data gets ``_predicted``), or ``None`` when off.
    """
    rule = active_rule(d)
    if rule is None:
        return None
    pos, thr = str(rule["positive_class"]), float(rule["threshold"])
    score_col = f"probability_{pos}"
    if score_col not in scored.columns:
        # A class label stored as text may have come back as a number column name.
        match = [c for c in scored.columns if str(c) == score_col]
        if not match:
            return None
        score_col = match[0]
    import pandas as pd

    score = pd.to_numeric(scored[score_col], errors="coerce")
    names = {"decision": _free_name(scored, "decision")}
    scored[names["decision"]] = (score >= thr).map({True: "yes", False: "no"})
    names["rank"] = _free_name(scored, "rank")
    scored[names["rank"]] = score.rank(ascending=False, method="first").astype("Int64")
    names["score"] = str(score_col)
    return names


def form_rule(d: Deployment | None, form_decision: dict[str, Any] | None) -> dict[str, Any] | None:
    """The public form's yes/no: the deployment's action rule wins over the form's own cut-off.

    The form keeps its texts (``yes_text`` / ``no_text``); with no form decision
    the form shows no yes/no, as before.
    """
    if not form_decision:
        return form_decision
    rule = active_rule(d) if d is not None else None
    if rule is None:
        return form_decision
    return {
        **form_decision,
        "positive_class": str(rule["positive_class"]),
        "threshold": float(rule["threshold"]),
    }


# ----------------------------------------------------------- model changes


class _Review(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _same_share(counts: dict[str, Any], target: Any, fallback: float) -> float:
    """The cut-off whose share of cases acted on is closest to ``target`` (ties: stricter)."""
    if not isinstance(target, (int, float)):
        return fallback
    total = int(counts["n_pos"]) + int(counts["n_neg"])
    if total <= 0:
        return fallback
    best_t, best_gap = fallback, None
    for t, tp, fp in dec.candidates(counts):
        gap = abs((tp + fp) / total - float(target))
        if best_gap is None or gap < best_gap - 1e-12 or (abs(gap - best_gap) <= 1e-12 and t > best_t):
            best_t, best_gap = t, gap
    return float(best_t)


def _carry(db: Session, d: Deployment, old: TrialDecision, mode: str, actor_id: str | None) -> dict:
    """Price the old decision's numbers on the new model's holdout and save it for that model."""
    from pycaret_server.api.plots import _resolve_run_task
    from pycaret_server.db import Run

    trial = db.get(Trial, d.trial_id) if d.trial_id else None
    run = db.get(Run, trial.run_id) if trial is not None else None
    if trial is None or run is None or not trial.stored_path:
        raise _Review("decision_model_unknown")
    if _resolve_run_task(run) != "classification":
        raise _Review("decision_needs_yes_no_model")
    try:
        values = dec.clean_values(dict(old.values or {}))
    except ValueError as exc:
        raise _Review("decision_bad_value") from exc
    h, counts, best = _price(db, run, trial.stored_path, values, old.positive_class)
    threshold = (
        _same_share(counts, (old.summary or {}).get("share"), best["threshold"])
        if mode == "share"
        else best["threshold"]
    )
    summary = _summary(h, counts, best, values, threshold)
    summary["recalibrated_from"] = {
        "trial_id": old.trial_id,
        "threshold": old.threshold,
        "mode": mode,
    }
    row = TrialDecision(
        trial_id=trial.id,
        run_id=run.id,
        workspace_id=trial.workspace_id,
        positive_class=h["positive"],
        currency=old.currency,
        threshold=threshold,
        values=dict(old.values or {}),
        summary=summary,
        updated_by=actor_id,
    )
    db.add(row)
    return _rule(trial.id, h["positive"], threshold, mode, status="recalculated")


def recalibrate_rule(
    db: Session,
    d: Deployment,
    *,
    actor_id: str | None = None,
    review: str | None = None,
) -> dict[str, Any] | None:
    """Carry the action rule of ``d`` to the model it serves now; the new rule (not committed).

    Called after a retrain promotion, a challenger promotion or a rollback. The
    rule is never dropped silently: the new model's own saved decision is used
    when it has one; otherwise the same numbers are priced on its holdout,
    keeping the rule's ``mode`` (most profitable cut-off, or the same share of
    cases acted on), and saved as that model's decision. When that is not
    possible the rule stays, is not applied, and carries ``needs_review`` (a
    code) until someone saves a decision for the new model. ``review`` forces
    that outcome (the caller could not tell which model now answers).
    """
    from datetime import UTC, datetime

    rule = d.decision_rule
    if not rule:
        return None
    if review is None and rule.get("trial_id") == d.trial_id and not rule.get("needs_review"):
        return None
    now = datetime.now(UTC).isoformat()
    prev_trial = rule.get("previous_trial_id") if rule.get("needs_review") else rule.get("trial_id")
    prev_thr = rule.get("previous_threshold") if rule.get("needs_review") else rule.get("threshold")
    old = load(db, prev_trial) if prev_trial else None
    mode = rule.get("mode") if rule.get("mode") in RULE_MODES else None
    if mode is None:
        mode = mode_of(old) if old is not None else "recommended"
    history = {
        "previous_trial_id": prev_trial,
        "previous_threshold": prev_thr,
        "recalibrated_at": now,
    }
    try:
        if review is not None:
            raise _Review(review)
        mine = load(db, d.trial_id) if d.trial_id else None
        if mine is not None:
            new_rule = _rule(
                mine.trial_id, mine.positive_class, mine.threshold, mode_of(mine), status="saved"
            )
        elif old is None:
            raise _Review("decision_not_saved_for_model")
        else:
            new_rule = _carry(db, d, old, mode, actor_id)
        new_rule.update(history)
    except (_Review, ApiError) as exc:
        new_rule = {
            **{k: v for k, v in rule.items() if k not in ("status", "needs_review")},
            "trial_id": prev_trial,
            "threshold": prev_thr,
            "mode": mode,
            "needs_review": getattr(exc, "code", None) or "decision_recalc_failed",
            **history,
        }
    except Exception:  # noqa: BLE001 - a model change must not fail on the rule
        import logging

        logging.getLogger(__name__).warning(
            "action rule of deployment %s could not be recalculated", d.id, exc_info=True
        )
        new_rule = {
            **{k: v for k, v in rule.items() if k not in ("status", "needs_review")},
            "trial_id": prev_trial,
            "threshold": prev_thr,
            "mode": mode,
            "needs_review": "decision_recalc_failed",
            **history,
        }
    d.decision_rule = new_rule
    _announce(d, new_rule)
    return new_rule


def describe_change(rule: dict[str, Any] | None) -> str | None:
    """One English sentence for logs and the retrain reason (``None``: nothing changed)."""
    if not rule or not rule.get("recalibrated_at"):
        return None
    before = rule.get("previous_threshold")
    if rule.get("needs_review"):
        return (
            "The action rule could not be recalculated for the new model "
            f"({rule['needs_review']}); it is off until a decision is saved for that model."
        )
    if rule.get("status") == "saved":
        return f"The action rule now uses the cut-off saved for this model: {rule['threshold']:.4f}."
    how = (
        "most profitable cut-off for the same numbers"
        if rule.get("mode") == "recommended"
        else "same share of cases acted on"
    )
    was = f"{before:.4f}" if isinstance(before, (int, float)) else "none"
    return f"The action rule was recalculated for the new model ({how}): cut-off {was} -> {rule['threshold']:.4f}."


def _announce(d: Deployment, rule: dict[str, Any]) -> None:
    """``deployment.decision_rule_recalibrated`` webhook (best effort)."""
    try:
        from pycaret_server.notifications import _fire_webhook

        _fire_webhook(
            "deployment.decision_rule_recalibrated",
            {
                "workspace_id": d.workspace_id,
                "deployment_id": d.id,
                # ``recalculated`` / ``saved``, or ``needs_review``: the rule is off
                # until someone confirms it (``needs_review_code`` says why).
                "status": "needs_review" if rule.get("needs_review") else rule.get("status"),
                "needs_review_code": rule.get("needs_review"),
                "decision_rule": {k: v for k, v in rule.items()},
                "summary": describe_change(rule),
            },
        )
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).debug("decision rule webhook failed", exc_info=True)
