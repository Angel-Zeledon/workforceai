"""Evidence providers for what exists today.

Each one reads rows that are already stored; nothing is estimated, no model is loaded and no LLM is
involved. A part with no data is reported as ``empty`` with a reason code, never left out silently.
"""

from __future__ import annotations

import importlib.metadata as md
import platform
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select

from pycaret_server.evidence.providers import (
    EvidenceContext,
    EvidenceFile,
    ProviderOutput,
    evidence_provider,
    json_file,
)

_NAMES: dict[str, str | None] = {}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _name(ctx: EvidenceContext, user_id: str | None) -> str | None:
    """Display name (never the e-mail) of a user."""
    if not user_id:
        return None
    from pycaret_server.db import User

    cache = ctx.cache.setdefault("names", {})
    if user_id not in cache:
        u = ctx.db.get(User, user_id)
        cache[user_id] = ((u.display_name or "").strip() or "user") if u is not None else None
    return cache[user_id]


def _in_period(ctx: EvidenceContext, value: datetime | None) -> bool:
    if value is None:
        return False
    v = value if value.tzinfo else value.replace(tzinfo=ctx.period_start.tzinfo)
    return ctx.period_start <= v <= ctx.period_end


def _version(pkg: str) -> str | None:
    try:
        return md.version(pkg)
    except md.PackageNotFoundError:
        return None


# ------------------------------------------------------------------ identity


def _data_identity(ctx: EvidenceContext) -> dict[str, Any] | None:
    from pycaret_server.db import DataSource, Dataset

    snap = (ctx.run.snapshot or {}) if ctx.run is not None else {}
    ds_id = snap.get("data_source_id")
    out: dict[str, Any] = {
        "kind": "inline" if snap.get("data_inline_rows") else ("sklearn" if snap.get("sklearn_dataset") else None),
        "inline_rows": snap.get("data_inline_rows") or None,
    }
    if not ds_id:
        return out if any(out.values()) else None
    ds = ctx.db.get(DataSource, ds_id)
    if ds is None:
        return {**out, "data_source_id": ds_id, "note": "data source no longer exists"}
    when = (ctx.trial.finished_at or ctx.trial.created_at) if ctx.trial is not None else None
    q = select(Dataset).where(Dataset.data_source_id == ds.id).order_by(Dataset.version.desc())
    versions = list(ctx.db.scalars(q).all())
    chosen = None
    if when is not None:
        w = when if when.tzinfo is None else when.replace(tzinfo=None)
        chosen = next(
            (d for d in versions if d.created_at is not None and d.created_at.replace(tzinfo=None) <= w),
            None,
        )
    chosen = chosen or (versions[0] if versions else None)
    out.update(
        {
            "data_source_id": ds.id,
            "data_source_name": ds.name,
            "data_source_kind": ds.kind,
            "last_refresh_at": _iso(ds.last_refresh_at),
        }
    )
    if chosen is not None:
        out["dataset"] = {
            "id": chosen.id,
            "version": chosen.version,
            "row_count": chosen.row_count,
            "byte_count": chosen.byte_count,
            "content_hash_sha256": chosen.content_hash,
            "columns": len((chosen.schema_json or {}).get("columns") or []) or None,
            "created_at": _iso(chosen.created_at),
            "chosen_by": "newest version not newer than the training"
            if when is not None
            else "newest version",
        }
    return out


