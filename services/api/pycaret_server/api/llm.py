"""LLM advisory routes.

Endpoints under ``/api/v1/``:

  GET   /workspaces/{id}/llm/settings          current active setting
  PUT   /workspaces/{id}/llm/settings          upsert the enabled provider
  DELETE /workspaces/{id}/llm/settings         remove the stored provider
  POST  /workspaces/{id}/llm/test-connection   round-trip probe
  POST  /llm/analyze-dataset                   dataset consultant
  POST  /llm/design-experiment                 experiment designer
  POST  /llm/explain-run                       run explainer
  POST  /llm/debug-run                         failure debugger
  POST  /llm/review-deployment                 deployment risk review
  POST  /llm/analyze-drift                     drift analysis
  POST  /llm/suggest-pipeline                  Pipeline Studio assistant (advisory)
  POST  /llm/consultations/{id}/decision       record accept / reject (audit)
  GET   /workspaces/{id}/llm/consultations     audit history
  GET   /llm/consultations/{id}                single consultation

Any workspace member can read settings and the consultation history. Every
route that makes a paid provider call (test-connection and the consultations)
refuses read-only workspace roles (``viewer``, ``service_account``) and is
rate limited per user (``rate_limit_llm_user`` per
``rate_limit_llm_window_seconds``), see ``_require_llm_caller`` (audit LL-3).
Writing settings requires admin (gated by ``_require_admin``); the pipeline
assistant and its decision route require a role that can edit pipelines.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import (
    READ_ONLY_WORKSPACE_ROLES,
    require_project_role,
    require_run_role,
    require_spec_role,
    visible_project_ids,
)
from pycaret_server.api.schemas import SetupStatusResponse  # noqa: F401 — keeps import graph stable
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings as _app_settings
from pycaret_server.crypto import encrypt as _encrypt_secret
from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.uploads import read_upload_bytes
from pycaret_server.db import (
    DataSource,
    Deployment,
    DriftReport,
    Event,
    Experiment,
    LLMConsultation,
    LLMProviderSetting,
    Pipeline,
    Run,
    User,
    Workspace,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.llm.consultations import (
    dataset_analysis,
    deployment_risk_review,
    drift_analysis,
    experiment_design,
    failure_debugging,
    pipeline_suggestion,
    run_explanation,
)
from pycaret_server.llm.language import request_language
from pycaret_server.llm.prompt_safety import plain_text_advice
from pycaret_server.llm.router import (
    ConsultationContext,
    ConsultationFailed,
    NoLLMConfigured,
    get_router,
)
from pycaret_server.llm.schemas import (
    PROVIDERS,
    AnalyzeDatasetRequest,
    AnalyzeDriftRequest,
    ConsultationDecisionRequest,
    DebugRunRequest,
    DesignExperimentRequest,
    ExplainRunRequest,
    LLMConsultationRead,
    LLMProviderSettingRead,
    LLMProviderSettingWrite,
    ReviewDeploymentRequest,
    SuggestPipelineRequest,
    TestConnectionResponse,
)
from pycaret_server.llm.verdicts import deployment_review_advice, drift_analysis_advice
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.security.egress import EgressBlockedError, check_llm_base_url

router = APIRouter(tags=["llm"])


# ---------------------------------------------------------------- helpers


def _serialise_setting(row: LLMProviderSetting) -> LLMProviderSettingRead:
    return LLMProviderSettingRead(
        id=row.id,
        workspace_id=row.workspace_id,
        provider=row.provider,
        base_url=row.base_url,
        model_name=row.model_name,
        enabled=row.enabled,
        config=dict(row.config) if row.config else None,
        has_api_key=bool(row.api_key_encrypted),
        created_at=row.created_at,
        created_by=row.created_by,
    )


def _prompt_hidden(row: LLMConsultation, user: User, role: str | None) -> bool:
    """Copilot prompts hold other members' free text and column names: only the
    author or a workspace admin may read them (``role`` = caller's workspace role)."""
    if row.type != "copilot_proposal":
        return False
    return not (user.is_superuser or row.created_by == user.id or role in ADMIN_ROLES)


def _role_in(db: Session, user: User, workspace_id: str) -> str | None:
    m = db.scalar(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    return m


def _serialise_consultation(
    row: LLMConsultation, *, hide_prompt: bool = False
) -> LLMConsultationRead:
    return LLMConsultationRead(
        id=row.id,
        workspace_id=row.workspace_id,
        project_id=row.project_id,
        experiment_id=row.experiment_id,
        run_id=row.run_id,
        type=row.type,
        provider=row.provider,
        model_name=row.model_name,
        prompt="" if hide_prompt else row.prompt,
        response_json=dict(row.response_json or {}),
        generated_config_json=dict(row.generated_config_json)
        if row.generated_config_json
        else None,
        latency_ms=row.latency_ms,
        error=row.error,
        created_at=row.created_at,
        created_by=row.created_by,
    )


def _require_llm_caller(request: Request, user: User, db: Session, workspace_id: str) -> None:
    """Gate a route that makes a paid provider call (audit LL-3).

    Membership, then a writer role: read-only workspace roles (``viewer``,
    ``service_account``) cannot spend the workspace's LLM budget. Then a
    per-user rate limit shared by every LLM route, so a loop or a leaked
    token cannot run up the provider bill.
    """
    member = _require_access(user, db, workspace_id)
    if not user.is_superuser and member is not None and member.role in READ_ONLY_WORKSPACE_ROLES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_cannot_run_llm_consultations",
            "your workspace role cannot run LLM consultations",
        )
    settings = _app_settings()
    enforce_limit(
        request,
        "llm",
        user.id,
        settings.rate_limit_llm_user,
        settings.rate_limit_llm_window_seconds,
    )


def _sees_all_consultations(user: User, member: object | None) -> bool:
    """Superusers and workspace admins read every consultation; others their own."""
    return bool(user.is_superuser or (member is not None and member.role in ADMIN_ROLES))


# ------------------------------------------------------------ settings CRUD


@router.get(
    "/workspaces/{workspace_id}/llm/settings",
    response_model=LLMProviderSettingRead | None,
)
def get_settings(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMProviderSettingRead | None:
    """Return the workspace's LLM setting, or null when nothing was ever saved.

    The enabled row wins; otherwise the most recently saved row is returned
    with ``enabled=false`` (its key stays on file). "Usable" means
    ``enabled and has_api_key``.
    """
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, workspace_id)
    row = get_router().get_configured_setting(db, workspace_id)
    return _serialise_setting(row) if row else None


def _same_endpoint(old: str | None, new: str | None) -> bool:
    """Whether two base URLs name the same endpoint (trailing ``/`` ignored)."""
    a = (old or "").strip().rstrip("/")
    b = (new or "").strip().rstrip("/")
    return a == b


@router.put(
    "/workspaces/{workspace_id}/llm/settings",
    response_model=LLMProviderSettingRead,
)
def upsert_settings(
    workspace_id: str,
    payload: LLMProviderSettingWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMProviderSettingRead:
    """Create or update the workspace's provider setting. Admin-gated.

    Uniqueness is on (workspace_id, provider) — switching providers creates a
    new row; the previous provider's row is flipped to `enabled=False` so we
    retain the audit trail.
    """
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)

    if payload.provider not in PROVIDERS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "provider_must_be_one_of_providers",
            f"provider must be one of {list(PROVIDERS)}",
            providers=list(PROVIDERS),
        )
    base_url = (payload.base_url or "").strip() or None
    try:
        check_llm_base_url(base_url)
    except EgressBlockedError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc

    # Disable any other enabled rows in this workspace.
    for other in db.scalars(
        select(LLMProviderSetting).where(
            LLMProviderSetting.workspace_id == workspace_id,
            LLMProviderSetting.enabled.is_(True),
        )
    ).all():
        if other.provider != payload.provider:
            other.enabled = False

    row = db.scalar(
        select(LLMProviderSetting).where(
            LLMProviderSetting.workspace_id == workspace_id,
            LLMProviderSetting.provider == payload.provider,
        )
    )
    # LL-1: the stored key is only ever sent to the endpoint it was entered
    # for. Pointing an existing row at another base URL needs the key again,
    # otherwise an admin-class role who cannot read the key could redirect it
    # to a host they control. Checked before any row is touched.
    if (
        row is not None
        and payload.api_key is None
        and row.api_key_encrypted
        and not _same_endpoint(row.base_url, base_url)
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "changing_the_base_url_requires_entering_the",
            "Changing the base URL requires entering the API key again.",
        )

    if row is None:
        row = LLMProviderSetting(
            workspace_id=workspace_id,
            provider=payload.provider,
            api_key_encrypted=_encrypt_secret(payload.api_key) if payload.api_key else None,
            base_url=base_url,
            model_name=payload.model_name,
            enabled=payload.enabled,
            config=dict(payload.config) if payload.config else None,
            created_by=user.id,
        )
        db.add(row)
    else:
        # Preserve existing key if caller passed no new one (PUT-merge).
        if payload.api_key is not None:
            row.api_key_encrypted = _encrypt_secret(payload.api_key)
        row.base_url = base_url
        row.model_name = payload.model_name
        row.enabled = payload.enabled
        row.config = dict(payload.config) if payload.config else None
        # A save that changes nothing must still make this the "latest" row.
        row.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)
    return _serialise_setting(row)


