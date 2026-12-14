"""FastAPI app factory.

Usage:
    from pycaret_server.app import create_app
    app = create_app()
    # uvicorn pycaret_server.app:create_app --factory --reload

Or via the CLI:
    pycaret-server serve --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware

from pycaret_server import __version__
from pycaret_server.api import (
    academy,
    admin,
    device_auth,
    agent_notebooks,
    agent_protocol,
    agency,
    agent_tools,
    analyses,
    api_keys,
    audit,
    auth,
    client_portal,
    autofe,
    backtests,
    backup,
    batch_definitions,
    batch_predictions,
    billing,
    integrations_hub,
    comments,
    compute_agents,
    compute_pools,
    copilot,
    compliance as compliance_api,
    evidence as evidence_api,
    connections,
    connectors as connectors_api,
    customers,
    data_import,
    data_prep,
    scale as scale_api,
    scale_agent as scale_agent_api,
    data_refresh,
    data_contracts,
    data_doctor,
    data_sources,
    automl as automl_api,
    autodoc as autodoc_api,
    automl_forecast,
    challengers as challengers_api,
    serving as serving_api,
    deploy_targets as deploy_targets_api,
    model_approvals as model_approvals_api,
    model_validation as model_validation_api,
    deployments,
    describe,
    drift,
    drift_alerts,
    ensembles,
    experiments,
    external_deployments,
    fairness,
    fairness_decision,
    recommenders,
    feature_platform,
    feature_store,
    git_repos,
    holdout_evaluations,
    google_auth,
    governance,
    image_predict,
    image_sources,
    sso as sso_api,
    text_features,
    decision,
    reason_codes,
    outcomes,
    rai,
    gains,
    crm_push,
    impact,
    whatif,
    integrations,
    llm,
    members,
    model_library,
    model_monitor,
    model_report,
    monitoring,
    notebook_collab,
    notebook_mgmt,
    notebook_servers,
    notebooks,
    ownership,
    pipeline_spec_diff,
    pipeline_specs,
    pipeline_steps,
    pipeline_templates,
    plots,
    project_members,
    actions,
    drivers,
    prediction_schedules,
    analyst_reports,
    project_state,
    ui_state,
    projects,
    public_contact,
    public_status,
    status_admin,
    queue_admin,
    recommendations,
    registry,
    retraining,
    run_downloads,
    runs,
    sample_data,
    schedules,
    setup,
    public_forms,
    shares,
    templates,
    tracking,
    trials,
    uplift,
    use_case_templates,
    validation_reports,
    webhooks,
    workspaces,
)
from pycaret_server.audit import AuditLogMiddleware
from pycaret_server.config import Settings, get_settings, warn_on_weak_secrets
from pycaret_server.db import Base
from pycaret_server.db.bootstrap import ensure_schema
from pycaret_server.ingest_limit import IngestBodyLimitMiddleware
from pycaret_server.llm.router import reset_router as reset_llm_router
from pycaret_server.mcp_gate import McpGate
from pycaret_server.openapi import (
    API_DESCRIPTION,
    API_TITLE,
    DOCS_URL,
    OPENAPI_URL,
    install_openapi,
)
from pycaret_server.predict_cors import PredictCorsMiddleware
from pycaret_server.predict_limits import PredictBodyLimitMiddleware
from pycaret_server.ratelimit import RateLimitHeadersMiddleware
from pycaret_server.request_errors import install_error_handlers
from pycaret_server.request_hygiene import RequestHygieneMiddleware
from pycaret_server.upload_gate import UploadGateMiddleware
from pycaret_server.runs.orchestrator import reset_orchestrator
from pycaret_server.safe_json import SafeJSONResponse
from pycaret_server.scheduler import (
    register_jobs_from_db,
    schedule_agent_sweep,
    schedule_notebook_reaper,
    schedule_scale_sweep,
    schedule_demo_purge,
    schedule_freshness_check,
    schedule_genai_maintenance,
    schedule_genai_online,
    schedule_cost_accrual,
    schedule_notebook_idle_stop,
    schedule_llm_maintenance,
    schedule_rag_sources,
    schedule_onvo_sync,
    schedule_reconcile,
    schedule_record_retention,
    schedule_audit_retention,
    schedule_share_purge,
    schedule_status_probe,
    shutdown_scheduler,
)
from pycaret_server.serving import reset_registry


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Lifespan hook: make sure the schema exists, then yield.

    Strategy:
    - If the DB already has the alembic_version table, no-op — the operator
      is managing migrations manually.
    - Else, if this is SQLite (dev / CI), apply the Alembic baseline. That
      keeps local dev one-command (`pycaret-server serve`) while still routing
      every schema change through a proper migration.
    - Else (Postgres / MySQL in production), fail loudly: explicit
      `alembic upgrade head` is required so schema drift is never silent.
    """
    settings = get_settings()
    warn_on_weak_secrets(settings)
    # Staging folders of image uploads that a killed process left in the temp dir.
    try:
        from pycaret_server.images.limits import sweep_orphans, sweep_slot_files

        sweep_orphans()
        sweep_slot_files()
    except Exception:  # noqa: BLE001 - housekeeping never stops the server
        pass
    # Pay for the dummy bcrypt hash now, not on the first unknown-account
    # login (that request would otherwise take twice as long, AU-5).
    from pycaret_server.api.auth import _dummy_password_hash

    _dummy_password_hash()
    # Resolve the engine at call time, not import time: a test module that
    # imports this module before its fixture sets PYCARET_DATABASE_URL would
    # otherwise leave us bound to the default engine / the wrong DB.
    import importlib

    engine = importlib.import_module("pycaret_server.db.session").engine
    ensure_schema(engine, dev_auto_migrate=settings.database_url.startswith("sqlite"))
    # Side-channel for tests + factory reuse: keep Base.metadata as a known-good
    # target in case an alternate runner wants to bypass Alembic entirely.
    _ = Base

    settings.artifact_dir.mkdir(parents=True, exist_ok=True)

    # Remove plot-cache directories whose trial is gone (a failed purge after
    # a delete leaves one behind). Best-effort.
    try:
        from pycaret_server.db import session as _sess
        from pycaret_server.storage.plot_cache import sweep_orphan_plot_caches

        with _sess.session_factory() as _db:
            sweep_orphan_plot_caches(_db)
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("plot cache sweep failed", exc_info=True)

    # Serving runtimes of active deployments start now (decisions 2026-12-09: no cold first
    # request after a restart); the others keep starting on demand. ``process`` launcher only.
    try:
        from pycaret_server.db import session as _rt_sess
        from pycaret_server.serving_ops.launcher import start_active_runtimes

        with _rt_sess.session_factory() as _db:
            start_active_runtimes(_db)
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("serving runtime boot start failed", exc_info=True)

    # Hydrate scheduled jobs from the DB. Best-effort: the scheduler is a
    # convenience layer, never the critical path — log + carry on if any
    # individual job fails to register.
    try:
        register_jobs_from_db()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("scheduler hydration failed")
    try:
        from pycaret_server import scheduler_lock
        from pycaret_server.pipedag import engine as pipedag_engine

        scheduler_lock.schedule_heartbeat()
        pipedag_engine.schedule_sweep()
        from pycaret_server.transforms import schedule as transforms_schedule

        transforms_schedule.schedule_backfill_sweep()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("pipeline scheduling failed")
    try:
        schedule_reconcile()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("scheduler reconcile scheduling failed")
    try:
        schedule_demo_purge()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("demo purge scheduling failed")
    try:
        schedule_cost_accrual()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("cost accrual scheduling failed")
    try:
        schedule_notebook_idle_stop()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("notebook idle stop scheduling failed")
    try:
        from pycaret_server.ragops.sources import set_app as _rag_sources_app

        _rag_sources_app(app)
        schedule_rag_sources()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("rag sources scheduling failed")
    try:
        schedule_llm_maintenance()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("llm maintenance scheduling failed")
    try:
        from pycaret_server.genai.online import set_app as _genai_online_app

        _genai_online_app(app)
        schedule_genai_online()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("genai online scheduling failed")
    try:
        schedule_genai_maintenance()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("genai maintenance scheduling failed")
    try:
        schedule_record_retention()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("record retention scheduling failed")
    try:
        schedule_onvo_sync()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("onvo sync scheduling failed")
    try:
        schedule_notebook_reaper()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("notebook reaper scheduling failed")
    try:
        schedule_agent_sweep()
        schedule_scale_sweep()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("agent sweep scheduling failed")
    try:
        from pycaret_server.compute.scaler import schedule_scaler

        schedule_scaler()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("compute pool scaler scheduling failed")
    try:
        from pycaret_server.pred_schedules.jobs import schedule_purge as schedule_pred_purge

        schedule_pred_purge()
        from pycaret_server.analyst_reports.jobs import schedule_purge as schedule_report_purge

        schedule_report_purge()
        from pycaret_server.pred_sink.jobs import schedule_sync as schedule_pred_sink_sync

        schedule_pred_sink_sync()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("prediction purge scheduling failed")
    try:
        from pycaret_server.activity.jobs import schedule as schedule_activity

        schedule_activity()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("inbox scheduling failed")
    try:
        from pycaret_server.scheduler import schedule_audit_sinks

        schedule_audit_sinks()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("audit stream scheduling failed")
    try:
        schedule_audit_retention()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("audit retention scheduling failed")
    try:
        schedule_freshness_check()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("freshness check scheduling failed")
    try:
        schedule_share_purge()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("share purge scheduling failed")
    try:
        schedule_status_probe()
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("status probe scheduling failed")
    try:
        # Model serving: rollouts, SLO alerts, async expiry, runtime status.
        from pycaret_server.db import session as _serving_sess
        from pycaret_server.scheduler import get_scheduler
        from pycaret_server.serving_ops.tick import schedule as schedule_serving_tick

        schedule_serving_tick(
            get_scheduler(), _serving_sess.session_factory, settings.serving_tick_seconds
        )
        if settings.stream_consumers_in_api:
            from pycaret_server.serving_ops.streams.supervisor import start_in_api

            start_in_api(_serving_sess.session_factory)
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("serving tick scheduling failed")

    if settings.smtp_host and not settings.public_base_url:
        import logging

        logging.getLogger(__name__).warning(
            "PYCARET_SMTP_HOST is set but PYCARET_PUBLIC_BASE_URL is not: "
            "account email (password reset, notifications) is disabled"
        )
    if settings.email_verification_enabled() and not (
        settings.smtp_host and settings.public_base_url
    ):
        import logging

        logging.getLogger(__name__).warning(
            "email verification is on but account email is not configured "
            "(PYCARET_SMTP_HOST / PYCARET_PUBLIC_BASE_URL): new accounts are NOT verified"
        )

    try:
        yield
    finally:
        from pycaret_server import mailer

        mailer.shutdown()
        # Tear down the run-orchestrator singleton so worker threads stop,
        # drop the in-memory deployment registry so cached pipelines don't
        # carry across processes (matters in reload mode), and reset the LLM
        # router so providers get rebuilt from fresh settings next boot.
        reset_orchestrator()
        reset_registry()
        reset_llm_router()
        try:
            from pycaret_server import scheduler_lock

            scheduler_lock.release_on_shutdown()
        except Exception:  # noqa: BLE001
            pass
        shutdown_scheduler()
        try:
            from pycaret_server.serving_ops import gateway as _serving_gateway
            from pycaret_server.serving_ops import launcher as _serving_launcher
            from pycaret_server.serving_ops.streams import supervisor as _stream_supervisor

            _stream_supervisor.stop_in_api()
            _serving_launcher.reset_launcher()
            from pycaret_server.deploytargets import service as _target_service

            _target_service.shutdown()
            _serving_gateway.reset_client()
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).warning("serving shutdown failed", exc_info=True)


