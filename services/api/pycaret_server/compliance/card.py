"""The model card of one deployment, from data already stored.

Nothing is estimated and no model is loaded. A part with no stored data is
left out and named in ``missing``. The card documents; it does not certify.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.compliance import questionnaire
from pycaret_server.compliance import records as record_keeping
from pycaret_server.db import (
    ApprovalWorkflow,
    Deployment,
    DriftAlert,
    DriftReport,
    Experiment,
    Pipeline,
    RegisteredModelVersion,
    Run,
    Trial,
    User,
)

_log = logging.getLogger(__name__)
SCHEMA_VERSION = 1
TOP_FEATURES = 8


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _person(db: Session, user_id: str | None) -> str | None:
    """Display name only (never the email) of ``user_id``."""
    if not user_id:
        return None
    user = db.get(User, user_id)
    if user is None:
        return None
    return (user.display_name or "").strip() or "user"


def _find_trial(db: Session, d: Deployment, pipe: Pipeline | None) -> Trial | None:
    if d.trial_id:
        trial = db.get(Trial, d.trial_id)
        if trial is not None:
            return trial
    if d.registered_model_version_id:
        v = db.get(RegisteredModelVersion, d.registered_model_version_id)
        if v is not None and v.trial_id and (t := db.get(Trial, v.trial_id)) is not None:
            return t
    if pipe is not None:
        return db.scalars(select(Trial).where(Trial.fitted_pipeline_id == pipe.id).limit(1)).first()
    return None


def _metrics(raw: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in (raw or {}).items():
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f == f and abs(f) != float("inf"):
            out[str(k)] = round(f, 6)
    return out


def _fairness(raw: Any) -> dict[str, Any] | None:
    """Short form of a stored analysis: attributes with their overall verdict."""
    if not raw or not raw.get("attributes"):
        return None
    return {
        "computed_at": raw.get("computed_at"),
        "rows_scored": raw.get("rows_scored"),
        "positive_class": raw.get("positive_class"),
        "attributes": [
            {"column": a.get("column"), "overall": a.get("overall", "unknown")}
            for a in raw["attributes"][:10]
        ],
    }


def _monitoring(db: Session, d: Deployment) -> dict[str, Any]:
    from pycaret_server.drift_monitor import drift_schedule_for

    sched = drift_schedule_for(db, d.id)
    last = db.scalars(
        select(DriftReport)
        .where(DriftReport.deployment_id == d.id)
        .order_by(DriftReport.created_at.desc())
        .limit(1)
    ).first()
    open_alerts = (
        db.scalar(
            select(func.count())
            .select_from(DriftAlert)
            .where(DriftAlert.deployment_id == d.id, DriftAlert.status.in_(("open", "acknowledged")))
        )
        or 0
    )
    return {
        "drift_monitoring": bool(sched and sched.enabled),
        "last_drift_check": _iso(last.window_end) if last else None,
        "last_drift_status": last.drift_status if last else None,
        "open_drift_alerts": int(open_alerts),
        "predictions_served": int(d.inference_count or 0),
        "last_prediction_at": _iso(d.last_inference_at),
        "error_count": int(d.error_count or 0),
    }


def _approvals(db: Session, d: Deployment) -> dict[str, Any]:
    out: dict[str, Any] = {"promoted_by": None, "promoted_at": None, "approvers": []}
    if not d.registered_model_version_id:
        return out
    v = db.get(RegisteredModelVersion, d.registered_model_version_id)
    if v is not None:
        out["promoted_by"] = _person(db, v.promoted_by)
        out["promoted_at"] = _iso(v.promoted_at)
    flows = db.scalars(
        select(ApprovalWorkflow).where(
            ApprovalWorkflow.target_kind == "registered_model_version",
            ApprovalWorkflow.target_id == d.registered_model_version_id,
            ApprovalWorkflow.status.in_(("approved", "executed")),
        )
    ).all()
    seen: set[str] = set()
    for flow in flows:
        for a in flow.approvals or []:
            uid = a.get("user_id")
            if uid and uid not in seen:
                seen.add(uid)
                out["approvers"].append(
                    {"name": _person(db, uid), "approved_at": a.get("approved_at")}
                )
    return out


def _validation(db: Session, d: Deployment) -> dict[str, Any]:
    """Independent validation evidence: who validated, the outcome, findings and any emergency override."""
    from pycaret_server import validation

    s = validation.deployment_summary(db, d)
    v = s["validation"]
    return {
        "required": s["required"],
        "status": s["status"],
        "validated_by": v["decided_by"] if v else None,
        "decided_at": v["decided_at"] if v else None,
        "rationale": v["rationale"] if v else None,
        "conditions": v["conditions"] if v else None,
        "findings": v["counts"] if v else None,
        "override": s["override"],
    }


def build(db: Session, d: Deployment, lang: str, *, timeout: float = 25.0) -> dict[str, Any]:
    """The card of deployment ``d`` in ``lang`` (``en`` or ``es``)."""
    from pycaret_server.model_report.names import algorithm_name, step_name

    pipe = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    trial = _find_trial(db, d, pipe)
    run_id = d.run_id or (pipe.origin_run_id if pipe is not None else None)
    run = db.get(Run, trial.run_id) if trial is not None and trial.run_id else None
    if run is None and run_id:
        run = db.get(Run, run_id)
    cfg = record_keeping.settings_for(db, d.id)
    missing: list[str] = []

    task = None
    if run is not None:
        snap = run.snapshot or {}
        task = (snap.get("task") or snap.get("task_type") or "").lower() or None
        if not task:
            exp = db.get(Experiment, run.experiment_id)
            task = str(getattr(exp, "task", "") or "").lower() or None

    version = None
    if d.registered_model_version_id:
        v = db.get(RegisteredModelVersion, d.registered_model_version_id)
        version = v.version if v is not None else None
    if version is None and pipe is not None:
        version = pipe.version

    model_id = trial.model_id if trial is not None else (pipe.model_id if pipe else None)
    card: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "lang": lang,
        "disclaimer": questionnaire.DISCLAIMER[lang],
        "deployment": {
            "id": d.id,
            "slug": d.endpoint_slug,
            "status": d.status,
            "auth_mode": d.auth_mode,
            "created_at": _iso(d.created_at),
            "live_since": _iso(d.live_since or d.created_at),
        },
        "model": {
            "name": (pipe.name if pipe is not None else None),
            "version": version,
            "algorithm": (algorithm_name(task or "", str(model_id), lang) or model_id)
            if model_id
            else None,
            "task": task,
        },
        "intended_use": {
            "intended_use": cfg.intended_use if cfg else None,
            "out_of_scope": cfg.out_of_scope if cfg else None,
            "limitations": cfg.limitations if cfg else None,
            "human_oversight": cfg.human_oversight if cfg else None,
            "contact": cfg.contact if cfg else None,
        },
        "approvals": _approvals(db, d),
        "validation": _validation(db, d),
        "monitoring": _monitoring(db, d),
        "record_keeping": record_keeping_summary(cfg),
        "risk": risk_summary(d, cfg, lang),
    }
    for key in ("intended_use", "limitations"):
        if not card["intended_use"][key]:
            missing.append(key)

    if trial is None or run is None:
        missing += ["training", "data", "performance"]
        card["training"] = card["data"] = card["performance"] = None
        card["explainability"] = card["fairness"] = None
        card["missing"] = missing
        return card

    from pycaret_server.model_report import facts as report_facts

    facts = report_facts.gather(run, trial, db, with_model=False, timeout=timeout)
    setup = (run.snapshot or {}).get("setup_params") or {}
    when = trial.finished_at or trial.created_at
    card["training"] = {
        "trained_by": _person(db, run.created_by),
        "trained_at": _iso(when),
        "run_id": run.id,
        "trial_id": trial.id,
        "kind": trial.kind or "compare",
        "pipeline_steps": list(
            dict.fromkeys(n for n in (step_name(x, lang) for x in facts.get("steps") or []) if n)
        ),
        "validation": {
            "folds": facts.get("folds"),
            "strategy": setup.get("fold_strategy"),
            "train_size": facts.get("train_size"),
            "seed": (run.snapshot or {}).get("session_id") or setup.get("session_id"),
        },
    }
    data: dict[str, Any] | None = None
    if facts.get("n_rows") or facts.get("n_features") or facts.get("classes"):
        data = {
            "target": facts.get("target"),
            "n_rows": facts.get("n_rows"),
            "n_features": facts.get("n_features"),
            "date_range": facts.get("date_range"),
            "classes": facts.get("classes"),
            "warnings": facts.get("warnings") or [],
        }
        snap = run.snapshot or {}
        if snap.get("data_source_id"):
            from pycaret_server.db import DataSource

            ds = db.get(DataSource, snap["data_source_id"])
            if ds is not None:
                data["source"] = {
                    "id": ds.id,
                    "name": ds.name,
                    "kind": ds.kind,
                    "last_refresh_at": _iso(ds.last_refresh_at),
                }
    else:
        missing.append("data")
    if data is None and facts.get("target"):
        data = {"target": facts.get("target")}
    card["data"] = data
    metrics = facts.get("metrics") or {}
    if metrics:
        card["performance"] = {
            "metrics": _metrics(metrics),
            "baseline": _metrics(facts.get("baseline_metrics")) or None,
        }
    else:
        card["performance"] = None
        missing.append("performance")
    importance = (facts.get("explain") or {}).get("importance") or []
    top = [
        {"column": str(r["column"]), "importance": round(float(r.get("importance", 0)), 6)}
        for r in importance[:TOP_FEATURES]
        if "column" in r and isinstance(r.get("importance", 0), int | float)
    ]
    card["explainability"] = {"top_features": top} if top else None
    if not top:
        missing.append("explainability")
    card["fairness"] = _fairness(facts.get("fairness"))
    if card["fairness"] is None:
        missing.append("fairness")
    card["missing"] = missing
    return card


def record_keeping_summary(cfg: Any) -> dict[str, Any]:
    return {
        "log_inputs": True if cfg is None else bool(cfg.rk_inputs),
        "log_outputs": True if cfg is None else bool(cfg.rk_outputs),
        "retention_days": None if cfg is None else cfg.rk_retention_days,
        "masked_columns": [] if cfg is None else list(cfg.rk_masked_columns or []),
    }


def risk_summary(d: Deployment, cfg: Any, lang: str) -> dict[str, Any] | None:
    if cfg is None or not cfg.risk_category:
        return None
    info = questionnaire.describe(
        cfg.risk_category,
        lang,
        unsure="unsure" in set((cfg.risk_answers or {}).values()),
        decision=bool(d.decision_rule),
        role=getattr(cfg, "ai_role", None),
    )
    info["assessed_at"] = _iso(cfg.risk_assessed_at)
    info["version"] = cfg.risk_version
    return info