@router.delete(
    "/workspaces/{workspace_id}/llm/settings",
    status_code=status.HTTP_204_NO_CONTENT,
)
def clear_settings(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Remove the workspace's stored LLM provider row (key + config + all).

    Idempotent: 204 even if nothing was stored. Used by the UI's "Clear" button
    so users can fully remove an API key without entering a replacement first.
    """
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)
    rows = db.scalars(
        select(LLMProviderSetting).where(LLMProviderSetting.workspace_id == workspace_id)
    ).all()
    for row in rows:
        db.delete(row)
    db.commit()


@router.post(
    "/workspaces/{workspace_id}/llm/test-connection",
    response_model=TestConnectionResponse,
)
def test_connection(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> TestConnectionResponse:
    """Verify the workspace's configured provider + API key actually work."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_llm_caller(request, user, db, workspace_id)

    row = get_router().get_active_setting(db, workspace_id)
    if row is None:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "no_llm_provider_configured_enabled_for_this",
            "no LLM provider configured + enabled for this workspace",
        )
    ok, err, latency = get_router().test_connection(row)
    return TestConnectionResponse(
        ok=ok, provider=row.provider, model_name=row.model_name, error=err, latency_ms=latency
    )


# ------------------------------------------------------------ consultations


@router.post(
    "/llm/analyze-dataset",
    response_model=LLMConsultationRead,
)
def analyze_dataset(
    payload: AnalyzeDatasetRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    """Run the dataset-consultant advisory for one ``csv_upload`` DataSource."""
    if db.get(Workspace, payload.workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_llm_caller(request, user, db, payload.workspace_id)

    ds = db.get(DataSource, payload.data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if ds.workspace_id != payload.workspace_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "workspace_id_mismatch", "workspace_id mismatch"
        )
    if ds.kind not in ("csv_upload", "derived"):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "only_csv_upload_data_sources_are_supported",
            f"only csv_upload data sources are supported (got {ds.kind!r}).",
            kind=ds.kind,
        )
    try:
        csv_bytes = read_upload_bytes(ds.config, workspace_id=ds.workspace_id, db=db)
    except DatasourceDriverError as exc:
        raise ApiError(status.HTTP_410_GONE, "gone", str(exc)) from exc

    try:
        system, user_prompt = dataset_analysis.build_prompt(csv_bytes, payload.task_type_hint)
    except Exception as exc:  # noqa: BLE001 — a corrupt CSV is a client problem
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "could_not_read_csv_exc",
            f"could not read CSV: {exc}",
            exc=exc,
        ) from exc

    ctx = ConsultationContext(
        workspace_id=payload.workspace_id,
        user_id=user.id,
        language=request_language(request),
        consultation_type="dataset_analysis",
        system=system,
        user=user_prompt,
        output_schema=dataset_analysis.OUTPUT_SCHEMA,
        postprocess=plain_text_advice,
    )
    try:
        _advice, row = get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "no_llm_provider_configured_enabled_for_this", str(exc)
        ) from exc
    except RuntimeError as exc:
        # Audit row was already persisted — surface the error to the caller but
        # don't 500, since the failure is in an *advisory* subsystem.
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "upstream_error", str(exc)) from exc
    return _serialise_consultation(row)


