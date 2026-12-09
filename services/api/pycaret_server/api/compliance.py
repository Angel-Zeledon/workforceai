"""EU compliance pack of a deployment: model card, AI risk self-assessment, record keeping.

Documentation support for the customer. Nothing here is legal advice, a
conformity assessment or a certification, and every answer says so.

  GET  /compliance/risk-questionnaire             the guided questionnaire (en/es)
  GET  /deployments/{id}/compliance               written fields, risk result, record keeping
  PUT  /deployments/{id}/compliance               intended use, limits, oversight, contact (editor)
  PUT  /deployments/{id}/compliance/risk          answers -> category and obligations (editor)
  GET  /deployments/{id}/model-card               the card as JSON
  GET  /deployments/{id}/model-card.pdf           the card as a PDF
  PUT  /deployments/{id}/record-keeping           what a prediction record keeps (admin)
  GET  /deployments/{id}/records/export           the records, streamed and capped (admin)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.compliance import card as card_mod
from pycaret_server.compliance import card_pdf, questionnaire, suppression
from pycaret_server.compliance import records as record_keeping
from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, DeploymentCompliance, PredictionLog, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["compliance"])

MAX_TEXT = 4000
MAX_CONTACT = 300
MAX_PDF_BYTES = 2_000_000
Lang = Annotated[str, Query(pattern="^(es|en)$", description="Language of the texts: `en` or `es`.")]


class ComplianceText(BaseModel):
    """The fields of the model card that the owner writes. Omitted fields stay as they are."""

    intended_use: str | None = Field(None, description="What the model is for, and for whom.")
    out_of_scope: str | None = Field(None, description="Uses it is not meant for.")
    limitations: str | None = Field(None, description="Known limits and weak spots.")
    human_oversight: str | None = Field(None, description="Who reviews the outputs and how.")
    contact: str | None = Field(None, description="Who to contact about this model.")


class RiskAnswers(BaseModel):
    answers: dict[str, str] = Field(
        description="`{question_id: yes | no | unsure}`; ids come from the questionnaire. "
        "Questions left out count as `no`."
    )


class RoleUpdate(BaseModel):
    role: str | None = Field(
        description="`provider` (you built or trained the model) or `deployer` (you use a system "
        "built by someone else); null clears it."
    )


class OptOutValues(BaseModel):
    values: list[str] = Field(
        description="Emails or business ids of people who objected to marketing profiling "
        "(up to 5000 per call). Stored as salted hashes."
    )


class RecordKeepingUpdate(BaseModel):
    log_inputs: bool = Field(True, description="Keep the request rows in the prediction records.")
    log_outputs: bool = Field(True, description="Keep the answers in the prediction records.")
    retention_days: int | None = Field(
        None, description="Delete records older than this many days; null keeps them."
    )
    masked_columns: list[str] = Field(
        default_factory=list,
        description="Input columns whose values are replaced by `***` before storing (up to 50).",
    )


def _deployment(db: Session, deployment_id: str) -> Deployment:
    d = db.get(Deployment, deployment_id)
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return d


def _external(db: Session, external_id: str) -> Deployment:
    """The hidden deployment row behind an external deployment."""
    from pycaret_server.db import ExternalDeployment

    ext = db.get(ExternalDeployment, external_id)
    d = db.get(Deployment, ext.deployment_id) if ext is not None else None
    if d is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "external_deployment_not_found",
            "external deployment not found",
        )
    return d


def _audit_export(
    db: Session, user: Any, d: Deployment, request: Request, kind: str, payload: dict[str, Any]
) -> None:
    """One audit row for something read out of the compliance pack (who, when, what range)."""
    from pycaret_server.db import AuditLog

    client = request.client.host if request.client else None
    db.add(
        AuditLog(
            workspace_id=d.workspace_id,
            user_id=str(getattr(user, "id", "")) or None,
            action=f"compliance.{kind}"[:64],
            method=request.method[:8],
            path=request.url.path[:512],
            target_type="deployment",
            target_id=d.id[:36],
            status_code=200,
            payload=payload,
            ip_address=client[:64] if client else None,
            user_agent=(request.headers.get("user-agent") or "")[:256] or None,
            created_at=datetime.now(UTC),
        )
    )
    db.commit()


def _cfg(db: Session, d: Deployment) -> DeploymentCompliance:
    """The deployment's compliance row, created (not committed) when missing."""
    cfg = record_keeping.settings_for(db, d.id)
    if cfg is None:
        cfg = DeploymentCompliance(
            deployment_id=d.id,
            workspace_id=d.workspace_id,
            rk_inputs=True,
            rk_outputs=True,
        )
        db.add(cfg)
    return cfg


