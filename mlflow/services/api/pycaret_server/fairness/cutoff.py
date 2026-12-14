"""The cut-off a fairness check at the decision uses, and where it came from."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, Trial, TrialDecision


def resolve_cutoff(
    db: Session,
    trial: Trial,
    *,
    explicit: float | None = None,
    use_deployment_rule: bool = True,
) -> dict[str, Any]:
    """``{"source", "threshold", "positive_class"}``.

    Order: explicit value, the rule of a deployment serving this trial, the
    threshold saved in the decision optimizer, else the model's own prediction
    (``threshold`` is ``None``).
    """
    if explicit is not None:
        return {"source": "explicit", "threshold": float(explicit), "positive_class": None}
    if use_deployment_rule:
        dep = db.scalars(
            select(Deployment)
            .where(Deployment.trial_id == trial.id, Deployment.decision_rule.is_not(None))
            .order_by(Deployment.created_at.desc())
            .limit(1)
        ).first()
        rule = dict(dep.decision_rule or {}) if dep is not None else {}
        if rule.get("threshold") is not None and str(rule.get("trial_id") or trial.id) == trial.id:
            return {
                "source": "deployment_rule",
                "threshold": float(rule["threshold"]),
                "positive_class": rule.get("positive_class"),
                "deployment_id": dep.id,
            }
    saved = db.scalar(select(TrialDecision).where(TrialDecision.trial_id == trial.id))
    if saved is not None:
        return {
            "source": "saved_decision",
            "threshold": float(saved.threshold),
            "positive_class": saved.positive_class,
        }
    return {"source": "model_default", "threshold": None, "positive_class": None}
