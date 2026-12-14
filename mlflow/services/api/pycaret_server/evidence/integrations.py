"""Evidence providers of the features merged next to evidence packs (INT21b).

* ``valreport``: the finalized validation and monitoring reports of the model (JSON + PDF);
* ``independent_validation``: the validator's records (findings, decisions, overrides) and
  whether their chain is intact;
* ``fairness_decision``: the stable fairness summary of the trial (parity + decision level)
  and the scheduled fairness checks of the deployment;
* ``reason_codes``: the reason-code (adverse action) configuration of the deployment;
* ``backtests``: the backtests of the deployment and of its trial.

Each provider reads stored records only (nothing is recomputed) and returns
``ProviderOutput.empty(reason)`` when the feature was not used for this model.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from pycaret_server.evidence.providers import (
    EvidenceContext,
    EvidenceFile,
    ProviderOutput,
    evidence_provider,
    json_file,
)

#: Upper bound of records per provider (packs stay small and fast).
MAX_ROWS = 50


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _in_period(ctx: EvidenceContext, value: Any) -> bool:
    from pycaret_server.evidence.builtin import _in_period as builtin_in_period

    return builtin_in_period(ctx, value)


# ------------------------------------------------------------------ valreport


@evidence_provider("valreport", order=36, title={"en": "Validation reports", "es": "Informes de validacion"})
def valreport(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.config import get_settings
    from pycaret_server.db import ValidationReport
    from pycaret_server.valreport import pdf as vr_pdf
    from pycaret_server.valreport import service as vr

    conds = [ValidationReport.deployment_id == ctx.deployment.id]
    if ctx.trial is not None:
        conds.append(ValidationReport.trial_id == ctx.trial.id)
    rows = ctx.db.scalars(
        select(ValidationReport)
        .where(ValidationReport.workspace_id == ctx.workspace_id, or_(*conds), ValidationReport.status == "final")
        .order_by(ValidationReport.created_at.desc())
        .limit(MAX_ROWS)
    ).all()
    if not rows:
        return ProviderOutput.empty("no_final_validation_reports")
    lang = "es" if ctx.lang == "es" else "en"
    files: list[EvidenceFile] = [
        json_file(
            "validation/reports/index.json",
            [
                {"id": r.id, "kind": r.kind, "version": r.version, "overall": r.overall,
                 "finalized_at": _iso(r.finalized_at), "in_period": _in_period(ctx, r.finalized_at),
                 "content_sha256": r.content_sha256}
                for r in rows
            ],
            ctx.t("Finalized validation and monitoring reports", "Informes de validacion y monitoreo finalizados"),
        )
    ]
    note = None
    app = get_settings().app_name
    for r in rows[:10]:
        stem = f"validation/reports/{r.kind}_v{r.version}_{r.id[:8]}"
        files.append(json_file(f"{stem}.json", vr.export_document(ctx.db, r, lang),
                               ctx.t("Report with its integrity hash", "Informe con su hash de integridad")))
        try:
            pdf = vr_pdf.build(vr.serialise(ctx.db, r), lang, app).render()
            files.append(EvidenceFile(f"{stem}.pdf", pdf, ctx.t("Report (PDF)", "Informe (PDF)")))
        except Exception:  # noqa: BLE001 - the JSON export is the evidence; the PDF is a convenience
            note = "pdf_failed"
    return ProviderOutput(files, "ok", note)


# ------------------------------------------------------- independent validation


@evidence_provider(
    "independent_validation", order=41,
    title={"en": "Independent validation", "es": "Validacion independiente"},
)
def independent_validation(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server import validation

    pid = ctx.pipeline.id if ctx.pipeline is not None else ctx.deployment.pipeline_id
    vid = ctx.version.id if ctx.version is not None else getattr(ctx.deployment, "registered_model_version_id", None)
    rows = validation._validations_of(ctx.db, ctx.workspace_id, pid, vid)  # noqa: SLF001
    settings = validation.read_settings(ctx.db.get(_workspace_model(), ctx.workspace_id))
    if not rows:
        if settings.get("required"):
            return ProviderOutput.of(json_file(
                "validation/independent_validation.json",
                {"required": True, "validations": [], "chain_ok": validation.chain_ok(ctx.db, ctx.workspace_id)},
                ctx.t("Validation required, none recorded for this model",
                      "Validacion obligatoria, ninguna registrada para este modelo"),
            ))
        return ProviderOutput.empty("no_independent_validation")
    data = {
        "required": bool(settings.get("required")),
        "chain_ok": validation.chain_ok(ctx.db, ctx.workspace_id),
        "validations": [validation.serialise(ctx.db, v, detail=True) for v in rows[:MAX_ROWS]],
    }
    return ProviderOutput.of(json_file(
        "validation/independent_validation.json", data,
        ctx.t("Independent validation: findings, responses, decisions, overrides",
              "Validacion independiente: hallazgos, respuestas, decisiones, anulaciones"),
    ))


def _workspace_model() -> Any:
    from pycaret_server.db import Workspace

    return Workspace


# ------------------------------------------------------------ fairness (decisions)


@evidence_provider(
    "fairness_decision", order=31,
    title={"en": "Fairness of decisions", "es": "Equidad de las decisiones"},
)
def fairness_decision(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.db import FairnessCheck
    from pycaret_server.fairness import monitor as mon
    from pycaret_server.fairness.summary import build_summary

    files: list[EvidenceFile] = []
    if ctx.trial is not None and (getattr(ctx.trial, "fairness_decision", None) or getattr(ctx.trial, "fairness", None)):
        files.append(json_file(
            "validation/fairness_summary.json", build_summary(ctx.db, ctx.trial),
            ctx.t("Fairness summary (schema mymlflow.fairness.summary)",
                  "Resumen de equidad (esquema mymlflow.fairness.summary)"),
        ))
    checks = ctx.db.scalars(
        select(FairnessCheck)
        .where(FairnessCheck.deployment_id == ctx.deployment.id)
        .order_by(FairnessCheck.created_at.desc())
        .limit(MAX_ROWS)
    ).all()
    if checks:
        files.append(json_file(
            "operations/fairness_checks.json",
            [{**mon.serialise(c), "in_period": _in_period(ctx, c.created_at)} for c in checks],
            ctx.t("Scheduled fairness checks of live decisions", "Controles programados de equidad de las decisiones"),
        ))
    if not files:
        return ProviderOutput.empty("no_decision_fairness")
    return ProviderOutput.of(*files)


# ------------------------------------------------------------------ reason codes


@evidence_provider("reason_codes", order=47, title={"en": "Reason codes", "es": "Codigos de motivo"})
def reason_codes(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.reasoncodes import service as rc

    row = rc.load(ctx.db, ctx.deployment.id)
    if row is None:
        return ProviderOutput.empty("no_reason_codes")
    cfg = rc.cfg_of(row)
    data = {
        "enabled": bool(row.enabled),
        "updated_at": _iso(row.updated_at),
        "config": cfg,
        "rule": rc.rule_info(cfg),
    }
    return ProviderOutput.of(json_file(
        "documents/reason_codes.json", data,
        ctx.t("Reason-code configuration (adverse action notices)",
              "Configuracion de codigos de motivo (avisos de decision adversa)"),
    ))


# ------------------------------------------------------------------ backtests


@evidence_provider("backtests", order=37, title={"en": "Backtests", "es": "Backtests"})
def backtests(ctx: EvidenceContext) -> ProviderOutput:
    from pycaret_server.backtest import service as bt
    from pycaret_server.db import Job

    rows = ctx.db.scalars(
        select(Job)
        .where(Job.kind == bt.JOB_KIND, Job.correlation_id == ctx.workspace_id)
        .order_by(Job.created_at.desc())
        .limit(500)
    ).all()
    trial_id = ctx.trial.id if ctx.trial is not None else None

    def mine(j: Any) -> bool:
        p = j.payload or {}
        return p.get("deployment_id") == ctx.deployment.id or (trial_id is not None and p.get("trial_id") == trial_id)

    picked = [j for j in rows if mine(j)][:MAX_ROWS]
    if not picked:
        return ProviderOutput.empty("no_backtests")
    items = [{**bt.serialise(j), "in_period": _in_period(ctx, j.created_at)} for j in picked]
    return ProviderOutput.of(json_file(
        "validation/backtests.json", items,
        ctx.t("Backtests on newer data (results as stored)", "Backtests con datos mas recientes (resultados guardados)"),
    ))