def _payload(db: Session, d: Deployment, lang: str, can_edit: bool, is_admin: bool) -> dict[str, Any]:
    cfg = record_keeping.settings_for(db, d.id)
    return {
        "deployment_id": d.id,
        "disclaimer": questionnaire.DISCLAIMER[lang],
        "text": {
            k: getattr(cfg, k) if cfg else None
            for k in ("intended_use", "out_of_scope", "limitations", "human_oversight", "contact")
        },
        "risk": card_mod.risk_summary(d, cfg, lang),
        "role": cfg.ai_role if cfg else None,
        "workspace_id": d.workspace_id,
        "opt_out": _opt_out_state(db, d.workspace_id),
        "risk_answers": dict(cfg.risk_answers or {}) if cfg else {},
        "has_decision_rule": bool(d.decision_rule),
        "record_keeping": {
            **card_mod.record_keeping_summary(cfg),
            "max_retention_days": record_keeping.retention_cap(db, d.workspace_id),
            "export_max_rows": get_settings().record_export_max_rows,
        },
        "can_edit": can_edit,
        "can_admin": is_admin,
    }


def _roles(user: Any, db: Session, workspace_id: str) -> tuple[bool, bool]:
    """``(may edit the documentation, is workspace admin)`` of a member."""
    from pycaret_server.api.project_access import READ_ONLY_WORKSPACE_ROLES
    from pycaret_server.api.workspaces import ADMIN_ROLES

    m = _require_access(user, db, workspace_id)
    if m is None:  # superuser
        return True, True
    return m.role not in READ_ONLY_WORKSPACE_ROLES, m.role in ADMIN_ROLES


@router.get(
    "/compliance/risk-questionnaire",
    summary="AI risk self-assessment questionnaire",
)
def risk_questionnaire(user: CurrentUser, lang: Lang = "en") -> dict[str, Any]:  # noqa: ARG001
    """The guided questions (prohibited, high-risk areas, transparency), with the official links.

    Self-assessment only: not legal advice. Answer each question `yes`, `no` or `unsure`.
    """
    return questionnaire.definition(lang)


@router.get(
    "/deployments/{deployment_id}/compliance",
    summary="Compliance data of a deployment",
)
def get_compliance(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """Written model-card fields, the risk self-assessment result and the record-keeping choices.

    Any workspace member may read it. `can_edit` and `can_admin` say what the caller may change.
    """
    d = _deployment(db, deployment_id)
    can_edit, is_admin = _roles(user, db, d.workspace_id)
    return _payload(db, d, lang, can_edit, is_admin)


@router.put("/deployments/{deployment_id}/compliance", summary="Write the model card fields")
def put_compliance(
    deployment_id: str,
    payload: ComplianceText,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """Save intended use, out of scope, limitations, human oversight and contact.

    Needs a writing workspace role (editor or above). An empty string clears a field;
    a field left out is not changed. Errors: 422 `compliance_text_too_long`.
    """
    d = _deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        limit = MAX_CONTACT if field == "contact" else MAX_TEXT
        if value is not None and len(value) > limit:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "compliance_text_too_long",
                f"{field} is too long (up to {limit} characters)",
                field=field,
                limit=limit,
            )
    cfg = _cfg(db, d)
    for key, value in changes.items():
        setattr(cfg, key, (value or "").strip() or None)
    db.commit()
    can_edit, is_admin = _roles(user, db, d.workspace_id)
    return _payload(db, d, lang, can_edit, is_admin)


@router.put("/deployments/{deployment_id}/compliance/risk", summary="Save the AI risk self-assessment")
def put_risk(
    deployment_id: str,
    payload: RiskAnswers,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """Store the answers and return the category with its obligations.

    Self-assessment, not legal advice. `unsure` is counted as `yes`. Needs a writing
    workspace role. Errors: 422 `compliance_unknown_question`, `compliance_bad_answer`.
    """
    d = _deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    answers, error = questionnaire.validate_answers(payload.answers)
    if error == "compliance_unknown_question":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "compliance_unknown_question",
            "that question is not part of the questionnaire",
        )
    if error:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "compliance_bad_answer",
            "each answer must be yes, no or unsure",
        )
    result = questionnaire.classify(answers)
    cfg = _cfg(db, d)
    cfg.risk_answers = answers
    cfg.risk_category = result["category"]
    cfg.risk_version = questionnaire.VERSION
    cfg.risk_assessed_at = datetime.now(UTC)
    cfg.risk_assessed_by = getattr(user, "id", None)
    db.commit()
    info = questionnaire.describe(
        result["category"], lang, unsure=bool(result["unsure"]), decision=bool(d.decision_rule),
        role=cfg.ai_role,
    )
    return {**info, **{k: result[k] for k in ("triggers", "unsure", "answered", "total")}}