@router.post(
    "/llm/design-experiment",
    response_model=LLMConsultationRead,
)
def design_experiment(
    payload: DesignExperimentRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    """Suggest a full RunConfig from a dataset + a plain-English goal.

    Reads the CSV profile (same columns + sample-values shape as
    `analyze-dataset`) and asks the LLM to propose task type, target,
    metric, preprocessing, and a model shortlist. User approves + copies
    into the New Experiment wizard — no one-click apply in v1 (waits on
    the canonical `RunConfig` Pydantic model, MVP-1 exit criterion).
    """
    if db.get(Workspace, payload.workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_llm_caller(request, user, db, payload.workspace_id)

    ds = db.get(DataSource, payload.data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if ds.workspace_id != payload.workspace_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "workspace_id_mismatch", "workspace_id mismatch"
        )
    if ds.kind not in ("csv_upload", "derived"):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "only_csv_upload_data_sources_are_supported",
            f"only csv_upload data sources are supported (got {ds.kind!r}).",
            kind=ds.kind,
        )
    try:
        csv_bytes = read_upload_bytes(ds.config, workspace_id=ds.workspace_id, db=db)
    except DatasourceDriverError as exc:
        raise ApiError(status.HTTP_410_GONE, "gone", str(exc)) from exc

    try:
        system, user_prompt = experiment_design.build_prompt(csv_bytes, payload.goal)
    except Exception as exc:  # noqa: BLE001 — a corrupt CSV is a client problem
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "could_not_read_csv_exc",
            f"could not read CSV: {exc}",
            exc=exc,
        ) from exc

    ctx = ConsultationContext(
        workspace_id=payload.workspace_id,
        user_id=user.id,
        language=request_language(request),
        consultation_type="experiment_design",
        system=system,
        user=user_prompt,
        output_schema=experiment_design.OUTPUT_SCHEMA,
        postprocess=plain_text_advice,
    )
    try:
        _advice, row = get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "no_llm_provider_configured_enabled_for_this", str(exc)
        ) from exc
    except RuntimeError as exc:
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "upstream_error", str(exc)) from exc
    return _serialise_consultation(row)


