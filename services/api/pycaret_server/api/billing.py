"""Usage and limits of the evaluation account; legacy plan checkout and webhooks.

mymlflow is sold as a license. The hosted app gives every workspace one
``evaluation`` account (all features, volume limits) and ``GET .../billing``
reports those limits next to the real usage, with how to buy a license. The
Stripe / ONVO routes below only answer while an operator keeps the retired
Free / Pro / Team plans on (``PYCARET_LEGACY_PLANS``); they stay so existing
subscriptions and their webhooks keep working.

Routes:

  GET  /workspaces/{id}/billing                limits and real usage (members)
  GET  /workspaces/{id}/billing/payments       payments received (owners / admins)
  POST /workspaces/{id}/billing/checkout       Stripe Checkout (owners / admins)
  POST /workspaces/{id}/billing/portal         Stripe Customer Portal (owners / admins)
  POST /workspaces/{id}/billing/onvo/checkout  ONVO payment frame ids (owners / admins)
  POST /workspaces/{id}/billing/onvo/confirm   re-read the paid ONVO subscription
  POST /workspaces/{id}/billing/onvo/cancel    end (or resume) at period end
  POST /billing/stripe/webhook                 signed Stripe events (no auth)
  POST /billing/onvo/webhook                   ONVO events, X-Webhook-Secret (no auth)

With hosted limits off (``PYCARET_EVALUATION_MODE=false``, the licensed
self-hosted default) the workspace reports the unlimited ``self_hosted`` plan
and ``limits`` is null. ``plans`` is empty and the write routes answer 404
unless legacy plans are on; each provider's routes answer 404 while that
provider is off.
Secret keys and webhook secrets are never returned or logged.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing import onvo as onvo_mod
from pycaret_server.billing import onvo_api, payment_mode
from pycaret_server.billing import account_limits
from pycaret_server.activity import limits as activity_limits
from pycaret_server.costs import limits as cost_limits
from pycaret_server.semantic import service as semantic_service
from pycaret_server.dashboards import limits as dashboard_limits
from pycaret_server.perms import limits as access_limits
from pycaret_server.billing import plans as plan_mod
from pycaret_server.billing import stripe_gateway as gateway
from pycaret_server.billing.webhook import apply_event
from pycaret_server.config import get_settings
from pycaret_server.db import BillingPayment, User, Workspace, get_db
from pycaret_server.dltrain import jobs as dltrain_jobs
from pycaret_server.errors import ApiError
from pycaret_server.tracking import service as tracking_svc

_log = logging.getLogger(__name__)

router = APIRouter(tags=["billing"])

# Workspace roles that may change the plan. Narrower than ADMIN_ROLES on
# purpose: a ``project_admin`` runs projects, not the subscription.
BILLING_ROLES = frozenset({"owner", "admin"})

Provider = Literal["stripe", "onvo"]


from pycaret_server.bi_security.embed import active_count as bi_embed_active  # noqa: E402
from pycaret_server.bi_security.service import policy_count as bi_policy_count  # noqa: E402


class UsageItem(BaseModel):
    key: Literal[
        "datasets",
        "storage",
        "concurrent_trials",
        "members",
        "projects",
        "deployments",
        "training_minutes",
        "endpoint_predictions",
        "automl_runs_today",
        "automl_minutes_today",
        "agency_clients",
        "finetune_jobs",
        "feature_views",
        "online_feature_rows",
        "traces",
        "training_jobs",
        "training_gpu_hours",
        "tracking_runs",
        "tracking_storage",
        "tracking_imports",
        "model_uploads",
        "serving_runtimes",
        "stream_consumers",
        "deploy_targets",
        "target_deployments",
        "online_evals",
        "dashboards",
        "saved_queries",
        "reproductions",
        "cost_budgets",
        "semantic_models",
        "integration_connections",
        "connections",
        "compute_pools",
        "pool_nodes",
        "feature_stream_ingests",
        "feature_transforms",
        "quarantined_rows",
        "manual_links",
        "activity_events",
        "inbox_routes",
        "watches",
        "transform_models",
        "transform_runs_today",
        "data_contracts",
        "glossary_terms",
        "catalog_llm_today",
        "rls_policies",
        "pred_sinks",
        "pred_sink_rows_today",
        "embed_tokens",
        "dashboards",
        "saved_queries",
        # agents-ship
        "ai_agents",
        "agent_runs_today",
        "agent_triggers",
        "agent_publications",
        # perm-coherence
        "access_groups",
        "resource_grants",
        "agent_memory_items",
        "collab_docs",
        "collab_comments",
        # bi-depth
        "dashboard_templates",
        "dashboard_exports",
        "open_requests",
        "materializations",
        "rag_sources",
        "gateway_cache_entries",
        "fleet_actions_today",
        "runbooks",
        "breach_workflows",
        "autoscale_policies",
    ]
    label: str
    # Whole numbers, except GPU hours (one decimal).
    current: int | float
    max: int | None
    unit: Literal["count", "bytes", "minutes", "hours"]
    # How often the counter starts again: ``month`` / ``day`` (UTC), or ``None`` (a stock).
    period: Literal["month", "day"] | None = None


class PlanLimitsRead(BaseModel):
    max_dataset_bytes: int | None
    max_datasets: int | None
    max_concurrent_trials: int | None
    max_storage_bytes: int | None
    max_members: int | None
    gpu: bool
    max_projects: int | None = None
    max_dataset_rows: int | None = None
    max_dataset_columns: int | None = None
    max_owned_workspaces: int | None = None
    max_concurrent_runs_per_user: int | None = None
    max_runs_per_day: int | None = None
    max_trial_seconds: int | None = None
    max_run_seconds: int | None = None
    # Series one forecasting run trains (one per SKU / store).
    max_forecast_series: int | None = None
    # AutoML: most algorithms and minutes of one run.
    max_automl_models: int | None = None
    max_automl_minutes: int | None = None
    max_automl_runs_per_day: int | None = None
    max_automl_minutes_per_day: int | None = None
    max_reproductions_per_day: int | None = None
    max_cost_budgets: int | None = None
    max_rls_policies: int | None = None
    max_embed_tokens: int | None = None
    max_semantic_models: int | None = None
    max_semantic_join_rows: int | None = None
    max_dashboards: int | None = None
    max_dashboard_templates: int | None = None
    max_dashboard_exports_per_day: int | None = None
    max_access_groups: int | None = None
    max_resource_grants: int | None = None
    max_saved_queries: int | None = None
    max_query_rows: int | None = None
    max_open_requests: int | None = None
    max_materializations: int | None = None
    max_rag_sources: int | None = None
    max_rag_source_items: int | None = None
    max_gateway_cache_entries: int | None = None
    max_materialize_rows: int | None = None
    max_pred_sinks: int | None = None
    max_pred_sink_rows_per_day: int | None = None
    max_pred_sink_retention_days: int | None = None
    max_pred_sink_destinations: int | None = None
    max_deployments: int | None = None
    max_endpoint_predictions_per_month: int | None = None
    max_training_cpu_minutes_per_month: int | None = None
    max_agency_clients: int | None = None
    max_form_predictions_per_month: int | None = None
    max_finetune_jobs_per_month: int | None = None
    max_feature_views: int | None = None
    max_online_feature_rows: int | None = None
    max_feature_stream_ingests: int | None = None
    max_feature_transforms: int | None = None
    max_quarantined_rows: int | None = None

    max_audit_sinks: int | None = None
    max_catalog_connections: int | None = None
    max_model_transfers_per_day: int | None = None
    # inbox-activity
    max_activity_retention_days: int | None = None
    max_activity_events: int | None = None
    max_inbox_routes: int | None = None
    max_watches: int | None = None

    # LLM traces accepted per UTC day, and the days one is kept.
    max_traces_per_day: int | None = None
    max_trace_retention_days: int | None = None
    # Online evaluation: model-judged verdicts per UTC day and rules per workspace.
    max_online_evals_per_day: int | None = None
    max_online_rules: int | None = None
    max_concurrent_training_jobs: int | None = None
    max_training_gpu_hours_per_month: int | None = None
    max_tracking_runs: int | None = None
    max_tracking_bytes: int | None = None
    max_hpo_trials_per_study: int | None = None
    max_hpo_parallelism: int | None = None
    max_hpo_active_studies: int | None = None
    max_hpo_studies: int | None = None
    max_pivot_cells: int | None = None
    max_saved_pivots: int | None = None
    max_pivot_rows: int | None = None
    max_science_sweep_points: int | None = None
    max_saved_science_reports: int | None = None
    max_science_seconds: int | None = None

    # Model serving (serving_ops).
    max_serving_runtimes: int | None = None
    max_runtime_replicas: int | None = None
    max_stream_consumers: int | None = None
    max_async_pending: int | None = None
    max_load_test_requests: int | None = None

    # Deploy targets (deploytargets).
    max_deploy_targets: int | None = None
    max_target_deployments: int | None = None
    max_target_replicas: int | None = None
    max_gpu_pool_gpus: int | None = None

    # INT21b: every evaluation cap is readable (labeling, data validation, pipelines, notebooks,
    # tracking imports, explanations, and the older ones the page did not list yet).
    max_log_bytes_per_day: int | None = None
    min_schedule_seconds: int | None = None
    max_compute_agents: int | None = None
    max_compute_clusters: int | None = None
    max_compute_pools: int | None = None
    max_pool_nodes: int | None = None
    max_pool_gpus: int | None = None
    max_manual_links: int | None = None
    max_images: int | None = None
    max_image_zip_bytes: int | None = None
    max_embed_seconds: int | None = None
    max_prediction_schedules: int | None = None
    max_prediction_rows: int | None = None
    max_prediction_runs_per_day: int | None = None
    # Scheduled reports and threshold alerts (analyst_reports).
    max_report_schedules: int | None = None
    max_report_recipients: int | None = None
    min_report_interval_seconds: int | None = None
    max_report_runs_per_day: int | None = None
    max_action_rules: int | None = None
    max_action_destinations: int | None = None
    max_challengers: int | None = None
    max_split_percent: int | None = None
    max_record_retention_days: int | None = None
    max_pipelines: int | None = None
    max_pipeline_steps: int | None = None
    max_pipeline_runs_per_day: int | None = None
    max_pipeline_triggers: int | None = None
    max_pipeline_parallel: int | None = None
    max_notebook_servers: int | None = None
    max_notebook_hours_per_month: int | None = None
    max_notebook_runs_per_month: int | None = None
    max_notebook_cpu: int | None = None
    max_notebook_memory_mb: int | None = None
    max_notebook_versions: int | None = None
    max_labeling_items: int | None = None
    max_validation_suites: int | None = None
    max_validation_runs_per_day: int | None = None
    # w1-de-transforms.
    max_transform_models: int | None = None
    max_transform_runs_per_day: int | None = None
    max_backfill_partitions: int | None = None
    max_fleet_actions_per_day: int | None = None
    max_fleet_action_targets: int | None = None
    max_runbooks: int | None = None
    max_breach_workflows: int | None = None
    max_autoscale_policies: int | None = None
    max_data_contracts: int | None = None
    # w2-catalog.
    max_glossary_terms: int | None = None
    max_catalog_llm_per_day: int | None = None
    max_tracking_imports_per_day: int | None = None
    max_model_upload_bytes: int | None = None
    max_model_uploads_per_day: int | None = None
    max_explained_rows_per_day: int | None = None
    # INT21c: scale and cloud integrations.
    max_scale_rows: int | None = None
    max_scale_batch_rows: int | None = None
    max_integration_connections: int | None = None
    max_integration_import_bytes: int | None = None
    max_connections: int | None = None
    max_connector_import_rows: int | None = None
    max_saved_queries: int | None = None
    max_query_rows: int | None = None
    # Agent runtime: agents kept, runs started per UTC day, steps of one run.
    max_agents: int | None = None
    max_agent_runs_per_day: int | None = None
    max_agent_steps: int | None = None
    # agents-ship
    max_agent_triggers: int | None = None
    max_agent_publications: int | None = None
    max_agent_memory_items: int | None = None
    max_agent_eval_cases: int | None = None
    # collab-notebooks
    max_collab_editors: int | None = None
    max_collab_docs: int | None = None
    max_collab_comments: int | None = None
    max_collab_doc_bytes: int | None = None
    agency: bool | None = None
    model_approvals: bool | None = None


class PlanOption(BaseModel):
    id: Literal["free", "pro", "team"]
    label: str
    price_label: str | None
    limits: PlanLimitsRead
    is_current: bool
    purchasable: bool
    # Providers that can sell this plan on this server.
    providers: list[Provider]


class BillingOverview(BaseModel):
    workspace_id: str
    plan: str
    plan_label: str
    plan_status: str | None
    billing_enabled: bool
    can_manage: bool
    has_subscription: bool
    limits: PlanLimitsRead | None
    usage: list[UsageItem]
    artifact_bytes: int
    dataset_bytes: int
    # True when the owner's other free workspaces use the same storage.
    storage_shared: bool
    plans: list[PlanOption]
    # Payment providers configured on this server.
    providers: list[Provider]
    # Provider of the workspace's live subscription, if any.
    subscription_provider: Provider | None
    # ONVO subscriptions are managed here (ONVO has no customer portal).
    period_end: datetime | None
    cancel_at_period_end: bool
    onvo_mode: Literal["test", "live"] | None
    # False when this viewer cannot buy yet although providers are set up
    # (test-mode payments on a production server): "Payments open soon".
    payments_open: bool
    sales_email: str
    # True while the hosted evaluation limits apply (false: licensed self-hosted).
    evaluation: bool = False
    # Where to read about and ask for a license.
    license_url: str = ""


class PaymentRead(BaseModel):
    id: str
    provider: str
    plan: str
    plan_label: str
    status: str
    amount_minor: int | None
    currency: str | None
    paid_at: datetime
    period_end: datetime | None


class OnvoCheckoutResponse(BaseModel):
    provider: Literal["onvo"] = "onvo"
    plan: Literal["pro", "team"]
    # Everything ONVO's widget needs, nothing more. The publishable key is
    # public by design: it can only pay a subscription this server created.
    public_key: str
    subscription_id: str
    customer_id: str
    sdk_url: str
    mode: Literal["test", "live"]


class OnvoConfirmRequest(BaseModel):
    subscription_id: str


class OnvoCancelRequest(BaseModel):
    # True: end at the end of the paid period. False: keep renewing (undo).
    cancel_at_period_end: bool


class OnvoSyncResponse(BaseModel):
    outcome: str
    plan: str
    plan_status: str | None
    cancel_at_period_end: bool
    period_end: datetime | None


class CheckoutRequest(BaseModel):
    plan: Literal["pro", "team"]


class RedirectResponse(BaseModel):
    url: str


def _can_manage(user, db: Session, workspace_id: str) -> bool:
    if user.is_superuser:
        return True
    m = _require_access(user, db, workspace_id)
    return m is not None and m.role in BILLING_ROLES


def _workspace(db: Session, user, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, ws.id)
    return ws


def _enabled_providers() -> list[Provider]:
    s = get_settings()
    out: list[Provider] = []
    if s.stripe_enabled:
        out.append("stripe")
    if s.onvo_enabled:
        out.append("onvo")
    return out


def _require_billing_manager(
    db: Session,
    user,
    workspace_id: str,
    provider: Provider | None = None,
    *,
    purchase: bool = False,
) -> Workspace:
    """The workspace, for a caller who may manage its billing.

    ``purchase`` marks the calls that can raise the plan: with test-mode
    payments on a production server they are for superusers only.
    """
    ws = _workspace(db, user, workspace_id)
    if not get_settings().checkout_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "billing_is_not_enabled_on_this_server",
            "billing is not enabled on this server",
        )
    if provider is not None and provider not in _enabled_providers():
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "payment_provider_not_enabled",
            f"{provider} payments are not enabled on this server",
            provider=provider,
        )
    if not _can_manage(user, db, ws.id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "workspace_owner_or_admin_required",
            "workspace owner or admin required",
        )
    if purchase and provider is not None:
        payment_mode.require_purchase(db, user, ws, provider)
    return ws


def _traces_today(db: Session, workspace_id: str) -> int:
    from pycaret_server.genai.service import traces_today

    return traces_today(db, workspace_id)


def _online_evals_today(db: Session, workspace_id: str) -> int:
    from pycaret_server.genai.online import evals_today

    return evals_today(db, workspace_id)


def _transform_models(db: Session, workspace_id: str) -> int:
    from pycaret_server.transforms.limits import model_count

    return model_count(db, workspace_id)


def _transform_runs_today(db: Session, workspace_id: str) -> int:
    from pycaret_server.transforms.limits import runs_today

    return runs_today(db, workspace_id)


def _data_contracts(db: Session, workspace_id: str) -> int:
    from pycaret_server.contracts.service import contract_count

    return contract_count(db, workspace_id)


def _glossary_terms(db: Session, workspace_id: str) -> int:
    from pycaret_server.catalog.limits import term_count

    return term_count(db, workspace_id)


def _catalog_llm_today(db: Session, workspace_id: str) -> int:
    from pycaret_server.catalog.limits import llm_today

    return llm_today(db, workspace_id)


def _limits_read(plan: str) -> PlanLimitsRead | None:
    limits = plan_mod.limits_for(plan)
    return None if limits is None else PlanLimitsRead(**limits.model_dump())


def _manual_links(db: Session, workspace_id: str) -> int:
    from pycaret_server.entities import limits as entity_limits

    return entity_limits.manual_link_count(db, workspace_id)


def _open_requests(db: Session, workspace_id: str) -> int:
    from pycaret_server.requests.limits import open_request_count

    return open_request_count(db, workspace_id)


def _materializations(db: Session, workspace_id: str) -> int:
    from pycaret_server.requests.limits import materialization_count

    return materialization_count(db, workspace_id)
def _rag_sources(db: Session, workspace_id: str) -> int:
    from pycaret_server.ragops.source_limits import source_count

    return source_count(db, workspace_id)


def _gateway_cache_entries(db: Session, workspace_id: str) -> int:
    from pycaret_server.llm_endpoints.optimizer_limits import cache_entry_count

    return cache_entry_count(db, workspace_id)




def _pred_sink_count(db: Session, workspace_id: str) -> int:
    from pycaret_server.pred_sink.limits import sink_count

    return sink_count(db, workspace_id)


def _pred_sink_rows_today(db: Session, workspace_id: str) -> int:
    from pycaret_server.pred_sink.limits import rows_today

    return rows_today(db, workspace_id)
def _saved_queries(db: Session, workspace_id: str) -> int:
    from pycaret_server.queries.limits import saved_query_count

    return saved_query_count(db, workspace_id)


def _integration_connections(db: Session, workspace_id: str) -> int:
    """Connections of the kinds counted against ``max_integration_connections`` (usage page)."""
    from sqlalchemy import func

    from pycaret_server.api.connections import INTEGRATION_KINDS
    from pycaret_server.db import Connection

    return int(
        db.scalar(
            select(func.count(Connection.id)).where(
                Connection.workspace_id == workspace_id, Connection.kind.in_(INTEGRATION_KINDS)
            )
        )
        or 0
    )


def _connection_count(db: Session, workspace_id: str) -> int:
    """Every connection of the workspace (usage page, ``max_connections``)."""
    from pycaret_server.connectors import limits as connector_limits

    return connector_limits.connection_count(db, workspace_id)


def _compute_count(db: Session, workspace_id: str, what: str) -> int:
    from sqlalchemy import func as _f

    from pycaret_server.compute.models import NODE_ACTIVE, ComputePool, ComputePoolNode

    if what == "pools":
        q = select(_f.count()).select_from(ComputePool).where(ComputePool.workspace_id == workspace_id)
    else:
        q = select(_f.count()).select_from(ComputePoolNode).where(
            ComputePoolNode.workspace_id == workspace_id, ComputePoolNode.status.in_(NODE_ACTIVE))
    return int(db.scalar(q) or 0)


def _fleet_usage(db: Session, workspace_id: str, cap: Any) -> list[UsageItem]:
    """ops-fleet: batch actions today, runbooks, breach workflows, autoscale policies."""
    from pycaret_server.ops_fleet.limits import usage_counts

    n = usage_counts(db, workspace_id)
    rows = (
        ("fleet_actions_today", "Fleet actions today", "max_fleet_actions_per_day", "day"),
        ("runbooks", "Runbooks", "max_runbooks", None),
        ("breach_workflows", "Breach workflows", "max_breach_workflows", None),
        ("autoscale_policies", "Autoscale policies", "max_autoscale_policies", None),
    )
    return [
        UsageItem(key=key, label=label, current=n[key], max=cap(attr), unit="count", period=period)
        for key, label, attr, period in rows
    ]


def _serving_count(db: Session, workspace_id: str, what: str) -> int:
    """Serving runtimes or stream consumers of a workspace (usage page)."""
    from sqlalchemy import func

    from pycaret_server.serving_ops.models import ServingRuntime, StreamConsumer

    model = ServingRuntime if what == "runtimes" else StreamConsumer
    return int(
        db.scalar(select(func.count()).select_from(model).where(model.workspace_id == workspace_id)) or 0
    )


def _target_count(db: Session, workspace_id: str, what: str) -> int:
    """Deploy targets or models deployed to them (usage page)."""
    from sqlalchemy import func

    from pycaret_server.deploytargets.models import DeployTarget, TargetDeployment

    model = DeployTarget if what == "targets" else TargetDeployment
    return int(
        db.scalar(select(func.count()).select_from(model).where(model.workspace_id == workspace_id)) or 0
    )


def _price_label(plan: str) -> str | None:
    s = get_settings()
    return {"pro": s.plan_price_label_pro, "team": s.plan_price_label_team}.get(plan)


def _price_id(plan: str) -> str | None:
    s = get_settings()
    return {"pro": s.stripe_price_id_pro, "team": s.stripe_price_id_team}.get(plan)


def _plan_providers(plan: str, enabled: list[Provider]) -> list[Provider]:
    """Providers of ``enabled`` with a price for ``plan``."""
    out: list[Provider] = []
    if "stripe" in enabled and _price_id(plan):
        out.append("stripe")
    if "onvo" in enabled and onvo_mod.price_for_plan(plan):
        out.append("onvo")
    return out


def _subscription_provider(ws: Workspace) -> Provider | None:
    if ws.stripe_subscription_id:
        return "stripe"
    if onvo_mod.has_live_subscription(ws):
        return "onvo"
    return None


def _web_base_url() -> str:
    s = get_settings()
    if s.public_base_url:
        return s.public_base_url
    if s.cors_origins:
        return s.cors_origins[0].rstrip("/")
    raise gateway.BillingUnavailable("set PYCARET_PUBLIC_BASE_URL to enable checkout")


def _billing_page_url(workspace_id: str, query: str = "") -> str:
    return f"{_web_base_url()}/workspaces/{workspace_id}/billing{query}"



def _agent_usage(db: Session, workspace_id: str, cap: Any) -> list[UsageItem]:
    """agents-ship: AI agents, runs today, triggers, published aliases, memory items."""
    from pycaret_server.agent_runtime.limits import usage_counts

    n = usage_counts(db, workspace_id)
    rows = (
        ("ai_agents", "AI agents", "max_agents", None),
        ("agent_runs_today", "AI agent runs today", "max_agent_runs_per_day", "day"),
        ("agent_triggers", "AI agent triggers", "max_agent_triggers", None),
        ("agent_publications", "Published AI agents", "max_agent_publications", None),
        ("agent_memory_items", "AI agent memory items", "max_agent_memory_items", None),
    )
    return [
        UsageItem(key=key, label=label, current=n[key], max=cap(attr), unit="count", period=period)
        for key, label, attr, period in rows
    ]

def _collab_usage(db: Session, workspace_id: str, cap: Any) -> list[UsageItem]:
    """collab-notebooks: notebooks with a live document, and cell comments."""
    from pycaret_server.collab.limits import usage_counts

    n = usage_counts(db, workspace_id)
    return [
        UsageItem(key="collab_docs", label="Live notebook documents", current=n["collab_docs"],
                  max=cap("max_collab_docs"), unit="count"),
        UsageItem(key="collab_comments", label="Notebook cell comments", current=n["collab_comments"],
                  max=cap("max_collab_comments"), unit="count"),
    ]


@router.get("/workspaces/{workspace_id}/billing", response_model=BillingOverview)
def get_billing(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> BillingOverview:
    """Evaluation limits and real usage counts. Any workspace member can read it."""
    ws = _workspace(db, user, workspace_id)
    settings = get_settings()
    plan = plan_mod.effective_plan(ws)
    limits = plan_mod.limits_for(plan)
    usage = plan_mod.workspace_usage(db, ws.id)

    def cap(attr: str) -> int | None:
        return None if limits is None else getattr(limits, attr)

    items = [
        UsageItem(
            key="datasets",
            label="Datasets",
            current=usage.datasets,
            max=cap("max_datasets"),
            unit="count",
        ),
        UsageItem(
            key="storage",
            label="Storage",
            current=usage.storage_bytes,
            max=cap("max_storage_bytes"),
            unit="bytes",
        ),
        UsageItem(
            key="concurrent_trials",
            label="Concurrent trials",
            current=usage.active_trials,
            max=cap("max_concurrent_trials"),
            unit="count",
        ),
        UsageItem(
            key="members",
            label="Members",
            current=usage.members,
            max=cap("max_members"),
            unit="count",
        ),
    ]
    if settings.billing_enabled:
        items += [
            UsageItem(
                key="projects",
                label="Projects",
                current=account_limits.project_count(db, ws.id),
                max=cap("max_projects"),
                unit="count",
            ),
            UsageItem(
                key="deployments",
                label="Deployments",
                current=account_limits.deployment_count(db, ws.id),
                max=cap("max_deployments"),
                unit="count",
            ),
            UsageItem(
                key="training_minutes",
                label="Training minutes",
                current=round(account_limits.training_minutes_this_month(db, ws.id)),
                max=cap("max_training_cpu_minutes_per_month"),
                unit="minutes",
                period="month",
            ),
            UsageItem(
                key="endpoint_predictions",
                label="Endpoint predictions",
                current=account_limits.endpoint_predictions_this_month(db, ws.id),
                max=cap("max_endpoint_predictions_per_month"),
                unit="count",
                period="month",
            ),
            UsageItem(
                key="finetune_jobs",
                label="Fine-tuning jobs",
                current=account_limits.finetune_jobs_this_month(db, ws.id),
                max=cap("max_finetune_jobs_per_month"),
                unit="count",
                period="month",
            ),
            UsageItem(
                key="automl_runs_today",
                label="AutoML runs today",
                current=account_limits.automl_used_today(db, ws.id)[0],
                max=cap("max_automl_runs_per_day"),
                unit="count",
                period="day",
            ),
            UsageItem(
                key="automl_minutes_today",
                label="AutoML minutes today",
                current=account_limits.automl_used_today(db, ws.id)[1],
                max=cap("max_automl_minutes_per_day"),
                unit="minutes",
                period="day",
            ),
            UsageItem(
                key="agency_clients",
                label="Agency clients",
                current=account_limits.client_count(db, ws.id),
                max=cap("max_agency_clients"),
                unit="count",
            ),
            UsageItem(
                key="feature_views",
                label="Feature views",
                current=account_limits.feature_view_count(db, ws.id),
                max=cap("max_feature_views"),
                unit="count",
            ),
            UsageItem(
                key="online_feature_rows",
                label="Online feature rows",
                current=account_limits.online_feature_row_count(db, ws.id),
                max=cap("max_online_feature_rows"),
                unit="count",
            ),
            UsageItem(
                key="feature_stream_ingests",
                label="Feature streams",
                current=account_limits.feature_stream_count(db, ws.id),
                max=cap("max_feature_stream_ingests"),
                unit="count",
            ),
            UsageItem(
                key="feature_transforms",
                label="On-demand transform sets",
                current=account_limits.feature_transform_count(db, ws.id),
                max=cap("max_feature_transforms"),
                unit="count",
            ),
            UsageItem(
                key="quarantined_rows",
                label="Rows in quarantine",
                current=account_limits.quarantined_row_count(db, ws.id),
                max=cap("max_quarantined_rows"),
                unit="count",
            ),
            # inbox-activity
            UsageItem(
                key="activity_events",
                label="Activity events kept",
                current=activity_limits.event_count(db, ws.id),
                max=cap("max_activity_events"),
                unit="count",
            ),
            UsageItem(
                key="inbox_routes",
                label="Chat and paging routes",
                current=activity_limits.route_count(db, ws.id),
                max=cap("max_inbox_routes"),
                unit="count",
            ),
            UsageItem(
                key="watches",
                label="Followed items",
                current=activity_limits.watch_count(db, ws.id),
                max=cap("max_watches"),
                unit="count",
            ),
            *_fleet_usage(db, ws.id, cap),
            UsageItem(
                key="transform_models",
                label="SQL models",
                current=_transform_models(db, ws.id),
                max=cap("max_transform_models"),
                unit="count",
            ),
            UsageItem(
                key="transform_runs_today",
                label="Model runs today",
                current=_transform_runs_today(db, ws.id),
                max=cap("max_transform_runs_per_day"),
                unit="count",
                period="day",
            ),
            UsageItem(
                key="data_contracts",
                label="Data contracts",
                current=_data_contracts(db, ws.id),
                max=cap("max_data_contracts"),
                unit="count",
            ),
            UsageItem(
                key="glossary_terms",
                label="Glossary terms",
                current=_glossary_terms(db, ws.id),
                max=cap("max_glossary_terms"),
                unit="count",
            ),
            UsageItem(
                key="catalog_llm_today",
                label="Catalog suggestions today",
                current=_catalog_llm_today(db, ws.id),
                max=cap("max_catalog_llm_per_day"),
                unit="count",
                period="day",
            ),
            UsageItem(
                key="traces",
                label="LLM traces today",
                current=_traces_today(db, ws.id),
                max=cap("max_traces_per_day"),
                unit="count",
                period="day",
            ),
            UsageItem(
                key="reproductions",
                label="Reproductions today",
                current=cost_limits.reproductions_today(db, ws.id),
                max=cap("max_reproductions_per_day"),
                unit="count",
                period="day",
            ),
            UsageItem(
                key="training_jobs",
                label="Training jobs running",
                current=dltrain_jobs.active_jobs(db, ws.id),
                max=cap("max_concurrent_training_jobs"),
                unit="count",
            ),
            UsageItem(
                key="training_gpu_hours",
                label="GPU hours (training jobs)",
                current=round(dltrain_jobs.gpu_hours_this_month(db, ws.id), 1),
                max=cap("max_training_gpu_hours_per_month"),
                unit="hours",
                period="month",
            ),
            UsageItem(
                key="tracking_runs",
                label="Runs logged from code",
                current=tracking_svc.workspace_run_count(db, ws.id),
                max=tracking_svc.workspace_cap(
                    db, ws.id, "max_tracking_runs", get_settings().tracking_max_runs_per_workspace
                ),
                unit="count",
            ),
            UsageItem(
                key="tracking_storage",
                label="Files logged from code",
                current=tracking_svc.workspace_tracking_bytes(db, ws.id),
                max=tracking_svc.workspace_cap(
                    db, ws.id, "max_tracking_bytes", get_settings().tracking_max_bytes_per_workspace
                ),
                unit="bytes",
            ),
            UsageItem(
                key="tracking_imports",
                label="Imports started today",
                current=tracking_svc.workspace_imports_today(db, ws.id),
                max=tracking_svc.workspace_cap(
                    db, ws.id, "max_tracking_imports_per_day", max(1, get_settings().tracking_max_imports_per_day)
                ),
                unit="count",
            ),
            UsageItem(
                key="model_uploads",
                label="Models imported today",
                current=_model_uploads_today(db, ws.id),
                max=_model_uploads_cap(db, ws.id),
                unit="count",
            ),
            UsageItem(
                key="serving_runtimes",
                label="Serving runtimes",
                current=_serving_count(db, ws.id, "runtimes"),
                max=cap("max_serving_runtimes"),
                unit="count",
            ),
            UsageItem(
                key="stream_consumers",
                label="Stream consumers",
                current=_serving_count(db, ws.id, "consumers"),
                max=cap("max_stream_consumers"),
                unit="count",
            ),
            UsageItem(
                key="deploy_targets",
                label="Deploy targets",
                current=_target_count(db, ws.id, "targets"),
                max=cap("max_deploy_targets"),
                unit="count",
            ),
            UsageItem(
                key="target_deployments",
                label="Models on deploy targets",
                current=_target_count(db, ws.id, "deployments"),
                max=cap("max_target_deployments"),
                unit="count",
            ),
            UsageItem(
                key="online_evals",
                label="Online evaluations today",
                current=_online_evals_today(db, ws.id),
                max=cap("max_online_evals_per_day"),
                unit="count",
                period="day",
            ),
            *_agent_usage(db, ws.id, cap),
            *_collab_usage(db, ws.id, cap),
            UsageItem(
                key="dashboards",
                label="Dashboards",
                current=dashboard_limits.dashboard_count(db, ws.id),
                max=cap("max_dashboards"),
                unit="count",
            ),
            UsageItem(
                key="dashboard_templates",
                label="Dashboard templates",
                current=dashboard_limits.template_count(db, ws.id),
                max=cap("max_dashboard_templates"),
                unit="count",
            ),
            UsageItem(
                key="dashboard_exports",
                label="Dashboard exports today",
                current=dashboard_limits.exports_today(db, ws.id),
                max=cap("max_dashboard_exports_per_day"),
                unit="count",
                period="day",
            ),
            UsageItem(
                key="access_groups",
                label="Access groups",
                current=access_limits.group_count(db, ws.id),
                max=cap("max_access_groups"),
                unit="count",
            ),
            UsageItem(
                key="resource_grants",
                label="Resource access grants",
                current=access_limits.grant_count(db, ws.id),
                max=cap("max_resource_grants"),
                unit="count",
            ),
            UsageItem(
                key="cost_budgets",
                label="Cost budgets",
                current=cost_limits.budget_count(db, ws.id),
                max=cap("max_cost_budgets"),
                unit="count",
            ),
            UsageItem(
                key="semantic_models",
                label="Semantic models",
                current=semantic_service.model_count(db, ws.id),
                max=cap("max_semantic_models"),
                unit="count",
            ),
            UsageItem(
                key="integration_connections",
                label="Cloud connections",
                current=_integration_connections(db, ws.id),
                max=cap("max_integration_connections"),
                unit="count",
            ),
            UsageItem(
                key="connections",
                label="Connections",
                current=_connection_count(db, ws.id),
                max=cap("max_connections"),
                unit="count",
            ),
            UsageItem(
                key="compute_pools",
                label="Compute pools",
                current=_compute_count(db, ws.id, "pools"),
                max=cap("max_compute_pools"),
                unit="count",
            ),
            UsageItem(
                key="pool_nodes",
                label="Pool nodes running",
                current=_compute_count(db, ws.id, "nodes"),
                max=cap("max_pool_nodes"),
                unit="count",
            ),
            # entity-graph
            UsageItem(
                key="manual_links",
                label="Links added by hand",
                current=_manual_links(db, ws.id),
                max=cap("max_manual_links"),
                unit="count",
            ),
            # bi-rls
            UsageItem(
                key="rls_policies",
                label="Row-security policies",
                current=bi_policy_count(db, ws.id),
                max=cap("max_rls_policies"),
                unit="count",
            ),
            UsageItem(
                key="embed_tokens",
                label="Active embed tokens",
                current=bi_embed_active(db, ws.id),
                max=cap("max_embed_tokens"),
                unit="count",
            ),
            # analyst-sql
            UsageItem(
                key="saved_queries",
                label="Saved queries",
                current=_saved_queries(db, ws.id),
                max=cap("max_saved_queries"),
                unit="count",
            ),
            # requests-materialize
            UsageItem(
                key="open_requests",
                label="Open data-science requests",
                current=_open_requests(db, ws.id),
                max=cap("max_open_requests"),
                unit="count",
            ),
            UsageItem(
                key="materializations",
                label="Materialised datasets",
                current=_materializations(db, ws.id),
                max=cap("max_materializations"),
                unit="count",
            ),
            # rag-connectors
            UsageItem(
                key="rag_sources",
                label="RAG document sources",
                current=_rag_sources(db, ws.id),
                max=cap("max_rag_sources"),
                unit="count",
            ),
            UsageItem(
                key="gateway_cache_entries",
                label="Gateway cache entries",
                current=_gateway_cache_entries(db, ws.id),
                max=cap("max_gateway_cache_entries"),
                unit="count",
            ),
            UsageItem(
                key="pred_sinks",
                label="Prediction sinks",
                current=_pred_sink_count(db, ws.id),
                max=cap("max_pred_sinks"),
                unit="count",
            ),
            UsageItem(
                key="pred_sink_rows_today",
                label="Prediction rows kept today",
                current=_pred_sink_rows_today(db, ws.id),
                max=cap("max_pred_sink_rows_per_day"),
                unit="count",
                period="day",
            ),
        ]
    options: list[PlanOption] = []
    enabled = _enabled_providers()
    usable = [p for p in enabled if payment_mode.may_purchase(user, p)]
    if settings.checkout_enabled:
        for pid in plan_mod.HOSTED_PLANS:
            options.append(
                PlanOption(
                    id=pid,  # type: ignore[arg-type]
                    label=plan_mod.PLAN_LABELS[pid],
                    price_label=_price_label(pid),
                    limits=_limits_read(pid),  # type: ignore[arg-type]
                    is_current=pid == plan,
                    purchasable=pid in plan_mod.PAID_PLANS and bool(_plan_providers(pid, usable)),
                    providers=_plan_providers(pid, usable) if pid in plan_mod.PAID_PLANS else [],
                )
            )
    sub_provider = _subscription_provider(ws) if settings.checkout_enabled else None
    onvo_live = sub_provider == "onvo"
    return BillingOverview(
        workspace_id=ws.id,
        plan=plan,
        plan_label=plan_mod.PLAN_LABELS.get(plan, plan),
        plan_status=ws.plan_status if settings.checkout_enabled else None,
        billing_enabled=settings.checkout_enabled,
        can_manage=settings.checkout_enabled and _can_manage(user, db, ws.id),
        has_subscription=sub_provider is not None,
        limits=_limits_read(plan),
        usage=items,
        artifact_bytes=usage.artifact_bytes,
        dataset_bytes=usage.dataset_bytes,
        storage_shared=settings.billing_enabled and len(plan_mod.storage_pool(db, ws.id)) > 1,
        plans=options,
        providers=enabled,
        subscription_provider=sub_provider,
        period_end=onvo_mod.aware(ws.onvo_period_end) if onvo_live else None,
        cancel_at_period_end=bool(onvo_live and ws.onvo_cancel_at_period_end),
        onvo_mode=settings.onvo_mode if settings.onvo_enabled else None,
        payments_open=bool(usable) or not enabled,
        sales_email=settings.sales_email,
        evaluation=settings.billing_enabled,
        license_url=settings.license_url,
    )


def _ensure_customer(db: Session, ws: Workspace) -> str:
    """Create the workspace's Stripe customer once, even under races.

    Concurrent first checkouts send the same idempotency key, so Stripe hands
    both the same customer. The row is then re-read under a lock and only
    filled if still empty, so a customer stored meanwhile always wins.
    """
    customer_id = gateway.create_customer(workspace_id=ws.id, workspace_name=ws.name)
    locked = db.scalar(
        select(Workspace)
        .where(Workspace.id == ws.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    if not locked.stripe_customer_id:
        locked.stripe_customer_id = customer_id
    stored = locked.stripe_customer_id
    db.commit()
    return stored


@router.post("/workspaces/{workspace_id}/billing/checkout", response_model=RedirectResponse)
def start_checkout(
    workspace_id: str,
    payload: CheckoutRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RedirectResponse:
    """Create a Stripe Checkout session for ``pro`` or ``team``.

    The plan only picks which configured Price to sell; the workspace's plan
    changes when Stripe's signed webhook reports the paid subscription.
    """
    ws = _require_billing_manager(db, user, workspace_id, "stripe", purchase=True)
    if ws.stripe_subscription_id or onvo_mod.has_live_subscription(ws):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "this_workspace_already_has_a_subscription_change",
            "this workspace already has a subscription; change it from Manage billing",
        )
    price_id = _price_id(payload.plan)
    if not price_id:
        raise gateway.BillingUnavailable(f"no Stripe price configured for the {payload.plan} plan")
    customer_id = ws.stripe_customer_id or _ensure_customer(db, ws)
    url = gateway.create_checkout_session(
        customer_id=customer_id,
        price_id=price_id,
        workspace_id=ws.id,
        success_url=_billing_page_url(ws.id, "?checkout=success"),
        cancel_url=_billing_page_url(ws.id, "?checkout=cancelled"),
    )
    return RedirectResponse(url=url)


@router.post("/workspaces/{workspace_id}/billing/portal", response_model=RedirectResponse)
def open_portal(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RedirectResponse:
    """Open the Stripe Customer Portal (invoices, payment method, cancel)."""
    # The portal can switch plans, so it counts as a purchase.
    ws = _require_billing_manager(db, user, workspace_id, "stripe", purchase=True)
    if not ws.stripe_customer_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "this_workspace_has_no_billing_account_yet",
            "this workspace has no billing account yet",
        )
    url = gateway.create_portal_session(
        customer_id=ws.stripe_customer_id, return_url=_billing_page_url(ws.id)
    )
    return RedirectResponse(url=url)


@router.post("/billing/stripe/webhook")
async def stripe_webhook(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Receive a Stripe event. Unauthenticated: the signature is the auth."""
    if not get_settings().stripe_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "billing_is_not_enabled_on_this_server",
            "billing is not enabled on this server",
        )
    payload = await _read_capped_body(request, get_settings().billing_webhook_max_body_bytes)
    try:
        event = gateway.verify_event(payload, request.headers.get("stripe-signature"))
    except gateway.InvalidSignature as exc:
        _log.warning("billing: rejected webhook delivery (%s)", exc)
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "invalid_signature", "invalid signature"
        ) from exc
    try:
        # Sync DB work and the Stripe re-fetch stay off the event loop.
        applied = await run_in_threadpool(apply_event, db, event)
    except ValueError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc
    except Exception as exc:
        # 500 makes Stripe retry; a permanent cause (missing subscription,
        # key without Subscriptions read access) would retry for days, so
        # make it visible. Only the event id and error type are logged.
        _log.error(
            "billing: could not apply Stripe event %s (%s)", event.get("id"), type(exc).__name__
        )
        raise
    return {"received": True, "duplicate": not applied}


