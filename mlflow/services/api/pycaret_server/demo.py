"""Temporary demo accounts: the whole policy in one place.

A visitor presses "Try the demo" and ``POST /api/v1/auth/demo`` hands back a
signed-in session for a throwaway account (``demo-<id>@demo.invalid``, no
password) in its own workspace, seeded from a use-case template. The rules:

- **Off unless** ``PYCARET_DEMO_ENABLED=true``.
- **A frequency limit per network, not a ban.** The client IP is resolved by
  :func:`pycaret_server.ratelimit.client_ip` (forwarded-for only when the
  operator trusts it, IPv6 grouped by /64) and stored only as an HMAC keyed
  with the JWT secret, in ``demo_grants``, with no link to the account. A
  network holds ``demo_max_per_ip`` grant slots, each busy for
  ``demo_ip_window_days``; once all are busy the request gets
  409 ``demo_already_used`` (shared offices and carrier NAT keep working; the
  message points to a free evaluation account). A global cap (``demo_max_per_hour``, counted
  in the database so every worker agrees) answers 429 ``demo_capacity``.
- **Expiry.** After ``demo_expires_at`` every auth path (bearer, API key,
  login, refresh, the run WebSocket) refuses the account with 401
  ``demo_expired``. :func:`purge_expired` deletes the account, its
  workspace and stored files ``demo_purge_grace_days`` later (scheduled in
  ``pycaret_server.scheduler``).
- **Restrictions** (403 ``demo_restricted``): the routes in
  :data:`RESTRICTED_ROUTES` (API keys, external connections and data
  source URLs, LLM calls, webhooks and alerts, email notifications,
  invites, schedules, external deployment targets, notebook sessions,
  billing), deployments other than ``workspace`` auth mode, request bodies
  and uploads over ``demo_max_upload_bytes``, more than
  ``demo_max_datasets`` data sources, more than ``demo_max_concurrent_runs``
  trainings at once and more than ``demo_max_runs`` trainings in total.
  In-app deployment and test predictions stay available.

The route checks run in the auth dependency, so they are default-on for
every route without opting in; the quota checks are called from the
dataset and dispatch choke points (``billing.plans`` / ``runs.dispatch``).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, Request, status
from sqlalchemy import and_, delete, distinct, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    DemoGrant,
    Experiment,
    Job,
    Project,
    Run,
    Trial,
    User,
    Workspace,
    WorkspaceMember,
)

_log = logging.getLogger(__name__)

#: Reserved, never-deliverable domain of demo accounts (RFC 2606).
DEMO_EMAIL_DOMAIN = "demo.invalid"

EXPIRED_CODE = "demo_expired"
RESTRICTED_CODE = "demo_restricted"
ALREADY_USED_CODE = "demo_already_used"
CAPACITY_CODE = "demo_capacity"

ALREADY_USED_MESSAGE = (
    "This network already started many demos recently. "
    "Create a free evaluation account with your email to keep going."
)
EXPIRED_MESSAGE = (
    "Your demo has ended. Create a free evaluation account, or write to "
    "sales@mlflow.es for a license."
)
CAPACITY_MESSAGE = "Too many demos are running right now. Please try again in a little while."

_API = "/api/v1"
_ACTIVE = ("queued", "running")


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite drops tz info on round-trips; treat naive values as UTC."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


# ------------------------------------------------------------------ identity


def is_demo(user: Any) -> bool:
    return bool(getattr(user, "is_demo", False))


def is_expired(user: Any, now: datetime | None = None) -> bool:
    """True for a demo account past its expiry (a demo without one is expired)."""
    if not is_demo(user):
        return False
    expires = as_utc(user.demo_expires_at)
    return expires is None or expires <= (now or datetime.now(UTC))


def expired_error() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        detail={"code": EXPIRED_CODE, "message": EXPIRED_MESSAGE},
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_not_expired(user: Any) -> None:
    if is_expired(user):
        raise expired_error()


class Limit(str):
    """A demo limit: its English sentence plus the ``reason`` the web app translates.

    ``params`` are the values that sentence interpolates.
    """

    reason: str
    params: dict[str, Any]

    def __new__(cls, reason: str, message: str, **params: Any) -> Limit:
        self = super().__new__(cls, message)
        self.reason, self.params = reason, params
        return self


def restricted(limit: Limit) -> HTTPException:
    return HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail={
            "code": RESTRICTED_CODE,
            "message": str(limit),
            "reason": limit.reason,
            **limit.params,
        },
    )


# --------------------------------------------------------- route restrictions

_KEYS = Limit("keys", "Demo accounts cannot create API keys. Create an account to use the API.")
_CONNECT = Limit("connections", "Demo accounts cannot connect to external databases, services or URLs.")
_LLM = Limit("assistant", "AI assistant features are not available in the demo.")
_NOTIFY = Limit("notifications", "Demo accounts cannot send webhooks, alerts or email notifications.")
_INVITE = Limit("invitations", "Demo accounts cannot invite people. Create an account to work with your team.")
_DEPLOY = Limit("external_deploy", "Demo accounts can deploy inside the app only, not to external targets.")
_SCHEDULE = Limit("schedules", "Scheduled and automatic jobs are not available in the demo.")
_ACCOUNT = Limit("account", "This account setting is not available in the demo.")
_COMPUTE = Limit("notebook_sessions", "Notebook sessions are not available in the demo.")
_SHARE = Limit("public_links", "Demo accounts cannot create public links.")
_AGENT = Limit("own_compute", "Demo accounts cannot connect their own compute.")
_CHALLENGER = Limit("challengers", "Challenger models are not available in the demo.")
_SSO = Limit("sso", "Single sign-on and audit exports are not available in the demo.")
_FORM = Limit("public_forms", "Demo accounts cannot create public forms.")
_KNOWLEDGE = Limit("knowledge", "Adding documents to the knowledge base is not available in the demo.")
_AGENCY = Limit("agency", "Agency mode is not available in the demo.")
_AUTOFE = Limit("feature_search", "Automatic feature search is not available in the demo.")
_RECORDS = Limit("records", "Changing record keeping and exporting prediction records are not available in the demo.")
_PIVOT = Limit("explorations", "Saving explorations is not available in the demo. You can still run them.")
_BILLING = Limit("billing", "Demo workspaces have no billing. Create a free evaluation account to keep your work.")
_BACKTEST = Limit("backtests", "Checking a model on new data is not available in the demo.")
_METRICS = Limit("metrics", "Demo accounts cannot define or approve metrics.")
_RLS = Limit("row_security", "Demo accounts cannot define row security or embed tokens.")
_DASH = Limit("dashboards", "Demo accounts cannot save dashboards or share them.")
_QUERIES = Limit("queries", "Demo accounts can run queries but not save them.")
_MATERIALIZE = Limit("query_datasets", "Demo accounts cannot keep query or pivot results as datasets.")
_PREDSINK = Limit("prediction_sinks", "Demo accounts cannot publish predictions or write them to a database.")
_PREPARE = Limit("prepare", "Demo accounts can preview Prepare data but not build new datasets.")
_SERVING = Limit("serving", "Dedicated serving, rollouts, queued and streaming predictions and load tests are not available in the demo.")
_HPO = Limit("optimization", "Optimization studies run many trainings and are not available in the demo.")
_FEATURES = Limit("feature_store", "The feature store is read-only in the demo.")
_BYO = Limit("model_import", "Importing models trained elsewhere is not available in the demo.")

#: ``(method, route path) -> reason``; paths are route templates under ``/api/v1``.
RESTRICTED_ROUTES: dict[tuple[str, str], Limit] = {
    ("POST", "/auth/api-keys"): _KEYS,
    # Feature store: every change (definitions, online store, training sets, lookups).
    ("POST", "/workspaces/{workspace_id}/model-uploads"): _BYO,
    ("POST", "/model-uploads/{upload_id}/check"): _BYO,
    ("POST", "/model-uploads/{upload_id}/register"): _BYO,
    ("DELETE", "/model-uploads/{upload_id}"): _BYO,
    ("POST", "/workspaces/{workspace_id}/feature-views"): _FEATURES,
    ("PATCH", "/feature-views/{view_id}"): _FEATURES,
    ("DELETE", "/feature-views/{view_id}"): _FEATURES,
    ("POST", "/feature-views/{view_id}/materialize"): _FEATURES,
    ("POST", "/workspaces/{workspace_id}/training-sets"): _FEATURES,
    ("PUT", "/deployments/{deployment_id}/feature-lookups"): _FEATURES,
    ("POST", "/feature-views/{view_id}/streams"): _FEATURES,
    ("PATCH", "/feature-streams/{stream_id}"): _FEATURES,
    ("DELETE", "/feature-streams/{stream_id}"): _FEATURES,
    ("POST", "/workspaces/{workspace_id}/feature-transforms"): _FEATURES,
    ("PATCH", "/feature-transforms/{transform_id}"): _FEATURES,
    ("DELETE", "/feature-transforms/{transform_id}"): _FEATURES,
    ("PUT", "/deployments/{deployment_id}/feature-transforms"): _FEATURES,
    ("POST", "/projects/{project_id}/autofe-jobs"): _AUTOFE,
    ("POST", "/runs/{run_id}/trials/{trial_id}/backtests"): _BACKTEST,
    ("POST", "/deployments/{deployment_ref}/backtests"): _BACKTEST,
    ("POST", "/backtests/{backtest_id}/retrain"): _BACKTEST,
    ("PUT", "/workspaces/{workspace_id}/sso"): _SSO,
    ("DELETE", "/workspaces/{workspace_id}/sso"): _SSO,
    ("POST", "/workspaces/{workspace_id}/sso/test"): _SSO,
    ("PUT", "/workspaces/{workspace_id}/audit-retention"): _SSO,
    ("GET", "/workspaces/{workspace_id}/audit-logs/export"): _SSO,
    ("DELETE", "/workspaces/{workspace_id}/api-keys/{key_id}"): _KEYS,
    ("POST", "/runs/{run_id}/shares"): _SHARE,
    ("POST", "/deployments/{deployment_id}/form"): _FORM,
    ("PATCH", "/deployments/{deployment_id}/form"): _FORM,
    ("POST", "/deployments/{deployment_id}/form/rotate"): _FORM,
    ("PUT", "/deployments/{deployment_id}/form/logo"): _FORM,
    ("POST", "/workspaces/{workspace_id}/knowledge/documents"): _KNOWLEDGE,
    ("POST", "/workspaces/{workspace_id}/clients"): _AGENCY,
    ("PATCH", "/workspaces/{workspace_id}/clients/{client_id}"): _AGENCY,
    ("PUT", "/workspaces/{workspace_id}/clients/{client_id}/logo"): _AGENCY,
    ("POST", "/workspaces/{workspace_id}/clients/{client_id}/links"): _AGENCY,
    ("PUT", "/workspaces/{workspace_id}/agency"): _AGENCY,
    ("PUT", "/workspaces/{workspace_id}/agency/logo"): _AGENCY,
    ("POST", "/auth/change-password"): _ACCOUNT,
    ("PUT", "/auth/me/notifications"): _NOTIFY,
    ("POST", "/workspaces"): Limit("one_workspace", "Demo accounts have a single workspace."),
    ("POST", "/workspaces/{workspace_id}/members"): _INVITE,
    ("POST", "/workspaces/{workspace_id}/ownership/transfers"): _INVITE,
    ("POST", "/workspace-transfers/{transfer_id}/accept"): _INVITE,
    ("PATCH", "/workspaces/{workspace_id}/members/{user_id}"): _INVITE,
    ("POST", "/projects/{project_id}/members"): _INVITE,
    ("PATCH", "/projects/{project_id}/members/{user_id}"): _INVITE,
    ("POST", "/workspaces/{workspace_id}/connections"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/connections/{connection_id}/preview"): _CONNECT,
    ("GET", "/workspaces/{workspace_id}/connections/{connection_id}/tables"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/connections/{connection_id}/test"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/connections/{connection_id}/push"): _CONNECT,
    ("POST", "/deployments/{deployment_id}/crm-push"): _CONNECT,
    ("POST", "/deployments/{deployment_id}/crm-pushes/{run_id}/cancel"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/data-sources"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/data-sources/from-connection"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/data-sources/from-url"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/secrets"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/git-repositories"): _CONNECT,
    ("PATCH", "/workspaces/{workspace_id}/git-repositories/{repo_id}"): _CONNECT,
    ("POST", "/git-repositories/{repo_id}/publish"): _CONNECT,
    ("PUT", "/workspaces/{workspace_id}/llm/settings"): _LLM,
    ("POST", "/workspaces/{workspace_id}/llm/test-connection"): _LLM,
    # LLM endpoints: provider URLs and the /models probe are an SSRF scanner.
    # LLM vs classic: demo accounts never run LLM candidates (the preview says why, the UI hides it).
    ("POST", "/pipeline-specs/{spec_id}/llm-vs/preview"): _LLM,
    ("POST", "/runs/{run_id}/llm-vs/cancel"): _LLM,
    # LLM evaluation and monitoring: every write.
    ("POST", "/workspaces/{workspace_id}/llm-eval/sets"): _LLM,
    ("PATCH", "/llm-eval/sets/{set_id}"): _LLM,
    ("DELETE", "/llm-eval/sets/{set_id}"): _LLM,
    ("PUT", "/llm-eval/sets/{set_id}/rows"): _LLM,
    ("POST", "/llm-eval/sets/{set_id}/runs"): _LLM,
    ("POST", "/llm-eval/runs/{run_id}/cancel"): _LLM,
    ("DELETE", "/llm-eval/runs/{run_id}"): _LLM,
    ("PUT", "/llm-endpoints/{endpoint_id}/monitor/settings"): _LLM,
    ("DELETE", "/llm-endpoints/{endpoint_id}/monitor/samples"): _LLM,
    # ragops guardrails attached to a gateway endpoint (INT22b: base failure fixed).
    ("PUT", "/llm-endpoints/{endpoint_id}/guardrails"): _LLM,
    # rag-connectors: answer cache and cheap-first routing of an endpoint.
    ("PUT", "/llm-endpoints/{endpoint_id}/cache"): _LLM,
    ("DELETE", "/llm-endpoints/{endpoint_id}/cache"): _LLM,
    ("POST", "/llm-endpoints/{endpoint_id}/cache/purge"): _LLM,
    ("PUT", "/llm-endpoints/{endpoint_id}/routing"): _LLM,
    ("DELETE", "/llm-endpoints/{endpoint_id}/routing"): _LLM,
    ("DELETE", "/llm-endpoints/{endpoint_id}/guardrails"): _LLM,
    ("POST", "/llm-alerts/{alert_id}/acknowledge"): _LLM,
    ("POST", "/monitor-alerts/{alert_id}/acknowledge"): _NOTIFY,
    ("POST", "/workspaces/{workspace_id}/llm-providers"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/llm-providers/test"): _CONNECT,
    ("PATCH", "/llm-providers/{provider_id}"): _CONNECT,
    ("DELETE", "/llm-providers/{provider_id}"): _CONNECT,
    ("PUT", "/workspaces/{workspace_id}/llm-prices"): _CONNECT,
    ("DELETE", "/workspaces/{workspace_id}/llm-prices"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/llm-endpoints"): _CONNECT,
    ("PATCH", "/llm-endpoints/{endpoint_id}"): _CONNECT,
    ("DELETE", "/llm-endpoints/{endpoint_id}"): _CONNECT,
    ("POST", "/workspaces/{workspace_id}/external-deployments"): _DEPLOY,
    ("POST", "/external-deployments/{external_id}/rotate-key"): _DEPLOY,
    ("POST", "/workspaces/{workspace_id}/webhooks"): _NOTIFY,
    ("PATCH", "/webhooks/{webhook_id}"): _NOTIFY,
    ("POST", "/webhooks/{webhook_id}/test"): _NOTIFY,
    ("POST", "/workspaces/{workspace_id}/alert-rules"): _NOTIFY,
    ("PATCH", "/alert-rules/{rule_id}"): _NOTIFY,
    ("POST", "/workspaces/{workspace_id}/report-schedules"): _SCHEDULE,
    ("POST", "/workspaces/{workspace_id}/report-schedules/preview"): _SCHEDULE,
    ("PATCH", "/report-schedules/{schedule_id}"): _SCHEDULE,
    ("POST", "/report-schedules/{schedule_id}/send-now"): _SCHEDULE,
    ("POST", "/report-schedules/{schedule_id}/resume"): _SCHEDULE,
    ("POST", "/workspaces/{workspace_id}/driver-digests"): _SCHEDULE,
    ("PATCH", "/driver-digests/{digest_id}"): _SCHEDULE,
    ("POST", "/driver-digests/{digest_id}/run-now"): _SCHEDULE,
    ("POST", "/deployments/{deployment_ref}/prediction-schedules"): _SCHEDULE,
    ("POST", "/deployments/{deployment_ref}/prediction-schedules/preview"): _SCHEDULE,
    ("PATCH", "/prediction-schedules/{schedule_id}"): _SCHEDULE,
    ("POST", "/prediction-schedules/{schedule_id}/run-now"): _SCHEDULE,
    ("POST", "/workspaces/{workspace_id}/action-destinations"): _NOTIFY,
    ("PATCH", "/action-destinations/{destination_id}"): _NOTIFY,
    ("DELETE", "/action-destinations/{destination_id}"): _NOTIFY,
    ("POST", "/action-destinations/{destination_id}/test"): _NOTIFY,
    ("POST", "/deployments/{deployment_ref}/action-rules"): _NOTIFY,
    ("PATCH", "/action-rules/{rule_id}"): _NOTIFY,
    ("DELETE", "/action-rules/{rule_id}"): _NOTIFY,
    ("POST", "/action-rules/{rule_id}/test"): _NOTIFY,
    ("POST", "/action-deliveries/{delivery_id}/retry"): _NOTIFY,
    ("POST", "/prediction-schedules/{schedule_id}/link"): _SHARE,
    ("POST", "/workspaces/{workspace_id}/schedules"): _SCHEDULE,
    ("PUT", "/data-sources/{data_source_id}/auto-refresh"): _SCHEDULE,
    # Prepare data: demo accounts may preview, not build (storage and CPU).
    ("PUT", "/deployments/{deployment_id}/prediction-sink"): _PREDSINK,
    ("POST", "/deployments/{deployment_id}/prediction-sink/destinations"): _PREDSINK,
    ("POST", "/prediction-sink-destinations/{destination_id}/push"): _PREDSINK,
    ("PUT", "/workspaces/{workspace_id}/connections/{connection_id}/write-back"): _PREDSINK,
    ("POST", "/workspaces/{workspace_id}/data-prep"): _PREPARE,
    ("PUT", "/data-sources/{data_source_id}/recipe"): _PREPARE,
    ("POST", "/data-sources/{data_source_id}/recompute"): _PREPARE,
    ("POST", "/workspaces/{workspace_id}/rls/policies"): _RLS,
    ("PATCH", "/rls/policies/{policy_id}"): _RLS,
    ("DELETE", "/rls/policies/{policy_id}"): _RLS,
    ("PUT", "/workspaces/{workspace_id}/rls/attributes/{user_id}"): _RLS,
    ("POST", "/workspaces/{workspace_id}/embed-tokens"): _RLS,
    ("DELETE", "/workspaces/{workspace_id}/embed-tokens/{token_id}"): _RLS,
    ("POST", "/workspaces/{workspace_id}/dashboards"): _DASH,
    ("PATCH", "/dashboards/{dashboard_id}"): _DASH,
    ("DELETE", "/dashboards/{dashboard_id}"): _DASH,
    ("POST", "/dashboards/{dashboard_id}/restore"): _DASH,
    ("POST", "/dashboards/{dashboard_id}/shares"): _DASH,
    ("DELETE", "/dashboard-shares/{share_id}"): _DASH,
    ("POST", "/workspaces/{workspace_id}/queries/saved"): _QUERIES,
    ("PATCH", "/workspaces/{workspace_id}/queries/saved/{query_id}"): _QUERIES,
    ("DELETE", "/workspaces/{workspace_id}/queries/saved/{query_id}"): _QUERIES,
    ("POST", "/workspaces/{workspace_id}/queries/saved/{query_id}/materialize"): _MATERIALIZE,
    ("POST", "/workspaces/{workspace_id}/pivots/{pivot_id}/materialize"): _MATERIALIZE,
    ("POST", "/workspaces/{workspace_id}/materializations/{mat_id}/run"): _MATERIALIZE,
    ("PUT", "/workspaces/{workspace_id}/materializations/{mat_id}/schedule"): _MATERIALIZE,
    ("POST", "/workspaces/{workspace_id}/metric-definitions"): _METRICS,
    ("PATCH", "/metric-definitions/{metric_id}"): _METRICS,
    ("POST", "/metric-definitions/{metric_id}/approve"): _METRICS,
    ("DELETE", "/metric-definitions/{metric_id}"): _METRICS,
    ("POST", "/data-sources/{data_source_id}/metric-definitions/suggest"): _METRICS,
    ("PATCH", "/schedules/{job_id}"): _SCHEDULE,
    ("POST", "/schedules/{job_id}/run-now"): _SCHEDULE,
    ("PUT", "/deployments/{deployment_id}/retrain-settings"): _SCHEDULE,
    ("PUT", "/deployments/{deployment_id}/drift-settings"): _SCHEDULE,
    ("PUT", "/deployments/{deployment_id}/validation-monitoring"): _SCHEDULE,
    ("POST", "/deployments/{deployment_id}/validation-monitoring/run"): _SCHEDULE,
    ("PUT", "/deployments/{deployment_id}/record-keeping"): _RECORDS,
    ("GET", "/deployments/{deployment_id}/records/export"): _RECORDS,
    ("PUT", "/external-deployments/{external_id}/record-keeping"): _RECORDS,
    ("GET", "/external-deployments/{external_id}/records/export"): _RECORDS,
    ("POST", "/deployments/{deployment_id}/challengers"): _CHALLENGER,
    ("PATCH", "/deployments/{deployment_id}/challengers/{challenger_id}"): _CHALLENGER,
    ("POST", "/deployments/{deployment_id}/challengers/{challenger_id}/promote"): _CHALLENGER,
    ("PUT", "/workspaces/{workspace_id}/approval-settings"): _NOTIFY,
    ("POST", "/notebooks/{notebook_id}/sessions"): _COMPUTE,
    ("POST", "/workspaces/{workspace_id}/compute-agents"): _AGENT,
    ("POST", "/workspaces/{workspace_id}/compute-agents/{agent_id}/rotate-token"): _AGENT,
    ("POST", "/workspaces/{workspace_id}/training-environments"): _AGENT,
    ("PUT", "/workspaces/{workspace_id}/training-code"): _AGENT,
    ("PUT", "/workspaces/{workspace_id}/training-registry"): _AGENT,
    ("POST", "/workspaces/{workspace_id}/training-jobs"): _AGENT,
    ("POST", "/workspaces/{workspace_id}/model-packages/import"): _AGENT,
    ("POST", "/workspaces/{workspace_id}/billing/checkout"): _BILLING,
    ("POST", "/workspaces/{workspace_id}/billing/portal"): _BILLING,
    ("POST", "/workspaces/{workspace_id}/pivots"): _PIVOT,
    ("POST", "/workspaces/{workspace_id}/billing/onvo/checkout"): _BILLING,
    ("POST", "/workspaces/{workspace_id}/billing/onvo/confirm"): _BILLING,
    ("POST", "/workspaces/{workspace_id}/billing/onvo/cancel"): _BILLING,
    ("POST", "/projects/{project_id}/optimization-studies"): _HPO,
    ("POST", "/optimization-studies/{study_id}/start"): _HPO,
    ("POST", "/optimization-studies/{study_id}/resume"): _HPO,
    ("POST", "/optimization-studies/{study_id}/train-best"): _HPO,
    ("POST", "/workspaces/{workspace_id}/serving-runtimes"): _SERVING,
    ("PATCH", "/serving-runtimes/{runtime_id}"): _SERVING,
    ("DELETE", "/serving-runtimes/{runtime_id}"): _SERVING,
    ("POST", "/serving-runtimes/{runtime_id}/start"): _SERVING,
    ("POST", "/serving-runtimes/{runtime_id}/stop"): _SERVING,
    ("PUT", "/deployments/{deployment_id}/serving"): _SERVING,
    ("POST", "/deployments/{deployment_id}/rollouts"): _SERVING,
    ("POST", "/rollouts/{rollout_id}/{action}"): _SERVING,
    ("POST", "/deployments/{endpoint_slug}/predict-async"): _SERVING,
    ("POST", "/deployments/{deployment_id}/stream-consumers"): _SERVING,
    ("PATCH", "/stream-consumers/{consumer_id}"): _SERVING,
    ("DELETE", "/stream-consumers/{consumer_id}"): _SERVING,
    ("POST", "/deployments/{deployment_id}/load-test"): _SERVING,
}

#: ``(method, path prefix) -> reason`` for whole route families.
_TRACKING = Limit("tracking", "Logging runs from your own code is not available in the demo.")
_DLTRAIN = Limit(
    "training_jobs",
    "Training jobs and model packages run on your own compute and are not available in the demo.",
)
RESTRICTED_PREFIXES: tuple[tuple[str, str, str], ...] = (
    ("POST", "/llm/", _LLM),
    *((m, p, _DLTRAIN) for m in ("POST", "PUT", "PATCH", "DELETE")
      for p in ("/training-", "/model-packages/", "/package-batches/")),
    *((m, p, _TRACKING) for m in ("POST", "PUT", "PATCH", "DELETE") for p in ("/tracking/", "/api/2.0/mlflow/", "/api/3.0/mlflow/")),
    *(
        (m, p, _TRACKING)
        for m in ("POST", "PUT", "PATCH", "DELETE")
        for p in (
            "/tracking/",
            "/api/2.0/mlflow/",
            "/api/3.0/mlflow/",
            "/api/2.0/mlflow-artifacts/",
            # Reports and imports of runs logged from code.
            "/workspaces/{workspace_id}/tracking/",
        )
    ),
)

#: Reads sent as POST (a filter does not fit a URL): allowed despite the prefixes above.
RESTRICTION_EXEMPT: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/tracking/runs/search"),
        ("POST", "/api/2.0/mlflow/runs/search"),
        ("POST", "/api/2.0/mlflow/experiments/search"),
        ("POST", "/api/2.0/mlflow/logged-models/search"),
        ("POST", "/api/3.0/mlflow/traces/search"),
    }
)


def route_restriction(method: str, path: str) -> Limit | None:
    """Why a demo account may not call ``method path`` (route template), or None."""
    method = method.upper()
    rel = path[len(_API) :] if path.startswith(_API) else path
    reason = RESTRICTED_ROUTES.get((method, rel))
    if reason is not None:
        return reason
    if (method, rel) in RESTRICTION_EXEMPT:
        return None
    for m, prefix, why in RESTRICTED_PREFIXES:
        if method == m and rel.startswith(prefix):
            return why
    return None


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.0f} MB" if n >= 1024 * 1024 else f"{n} bytes"


def enforce_request_policy(request: Request, user: Any) -> None:
    """Expiry, restricted routes and the body-size cap for a demo caller.

    Called by the auth dependency for every authenticated request (bearer
    and API key), so a new route is covered without anyone opting in.
    """
    if not is_demo(user):
        return
    require_not_expired(user)
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    reason = route_restriction(request.method, path)
    if reason is not None:
        raise restricted(reason)
    cap = get_settings().demo_max_upload_bytes
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > cap:
        raise restricted(Limit("upload_size", f"Demo uploads are limited to {_mb(cap)}.", limit=_mb(cap)))


def check_deployment_auth_mode(user: Any, auth_mode: str) -> None:
    """Demo deployments are callable only by signed-in workspace members."""
    if is_demo(user) and auth_mode != "workspace":
        raise restricted(
            Limit("public_deploy", _DEPLOY + " Public and API-key endpoints are not available.")
        )


# ------------------------------------------------------------ workspace quotas


def demo_owner(db: Session, workspace_id: str) -> User | None:
    """The demo account that owns ``workspace_id``, or None for a regular workspace."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        return None
    owner = db.get(User, ws.created_by)
    return owner if is_demo(owner) else None


