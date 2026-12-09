"""Stable fairness summary of one model version, for reports and evidence packs.

Schema ``mymlflow.fairness.summary`` v1 (documented in the design note and the
docs page "Fairness at the decision"). Additive changes only: new keys may
appear, existing keys keep their type and meaning. The numbers come only from
what is stored (``trials.fairness``, ``trials.fairness_decision``,
``fairness_checks``); nothing is recomputed here.

A registered model version maps to its ``trial_id``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, FairnessCheck, Trial

SCHEMA = "mymlflow.fairness.summary"
SCHEMA_VERSION = 1
HISTORY = 12
LIMITATIONS = [
    "screening_not_legal_determination",
    "holdout_or_recent_decisions_only",
    "protected_attributes_supplied_by_customer",
]
_ORDER = {"flag": 3, "inconclusive": 2, "ok": 1, "insufficient": 0}


def _parity(fair: dict[str, Any] | None) -> dict[str, Any] | None:
    if not fair:
        return None
    return {
        "computed_at": fair.get("computed_at"),
        "positive_class": fair.get("positive_class"),
        "rows_scored": fair.get("rows_scored"),
        "attributes": [
            {
                "column": a.get("column"),
                "overall": a.get("overall"),
                "is_model_input": bool(a.get("is_model_input")),
            }
            for a in fair.get("attributes") or []
        ],
    }


def _decision(dec: dict[str, Any] | None) -> dict[str, Any] | None:
    if not dec:
        return None
    attrs = []
    for a in dec.get("attributes") or []:
        s = a.get("summary") or {}
        attrs.append(
            {
                "column": a.get("column"),
                "kind": a.get("kind"),
                "status": s.get("status"),
                "reference_group": a.get("reference_group"),
                "min_air": s.get("min_air"),
                "min_air_group": s.get("min_air_group"),
                "max_approval_difference": s.get("max_approval_difference"),
                "equal_opportunity_difference": s.get("equal_opportunity_difference"),
                "fpr_difference": s.get("fpr_difference"),
                "groups_compared": s.get("groups_compared"),
                "flags": list(s.get("flags") or []),
            }
        )
    test = dec.get("test_only")
    return {
        "computed_at": dec.get("computed_at"),
        "status": dec.get("status"),
        "cutoff": dict(dec.get("cutoff") or {}),
        "favourable": dec.get("favourable"),
        "positive_class": dec.get("positive_class"),
        "rows_scored": dec.get("rows_scored"),
        "test_only": None
        if not test
        else {
            "data_source_id": test.get("data_source_id"),
            "columns": list(test.get("columns") or []),
            "matched_rows": test.get("matched_rows"),
            "match_rate": test.get("match_rate"),
        },
        "attributes": attrs,
    }


def _monitoring(db: Session, trial: Trial) -> dict[str, Any] | None:
    dep_ids = [
        d
        for d in db.scalars(select(Deployment.id).where(Deployment.trial_id == trial.id)).all()
    ]
    if not dep_ids:
        return None
    base = FairnessCheck.deployment_id.in_(dep_ids)
    total = db.scalar(select(func.count()).select_from(FairnessCheck).where(base)) or 0
    if not total:
        return None
    rows = db.scalars(
        select(FairnessCheck).where(base).order_by(FairnessCheck.created_at.desc()).limit(HISTORY)
    ).all()
    latest = rows[0]
    return {
        "deployment_id": latest.deployment_id,
        "latest_check_at": latest.created_at.isoformat() if latest.created_at else None,
        "status": latest.status,
        "checks_stored": int(total),
        "history": [
            {
                "at": r.created_at.isoformat() if r.created_at else None,
                "status": r.status,
                "n_flags": len(r.flags or []),
            }
            for r in rows
        ],
        "_flags": list(latest.flags or []),
    }


def build_summary(db: Session, trial: Trial) -> dict[str, Any]:
    """The stable summary of ``trial``'s fairness evidence."""
    parity = _parity(trial.fairness)
    decision = _decision(trial.fairness_decision)
    monitoring = _monitoring(db, trial)
    flags: list[dict[str, Any]] = []
    if decision:
        for a in decision["attributes"]:
            for f in a["flags"]:
                flags.append({"assessment": "decision_level", "attribute": a["column"], **f})
    mon_flags = monitoring.pop("_flags") if monitoring else []
    for f in mon_flags:
        flags.append({"assessment": "monitoring", **f})
    statuses = []
    if decision and decision["status"]:
        statuses.append(decision["status"])
    if monitoring:
        statuses.append(monitoring["status"])
    if parity:
        worst = [a["overall"] for a in parity["attributes"]]
        statuses.append("flag" if "risk" in worst else "inconclusive" if "review" in worst else "ok")
    status_ = max(statuses, key=lambda s: _ORDER.get(s, 0)) if statuses else "not_assessed"
    advisory: list[str] = []
    if status_ == "flag":
        advisory += ["review_cutoff", "check_labels", "human_review"]
    elif status_ == "inconclusive":
        advisory += ["collect_more_data"]
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": {
            "trial_id": trial.id,
            "run_id": trial.run_id,
            "task": (trial.fairness or {}).get("task") or ("classification" if decision else None),
            "target": (trial.fairness or {}).get("target"),
        },
        "status": status_,
        "assessments": {
            "group_parity": parity,
            "decision_level": decision,
            "monitoring": monitoring,
        },
        "flags": flags,
        "advisory": advisory,
        "limitations": list(LIMITATIONS),
    }