@router.put("/deployments/{deployment_id}/compliance/role", summary="Record provider or deployer role")
def put_role(
    deployment_id: str,
    payload: RoleUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """Record whether you are the provider or the deployer of this model; the obligations
    shown (`risk.items`) are filtered to that role. Needs a writing workspace role.
    Errors: 422 `compliance_bad_role`.
    """
    d = _deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    if payload.role is not None and payload.role not in questionnaire.ROLES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "compliance_bad_role",
            "role must be provider or deployer",
        )
    cfg = _cfg(db, d)
    cfg.ai_role = payload.role
    cfg.ai_role_set_at = datetime.now(UTC) if payload.role else None
    db.commit()
    can_edit, is_admin = _roles(user, db, d.workspace_id)
    return _payload(db, d, lang, can_edit, is_admin)


def no_identity_error(exc: suppression.NoIdentityColumn) -> ApiError:
    """The coded 422 an output returns when it cannot be checked against the opt-out list."""
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "opt_out_no_identity_column",
        str(exc),
        source=exc.source,
        columns=", ".join(exc.available),
    )


class OptOutColumns(BaseModel):
    columns: list[str] = Field(
        description="Columns that hold an email or customer id (up to 10). An empty list goes "
        "back to detecting them by name (email, customer_id, ...)."
    )


def _opt_out_state(db: Session, workspace_id: str) -> dict[str, Any]:
    return {
        "columns": suppression.configured_columns(db, workspace_id) or None,
        "count": suppression.count(db, workspace_id),
        "excluded_rows": suppression.excluded_total(db, workspace_id),
    }


def _opt_out_values(payload: OptOutValues) -> list[str]:
    if len(payload.values) > suppression.MAX_ENTRIES_PER_REQUEST:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "opt_out_over_limit",
            f"up to {suppression.MAX_ENTRIES_PER_REQUEST} values per call",
            limit=suppression.MAX_ENTRIES_PER_REQUEST,
        )
    return payload.values