@router.post(
    "/llm/explain-run",
    response_model=LLMConsultationRead,
)
def explain_run(
    payload: ExplainRunRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    """Explain a completed run + suggest next experiments.

    Reads the Run's snapshot + leaderboard + the tail of its event stream,
    asks the LLM for a plain-prose explanation + concrete next actions.
    Guarded: only runs in terminal states can be explained.
    """
    # Access control traverses run → experiment → project (viewer: advisory read).
    run, exp, proj = require_run_role(db, user, payload.run_id, "viewer")
    workspace_id = proj.workspace_id
    # Reading the run is a project-viewer right; paying for a provider call
    # is not open to read-only workspace roles (LL-3).
    _require_llm_caller(request, user, db, workspace_id)

    if run.status not in ("succeeded", "failed", "cancelled"):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "run_is_in_state_status_wait_for",
            f"run is in state {run.status!r}; wait for a terminal state before explaining.",
            status_=run.status,
        )

    # Pull the run's event stream for context. Bounded to the first + last 50
    # in the consultation module; we send everything here.
    events = [
        {
            "kind": e.kind,
            "message": e.message,
            "payload": dict(e.payload) if e.payload else {},
            "duration_ms": e.duration_ms,
            "emitted_at": e.emitted_at.isoformat() if e.emitted_at else None,
        }
        # Bounded here as well: an agent may have written thousands of events, and the
        # prompt keeps only the first and last few (``run_explanation._truncate_events``).
        for e in reversed(
            db.scalars(
                select(Event).where(Event.run_id == run.id).order_by(Event.emitted_at.desc()).limit(200)
            ).all()
        )
    ]
    leaderboard = run.leaderboard if isinstance(run.leaderboard, list) else None

    system, user_prompt = run_explanation.build_prompt(
        run_snapshot=run.snapshot,
        status=run.status,
        duration_ms=run.duration_ms,
        leaderboard=leaderboard,
        events=events,
        error=run.error,
    )

    ctx = ConsultationContext(
        workspace_id=workspace_id,
        user_id=user.id,
        language=request_language(request),
        consultation_type="run_summary",
        system=system,
        user=user_prompt,
        output_schema=run_explanation.OUTPUT_SCHEMA,
        postprocess=plain_text_advice,
        project_id=exp.project_id,
        experiment_id=exp.id,
        run_id=run.id,
    )
    try:
        _advice, row = get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "no_llm_provider_configured_enabled_for_this", str(exc)
        ) from exc
    except RuntimeError as exc:
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "upstream_error", str(exc)) from exc
    return _serialise_consultation(row)