def _split_csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _mcp_allowed_hosts(settings: Settings) -> list[str]:
    """Configured hosts plus the installation's own public host name."""
    hosts = _split_csv(settings.mcp_allowed_hosts)
    for url in (settings.public_base_url, settings.public_url):
        netloc = urlsplit(url or "").netloc.rpartition("@")[2]
        if netloc and netloc not in hosts:
            hosts.append(netloc)
    return hosts


def _build_mcp_app(settings: Settings, api_app: FastAPI) -> Any:
    """The Streamable HTTP MCP app for the optional ``/mcp`` route.

    Lives in the separate, internal ``mlflow-es-mcp`` package and acts only
    through ordinary REST requests carrying the caller's own API key, so it
    adds no authorization of its own. Those requests are dispatched in
    process into ``api_app`` with the MCP caller's peer address and proxy
    headers, not over loopback, so per-IP rate limits and the audit log see
    the real client. The caller is admitted by :class:`~pycaret_server.mcp_gate.McpGate`.
    """
    try:
        from mlflow_es_mcp.http_app import create_http_app
        from mlflow_es_mcp.inprocess import in_process_transport_factory
        from mlflow_es_mcp.server import ServerConfig
    except ImportError as exc:  # pragma: no cover - depends on the image
        raise RuntimeError(
            "PYCARET_MCP_ENABLED=true needs the packages packages/sdk-python and "
            "packages/mcp-server of this repository installed (infra/docker/Dockerfile.api "
            "does it); they are not published on any package index"
        ) from exc
    config = ServerConfig(
        # Never dialled: the transport hands requests straight to api_app.
        base_url="http://pycaret-api.internal",
        api_key_header="X-API-Key",
        transport_factory=in_process_transport_factory(api_app),
        # No retries: a 429 with Retry-After must not park a tool thread.
        extra_client_kwargs={"max_retries": 0},
        max_upload_bytes=settings.mcp_max_url_upload_bytes,
        website_url=settings.public_base_url or None,
    )
    return create_http_app(
        config,
        path="/mcp",
        allowed_hosts=_mcp_allowed_hosts(settings),
        allowed_origins=_split_csv(settings.mcp_allowed_origins),
    )