@router.get("/workspaces/{workspace_id}/opt-outs", summary="Marketing opt-out list: size and exclusions")
def get_opt_outs(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """How many people are on the workspace opt-out list (GDPR Article 21) and how many rows
    outputs have left out because of it (`excluded_rows`). The list holds salted hashes, never
    emails. Any workspace member may read it.
    """
    _require_access(user, db, workspace_id)
    return _opt_out_state(db, workspace_id)


@router.post("/workspaces/{workspace_id}/opt-outs", summary="Add people to the marketing opt-out list")
def add_opt_outs(
    workspace_id: str,
    payload: OptOutValues,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Add emails or business ids. From then on scheduled lists, batch predictions, record
    exports, spreadsheet functions and CRM pushes of this workspace leave these people out.
    Needs a writing workspace role. Errors: 422 `opt_out_over_limit`, `opt_out_list_full`.
    """
    require_workspace_writer(user, db, workspace_id)
    values = _opt_out_values(payload)
    if suppression.count(db, workspace_id) + len(values) > suppression.MAX_ENTRIES_PER_WORKSPACE:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "opt_out_list_full",
            "the opt-out list is full",
            limit=suppression.MAX_ENTRIES_PER_WORKSPACE,
        )
    added, ignored = suppression.add(db, workspace_id, values)
    db.commit()
    return {**_opt_out_state(db, workspace_id), "added": added, "ignored": ignored}


@router.put("/workspaces/{workspace_id}/opt-outs/columns", summary="Choose the identity columns")
def put_opt_out_columns(
    workspace_id: str,
    payload: OptOutColumns,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Say which column(s) hold the email or customer id that the opt-out list is matched on.
    While the list is not empty, an output with no such column is refused with 422
    `opt_out_no_identity_column`. Needs a writing workspace role. Errors: 422 `opt_out_columns_invalid`.
    """
    require_workspace_writer(user, db, workspace_id)
    cols = suppression.clean_columns(payload.columns)
    if cols is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "opt_out_columns_invalid",
            "give up to 10 column names of at most 128 characters",
            limit=suppression.MAX_CONFIGURED_COLUMNS,
        )
    suppression.set_columns(db, workspace_id, cols)
    db.commit()
    return _opt_out_state(db, workspace_id)


@router.post(
    "/workspaces/{workspace_id}/opt-outs/remove", summary="Take people off the marketing opt-out list"
)
def remove_opt_outs(
    workspace_id: str,
    payload: OptOutValues,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Remove people whose objection was withdrawn. Workspace admins only."""
    _require_admin(user, db, workspace_id)
    removed = suppression.remove(db, workspace_id, _opt_out_values(payload))
    db.commit()
    return {**_opt_out_state(db, workspace_id), "removed": removed}


def _limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "model-card",
        str(getattr(user, "id", "anon")),
        s.rate_limit_model_card,
        s.rate_limit_model_card_window_seconds,
    )


@router.get("/deployments/{deployment_id}/model-card", summary="Model card (JSON)")
def get_model_card(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """The model card built from stored data: model, training, data, metrics, fairness,
    explainability, monitoring, approvals, record keeping and the risk self-assessment.

    Parts without stored data are `null` and named in `missing`. Documentation support,
    not legal advice. Any workspace member may read it. Rate limited per user.
    """
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    _limit(request, user)
    _audit_export(db, user, d, request, "model_card_export", {"format": "json", "lang": lang})
    return card_mod.build(db, d, lang, timeout=get_settings().model_report_timeout_seconds)


@router.get(
    "/deployments/{deployment_id}/model-card.pdf",
    summary="Model card (PDF)",
    responses={200: {"content": {"application/pdf": {}}}},
)
def get_model_card_pdf(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> Response:
    """The same card as a PDF of a few pages. Rate limited per user. 413 `report_too_large`."""
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    _limit(request, user)
    _audit_export(db, user, d, request, "model_card_export", {"format": "pdf", "lang": lang})
    card = card_mod.build(db, d, lang, timeout=get_settings().model_report_timeout_seconds)
    slug = d.endpoint_slug
    db.close()
    pdf = card_pdf.build(card, get_settings().app_name).render()
    if len(pdf) > MAX_PDF_BYTES:
        raise ApiError(413, "report_too_large", "the report is too large")
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in slug) or "model"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{stem}_model_card_{lang}.pdf"'},
    )


@router.put("/deployments/{deployment_id}/record-keeping", summary="Set what predictions keep")
def put_record_keeping(
    deployment_id: str,
    payload: RecordKeepingUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """Choose whether inputs and outputs are stored, mask personal-data columns and set a
    retention. Workspace admins only. Applies to new predictions (masking, switches) and to
    the daily clean-up (retention); older rows are not rewritten, but exports mask them.

    Errors: 422 `record_retention_invalid`, `record_masked_columns_invalid`;
    402 `record_retention_over_plan`.
    """
    d = _deployment(db, deployment_id)
    _require_admin(user, db, d.workspace_id)
    return _apply_record_keeping(db, d, payload, lang)


@router.get(
    "/external-deployments/{external_id}/record-keeping",
    summary="Record keeping of an external deployment",
)
def get_external_record_keeping(
    external_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """What the records ingested for an external deployment keep (inputs, outputs, masked
    columns, retention). Any workspace member may read it."""
    d = _external(db, external_id)
    can_edit, is_admin = _roles(user, db, d.workspace_id)
    return _payload(db, d, lang, can_edit, is_admin)["record_keeping"]


@router.put(
    "/external-deployments/{external_id}/record-keeping",
    summary="Set what an external deployment keeps",
)
def put_external_record_keeping(
    external_id: str,
    payload: RecordKeepingUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """Same choices as for a hosted deployment (inputs and outputs on/off, masked columns,
    retention), applied to records ingested from now on and to the daily clean-up.
    Workspace admins only. Errors as for the hosted route."""
    d = _external(db, external_id)
    _require_admin(user, db, d.workspace_id)
    return _apply_record_keeping(db, d, payload, lang)["record_keeping"]


def _apply_record_keeping(
    db: Session, d: Deployment, payload: RecordKeepingUpdate, lang: str
) -> dict[str, Any]:
    days = payload.retention_days
    if days is not None and days < 1:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "record_retention_invalid",
            "retention must be at least 1 day",
        )
    cap = record_keeping.retention_cap(db, d.workspace_id)
    if days is not None and days > cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "record_retention_over_plan",
            f"this account keeps records up to {cap} days",
            cap=cap,
        )
    columns = record_keeping.clean_columns(payload.masked_columns)
    if columns is None:
        limit = record_keeping.MAX_MASKED_COLUMNS
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "record_masked_columns_invalid",
            f"give up to {limit} column names of at most 128 characters",
            limit=limit,
        )
    cfg = _cfg(db, d)
    cfg.rk_inputs = payload.log_inputs
    cfg.rk_outputs = payload.log_outputs
    cfg.rk_retention_days = days
    cfg.rk_masked_columns = columns
    db.commit()
    return _payload(db, d, lang, True, True)


def _parse_instant(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "record_export_bad_range",
            "dates must look like 2026-01-31 or 2026-01-31T10:00:00Z",
        ) from None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@router.get(
    "/deployments/{deployment_id}/records/export",
    summary="Export the prediction records",
    responses={200: {"content": {"text/csv": {}, "application/x-ndjson": {}}}},
)
def export_records(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[str, Query(description="`csv` or `jsonl`.")] = "csv",  # noqa: A002
    since: Annotated[str | None, Query(description="Only records at or after this instant.")] = None,
    until: Annotated[str | None, Query(description="Only records before this instant.")] = None,
    limit: Annotated[int | None, Query(ge=1, description="Most rows to export.")] = None,
) -> StreamingResponse:
    """The deployment's prediction records, oldest first, streamed.

    At most `export_max_rows` rows (see the compliance settings); `X-Export-Truncated: true`
    says the range held more. Columns masked in the record-keeping settings are masked here
    too. Workspace admins only, rate limited per user. Errors: 422 `record_export_format_invalid`,
    `record_export_bad_range`.
    """
    d = _deployment(db, deployment_id)
    _require_admin(user, db, d.workspace_id)
    return _export(request, user, db, d, format, since, until, limit)


@router.get(
    "/external-deployments/{external_id}/records/export",
    summary="Export the records of an external deployment",
    responses={200: {"content": {"text/csv": {}, "application/x-ndjson": {}}}},
)
def export_external_records(
    external_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[str, Query(description="`csv` or `jsonl`.")] = "csv",  # noqa: A002
    since: Annotated[str | None, Query(description="Only records at or after this instant.")] = None,
    until: Annotated[str | None, Query(description="Only records before this instant.")] = None,
    limit: Annotated[int | None, Query(ge=1, description="Most rows to export.")] = None,
) -> StreamingResponse:
    """The records ingested for an external deployment, same format, caps, masking and
    audit as the hosted export. Workspace admins only."""
    d = _external(db, external_id)
    _require_admin(user, db, d.workspace_id)
    return _export(request, user, db, d, format, since, until, limit)


def _export(
    request: Request,
    user: Any,
    db: Session,
    d: Deployment,
    format: str,  # noqa: A002
    since: str | None,
    until: str | None,
    limit: int | None,
) -> StreamingResponse:
    s = get_settings()
    enforce_limit(
        request,
        "record-export",
        str(getattr(user, "id", "anon")),
        s.rate_limit_record_export,
        s.rate_limit_record_export_window_seconds,
    )
    if format not in record_keeping.EXPORT_FORMATS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "record_export_format_invalid",
            "format must be csv or jsonl",
        )
    t0, t1 = _parse_instant(since), _parse_instant(until)
    if t0 is not None and t1 is not None and t1 <= t0:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "record_export_bad_range",
            "the end of the range must be after its start",
        )
    cap = min(limit or s.record_export_max_rows, s.record_export_max_rows)
    count_stmt = select(func.count()).select_from(PredictionLog).where(
        PredictionLog.deployment_id == d.id
    )
    if t0 is not None:
        count_stmt = count_stmt.where(PredictionLog.created_at >= t0)
    if t1 is not None:
        count_stmt = count_stmt.where(PredictionLog.created_at < t1)
    total = db.scalar(count_stmt) or 0
    try:
        record_keeping.check_identity(db, d, t0, t1)
    except suppression.NoIdentityColumn as exc:
        raise no_identity_error(exc) from exc
    _audit_export(
        db,
        user,
        d,
        request,
        "records_export",
        {
            "format": format,
            "since": t0.isoformat() if t0 else None,
            "until": t1.isoformat() if t1 else None,
            "rows": min(total, cap),
            "truncated": total > cap,
        },
    )
    dep_id, slug = d.id, d.endpoint_slug
    db.close()  # the stream opens its own session
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in slug) or "deployment"
    media = "text/csv; charset=utf-8" if format == "csv" else "application/x-ndjson"
    return StreamingResponse(
        record_keeping.export_stream(dep_id, format, since=t0, until=t1, limit=cap),
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{stem}_records.{format}"',
            "X-Export-Truncated": "true" if total > cap else "false",
            "X-Export-Rows": str(min(total, cap)),
            "Cache-Control": "no-store",
        },
    )