@router.post(
    "/llm/debug-run",
    response_model=LLMConsultationRead,
)
def debug_run(
    payload: DebugRunRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    """Diagnose a failed run's error + event tail.

    Only runs in ``status='failed'`` can be debugged; succeeded runs get
    `explain-run`, in-flight runs have nothing to debug yet.
    """
    run, exp, proj = require_run_role(db, user, payload.run_id, "viewer")
    workspace_id = proj.workspace_id
    # Reading the run is a project-viewer right; paying for a provider call
    # is not open to read-only workspace roles (LL-3).
    _require_llm_caller(request, user, db, workspace_id)

    if run.status != "failed":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "debug_is_for_failed_runs_only_run",
            f"debug is for failed runs only; run is {run.status!r}. "
            "Use /llm/explain-run for succeeded runs.",
            status_=run.status,
        )

    events = [
        {
            "kind": e.kind,
            "message": e.message,
            "payload": dict(e.payload) if e.payload else {},
            "duration_ms": e.duration_ms,
            "emitted_at": e.emitted_at.isoformat() if e.emitted_at else None,
        }
        for e in db.scalars(
            select(Event).where(Event.run_id == run.id).order_by(Event.emitted_at.asc())
        ).all()
    ]

    system, user_prompt = failure_debugging.build_prompt(
        run_snapshot=run.snapshot,
        error=run.error,
        events=events,
    )
    ctx = ConsultationContext(
        workspace_id=workspace_id,
        user_id=user.id,
        language=request_language(request),
        consultation_type="failure_debugging",
        system=system,
        user=user_prompt,
        output_schema=failure_debugging.OUTPUT_SCHEMA,
        postprocess=plain_text_advice,
        project_id=exp.project_id if exp else None,
        experiment_id=exp.id if exp else None,
        run_id=run.id,
    )
    try:
        _advice, row = get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "no_llm_provider_configured_enabled_for_this", str(exc)
        ) from exc
    except RuntimeError as exc:
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "upstream_error", str(exc)) from exc
    return _serialise_consultation(row)


def _readable_origin_run(
    db: Session, user: User, pipeline: Pipeline
) -> tuple[Run | None, Experiment | None]:
    """The pipeline's origin run and experiment, checked for project ``viewer``.

    ``(None, None)`` when the pipeline has no origin run (or it was deleted):
    the prompt then holds workspace-level data only.
    """
    if not pipeline.origin_run_id or db.get(Run, pipeline.origin_run_id) is None:
        return None, None
    run, exp, _proj = require_run_role(db, user, pipeline.origin_run_id, "viewer")
    return run, exp