def check_dataset_quota(
    db: Session, workspace_id: str, size_bytes: int | None = None, adding: int = 1
) -> None:
    """Refuse a data source over the demo's size cap or dataset count."""
    if demo_owner(db, workspace_id) is None:
        return
    settings = get_settings()
    if size_bytes is not None and size_bytes > settings.demo_max_upload_bytes:
        cap = _mb(settings.demo_max_upload_bytes)
        raise restricted(Limit("upload_size", f"Demo uploads are limited to {cap}.", limit=cap))
    count = db.scalar(
        select(func.count()).select_from(DataSource).where(DataSource.workspace_id == workspace_id)
    )
    if size_bytes is None and int(count or 0) + adding > settings.demo_max_datasets:
        most = settings.demo_max_datasets
        raise restricted(
            Limit("dataset_limit", f"A demo workspace holds at most {most} datasets.", limit=most)
        )


def _active_trainings(db: Session, workspace_id: str) -> int:
    """Runs with queued / running work, plus in-flight tune / ensemble actions."""
    from pycaret_server.billing.plans import ACTION_JOB_KIND, _fresh_cutoff

    cutoff = _fresh_cutoff()
    runs = db.scalar(
        select(func.count(distinct(Run.id)))
        .select_from(Run)
        .join(Experiment, Experiment.id == Run.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .outerjoin(Trial, Trial.run_id == Run.id)
        .where(
            Project.workspace_id == workspace_id,
            or_(
                and_(Run.status.in_(_ACTIVE), Run.updated_at >= cutoff),
                and_(Trial.status.in_(_ACTIVE), Trial.updated_at >= cutoff),
            ),
        )
    )
    actions = db.scalar(
        select(func.count())
        .select_from(Job)
        .join(Run, Run.id == Job.run_id)
        .join(Experiment, Experiment.id == Run.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .where(
            Project.workspace_id == workspace_id,
            Job.kind == ACTION_JOB_KIND,
            Job.status.in_(_ACTIVE),
            Job.updated_at >= cutoff,
        )
    )
    return int(runs or 0) + int(actions or 0)


def claim_training(db: Session, workspace_id: str) -> bool:
    """Admit one training (run, tune or ensemble) in a demo workspace.

    Refuses while ``demo_max_concurrent_runs`` trainings are active, then
    spends one unit of the ``demo_max_runs`` budget with a conditional
    UPDATE (so concurrent requests cannot overspend it). The caller's commit
    persists the claim. Returns True when the workspace is a demo one.
    """
    owner = demo_owner(db, workspace_id)
    if owner is None:
        return False
    settings = get_settings()
    if is_expired(owner):
        raise restricted(Limit("ended", EXPIRED_MESSAGE))
    if _active_trainings(db, workspace_id) >= settings.demo_max_concurrent_runs:
        raise restricted(
            Limit(
                "one_training",
                "A demo trains one model at a time. Wait for the current run to finish.",
            )
        )
    claimed = db.execute(
        update(User)
        .where(User.id == owner.id, User.demo_runs_used < settings.demo_max_runs)
        .values(demo_runs_used=User.demo_runs_used + 1)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        raise restricted(
            Limit(
                "run_limit",
                f"This demo has used its {settings.demo_max_runs} training runs. "
                "Create an account or contact sales to keep going.",
                limit=settings.demo_max_runs,
            )
        )
    return True


# ------------------------------------------------------------------ creation


def ip_hash(ip: str, slot: int = 0) -> str:
    """HMAC-SHA256 of the normalised client IP, keyed with the server secret.

    ``slot`` 0 is the legacy one-grant-per-network hash, so grants made before
    slots existed keep counting until they leave the window.
    """
    key = get_settings().jwt_secret.encode("utf-8")
    tag = f"demo-ip:{ip}" if slot == 0 else f"demo-ip:{ip}#{slot}"
    return hmac.new(key, tag.encode(), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class DemoAccount:
    user: User
    workspace_id: str
    project_id: str | None
    pipeline_spec_id: str | None


def _already_used() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail={"code": ALREADY_USED_CODE, "message": ALREADY_USED_MESSAGE},
    )


def _claim_grant(db: Session, ip: str, now: datetime) -> None:
    """Take a free grant slot of network ``ip`` or raise 409 / 429 (not committed)."""
    settings = get_settings()
    window_start = now - timedelta(days=settings.demo_ip_window_days)
    digests = [ip_hash(ip, slot) for slot in range(settings.demo_max_per_ip)]
    grants = {
        g.ip_hash: g for g in db.scalars(select(DemoGrant).where(DemoGrant.ip_hash.in_(digests)))
    }
    free = [
        d
        for d in digests
        if d not in grants or as_utc(grants[d].created_at) <= window_start
    ]
    if not free:
        raise _already_used()
    digest = free[0]
    grant = grants.get(digest)
    recent = db.scalar(
        select(func.count())
        .select_from(DemoGrant)
        .where(DemoGrant.created_at > now - timedelta(hours=1))
    )
    if int(recent or 0) >= settings.demo_max_per_hour:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": CAPACITY_CODE, "message": CAPACITY_MESSAGE},
            headers={"Retry-After": "600"},
        )
    try:
        with db.begin_nested():
            if grant is not None:  # the old grant left the window: renew it
                grant.created_at = now
            else:
                db.add(DemoGrant(ip_hash=digest, created_at=now))
            db.flush()
    except IntegrityError:  # a concurrent request from the same network won
        raise _already_used() from None


def _seed(db: Session, user: User, workspace_id: str) -> tuple[str | None, str | None]:
    """Stage the demo project from the configured template; commits everything.

    A missing template or sample is logged and skipped (the demo still
    works, with an empty workspace). Nothing is trained here: the visitor
    starts the first run from the seeded pipeline.
    """
    from pycaret_server.api.sample_data import _read_catalog, _stage_quickstart
    from pycaret_server.use_case_templates import get_template

    template = get_template(get_settings().demo_template)
    sample = {s.name: s for s in _read_catalog()}.get(template.sample_dataset) if template else None
    if template is None or sample is None or not sample.available:
        _log.warning("demo template %r is not available; demo left empty", template)
        db.commit()
        return None, None
    res = _stage_quickstart(
        db,
        user.id,
        workspace_id,
        sample,
        template.task,
        target=template.target,
        steps=template.steps_list(),
        model_selection=template.model_selection(),
        project_name=template.title,
        pipeline_name=f"{template.title} v{template.version}",
        description=f"Demo project from the {template.title} template: {template.description}",
    )
    return res.project_id, res.pipeline_spec_id


def create_demo(db: Session, request: Request) -> DemoAccount:
    """Create, seed and commit a demo account for the calling network.

    The grant, the account, its workspace and the seeded project land in
    one commit, so a refused or failed request leaves nothing behind.
    """
    from pycaret_server.ratelimit import client_ip

    settings = get_settings()
    if not settings.demo_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "the demo is not available")
    now = datetime.now(UTC)
    _claim_grant(db, client_ip(request, settings), now)

    suffix = secrets.token_hex(6)
    user = User(
        email=f"demo-{suffix}@{DEMO_EMAIL_DOMAIN}",
        display_name="Demo user",
        password_hash=None,  # no password: the demo is reachable only via its session
        is_active=True,
        is_superuser=False,
        is_demo=True,
        demo_expires_at=now + timedelta(hours=settings.demo_ttl_hours),
        demo_runs_used=0,
        email_verified_at=now,  # nothing to verify on a reserved domain
        terms_accepted_at=now,
        terms_version=settings.terms_version,
    )
    db.add(user)
    db.flush()
    workspace = Workspace(name=f"Demo workspace {suffix}", created_by=user.id)
    db.add(workspace)
    db.flush()
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="admin"))
    db.flush()
    project_id, spec_id = _seed(db, user, workspace.id)
    return DemoAccount(
        user=user, workspace_id=workspace.id, project_id=project_id, pipeline_spec_id=spec_id
    )