@evidence_provider("identity", order=10, title={"en": "Model identity", "es": "Identidad del modelo"})
def identity(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server import __version__
    from pycaret_server.compliance.card import _metrics
    from pycaret_server.db import Workspace

    d, p, t, r, v = ctx.deployment, ctx.pipeline, ctx.trial, ctx.run, ctx.version
    ws = ctx.db.get(Workspace, ctx.workspace_id)
    snap = (r.snapshot or {}) if r is not None else {}
    setup = snap.get("setup_params") or {}
    importance = ((t.explain or {}).get("importance") or []) if t is not None else []
    features = [str(x["column"]) for x in importance if isinstance(x, dict) and "column" in x]
    data = {
        "workspace": {"id": ctx.workspace_id, "name": ws.name if ws is not None else None},
        "deployment": {
            "id": d.id,
            "slug": d.endpoint_slug,
            "status": d.status,
            "live_since": _iso(d.live_since or d.created_at),
            "created_by": _name(ctx, d.created_by),
        },
        "pipeline": None
        if p is None
        else {
            "id": p.id,
            "name": p.name,
            "version": p.version,
            "family_id": p.family_id,
            "model_id": p.model_id,
            "artifact_sha256": p.sha256,
            "created_at": _iso(p.created_at),
            "created_by": _name(ctx, p.created_by),
            "pipeline_spec_id": p.pipeline_spec_id,
            "pipeline_spec_version": p.pipeline_spec_version,
            "hyperparameters": p.params,
        },
        "registered_model_version": None
        if v is None
        else {
            "id": v.id,
            "version": v.version,
            "status": v.status,
            "artifact_sha256": v.sha256,
            "size_bytes": v.size_bytes,
            "promoted_by": _name(ctx, v.promoted_by),
            "promoted_at": _iso(v.promoted_at),
        },
        "training": None
        if t is None or r is None
        else {
            "run_id": r.id,
            "trial_id": t.id,
            "kind": t.kind,
            "algorithm_id": t.model_id,
            "task": (snap.get("task") or "").lower() or None,
            "target": snap.get("target"),
            "trained_by": _name(ctx, r.created_by),
            "trained_at": _iso(t.finished_at or t.created_at),
            "folds": setup.get("fold"),
            "fold_strategy": setup.get("fold_strategy"),
            "train_size": setup.get("train_size") or snap.get("train_size"),
            "seed": snap.get("session_id") or setup.get("session_id"),
            "artifact_sha256": t.sha256,
            "hyperparameters": t.params,
            "metrics": _metrics(t.metrics),
            "pipeline_steps": [
                s.get("type") for s in (snap.get("pipeline_spec_steps") or []) if isinstance(s, dict)
            ],
            "features_by_importance": features,
        },
        "training_data": _data_identity(ctx),
        "code": {
            "server": "mlflow-es",
            "server_version": __version__,
            "engine_version": _version("pycaret"),
            "scikit_learn": _version("scikit-learn"),
            "python": platform.python_version(),
        },
        "period": {"start": ctx.period_start.isoformat(), "end": ctx.period_end.isoformat()},
    }
    return ProviderOutput.of(
        json_file("identity/model_identity.json", data, ctx.t("Model identity", "Identidad del modelo"))
    )


# ------------------------------------------------------------------ documents


@evidence_provider("model_card", order=20, title={"en": "Model card", "es": "Ficha del modelo"})
def model_card(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.compliance import card as card_mod
    from pycaret_server.compliance import card_pdf
    from pycaret_server.config import get_settings

    d = ctx.deployment
    if ctx.pipeline is not None and ctx.pipeline.id != d.pipeline_id:
        return ProviderOutput.empty("card_only_for_current_version")
    s = get_settings()
    card = card_mod.build(ctx.db, d, ctx.lang, timeout=s.model_report_timeout_seconds)
    files = [json_file("documents/model_card.json", card, ctx.t("Model card (data)", "Ficha del modelo (datos)"))]
    try:
        pdf = card_pdf.build(card, s.app_name).render()
        files.append(EvidenceFile("documents/model_card.pdf", pdf, ctx.t("Model card (PDF)", "Ficha del modelo (PDF)")))
    except Exception:  # noqa: BLE001 - the JSON card is still evidence
        return ProviderOutput(files, "ok", "pdf_failed")
    return ProviderOutput(files)


@evidence_provider("fairness", order=30, title={"en": "Fairness analysis", "es": "Analisis de equidad"})
def fairness(ctx: EvidenceContext) -> ProviderOutput:
    t = ctx.trial
    if t is None or not getattr(t, "fairness", None):
        return ProviderOutput.empty("no_fairness_analysis")
    return ProviderOutput.of(
        json_file("validation/fairness.json", {"trial_id": t.id, "analysis": t.fairness},
                  ctx.t("Last fairness analysis of the holdout", "Ultimo analisis de equidad del holdout"))
    )


@evidence_provider("holdout", order=35, title={"en": "Holdout and backtests", "es": "Holdout y backtests"})
def holdout(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.db import HoldoutEvaluation

    rows = ctx.db.scalars(
        select(HoldoutEvaluation)
        .where(HoldoutEvaluation.deployment_id == ctx.deployment.id)
        .order_by(HoldoutEvaluation.created_at)
    ).all()
    items = [
        {
            "id": h.id,
            "created_at": _iso(h.created_at),
            "in_period": _in_period(ctx, h.created_at),
            "file": h.filename,
            "target": h.target,
            "task": h.task,
            "n_rows": h.n_rows,
            "pipeline_id": h.pipeline_id,
            "metrics": h.metrics,
            "by": _name(ctx, h.created_by),
        }
        for h in rows
    ]
    train = None
    if ctx.trial is not None:
        from pycaret_server.compliance.card import _metrics

        train = _metrics(ctx.trial.metrics)
    if not items and not train:
        return ProviderOutput.empty("no_holdout_evaluations")
    return ProviderOutput.of(
        json_file(
            "validation/holdout_evaluations.json",
            {"training_validation_metrics": train, "evaluations_on_real_outcomes": items},
            ctx.t("Validation metrics and holdout evaluations", "Metricas de validacion y evaluaciones holdout"),
        )
    )


# ------------------------------------------------------------------ governance


@evidence_provider("approvals", order=40, title={"en": "Approvals", "es": "Aprobaciones"})
def approvals(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.db import ApprovalWorkflow, ModelApproval

    d = ctx.deployment
    reqs = ctx.db.scalars(
        select(ModelApproval).where(ModelApproval.deployment_id == d.id).order_by(ModelApproval.created_at)
    ).all()
    flows = []
    if ctx.version is not None:
        flows = ctx.db.scalars(
            select(ApprovalWorkflow).where(
                ApprovalWorkflow.target_kind == "registered_model_version",
                ApprovalWorkflow.target_id == ctx.version.id,
            )
        ).all()
    if not reqs and not flows:
        return ProviderOutput.empty("no_approvals_recorded")
    data = {
        "model_approvals": [
            {
                "id": a.id,
                "kind": a.kind,
                "state": a.state,
                "model": a.model_label,
                "pipeline_id": a.pipeline_id,
                "requested_by": _name(ctx, a.requested_by),
                "requested_at": _iso(a.created_at),
                "request_note": a.request_note,
                "decided_by": _name(ctx, a.decided_by),
                "decided_at": _iso(a.decided_at),
                "decision_reason": a.decision_reason,
                "in_period": _in_period(ctx, a.created_at) or _in_period(ctx, a.decided_at),
            }
            for a in reqs
        ],
        "version_workflows": [
            {
                "id": f.id,
                "action": f.action,
                "status": f.status,
                "required_approvals": f.required_approvals,
                "requested_by": _name(ctx, f.requested_by),
                "requested_at": _iso(f.created_at),
                "approvals": [
                    {"name": _name(ctx, x.get("user_id")), "approved_at": x.get("approved_at"), "comment": x.get("comment")}
                    for x in (f.approvals or [])
                    if isinstance(x, dict)
                ],
            }
            for f in flows
        ],
    }
    return ProviderOutput.of(
        json_file("governance/approvals.json", data, ctx.t("Approval and validation history", "Historial de aprobacion y validacion"))
    )


def _audit_rows(ctx: EvidenceContext, *, like: tuple[str, ...] = ()) -> tuple[list[Any], bool]:
    """Audit rows of the period that touch this model/deployment (``like``: path fragments)."""
    from pycaret_server.config import get_settings
    from pycaret_server.db import AuditLog, DeploymentChallenger, ModelApproval

    key = "audit:" + "|".join(like)
    if key in ctx.cache:
        return ctx.cache[key]
    d = ctx.deployment
    db = ctx.db
    ids = {d.id}
    for obj in (ctx.pipeline, ctx.trial, ctx.run, ctx.version):
        if obj is not None:
            ids.add(obj.id)
    ids.update(db.scalars(select(DeploymentChallenger.id).where(DeploymentChallenger.deployment_id == d.id)).all())
    ids.update(db.scalars(select(ModelApproval.id).where(ModelApproval.deployment_id == d.id)).all())
    ids = {i for i in ids if i}
    touches = or_(AuditLog.target_id.in_(ids), AuditLog.path.contains(d.id))
    if like:
        touches = touches & or_(*[AuditLog.path.contains(x) | AuditLog.action.contains(x) for x in like])
    cap = get_settings().evidence_audit_max_rows
    rows = list(
        db.scalars(
            select(AuditLog)
            .where(
                AuditLog.workspace_id == ctx.workspace_id,
                AuditLog.created_at >= ctx.period_start,
                AuditLog.created_at <= ctx.period_end,
                touches,
            )
            .order_by(AuditLog.created_at, AuditLog.id)
            .limit(cap + 1)
        ).all()
    )
    truncated = len(rows) > cap
    ctx.cache[key] = (rows[:cap], truncated)
    return ctx.cache[key]


def _audit_json(ctx: EvidenceContext, row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "at": _iso(row.created_at),
        "who": _name(ctx, row.user_id or row.chain_actor),
        "action": row.action,
        "method": row.method,
        "path": row.path,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "status_code": row.status_code,
        "payload": row.payload,
        "ip": row.ip_address,
        "chain_seq": row.chain_seq,
        "entry_hash": row.entry_hash,
    }


@evidence_provider("decision_rules", order=45, title={"en": "Decision rule history", "es": "Historial de reglas de decision"})
def decision_rules(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.db import TrialDecision

    saved = None
    if ctx.trial is not None:
        saved = ctx.db.scalar(select(TrialDecision).where(TrialDecision.trial_id == ctx.trial.id))
    rows, truncated = _audit_rows(ctx, like=("decision", "override"))
    current = ctx.deployment.decision_rule
    if saved is None and not current and not rows:
        return ProviderOutput.empty("no_decision_rule")
    data = {
        "current_deployment_rule": current,
        "saved_with_model": None
        if saved is None
        else {
            "positive_class": saved.positive_class,
            "threshold": saved.threshold,
            "currency": saved.currency,
            "values": saved.values,
            "summary": saved.summary,
            "updated_by": _name(ctx, saved.updated_by),
            "updated_at": _iso(saved.updated_at),
        },
        "changes_in_period": [_audit_json(ctx, r) for r in rows],
        "truncated": truncated,
    }
    return ProviderOutput.of(
        json_file("governance/decision_rules.json", data, ctx.t("Decision rules and overrides", "Reglas de decision y excepciones"))
    )


# ------------------------------------------------------------------ operations


@evidence_provider("deployments", order=50, title={"en": "Deployment history", "es": "Historial de despliegues"})
def deployments(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.db import DeploymentChallenger, Pipeline, RetrainDecision

    d, db = ctx.deployment, ctx.db
    family = []
    if ctx.pipeline is not None and ctx.pipeline.family_id:
        family = db.scalars(
            select(Pipeline).where(Pipeline.family_id == ctx.pipeline.family_id).order_by(Pipeline.version)
        ).all()
    challengers = db.scalars(
        select(DeploymentChallenger).where(DeploymentChallenger.deployment_id == d.id).order_by(DeploymentChallenger.created_at)
    ).all()
    retrains = db.scalars(
        select(RetrainDecision).where(RetrainDecision.deployment_id == d.id).order_by(RetrainDecision.created_at)
    ).all()
    rows, truncated = _audit_rows(ctx, like=("deployments", "challengers", "model-approvals", "rollback", "promote"))
    data = {
        "deployment": {
            "id": d.id,
            "slug": d.endpoint_slug,
            "status": d.status,
            "created_at": _iso(d.created_at),
            "live_since": _iso(d.live_since or d.created_at),
            "serving_pipeline_id": d.pipeline_id,
        },
        "model_versions": [
            {
                "pipeline_id": x.id,
                "version": x.version,
                "artifact_sha256": x.sha256,
                "created_at": _iso(x.created_at),
                "created_by": _name(ctx, x.created_by),
                "serving_now": x.id == d.pipeline_id,
            }
            for x in family
        ],
        "challengers": [
            {
                "id": c.id,
                "label": c.label,
                "mode": c.mode,
                "split_percent": c.split_percent,
                "former_champion": c.former_champion,
                "pipeline_id": c.pipeline_id,
                "created_at": _iso(c.created_at),
                "created_by": _name(ctx, c.created_by),
            }
            for c in challengers
        ],
        "retrain_decisions": [
            {
                "id": r.id,
                "status": r.status,
                "reason": r.reason,
                "metric": r.primary_metric,
                "current_value": r.current_value,
                "candidate_value": r.candidate_value,
                "previous_pipeline_id": r.previous_pipeline_id,
                "new_pipeline_id": r.new_pipeline_id,
                "dataset_id": r.dataset_id,
                "dataset_version": r.dataset_version,
                "at": _iso(r.decided_at or r.created_at),
            }
            for r in retrains
        ],
        "events_in_period": [_audit_json(ctx, r) for r in rows],
        "events_truncated": truncated,
    }
    return ProviderOutput.of(
        json_file("operations/deployments.json", data, ctx.t("What served when", "Que sirvio y cuando"))
    )


@evidence_provider("drift", order=60, title={"en": "Drift reports", "es": "Informes de deriva"})
def drift(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.db import DriftAlert, DriftReport

    d, db = ctx.deployment, ctx.db
    reports = db.scalars(
        select(DriftReport)
        .where(
            DriftReport.deployment_id == d.id,
            DriftReport.window_end >= ctx.period_start,
            DriftReport.window_end <= ctx.period_end,
        )
        .order_by(DriftReport.window_end)
    ).all()
    alerts = db.scalars(
        select(DriftAlert)
        .where(
            DriftAlert.deployment_id == d.id,
            DriftAlert.created_at >= ctx.period_start,
            DriftAlert.created_at <= ctx.period_end,
        )
        .order_by(DriftAlert.created_at)
    ).all()
    if not reports and not alerts:
        return ProviderOutput.empty("no_drift_reports_in_period")
    data = {
        "reports": [
            {
                "id": r.id,
                "window_start": _iso(r.window_start),
                "window_end": _iso(r.window_end),
                "drift_score": r.drift_score,
                "drift_status": r.drift_status,
                "sample_size": r.sample_size,
                "feature_drift": r.feature_drift_json,
                "prediction_drift": r.prediction_drift_json,
            }
            for r in reports
        ],
        "alerts": [
            {
                "id": a.id,
                "status": a.status,
                "max_psi": a.max_psi,
                "psi_threshold": a.psi_threshold,
                "breached_features": a.breached_features,
                "at": _iso(a.created_at),
            }
            for a in alerts
        ],
    }
    return ProviderOutput.of(
        json_file("operations/drift_reports.json", data, ctx.t("Drift reports and alerts", "Informes y alertas de deriva"))
    )


@evidence_provider("monitoring", order=65, title={"en": "Monitoring", "es": "Monitoreo"})
def monitoring(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.compliance import card as card_mod
    from pycaret_server.db import PredictionLog

    d, db = ctx.deployment, ctx.db
    base = [
        PredictionLog.deployment_id == d.id,
        PredictionLog.created_at >= ctx.period_start,
        PredictionLog.created_at <= ctx.period_end,
    ]
    requests = db.scalar(select(func.count()).select_from(PredictionLog).where(*base)) or 0
    rows = db.scalar(select(func.coalesce(func.sum(PredictionLog.n_rows), 0)).where(*base)) or 0
    errors = db.scalar(
        select(func.count()).select_from(PredictionLog).where(*base, PredictionLog.status != "ok")
    ) or 0
    data = {
        "period": {"start": ctx.period_start.isoformat(), "end": ctx.period_end.isoformat()},
        "prediction_requests": int(requests),
        "rows_scored": int(rows),
        "failed_requests": int(errors),
        "status_now": card_mod._monitoring(db, d),
    }
    return ProviderOutput.of(
        json_file("operations/monitoring.json", data, ctx.t("Monitoring summary", "Resumen de monitoreo"))
    )


# ------------------------------------------------------------------ audit


@evidence_provider("audit", order=90, title={"en": "Audit log", "es": "Registro de auditoria"})
def audit(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.db import audit_chain

    rows, truncated = _audit_rows(ctx)
    chain = audit_chain.verify_scope(ctx.db, ctx.workspace_id)
    ctx.cache["chain"] = chain
    files = [
        json_file(
            "audit/audit_entries.json",
            {
                "period": {"start": ctx.period_start.isoformat(), "end": ctx.period_end.isoformat()},
                "count": len(rows),
                "truncated": truncated,
                "entries": [_audit_json(ctx, r) for r in rows],
            },
            ctx.t("Audit log entries for this model and deployment", "Entradas del registro de auditoria de este modelo y despliegue"),
        ),
        json_file(
            "audit/audit_chain.json",
            {
                "chain": chain,
                "explanation": ctx.t(
                    "Entries written after the hash chain was introduced are linked by SHA-256. "
                    "status=ok means the workspace's chain is unbroken up to the head recorded here.",
                    "Las entradas escritas despues de introducir la cadena de hashes estan enlazadas con SHA-256. "
                    "status=ok significa que la cadena del espacio de trabajo esta intacta hasta la cabeza registrada aqui.",
                ),
            },
            ctx.t("Audit chain verification at generation time", "Verificacion de la cadena de auditoria al generar"),
        ),
    ]
    return ProviderOutput(files)