@router.post(
    "/llm/review-deployment",
    response_model=LLMConsultationRead,
)
def review_deployment(
    payload: ReviewDeploymentRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    """Pre-deploy safety review for a Pipeline.

    Reads the Pipeline + its origin Run snapshot + leaderboard, asks the
    LLM to flag overfit / tiny-margin / missing-preprocessing risks, and
    deliver a verdict (APPROVE / APPROVE WITH CAVEATS / DO NOT DEPLOY).
    Advisory: the user still decides.
    """
    pipeline = db.get(Pipeline, payload.pipeline_id)
    if pipeline is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    _require_llm_caller(request, user, db, pipeline.workspace_id)

    # The prompt carries the origin run's snapshot and leaderboard: the
    # caller must be able to read that run's project, and the consultation
    # is stamped with it so the project filters on the read routes apply.
    origin_run, origin_exp = _readable_origin_run(db, user, pipeline)
    pipeline_payload = {
        "id": pipeline.id,
        "name": pipeline.name,
        "description": pipeline.description,
        "tags": list(pipeline.tags or []),
        "model_id": pipeline.model_id,
        "sha256": pipeline.sha256,
        "origin_run_id": pipeline.origin_run_id,
    }
    leaderboard = (
        origin_run.leaderboard if origin_run and isinstance(origin_run.leaderboard, list) else None
    )

    system, user_prompt = deployment_risk_review.build_prompt(
        pipeline=pipeline_payload,
        origin_run_snapshot=origin_run.snapshot if origin_run else None,
        leaderboard=leaderboard,
        origin_run_status=origin_run.status if origin_run else None,
    )
    ctx = ConsultationContext(
        workspace_id=pipeline.workspace_id,
        user_id=user.id,
        language=request_language(request),
        consultation_type="deployment_risk_review",
        system=system,
        user=user_prompt,
        output_schema=deployment_risk_review.OUTPUT_SCHEMA,
        postprocess=deployment_review_advice,
        project_id=origin_exp.project_id if origin_exp else None,
        experiment_id=origin_exp.id if origin_exp else None,
        run_id=origin_run.id if origin_run else None,
    )
    try:
        _advice, row = get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "no_llm_provider_configured_enabled_for_this", str(exc)
        ) from exc
    except RuntimeError as exc:
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "upstream_error", str(exc)) from exc
    return _serialise_consultation(row)


@router.post(
    "/llm/analyze-drift",
    response_model=LLMConsultationRead,
)
def analyze_drift(
    payload: AnalyzeDriftRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    """Interpret a drift report + recommend an action.

    Reads the DriftReport + its owning Deployment + (if linked) the Pipeline
    snapshot, asks the LLM to classify drift severity and name specific
    features driving it. Verdict: RETRAIN NOW / INVESTIGATE / MONITOR /
    NO ACTION. Advisory — the user still decides.
    """
    report = db.get(DriftReport, payload.drift_report_id)
    if report is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "drift_report_not_found", "drift report not found"
        )
    dep = db.get(Deployment, report.deployment_id)
    if dep is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "owning_deployment_missing", "owning deployment missing"
        )
    _require_llm_caller(request, user, db, dep.workspace_id)

    pipeline = db.get(Pipeline, dep.pipeline_id) if dep.pipeline_id else None
    origin_run, origin_exp = (
        _readable_origin_run(db, user, pipeline) if pipeline is not None else (None, None)
    )

    report_payload = {
        "id": report.id,
        "window_start": report.window_start.isoformat(),
        "window_end": report.window_end.isoformat(),
        "drift_score": report.drift_score,
        "drift_status": report.drift_status,
        # Under-sampled and unmonitorable features carry a placeholder score
        # of 0; drop it so the analyst cannot read "not measured" as "no drift".
        "feature_drift": {
            name: (
                {k: v for k, v in entry.items() if k != "score"}
                if isinstance(entry, dict)
                and entry.get("kind") in ("insufficient_data", "not_monitored")
                else entry
            )
            for name, entry in dict(report.feature_drift_json or {}).items()
        },
        "prediction_drift": dict(report.prediction_drift_json)
        if report.prediction_drift_json
        else None,
        "sample_size": report.sample_size,
    }
    deployment_payload = {
        "id": dep.id,
        "endpoint_slug": dep.endpoint_slug,
        "status": dep.status,
        "inference_count": dep.inference_count,
        "last_inference_at": dep.last_inference_at.isoformat() if dep.last_inference_at else None,
        "p50_latency_ms": dep.p50_latency_ms,
        "p95_latency_ms": dep.p95_latency_ms,
        "error_count": dep.error_count,
    }
    pipeline_payload: dict | None = None
    if pipeline is not None:
        pipeline_payload = {
            "id": pipeline.id,
            "name": pipeline.name,
            "model_id": pipeline.model_id,
            "tags": list(pipeline.tags or []),
        }

    system, user_prompt = drift_analysis.build_prompt(
        drift_report=report_payload,
        deployment=deployment_payload,
        pipeline=pipeline_payload,
    )
    ctx = ConsultationContext(
        workspace_id=dep.workspace_id,
        user_id=user.id,
        language=request_language(request),
        consultation_type="drift_analysis",
        system=system,
        user=user_prompt,
        output_schema=drift_analysis.OUTPUT_SCHEMA,
        postprocess=drift_analysis_advice,
        project_id=origin_exp.project_id if origin_exp else None,
        experiment_id=origin_exp.id if origin_exp else None,
        run_id=origin_run.id if origin_run else None,
    )
    try:
        _advice, row = get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "no_llm_provider_configured_enabled_for_this", str(exc)
        ) from exc
    except RuntimeError as exc:
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "upstream_error", str(exc)) from exc
    return _serialise_consultation(row)