def session_expiry(user: User, default: datetime) -> datetime:
    """A demo's refresh session never outlives the demo itself."""
    expires = as_utc(user.demo_expires_at) if is_demo(user) else None
    return min(default, expires) if expires is not None else default


# --------------------------------------------------------------------- purge


def _purge_user(db: Session, user: User) -> None:
    """Delete a demo account, its workspaces and their stored files.

    Workspace rows cascade (ORM relationships plus ``ON DELETE CASCADE``
    foreign keys) before the user row goes, so no ``RESTRICT`` reference to
    the user is left inside them. If the account still created something
    elsewhere (a workspace it was invited to), it is deactivated and
    anonymised instead, like a self-deleted account.
    """
    from pycaret_server.db import Session as UserSession
    from pycaret_server.storage.purge import collect_workspace_objects, purge_objects

    workspaces = db.scalars(select(Workspace).where(Workspace.created_by == user.id)).all()
    stored = collect_workspace_objects(db, [ws.id for ws in workspaces])
    for ws in workspaces:
        db.delete(ws)
    db.flush()
    try:
        with db.begin_nested():
            db.delete(user)
            db.flush()
    except IntegrityError:
        now = datetime.now(UTC)
        for row in db.scalars(select(UserSession).where(UserSession.user_id == user.id)):
            row.revoked_at = row.revoked_at or now
        db.execute(
            delete(WorkspaceMember)
            .where(WorkspaceMember.user_id == user.id)
            .execution_options(synchronize_session=False)
        )
        user.is_active = False
        user.password_hash = None
        user.display_name = None
        user.email = f"deleted-{user.id}@invalid"
        user.demo_expires_at = None
    db.commit()
    purge_objects(stored)