def _lifespan_with(holder: list[Any]) -> Any:
    """``_lifespan`` plus the MCP app's own lifespan (a parent never runs it).

    ``holder`` is filled after the FastAPI app exists, because the MCP app
    needs that app to dispatch into.
    """
    from mlflow_es_mcp.http_app import lifespan as sub_lifespan

    @asynccontextmanager
    async def combined(app: FastAPI):
        async with _lifespan(app), sub_lifespan(holder[0]):
            yield

    return combined


def create_app() -> FastAPI:
    """Build and return a configured FastAPI application."""
    settings = get_settings()
    # Share tokens are in URLs: never let them reach the access or error logs.
    from pycaret_server.sharing.redact import install as install_log_redaction

    install_log_redaction()
    # Cross-feature seams: pipedag <- dataval / dltrain, hpo and finetune <- dltrain (INT21b).
    from pycaret_server import seams

    seams.install()
    mcp_holder: list[Any] = []

    app = FastAPI(
        title=API_TITLE,
        version=__version__,
        description=API_DESCRIPTION,
        # Docs + schema are added by ``install_openapi`` under /api/ (reachable
        # through the web container's /api/ proxy) with root-path aliases.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        default_response_class=SafeJSONResponse,
        lifespan=_lifespan_with(mcp_holder) if settings.mcp_enabled else _lifespan,
    )

    # {detail, code, params} body for every failure (see pycaret_server.errors
    # and pycaret_server.request_errors).
    install_error_handlers(app)

    # CORS for the React UI dev server. In prod, set PYCARET_CORS_ORIGINS.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Audit-log middleware records POST/PATCH/PUT/DELETE on /api/v1/*.
    # Added here so every route is covered. See pycaret_server.audit.
    app.add_middleware(AuditLogMiddleware)
    # Text Postgres cannot store (NUL, half an emoji) and NaN in JSON bodies,
    # before the audit log and the routes read them.
    app.add_middleware(RequestHygieneMiddleware)
    # Outermost of the two: refuse oversize ingestion bodies before anything
    # (audit included) reads them.
    app.add_middleware(IngestBodyLimitMiddleware)
    # Predict bodies (anonymous on public deployments) are capped while read;
    # inside the predict CORS layer so a refusal is readable by a browser.
    app.add_middleware(PredictBodyLimitMiddleware)
    # Outside the audit log (which buffers mutating bodies) and the routes
    # (FastAPI parses multipart before auth): credentials and Content-Length
    # of uploads are checked before any body byte is read.
    app.add_middleware(UploadGateMiddleware)
    # X-RateLimit-* on API-key responses (state set by the API-key auth path).
    app.add_middleware(RateLimitHeadersMiddleware)
    # Outermost: landing origins may call the public contact form (that path
    # only); its preflight is answered before the global CORS policy.
    app.add_middleware(public_contact.ContactCorsMiddleware)
    # Any origin may call predict on ``public`` / ``api-key`` deployments.
    app.add_middleware(PredictCorsMiddleware)
    # learning.mymlflow.com calls /api/v1/academy/* (that prefix only).
    app.add_middleware(academy.AcademyCorsMiddleware)

    # Mount all /api/v1/* routers.
    for router in (
        setup.router,
        auth.router,
        google_auth.router,
        sso_api.public_router,
        sso_api.admin_router,
        api_keys.router,
        api_keys.workspace_router,
        describe.router,
        workspaces.router,
        members.router,
        ownership.router,
        ownership.incoming_router,
        projects.router,
        # Studio v2 Task 27 — project roles + comments.
        project_members.router,
        comments.router,
        experiments.router,
        runs.router,
        run_downloads.router,
        trials.router,
        data_sources.router,
        image_sources.router,
        image_predict.router,
        data_doctor.router,
        data_contracts.router,
        text_features.router,
        data_import.router,
        # Customer pack: RFM / ABC / cohorts and churn + value tables from orders.
        customers.router,
        # Runs logged from the user's own code (API key scope ``track``).
        tracking.router,
        # Prepare data: recipes that build a derived dataset.
        data_prep.router,
        # Data at scale: partitioned Parquet, out-of-core stats, partitioned batch.
        scale_api.router,
        scale_agent_api.router,
        data_refresh.router,
        deployments.router,
        challengers_api.router,
        # Model serving: dedicated runtimes, rollouts, SLOs, async + streaming inference.
        serving_api.router,
        # Deploy where the customer runs: target connections, revisions, GPU pools, edge export.
        deploy_targets_api.router,
        # AutoML: leaderboard insights, search log, blueprint, compare, quick challenger, forecast backtest.
        automl_api.router,
        automl_forecast.router,
        autodoc_api.router,
        compliance_api.router,
        evidence_api.router,
        model_approvals_api.router,
        model_validation_api.router,
        integrations.router,
        agent_tools.router,
        external_deployments.router,
        batch_predictions.router,
        integrations_hub.router,
        batch_definitions.router,
        holdout_evaluations.router,
        drift.router,
        # Task 24 — drift thresholds/alerts + guarded scheduled retraining.
        drift_alerts.router,
        retraining.router,
        llm.router,
        copilot.router,
        model_library.router,
        model_report.router,
        fairness.router,
        fairness_decision.router,
        uplift.router,
        validation_reports.router,
        recommenders.router,
        # Feature store: feature views, online store, point-in-time training sets.
        feature_store.router,
        feature_platform.router,
        schedules.router,
        templates.router,
        webhooks.router,
        backup.router,
        audit.router,
        plots.router,
        admin.router,
        # Phase 4 — data catalog (secrets, connections, datasets, lineage).
        connections.router,
        connectors_api.router,
        # Phase 5 — git integration.
        git_repos.router,
        # Phase 7 — model registry v2.
        registry.router,
        # Phase 10 — monitoring v2.
        monitoring.router,
        # Phase 12 — approval workflows.
        governance.router,
        # Phase 14 — queue + worker admin.
        queue_admin.router,
        # Phase 8 — notebook runtime.
        notebooks.router,
        # Phase 11 — statistical computing.
        analyses.router,
        # Bundled sample datasets (browse + register-as-DataSource).
        sample_data.router,
        # Pipeline Studio — pipeline spec CRUD/validate/execute + step catalog.
        pipeline_specs.router,
        pipeline_spec_diff.router,
        pipeline_templates.router,
        pipeline_steps.router,
        # Sub-project C — deterministic (rule-based) recommendation engine.
        recommendations.router,
        # Where each person left each pipeline, and their drafts.
        project_state.router,
        # nav-personas: the caller's persona preset, recents, pins and nav groups.
        ui_state.router,
        # Impact calculator: the holdout aggregated, priced in the browser.
        impact.router,
        # Gains / lift / calibration of a classifier, in plain words.
        gains.router,
        decision.router,
        # Adverse-action reason codes: why each denial, in the customer's words.
        reason_codes.router,
        # Real outcomes by business id: how each scored list did, control group.
        outcomes.router,
        # Write a scored list to HubSpot / Shopify / WooCommerce under the same rules as batch lists.
        crm_push.router,
        # What-if explorer: move a row's values, find what would flip the outcome.
        whatif.router,
        # Monitoring v2 (windows, alert rules, ground truth), explanations and Responsible AI.
        model_monitor.router,
        model_monitor.xrouter,
        rai.router,
        # Automatic feature engineering: propose new columns, measure which help.
        autofe.router,
        # Check a model on new labelled data: metrics, verdict, business view, drift.
        backtests.router,
        use_case_templates.router,
        # Studio v2 — Blend / Stack ensembles from the results screen.
        ensembles.router,
        # Studio v2 Task 28 — plans, usage and optional Stripe billing.
        billing.router,
        # Public (unauthenticated) sales contact form for the landing page.
        public_contact.router,
        public_status.router,
        status_admin.router,
        # Public read-only share links of a run's results (JSON + authed side).
        shares.router,
        # Scheduled predictions: a deployment scores a data source on a timetable.
        prediction_schedules.router,
        # Scheduled reports and threshold alerts on governed metrics / saved queries.
        analyst_reports.router,
        # Actions after prediction: rules that message Slack, Telegram, Zapier, ...
        actions.router,
        # Key drivers ("why did it change") and saved narrated summaries.
        drivers.router,
        # Public prediction forms of a deployment (authed side + public JSON).
        public_forms.router,
        # Agency mode: clients, white-label profile, client view links, usage export.
        agency.router,
        # Public JSON of a client view link.
        client_portal.router,
        # learning.mymlflow.com: learner accounts, progress, exams, certificates.
        academy.router,
        # Bring-your-own compute: agent management (users) and protocol (agents).
        compute_agents.router,
        agent_protocol.router,
        # Managed compute: Kubernetes clusters, pools that scale to zero, project quotas.
        compute_pools.router,
        # Real server-side notebooks, notebook versions / runs / git, agent notebook protocol, CLI sign-in.
        notebook_servers.router,
        notebook_mgmt.router,
        notebook_collab.router,
        agent_notebooks.router,
        device_auth.router,
    ):
        app.include_router(router, prefix="/api/v1")

    # Training from code: environments, jobs on the workspace's own agents, model packages.
    from pycaret_server.api import agent_work as agent_work_api
    from pycaret_server.api import model_packages as model_packages_api
    from pycaret_server.api import training as training_api

    app.include_router(training_api.router, prefix="/api/v1")
    app.include_router(model_packages_api.router, prefix="/api/v1")
    app.include_router(agent_work_api.router, prefix="/api/v1")

    # LLM endpoints: management API under /api/v1, the OpenAI-format gateway at
    # /llm/v1 (404 llm_endpoints_disabled unless PYCARET_LLM_ENDPOINTS_ENABLED).
    from pycaret_server.llm_endpoints import gateway as llm_gateway
    from pycaret_server.llm_endpoints import manage as llm_manage

    from pycaret_server.llm_endpoints import optimizer_api as llm_optimizer_api

    app.include_router(llm_manage.router, prefix="/api/v1")
    app.include_router(llm_optimizer_api.router, prefix="/api/v1")
    app.include_router(llm_gateway.router)
    # LLM vs classic models on the same holdout (needs the endpoints above).
    from pycaret_server.api import llm_vs as llm_vs_api

    app.include_router(llm_vs_api.router, prefix="/api/v1")
    # LLM evaluation (test sets, runs) and monitoring of live endpoint traffic.
    from pycaret_server.api import llm_eval as llm_eval_api

    app.include_router(llm_eval_api.router, prefix="/api/v1")
    # Data validation suites, dataset versions and the lineage graph / impact analysis.
    from pycaret_server.api import dataval as dataval_api

    app.include_router(dataval_api.router, prefix="/api/v1")

    # Model breadth (wave 14): custom metrics, bring-your-own estimators, neural networks in AutoML,
    # vision fine-tuning on agents, bias mitigation.
    from pycaret_server.api import fairness_mitigation as fairness_mitigation_api
    from pycaret_server.api import model_metrics as model_metrics_api
    from pycaret_server.api import vision_finetune as vision_finetune_api

    app.include_router(model_metrics_api.router, prefix="/api/v1")
    app.include_router(vision_finetune_api.router, prefix="/api/v1")
    app.include_router(fairness_mitigation_api.router, prefix="/api/v1")

    # Tracking at parity: experiments lifecycle, nested runs, search, inputs, artifacts, models.
    from pycaret_server.api import tracking_v2

    app.include_router(tracking_v2.router, prefix="/api/v1")
    # Shareable reports of tracked runs (versions, HTML / PDF export).
    from pycaret_server.api import tracking_reports

    app.include_router(tracking_reports.router, prefix="/api/v1")

    # DAG pipelines: definitions, runs, triggers, exports.
    from pycaret_server.api import orchestration as orchestration_api

    app.include_router(orchestration_api.router, prefix="/api/v1")
    # Calls of the MLflow tracking REST protocol, for clients that speak it.
    from pycaret_server.api import tracking_compat

    app.include_router(tracking_compat.router)
    # Logged models and the artifact service of the same protocol.
    from pycaret_server.api import tracking_compat_artifacts, tracking_compat_models

    app.include_router(tracking_compat_models.router)
    app.include_router(tracking_compat_artifacts.router)
    from pycaret_server.api import tracking_compat_mpu

    app.include_router(tracking_compat_mpu.router)
    # Dashboards of panels and metric alerts of tracked runs.
    from pycaret_server.api import tracking_boards

    app.include_router(tracking_boards.router, prefix="/api/v1")
    from pycaret_server.api import tracking_compat_registry

    app.include_router(tracking_compat_registry.router)
    # Import runs from a server that speaks the protocol, or from W&B export files.
    from pycaret_server.api import tracking_import

    app.include_router(tracking_import.router, prefix="/api/v1")
    # Models trained elsewhere: upload, check in a sandbox, register, deploy.
    from pycaret_server.api import model_uploads

    app.include_router(model_uploads.router, prefix="/api/v1")
    # Ask your data: plain-language questions run as validated query plans.
    from pycaret_server.api import ask_data as ask_data_api

    app.include_router(ask_data_api.router, prefix="/api/v1")
    # Viewer row security, view-as preview and signed embed tokens for BI.
    from pycaret_server.api import bi_security as bi_security_api

    app.include_router(bi_security_api.router, prefix="/api/v1")
    app.include_router(bi_security_api.public_router, prefix="/api/v1")
    # Dashboards: panels over governed metrics, public read-only snapshot links (/s/d/<token>).
    from pycaret_server.api import dashboards as dashboards_api
    from pycaret_server.api import dashboards_depth as dashboards_depth_api

    app.include_router(dashboards_depth_api.router, prefix="/api/v1")
    app.include_router(dashboards_api.router, prefix="/api/v1")
    app.include_router(dashboards_api.pages_router)
    from pycaret_server.api import resource_access as resource_access_api  # perm-coherence

    app.include_router(resource_access_api.router, prefix="/api/v1")
    from pycaret_server.perms import defaults as perm_defaults

    perm_defaults.register()
    # SQL editor: read-only queries, visual builder, saved queries with parameters.
    from pycaret_server.api import queries as queries_api

    app.include_router(queries_api.router, prefix="/api/v1")
    # requests-materialize: "ask data science" requests, and saved queries / pivots kept as datasets.
    from pycaret_server.api import materialize as materialize_api
    from pycaret_server.api import requests as requests_api

    app.include_router(requests_api.router, prefix="/api/v1")
    app.include_router(materialize_api.router, prefix="/api/v1")
    # pred-to-data: predictions and model health as data sources, write-back to customer databases.
    from pycaret_server.api import pred_sink as pred_sink_api

    app.include_router(pred_sink_api.router, prefix="/api/v1")
    # Governed metric definitions used by Ask your data and the key drivers.
    from pycaret_server.api import metrics as metrics_api

    app.include_router(metrics_api.router, prefix="/api/v1")
    # Semantic models: relationships, measures and time helpers over data sources.
    from pycaret_server.api import semantic as semantic_api

    app.include_router(semantic_api.router, prefix="/api/v1")
    # Pivot tables and no-code exploration (segment compare, cohorts, funnels).
    from pycaret_server.api import pivot as pivot_api

    app.include_router(pivot_api.router, prefix="/api/v1")
    # onboarding-personas: guided first run per persona (steps from real data, sample packs).
    from pycaret_server.api import onboarding as onboarding_api

    app.include_router(onboarding_api.router, prefix="/api/v1")
    # Science tools: statistics, symbolic maths, solvers, units, DoE, molecules, signals, fitting.
    from pycaret_server.api import science as science_api
    from pycaret_server.api import science_agent as science_agent_api

    app.include_router(science_api.router, prefix="/api/v1")
    app.include_router(science_agent_api.router, prefix="/api/v1")
    # Zero-shot labeling and field extraction on a text column.
    from pycaret_server.api import llm_extract as llm_extract_api

    app.include_router(llm_extract_api.router, prefix="/api/v1")
    # Foundation model catalog and fine-tuning (compute agents, provider-hosted).
    from pycaret_server.api import finetune as finetune_api

    app.include_router(finetune_api.router, prefix="/api/v1")

    # Data labeling: projects, annotators, agreement, adjudication, export.
    from pycaret_server.api import labeling as labeling_api

    app.include_router(labeling_api.router, prefix="/api/v1")

    # Hyperparameter optimization studies (search algorithms, pruning, ask / report / tell).
    from pycaret_server.api import hpo as hpo_api

    app.include_router(hpo_api.router, prefix="/api/v1")

    # Reproducibility records, reproduce-a-run and environment locks; cost management.
    from pycaret_server.api import costs as costs_api
    from pycaret_server.api import repro as repro_api

    app.include_router(repro_api.router, prefix="/api/v1")
    app.include_router(costs_api.router, prefix="/api/v1")
    # Ask your documents: a workspace knowledge base answered with cited passages.
    from pycaret_server.api import knowledge as knowledge_api

    app.include_router(knowledge_api.router, prefix="/api/v1")
    # GenAI ops: prompt registry, LLM traces (OTLP receiver), feedback and judges on traces.
    from pycaret_server.api import genai_prompts as genai_prompts_api
    from pycaret_server.api import genai_settings as genai_settings_api
    from pycaret_server.api import genai_traces as genai_traces_api

    app.include_router(genai_prompts_api.router, prefix="/api/v1")
    app.include_router(genai_traces_api.router, prefix="/api/v1")
    app.include_router(genai_settings_api.router, prefix="/api/v1")
    # The same traces and prompts for clients of the MLflow REST protocol, and OTLP at /v1.
    from pycaret_server.api import genai_compat as genai_compat_api

    app.include_router(genai_compat_api.r3)
    app.include_router(genai_compat_api.r2)
    app.include_router(genai_compat_api.otlp)

    # Enterprise identity: two-factor, roles / group mappings / security policy,
    # SAML 2.0 single sign-on and SCIM 2.0 provisioning (one block, so parallel
    # branches touching the list above do not collide with it).
    from pycaret_server.api import mfa as mfa_api
    from pycaret_server.api import saml as saml_api
    from pycaret_server.api import scim as scim_api
    from pycaret_server.api import workspace_roles as workspace_roles_api

    for router in (
        mfa_api.router,
        mfa_api.admin_router,
        workspace_roles_api.router,
        workspace_roles_api.policy_router,
        saml_api.admin_router,
        saml_api.public_router,
        saml_api.logout_router,
        scim_api.admin_router,
        scim_api.router,
    ):
        app.include_router(router, prefix="/api/v1")
    scim_api.install(app)

    # RAG pipeline builder, gateway guardrails, session / tool evaluation and the playground.
    from pycaret_server.api import ragops as ragops_api
    from pycaret_server.api import ragops_agents as ragops_agents_api
    from pycaret_server.api import ragops_guard as ragops_guard_api

    from pycaret_server.api import ragops_sources as ragops_sources_api

    app.include_router(ragops_api.router, prefix="/api/v1")
    app.include_router(ragops_sources_api.router, prefix="/api/v1")
    app.include_router(ragops_guard_api.router, prefix="/api/v1")
    app.include_router(ragops_agents_api.router, prefix="/api/v1")

    # w1-de-transforms: SQL models, DAG, backfill, stored data contracts.
    from pycaret_server.api import data_contracts as data_contracts_api
    from pycaret_server.api import transforms as transforms_api

    app.include_router(transforms_api.router, prefix="/api/v1")
    app.include_router(data_contracts_api.stored_router, prefix="/api/v1")

    # w2-catalog: owners, tags, certification, column notes, glossary, catalog search.
    from pycaret_server.api import catalog as catalog_api

    app.include_router(catalog_api.router, prefix="/api/v1")

    # Registry governance: aliases, transfers between workspaces / installations, CI status,
    # column-level lineage, OpenLineage export, catalog sync, audit streams.
    from pycaret_server.api import audit_streams as audit_streams_api
    from pycaret_server.api import lineage_governance as lineage_governance_api
    from pycaret_server.api import registry_governance as registry_governance_api

    app.include_router(registry_governance_api.router, prefix="/api/v1")
    app.include_router(lineage_governance_api.router, prefix="/api/v1")
    app.include_router(audit_streams_api.router, prefix="/api/v1")
    # entity-graph: global search, the entity registry and hand-made lineage links.
    from pycaret_server.api import search as entity_search_api

    app.include_router(entity_search_api.router, prefix="/api/v1")

    # inbox-activity: the bell and inbox, activity feeds, watches, chat / paging routes, one approvals list.
    from pycaret_server.api import approvals_inbox as approvals_inbox_api
    from pycaret_server.api import inbox as inbox_api

    app.include_router(inbox_api.router, prefix="/api/v1")
    app.include_router(inbox_api.activity_router, prefix="/api/v1")
    app.include_router(approvals_inbox_api.router, prefix="/api/v1")
    # Public share pages and images at /s/<token> (no auth, no prefix).
    app.include_router(shares.pages_router)
    # Private CSV link of a scheduled prediction at /p/<token>.csv (no auth, no prefix).
    app.include_router(prediction_schedules.pages_router)
    # Public prediction form pages at /f/<token> (no auth, no prefix).
    app.include_router(public_forms.pages_router)
    # Client view pages at /c/<token> (no auth, no prefix).
    app.include_router(client_portal.pages_router)

    # Optional remote MCP endpoint (PYCARET_MCP_ENABLED); off by default. A
    # plain route rather than Mount, so the exact URL /mcp answers instead of
    # 307-redirecting to /mcp/ (not every MCP client re-POSTs on a redirect).
    if settings.mcp_enabled:
        mcp_app = _build_mcp_app(settings, app)
        mcp_holder.append(mcp_app)
        app.router.add_route("/mcp", McpGate(mcp_app), include_in_schema=False)

    # Health + version endpoints at root.
    @app.get("/", tags=["meta"])
    def root() -> dict:
        return {
            "app": settings.app_name,
            "version": __version__,
            "docs": DOCS_URL,
            "openapi": OPENAPI_URL,
        }

    @app.get("/healthz", tags=["meta"])
    def healthz() -> dict:
        """Liveness. Asserts only that the process is answering HTTP.

        Deliberately dependency-free and deliberately unchanged:
        ``nginx.ui.conf`` proxies this path, so it is a published surface.
        Use ``/readyz`` for anything that gates traffic.
        """
        return {"ok": True}

    @app.get("/readyz", tags=["meta"])
    def readyz(response: Response) -> dict:
        """Readiness. Asserts the database is actually reachable.

        ``/healthz`` returns ``{"ok": True}`` unconditionally, so an API
        that could not reach Postgres still reported healthy — and because
        ``web`` gates on ``api: service_healthy`` and ``caddy`` gates on
        ``web``, the whole ingress came up green over a dead backend.

        ``SELECT 1`` and nothing more: a readiness probe that checks every
        subsystem turns any one dependency's blip into a rolling restart of
        a service that was serving fine. The database is the one thing no
        request can survive without.

        Returns 503 rather than raising, so the body always carries the
        reason — that is what an operator reads out of `docker inspect`.
        """
        from sqlalchemy import text

        from pycaret_server.db.session import engine

        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 — any driver error means not ready
            # Driver errors can carry hosts, users and DSN fragments, and this
            # probe is unauthenticated: log the detail, return a fixed string
            # (AU-9).
            logging.getLogger("pycaret_server.readyz").warning(
                "readiness: database unreachable", exc_info=True
            )
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return {
                "ok": False,
                "database": "unavailable",
                "detail": "database unreachable; see server logs",
            }
        return {"ok": True, "database": "ok"}

    # Account email (Task 25) is the email channel of the drift / retrain
    # notification seam (Task 24); it honours each user's switches.
    from pycaret_server.notifications import email_notifier, register_email_notifier

    register_email_notifier(email_notifier)

    # Fleet operations (ops-fleet): fleet table, batch actions, autoscaler, pod logs, runbooks.
    from pycaret_server.api import ops_fleet as ops_fleet_api

    app.include_router(ops_fleet_api.router, prefix="/api/v1")

    # AI agents (agent runtime): versioned specs, governed tools, approvals, traces.
    from pycaret_server.agent_runtime.platform import set_app as _agentrt_set_app
    from pycaret_server.api import agent_runtime as agent_runtime_api

    app.include_router(agent_runtime_api.router, prefix="/api/v1")
    app.include_router(agent_tools.manifest_router, prefix="/api/v1")
    # agents-ship: triggers, publishing (OpenAI-compatible, chat page, MCP), memory, evals.
    from pycaret_server.api import agent_ship as agent_ship_api

    app.include_router(agent_ship_api.router, prefix="/api/v1")
    app.include_router(agent_ship_api.hooks_router, prefix="/api/v1")
    app.include_router(agent_ship_api.public_router, prefix="/api/v1")
    app.include_router(agent_ship_api.gateway_router)
    _agentrt_set_app(app)

    install_openapi(app)
    return app


# Uvicorn entry point for `uvicorn pycaret_server.app:app`.
# Prefer `--factory` + `create_app` for test-friendliness.
app = create_app()