_EDIT_ROLES = ADMIN_ROLES | frozenset({"ml_engineer", "data_scientist", "member"})


def _require_editor(user: User, db: Session, workspace_id: str) -> None:
    member = _require_access(user, db, workspace_id)
    if not user.is_superuser and (member is None or member.role not in _EDIT_ROLES):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_cannot_edit_pipelines",
            "your workspace role cannot edit pipelines",
        )


@router.post("/llm/suggest-pipeline", response_model=LLMConsultationRead)
def suggest_pipeline(
    payload: SuggestPipelineRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    """Suggest Pipeline Studio steps + algorithms from the dataset profile.

    Advisory only: nothing is saved to the spec and nothing runs. The prompt
    carries the aggregate profile (see ``pipeline_suggestion`` for the privacy
    contract: no rows, sample values, quantiles or min/max) and the model
    output is re-validated against the real step and model catalogues.

    Error contract: unlike the older consultation routes (502), a provider or
    parsing failure returns **200 with the persisted consultation and its
    ``error`` field set**, so the Studio can show the audited failure and offer
    a retry. Clients must check ``error`` rather than the status code. No
    provider configured is still a 400.
    """
    from pycaret_server.api import data_sources
    from pycaret_server.api.pipeline_specs import _data_source_ids

    # Persists a consultation about the spec: a write on its project (editor).
    spec, exp, proj = require_spec_role(db, user, payload.pipeline_spec_id, "editor")
    _require_llm_caller(request, user, db, proj.workspace_id)
    if exp.task == "time_series":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "the_pipeline_assistant_does_not_support_time",
            "The pipeline assistant does not support time_series tasks yet",
        )
    data_source_id = _data_source_ids(db, [spec]).get(spec.dataset_id or "")
    if not data_source_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "this_pipeline_has_no_data_source_to",
            "this pipeline has no data source to profile",
        )

    profile = data_sources.dataset_profile(data_source_id, user, db, target_column=exp.target or "")
    # One prompt-name map for both sides: the names the model sees and the
    # names the sanitizer maps its answer back from must be the same dict.
    names = pipeline_suggestion.prompt_name_map(pipeline_suggestion.profile_names(profile))
    system, user_prompt = pipeline_suggestion.build_prompt(
        profile, task=exp.task, target=exp.target or None, names=names
    )
    column_kinds = {
        str(c.get("name")): str(c.get("kind") or "") for c in profile.get("columns") or []
    }
    ctx = ConsultationContext(
        workspace_id=proj.workspace_id,
        user_id=user.id,
        language=request_language(request),
        consultation_type="pipeline_recommendation",
        system=system,
        user=user_prompt,
        output_schema=pipeline_suggestion.OUTPUT_SCHEMA,
        project_id=proj.id,
        postprocess=pipeline_suggestion.make_postprocess(
            task=exp.task, column_kinds=column_kinds, target=exp.target or None, names=names
        ),
    )
    try:
        _advice, row = get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "no_llm_provider_configured_enabled_for_this", str(exc)
        ) from exc
    except ConsultationFailed as exc:
        return _serialise_consultation(exc.row)
    return _serialise_consultation(row)


