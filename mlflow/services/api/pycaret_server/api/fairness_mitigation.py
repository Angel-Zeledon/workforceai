"""Bias mitigation applied to a model (reweighing, threshold optimizer), next to the fairness reports.

  GET  /runs/{run}/trials/{trial}/fairness/mitigation   options + earlier mitigations of this model
  POST /runs/{run}/trials/{trial}/fairness/mitigation   apply one (editor); returns before / after

Works on yes/no models and the labelled holdout, like fairness at the decision. A mitigation never
deploys anything and never changes a decision rule: it can add a new `mitigated` model to the run,
which can then be checked again with the fairness reports and chosen by the user.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.fairness import _context
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.fairness import analysis as A
from pycaret_server.fairness import decision_level as D
from pycaret_server.fairness import mitigation as MIT
from pycaret_server.fairness import mitigation_service as svc
from pycaret_server.fairness.cutoff import resolve_cutoff
from pycaret_server.modelmetrics.models import FairnessMitigation
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["bias-mitigation"])


class MitigationRequest(BaseModel):
    method: Literal["reweighing", "threshold_optimizer"]
    column: str = Field(min_length=1, max_length=200, description="The protected column (a column of the data).")
    bins: list[float] | None = Field(default=None, max_length=11, description="Cut points for a numeric column.")
    criterion: Literal["demographic_parity", "equal_opportunity"] | None = Field(
        default=None, description="Threshold optimizer: equal selection rate, or equal true-positive rate."
    )
    positive_class: str | None = Field(default=None, max_length=200, description="The good outcome for the person.")
    threshold: float | None = Field(default=None, ge=0, le=1, description="Cut-off for the original model; omit for the deployment's rule.")
    min_group_rows: int = Field(D.MIN_GROUP_ROWS, ge=10, le=1000)
    save_model: bool = Field(True, description="Threshold optimizer: also save the result as a new model of the run.")


def _brief(row: FairnessMitigation) -> dict[str, Any]:
    r = row.result or {}
    return {
        "id": row.id,
        "method": row.method,
        "criterion": row.criterion,
        "column": (row.attribute or {}).get("column"),
        "new_trial_id": row.new_trial_id,
        "improved": r.get("improved"),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.get(
    "/runs/{run_id}/trials/{trial_id}/fairness/mitigation",
    summary="Bias mitigation options and earlier results of a model",
)
def get_mitigation(run_id: str, trial_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    from pycaret_server.api.runs import _trial_access

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    df, target, task, _snap, _inputs = _context(run, trial, db)
    classes = sorted({str(c) for c in df[target].dropna().unique()}) if task == "classification" else []
    rows = db.scalars(
        select(FairnessMitigation).where(FairnessMitigation.trial_id == trial.id).order_by(FairnessMitigation.created_at.desc()).limit(20)
    )
    return {
        "supported": task == "classification" and len(classes) == 2,
        "methods": list(MIT.METHODS),
        "criteria": list(MIT.CRITERIA),
        "classes": classes,
        "default_positive_class": A.default_positive(classes, df[target]) if len(classes) == 2 else None,
        "candidates": A.candidates(df, target),
        "items": [_brief(r) for r in rows],
        "is_mitigated": trial.kind == "mitigated",
    }


@router.get("/fairness-mitigations/{mitigation_id}", summary="One bias mitigation with its before and after")
def get_one(mitigation_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    from pycaret_server.api.workspaces import _require_access

    row = db.get(FairnessMitigation, mitigation_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "fairness_mitigation_not_found", "bias mitigation not found")
    _require_access(user, db, row.workspace_id)
    return {**(row.result or {}), "id": row.id, "trial_id": row.trial_id}


@router.post(
    "/runs/{run_id}/trials/{trial_id}/fairness/mitigation",
    summary="Apply a bias mitigation to a model",
)
def apply_mitigation(
    run_id: str,
    trial_id: str,
    body: MitigationRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Reweighing refits the model with fairness weights; the threshold optimizer sets a cut-off per group.

    The result compares both on the labelled holdout (the optimizer is fitted on half the rows and
    measured on the other half). A per-group cut-off uses the protected attribute when deciding:
    the result carries a warning to review with your compliance owner.
    """
    import joblib

    from pycaret_server.api.runs import _trial_access, _trial_stored_path, _uri_to_local_path

    s = get_settings()
    enforce_limit(request, "fairness", str(getattr(user, "id", "anon")), s.rate_limit_fairness, s.rate_limit_fairness_window_seconds)
    run, trial = _trial_access(run_id, trial_id, user, db, "editor")
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "trial_has_no_stored_pipeline_artifact", "trial has no stored pipeline artifact")
    ctx = _context(run, trial, db)
    df, target, task, _snap, _inputs = ctx
    classes = sorted({str(c) for c in df[target].dropna().unique()}) if task == "classification" else []
    if task != "classification" or len(classes) != 2:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "fairness_needs_yes_no_model", "the decision-level analysis is for yes/no models")
    cutoff = resolve_cutoff(db, trial, explicit=body.threshold)
    positive = body.positive_class or cutoff.get("positive_class") or A.default_positive(classes, df[target])
    if positive not in classes:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "fairness_unknown_class", f"{positive!r} is not a class of this model",
            positive_class=str(positive),
        )
    try:
        pipe = joblib.load(_uri_to_local_path(stored))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "could_not_reload_pipeline_exc", f"could not reload pipeline: {exc}", exc=exc
        ) from exc
    try:
        return svc.run(
            db, user, run_row=run, trial=trial, ctx=ctx, pipeline=pipe, body=body.model_dump(),
            cutoff=cutoff, classes=classes, positive=str(positive),
        )
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(status.HTTP_400_BAD_REQUEST, "mitigation_failed", f"the mitigation could not be applied: {type(exc).__name__}", reason=type(exc).__name__) from exc