async def _read_capped_body(request: Request, limit: int) -> bytes:
    """Read the body, refusing anything over ``limit`` bytes with 413."""
    too_large = ApiError(
        413, "body_exceeds_limit_bytes", f"body exceeds {limit} bytes", limit=limit
    )
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise too_large
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise too_large
        chunks.append(chunk)
    return b"".join(chunks)


# ---------------------------------------------------------------- ONVO Pay


def _onvo_unavailable() -> HTTPException:
    return ApiError(
        status.HTTP_502_BAD_GATEWAY,
        "payment_provider_unreachable",
        "ONVO could not be reached. Nothing was charged; try again.",
    )


def _ensure_onvo_customer(db: Session, ws: Workspace, user: User) -> str:
    """Create the workspace's ONVO customer once; a stored one always wins."""
    customer_id = onvo_api.create_customer(
        name=ws.name, email=getattr(user, "email", None), workspace_id=ws.id
    )
    locked = db.scalar(
        select(Workspace)
        .where(Workspace.id == ws.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    if not locked.onvo_customer_id:
        locked.onvo_customer_id = customer_id
    stored = str(locked.onvo_customer_id)
    db.commit()
    return stored


def _reusable_pending(db: Session, ws: Workspace, price_id: str) -> str | None:
    """The pending subscription a second click should pay, if still valid.

    ONVO is asked first: one that is no longer ``incomplete`` (it may have
    been paid meanwhile) is applied, and a new one is only opened if the
    workspace is still not subscribed.
    """
    sub_id = ws.onvo_subscription_id
    opened = onvo_mod.aware(ws.onvo_checkout_created_at)
    if not sub_id or ws.onvo_subscription_status != "incomplete" or opened is None:
        return None
    if datetime.now(UTC) - opened > onvo_mod.PENDING_REUSE:
        return None
    current = onvo_api.normalize_subscription(onvo_api.get_subscription(sub_id))
    if current["status"] == "incomplete" and current["price_id"] == price_id:
        return sub_id
    if current["status"] != "incomplete":
        onvo_mod.sync_subscription(db, ws, sub_id, "checkout")
        db.refresh(ws)
    return None


@router.post(
    "/workspaces/{workspace_id}/billing/onvo/checkout", response_model=OnvoCheckoutResponse
)
def start_onvo_checkout(
    workspace_id: str,
    payload: CheckoutRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> OnvoCheckoutResponse:
    """Open an ``incomplete`` ONVO subscription for ONVO's payment frame.

    Nothing is granted here: the plan changes when the subscription read
    back from ONVO is active (confirm, webhook or the periodic sync).
    """
    ws = _require_billing_manager(db, user, workspace_id, "onvo", purchase=True)
    if ws.stripe_subscription_id or onvo_mod.has_live_subscription(ws):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "this_workspace_already_has_a_subscription_change",
            "this workspace already has a subscription; change it from Manage billing",
        )
    price_id = onvo_mod.price_for_plan(payload.plan)
    if not price_id:
        raise gateway.BillingUnavailable(f"no ONVO price configured for the {payload.plan} plan")
    settings = get_settings()
    try:
        sub_id = _reusable_pending(db, ws, price_id)
        if onvo_mod.has_live_subscription(ws):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "this_workspace_already_has_a_subscription_change",
                "this workspace already has a subscription; change it from Manage billing",
            )
        customer_id = ws.onvo_customer_id or _ensure_onvo_customer(db, ws, user)
        if not sub_id:
            created = onvo_api.create_subscription(
                workspace_id=ws.id, customer_id=customer_id, price_id=price_id
            )
            sub_id = str(created["id"])
            ws = db.get(Workspace, ws.id) or ws
            ws.onvo_subscription_id = sub_id
            ws.onvo_subscription_status = "incomplete"
            ws.onvo_subscription_updated_at = None
            ws.onvo_period_end = None
            ws.onvo_cancel_at_period_end = False
            ws.onvo_checkout_created_at = datetime.now(UTC)
            db.commit()
    except onvo_api.OnvoError as exc:
        raise _onvo_unavailable() from exc
    return OnvoCheckoutResponse(
        plan=payload.plan,
        public_key=(settings.onvo_publishable_key or "").strip(),
        subscription_id=sub_id,
        customer_id=customer_id,
        sdk_url=onvo_api.SDK_URL,
        mode=settings.onvo_mode,
    )


def _sync_response(ws: Workspace, outcome: str) -> OnvoSyncResponse:
    return OnvoSyncResponse(
        outcome=outcome,
        plan=plan_mod.effective_plan(ws),
        plan_status=ws.plan_status,
        cancel_at_period_end=bool(ws.onvo_cancel_at_period_end),
        period_end=onvo_mod.aware(ws.onvo_period_end),
    )


@router.post("/workspaces/{workspace_id}/billing/onvo/confirm", response_model=OnvoSyncResponse)
def confirm_onvo(
    workspace_id: str,
    payload: OnvoConfirmRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> OnvoSyncResponse:
    """The payer is back from ONVO's frame: read the subscription and apply it.

    The browser's word that it paid is never the evidence; the status ONVO
    answers is. Only the workspace's own subscription can be confirmed.
    """
    ws = _require_billing_manager(db, user, workspace_id, "onvo", purchase=True)
    if payload.subscription_id != ws.onvo_subscription_id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "subscription_not_found",
            "this workspace has no such subscription",
        )
    try:
        outcome = onvo_mod.sync_subscription(db, ws, payload.subscription_id, "confirm")
    except onvo_api.OnvoError as exc:
        raise _onvo_unavailable() from exc
    db.refresh(ws)
    return _sync_response(ws, outcome)


@router.post("/workspaces/{workspace_id}/billing/onvo/cancel", response_model=OnvoSyncResponse)
def cancel_onvo(
    workspace_id: str,
    payload: OnvoCancelRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> OnvoSyncResponse:
    """End the ONVO subscription at the end of the paid period, or undo that.

    ONVO has no customer portal, so this is it. Never an immediate
    cancellation; the plan follows what ONVO then says.
    """
    ws = _require_billing_manager(db, user, workspace_id, "onvo")
    if not onvo_mod.has_live_subscription(ws):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "subscription_not_found",
            "this workspace has no ONVO subscription",
        )
    sub_id = str(ws.onvo_subscription_id)
    trigger = "cancel" if payload.cancel_at_period_end else "resume"
    try:
        onvo_api.set_cancel_at_period_end(sub_id, payload.cancel_at_period_end)
        outcome = onvo_mod.sync_subscription(db, ws, sub_id, trigger)
    except onvo_api.OnvoError as exc:
        raise _onvo_unavailable() from exc
    db.refresh(ws)
    return _sync_response(ws, outcome)


@router.get("/workspaces/{workspace_id}/billing/payments", response_model=list[PaymentRead])
def list_payments(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[PaymentRead]:
    """Payments a provider confirmed for this workspace, newest first."""
    ws = _workspace(db, user, workspace_id)
    if not _can_manage(user, db, ws.id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "workspace_owner_or_admin_required",
            "workspace owner or admin required",
        )
    rows = db.scalars(
        select(BillingPayment)
        .where(BillingPayment.workspace_id == ws.id)
        .order_by(BillingPayment.paid_at.desc())
        .limit(200)
    ).all()
    return [
        PaymentRead(
            id=r.id,
            provider=r.provider,
            plan=r.plan,
            plan_label=plan_mod.PLAN_LABELS.get(r.plan, r.plan),
            status=r.status,
            amount_minor=r.amount_minor,
            currency=r.currency,
            paid_at=onvo_mod.aware(r.paid_at) or r.paid_at,
            period_end=onvo_mod.aware(r.period_end),
        )
        for r in rows
    ]


@router.post("/billing/onvo/webhook")
async def onvo_webhook(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Receive an ONVO event. Unauthenticated: ``X-Webhook-Secret`` is the auth.

    The event only says which subscription to re-read from ONVO's API; its
    body is never applied as such.
    """
    settings = get_settings()
    if not settings.onvo_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "ONVO payments are not enabled")
    secret = settings.onvo_webhook_secret
    if secret is None or not secret.get_secret_value().strip():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "ONVO webhook secret is not configured"
        )
    payload = await _read_capped_body(request, settings.billing_webhook_max_body_bytes)
    try:
        onvo_mod.verify_secret(request.headers.get("x-webhook-secret"))
    except onvo_mod.InvalidWebhook as exc:
        _log.warning("billing: rejected ONVO webhook delivery (%s)", exc)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid webhook secret") from exc
    try:
        processed, outcome = await run_in_threadpool(onvo_mod.handle_webhook, db, payload)
    except onvo_mod.InvalidWebhook as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except onvo_api.OnvoError as exc:
        # 5xx so ONVO retries; the periodic sync catches up meanwhile.
        _log.error("billing: could not read ONVO for a webhook (%s)", exc.kind)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "ONVO could not be reached") from exc
    return {"received": True, "duplicate": not processed, "outcome": outcome}


def _model_uploads_today(db: Session, workspace_id: str) -> int:
    from pycaret_server.model_upload.service import uploads_today

    return uploads_today(db, workspace_id)


def _model_uploads_cap(db: Session, workspace_id: str) -> int | None:
    from pycaret_server.model_upload.service import per_day

    cap = per_day(db, workspace_id)
    return cap or None