@router.post("/llm/consultations/{consultation_id}/decision", response_model=LLMConsultationRead)
def record_decision(
    consultation_id: str,
    payload: ConsultationDecisionRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    """Record that the user accepted or rejected a pipeline suggestion.

    Audit only: it never applies anything. Only successful
    ``pipeline_recommendation`` and ``copilot_proposal`` consultations take a
    decision (400 otherwise),
    and only once (409 on a second call), so the recorded decision cannot be
    silently overwritten. It is stored under ``response_json["decision"]``
    beside the untouched advice fields.
    """
    row = db.scalar(
        select(LLMConsultation).where(LLMConsultation.id == consultation_id).with_for_update()
    )
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "consultation_not_found", "consultation not found"
        )
    if row.project_id:
        require_project_role(db, user, row.project_id, "editor", not_found="consultation not found")
    else:
        _require_editor(user, db, row.workspace_id)
    if row.type not in ("pipeline_recommendation", "copilot_proposal") or row.error:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "only_a_successful_pipeline_suggestion_can_be",
            "only a successful pipeline suggestion can be accepted or rejected",
        )
    if (row.response_json or {}).get("decision"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "a_decision_was_already_recorded_for_this",
            "a decision was already recorded for this suggestion",
        )
    body = dict(row.response_json or {})
    body["decision"] = {
        "status": payload.decision,
        "decided_by": user.id,
        "decided_at": datetime.now(UTC).isoformat(),
    }
    row.response_json = body
    db.commit()
    db.refresh(row)
    return _serialise_consultation(
        row, hide_prompt=_prompt_hidden(row, user, _role_in(db, user, row.workspace_id))
    )


@router.get(
    "/workspaces/{workspace_id}/llm/consultations",
    response_model=list[LLMConsultationRead],
)
def list_consultations(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 50,
) -> list[LLMConsultationRead]:
    """Recent consultations for a workspace (newest first)."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    stmt = select(LLMConsultation).where(LLMConsultation.workspace_id == workspace_id)
    member = _require_access(user, db, workspace_id)
    if not _sees_all_consultations(user, member):
        # Prompts quote the caller's data: others only see their own.
        stmt = stmt.where(LLMConsultation.created_by == user.id)
    visible = visible_project_ids(db, user, workspace_id)
    if visible is not None:
        # Hide advice about runs in projects the caller cannot read.
        stmt = stmt.where(
            or_(LLMConsultation.project_id.is_(None), LLMConsultation.project_id.in_(visible))
        )
    rows = db.scalars(
        stmt.order_by(LLMConsultation.created_at.desc()).limit(max(1, min(limit, 500)))
    ).all()
    role = _role_in(db, user, workspace_id)
    return [_serialise_consultation(r, hide_prompt=_prompt_hidden(r, user, role)) for r in rows]


@router.get("/llm/consultations/{consultation_id}", response_model=LLMConsultationRead)
def get_consultation(
    consultation_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> LLMConsultationRead:
    row = db.get(LLMConsultation, consultation_id)
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "consultation_not_found", "consultation not found"
        )
    member = _require_access(user, db, row.workspace_id)
    if not _sees_all_consultations(user, member) and row.created_by != user.id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "consultation_not_found", "consultation not found"
        )
    if row.project_id:
        require_project_role(db, user, row.project_id, "viewer", not_found="consultation not found")
    return _serialise_consultation(
        row, hide_prompt=_prompt_hidden(row, user, _role_in(db, user, row.workspace_id))
    )