def purge_expired(db: Session | None = None, now: datetime | None = None) -> int:
    """Delete demos expired more than ``demo_purge_grace_days`` ago; return the count.

    Also forgets IP grants older than the reuse window. Each account is
    purged in its own transaction; a failure is logged and the rest go on.
    """
    if db is None:
        from pycaret_server.db import get_session

        with get_session() as session:
            return purge_expired(session, now)
    settings = get_settings()
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=settings.demo_purge_grace_days)
    ids = db.scalars(
        select(User.id).where(
            User.is_demo.is_(True),
            User.is_active.is_(True),
            User.demo_expires_at.is_not(None),
            User.demo_expires_at < cutoff,
        )
    ).all()
    purged = 0
    for user_id in ids:
        user = db.get(User, user_id)
        if user is None:
            continue
        try:
            _purge_user(db, user)
            purged += 1
        except Exception:  # noqa: BLE001 - one bad account must not stop the sweep
            db.rollback()
            _log.exception("demo purge failed for user %s", user_id)
    db.execute(
        delete(DemoGrant)
        .where(DemoGrant.created_at < now - timedelta(days=settings.demo_ip_window_days))
        .execution_options(synchronize_session=False)
    )
    db.commit()
    if purged:
        _log.info("purged %d expired demo account(s)", purged)
    return purged
