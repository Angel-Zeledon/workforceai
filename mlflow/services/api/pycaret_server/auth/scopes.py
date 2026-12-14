"""API key scopes: which scope each route needs, and how a key is checked.

A route's required scope is derived from the matched route, so new routers
are covered without opting in:

* ``admin`` -- installation-admin routes (``/api/v1/admin/*`` and any route
  depending on :func:`pycaret_server.auth.deps.require_admin`);
* ``read`` -- ``GET`` / ``HEAD`` / ``OPTIONS``;
* ``write`` -- every other method;

then :data:`ROUTE_SCOPE_OVERRIDES` pins the exceptions: deployment inference
(``predict``), ``POST`` routes that only read (``read``) and account / billing
routes that an API key must never reach (``session``: interactive login only).

Granted scopes expand as ``write`` -> ``read`` + ``write`` + ``predict``; a key
with no stored scopes (NULL / empty) is least-privilege: ``read`` only, as is a
list of only unknown legacy values. Keys minted before scopes existed were
backfilled to an explicit ``read`` + ``write`` + ``predict`` by migration
``d1e5a7c93b24`` so their behaviour did not change. ``admin`` is orthogonal (it implies nothing else) and only a
platform superuser may mint it.

Keys act as their owning user, so the workspace / project role checks of
every route still apply (a key never sees more than its user). The one
privilege a key does not inherit by default is the superuser bypass: a
superuser's key without the ``admin`` scope is treated as a regular member
for the rest of the request (:func:`apply_api_key_policy`).
"""

from __future__ import annotations

import weakref
from typing import Any

from fastapi import Request, status
from sqlalchemy import event
from sqlalchemy.orm.attributes import set_committed_value

from pycaret_server.db import User
from pycaret_server.errors import ApiError

#: The scope vocabulary accepted when minting a key.
API_KEY_SCOPES = frozenset({"read", "write", "predict", "admin", "llm", "track", "agent"})

#: Pseudo-scope of routes that refuse API keys altogether.
SESSION_ONLY = "session"

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_EXPANDS = {
    "read": {"read"},
    "write": {"read", "write", "predict", "track"},
    "predict": {"predict"},
    "admin": {"admin"},
    # Logging runs from the user's own code (tracking API); nothing else.
    "track": {"track"},
    # Paid LLM calls through /llm/v1 only; ``write`` does not imply it.
    "llm": {"llm"},
    # agents-ship: chat with published agents only (``/llm/v1/agents/...``).
    "agent": {"agent"},
}
_ADMIN_PREFIX = "/api/v1/admin/"
#: Route families a ``track`` key may use: native tracking and the MLflow-protocol layer.
_TRACKING_PREFIXES = (
    "/api/v1/tracking/",
    "/api/2.0/mlflow/",
    "/api/3.0/mlflow/",
    "/api/2.0/mlflow-artifacts/",
    "/v1/",  # OTLP exporters (traces, metrics, logs)
)

#: ``(method, route path) -> accepted scopes`` exceptions to the method rule.
#: A route listing several scopes accepts a key holding any one of them.
ROUTE_SCOPE_OVERRIDES: dict[tuple[str, str], frozenset[str]] = {
    # Customer pack analysis only reads the orders (no model, nothing stored).
    ("POST", "/api/v1/data-sources/{data_source_id}/customers/analyze"): frozenset({"read"}),
    ("POST", "/api/v1/data-sources/{data_source_id}/customers/export"): frozenset({"read"}),
    # Pivot tables only read the data (nothing is stored); saving a pivot needs ``write``.
    ("POST", "/api/v1/workspaces/{workspace_id}/datasets/{data_source_id}/pivot"): frozenset({"read"}),
    ("POST", "/api/v1/workspaces/{workspace_id}/pivots/{pivot_id}/run"): frozenset({"read"}),
    # bi-depth: a semantic-model query reads; asking in words is a paid AI call (an ``llm`` or ``write`` key);
    # the rows behind a dashboard panel and an export of one read.
    ("POST", "/api/v1/workspaces/{workspace_id}/semantic-models/{model_id}/query"): frozenset({"read"}),
    ("POST", "/api/v1/llm/workspaces/{workspace_id}/semantic-models/{model_id}/ask"): frozenset({"llm", "write"}),
    ("POST", "/api/v1/dashboards/{dashboard_id}/panels/{panel_id}/rows"): frozenset({"read"}),
    ("POST", "/api/v1/dashboards/{dashboard_id}/export"): frozenset({"read"}),
    # Checking an uploaded evidence pack only reads it (nothing is stored).
    ("POST", "/api/v1/evidence/verify"): frozenset({"read"}),
    # Deployment inference: what a ``predict`` key exists for.
    ("POST", "/api/v1/deployments/{endpoint_slug}/predict"): frozenset({"predict"}),
    # A model package served on a compute agent: the same inference scope.
    ("POST", "/api/v1/model-packages/{package_id}/predict"): frozenset({"predict"}),
    ("POST", "/api/v1/inference/{workspace_id}/{model_name}/predict"): frozenset({"predict"}),
    ("POST", "/api/v1/deployments/{deployment_ref}/batch"): frozenset({"predict"}),
    # What a predict-only client needs to follow its batch jobs and shape rows.
    ("GET", "/api/v1/deployments/{deployment_ref}/batch-jobs"): frozenset({"read", "predict"}),
    ("GET", "/api/v1/batch-jobs/{batch_id}"): frozenset({"read", "predict"}),
    ("GET", "/api/v1/batch-jobs/{batch_id}/download"): frozenset({"read", "predict"}),
    ("GET", "/api/v1/pipelines/{pipeline_id}/input-schema"): frozenset({"read", "predict"}),
    # Which models an agent holding a predict-only key may call, and how.
    ("GET", "/api/v1/agent-tools"): frozenset({"read", "predict"}),
    ("GET", "/api/v1/agent-tools/{endpoint_slug}"): frozenset({"read", "predict"}),
    ("GET", "/api/v1/deployments/{endpoint_slug}/tool-manifest"): frozenset({"read", "predict"}),
    # agents-ship: a published agent answers an ``agent`` key (or an ``llm`` key).
    ("POST", "/llm/v1/agents/{alias}/chat/completions"): frozenset({"agent", "llm"}),
    ("GET", "/llm/v1/agents/{alias}/models"): frozenset({"agent", "llm", "read"}),
    ("POST", "/api/v1/workspaces/{workspace_id}/agent-chat/{alias}"): frozenset({"agent", "llm", "write"}),
    # Reports of tracked runs: editing needs ``write`` (a logging-only ``track`` key cannot);
    # reading accepts ``read``.
    ("PUT", "/api/v1/tracking/reports/{report_id}"): frozenset({"write"}),
    ("DELETE", "/api/v1/tracking/reports/{report_id}"): frozenset({"write"}),
    ("GET", "/api/v1/tracking/reports/{report_id}"): frozenset({"read"}),
    ("GET", "/api/v1/tracking/reports/{report_id}/versions"): frozenset({"read"}),
    ("GET", "/api/v1/tracking/reports/{report_id}/versions/{version}"): frozenset({"read"}),
    ("GET", "/api/v1/tracking/reports/{report_id}/export"): frozenset({"read"}),
    # LLM endpoints gateway (OpenAI format): its own scope, spends money.
    ("POST", "/llm/v1/chat/completions"): frozenset({"llm"}),
    ("POST", "/llm/v1/embeddings"): frozenset({"llm"}),
    ("GET", "/llm/v1/models"): frozenset({"llm"}),
    # What-if explorer: computations on a model, nothing stored.
    ("POST", "/api/v1/runs/{run_id}/trials/{trial_id}/whatif/predict"): frozenset({"read", "predict"}),
    ("POST", "/api/v1/runs/{run_id}/trials/{trial_id}/whatif/sensitivity"): frozenset({"read", "predict"}),
    ("POST", "/api/v1/runs/{run_id}/trials/{trial_id}/whatif/changes"): frozenset({"read", "predict"}),
    ("GET", "/api/v1/runs/{run_id}/trials/{trial_id}/whatif"): frozenset({"read", "predict"}),
    ("POST", "/api/v1/deployments/{deployment_id}/whatif/predict"): frozenset({"read", "predict"}),
    ("POST", "/api/v1/deployments/{deployment_id}/whatif/sensitivity"): frozenset({"read", "predict"}),
    ("POST", "/api/v1/deployments/{deployment_id}/whatif/changes"): frozenset({"read", "predict"}),
    ("GET", "/api/v1/deployments/{deployment_id}/whatif"): frozenset({"read", "predict"}),
    # Reason codes: a draft, a preview and a notice compute from the saved table and store nothing.
    ("POST", "/api/v1/deployments/{deployment_id}/reason-codes/suggest"): frozenset({"read"}),
    ("POST", "/api/v1/deployments/{deployment_id}/reason-codes/preview"): frozenset({"read"}),
    ("POST", "/api/v1/deployments/{deployment_id}/reason-codes/notice"): frozenset({"read"}),
    # Recommender serving: a predict-only key may ask for suggestions.
    ("POST", "/api/v1/recommenders/{recommender_id}/recommend"): frozenset({"read", "predict"}),
    ("POST", "/api/v1/recommenders/{recommender_id}/similar"): frozenset({"read", "predict"}),
    # Feature store: reading online feature values is a read (or a predict key's job);
    # a training-set preview saves nothing.
    ("POST", "/api/v1/feature-views/{view_id}/online"): frozenset({"read", "predict"}),
    ("POST", "/api/v1/workspaces/{workspace_id}/training-sets/preview"): frozenset({"read"}),
    # Provenance of a run of the user's own code (git commit, environment, data hash): a logging key may report it.
    ("POST", "/api/v1/runs/{run_id}/repro"): frozenset({"track"}),
    # POST routes that change nothing.
    ("POST", "/api/v1/genai/prompts/{prompt_id}/render"): frozenset({"read"}),
    ("POST", "/api/v1/runs/{run_id}/wait"): frozenset({"read"}),
    ("POST", "/api/v1/pipeline-specs/{spec_id}/validate"): frozenset({"read"}),
    # A model version is a registry change: a logging-only key must not make one.
    ("POST", "/api/v1/tracking/runs/{run_id}/models"): frozenset({"write"}),
    ("POST", "/api/v1/tracking/models/{model_id}/register"): frozenset({"write"}),
    # The registry of the MLflow-protocol layer: a logging-only (``track``) key may read it,
    # never change it.
    **{
        (method, f"/api/2.0/mlflow/{path}"): frozenset({"write"})
        for method, path in (
            ("POST", "registered-models/create"),
            ("POST", "registered-models/rename"),
            ("PATCH", "registered-models/update"),
            ("DELETE", "registered-models/delete"),
            ("POST", "registered-models/set-tag"),
            ("DELETE", "registered-models/delete-tag"),
            ("POST", "registered-models/alias"),
            ("DELETE", "registered-models/alias"),
            ("POST", "model-versions/create"),
            ("PATCH", "model-versions/update"),
            ("DELETE", "model-versions/delete"),
            ("POST", "model-versions/transition-stage"),
            ("POST", "model-versions/set-tag"),
            ("DELETE", "model-versions/delete-tag"),
        )
    },
    ("POST", "/api/2.0/mlflow/registered-models/get-latest-versions"): frozenset({"read", "track"}),
    # Searching runs is a read sent as POST (the filter does not fit a URL).
    ("POST", "/api/v1/tracking/runs/search"): frozenset({"read", "track"}),
    ("POST", "/api/2.0/mlflow/runs/search"): frozenset({"read", "track"}),
    ("POST", "/api/2.0/mlflow/experiments/search"): frozenset({"read", "track"}),
    ("POST", "/api/2.0/mlflow/logged-models/search"): frozenset({"read", "track"}),
    ("POST", "/api/3.0/mlflow/traces/search"): frozenset({"read", "track"}),
    # Account, credential and billing routes: interactive session only. A key
    # that could mint keys would survive its own revocation.
    ("POST", "/api/v1/auth/api-keys"): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/auth/change-password"): frozenset({SESSION_ONLY}),
    # Who may sign in and how long the trail is kept: a key must not rewrite it.
    ("PUT", "/api/v1/workspaces/{workspace_id}/sso"): frozenset({SESSION_ONLY}),
    ("DELETE", "/api/v1/workspaces/{workspace_id}/sso"): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/workspaces/{workspace_id}/sso/test"): frozenset({SESSION_ONLY}),
    ("PUT", "/api/v1/workspaces/{workspace_id}/audit-retention"): frozenset({SESSION_ONLY}),
    # Revoking other people's keys: a person, not a key. (The audit export accepts
    # only workspace-bound keys, checked in the route.)
    ("DELETE", "/api/v1/workspaces/{workspace_id}/api-keys/{key_id}"): frozenset({SESSION_ONLY}),
    ("DELETE", "/api/v1/auth/me"): frozenset({SESSION_ONLY}),
    # Full personal-data export: an account action, not a data API.
    ("GET", "/api/v1/auth/me/export"): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/workspaces/{workspace_id}/billing/checkout"): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/workspaces/{workspace_id}/billing/portal"): frozenset({SESSION_ONLY}),
    # A public link outlives the key that made it: browser session only.
    ("POST", "/api/v1/runs/{run_id}/shares"): frozenset({SESSION_ONLY}),
    # Notebook servers run user code: a kernel's own key must not start servers, open them or mint keys.
    # (start / open accept a person's key, but refuse a notebook kernel's own key in the handler.)
    ("POST", "/api/v1/workspaces/{workspace_id}/notebook-lite-key"): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/auth/device/approve"): frozenset({SESSION_ONLY}),
    # Compute agents: a leaked API key must not mint or re-key a machine that trains.
    ("POST", "/api/v1/workspaces/{workspace_id}/compute-agents"): frozenset({SESSION_ONLY}),
    (
        "POST",
        "/api/v1/workspaces/{workspace_id}/compute-agents/{agent_id}/rotate-token",
    ): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/runs/{run_id}/shares/preview"): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/prediction-schedules/{schedule_id}/link"): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/deployments/{deployment_id}/form"): frozenset({SESSION_ONLY}),
    ("POST", "/api/v1/deployments/{deployment_id}/form/rotate"): frozenset({SESSION_ONLY}),
    ("PATCH", "/api/v1/deployments/{deployment_id}/form"): frozenset({SESSION_ONLY}),
    ("DELETE", "/api/v1/deployments/{deployment_id}/form"): frozenset({SESSION_ONLY}),
    ("PUT", "/api/v1/deployments/{deployment_id}/form/logo"): frozenset({SESSION_ONLY}),
    ("DELETE", "/api/v1/deployments/{deployment_id}/form/logo"): frozenset({SESSION_ONLY}),
    # Agency mode: a client's view link outlives the key; logos go through the same image checks.
    ("POST", "/api/v1/workspaces/{workspace_id}/clients/{client_id}/links"): frozenset({SESSION_ONLY}),
    ("PUT", "/api/v1/workspaces/{workspace_id}/clients/{client_id}/logo"): frozenset({SESSION_ONLY}),
    ("PUT", "/api/v1/workspaces/{workspace_id}/agency/logo"): frozenset({SESSION_ONLY}),
    # Where predictions are sent (webhook / Slack / Telegram secrets): a leaked key must not add a destination.
    ("POST", "/api/v1/workspaces/{workspace_id}/action-destinations"): frozenset({SESSION_ONLY}),
    ("PATCH", "/api/v1/action-destinations/{destination_id}"): frozenset({SESSION_ONLY}),
}

_admin_route_cache: dict[int, bool] = {}

# User instances authenticated by a key without ``admin`` in this request.
# Weak, so it empties itself when the request's session and objects go.
_SUPERUSER_DROPPED: weakref.WeakSet[User] = weakref.WeakSet()


def drop_superuser_bypass(user: User) -> None:
    """Treat ``user`` as a non-superuser for as long as this instance lives.

    ``set_committed_value`` never marks the column dirty, so nothing is
    written back; the ``refresh`` listener below re-applies it whenever the
    row is reloaded (``db.refresh``, or the lazy reload after a rollback or
    ``expire``), so a route cannot accidentally restore the bypass.
    """
    _SUPERUSER_DROPPED.add(user)
    set_committed_value(user, "is_superuser", False)


@event.listens_for(User, "refresh")
def _keep_superuser_dropped(target: User, _context: Any, attrs: Any) -> None:
    if target in _SUPERUSER_DROPPED and (attrs is None or "is_superuser" in attrs):
        set_committed_value(target, "is_superuser", False)


def granted_scopes(key_scopes: list[str] | None) -> frozenset[str]:
    """Effective scopes of a key whose stored ``scopes`` are ``key_scopes``."""
    if not key_scopes:
        return frozenset({"read"})
    out: set[str] = set()
    for s in key_scopes:
        out |= _EXPANDS.get(s, set())
    # Only unknown legacy values (e.g. ``runs:read``): read-only, as before.
    return frozenset(out) or frozenset({"read"})


def _depends_on_require_admin(route: Any) -> bool:
    cached = _admin_route_cache.get(id(route))
    if cached is not None:
        return cached
    from pycaret_server.auth.deps import require_admin

    found = False
    stack = list(getattr(getattr(route, "dependant", None), "dependencies", []))
    while stack and not found:
        dep = stack.pop()
        found = dep.call is require_admin
        stack.extend(dep.dependencies)
    _admin_route_cache[id(route)] = found
    return found


def required_scopes(method: str, path: str, route: Any = None) -> frozenset[str]:
    """Scopes accepted by ``method path`` (``path`` is the route template)."""
    method = method.upper()
    override = ROUTE_SCOPE_OVERRIDES.get((method, path))
    if override is not None:
        return override
    if path.startswith(_ADMIN_PREFIX) or (route is not None and _depends_on_require_admin(route)):
        return frozenset({"admin"})
    if path.startswith(_TRACKING_PREFIXES):
        # Writes: ``track`` (``write`` implies it). Reads: ``read`` or ``track``.
        return (
            frozenset({"read", "track"}) if method in _SAFE_METHODS else frozenset({"track"})
        )
    return frozenset({"read"}) if method in _SAFE_METHODS else frozenset({"write"})


def _forbidden(code: str, detail: str, **params: object) -> ApiError:
    return ApiError(status.HTTP_403_FORBIDDEN, code, detail, **params)


def enforce_key_scopes(request: Request, key_scopes: list[str] | None) -> None:
    """403 unless a key holding ``key_scopes`` may call the matched route."""
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    needed = required_scopes(request.method, path, route)
    if SESSION_ONLY in needed:
        raise _forbidden(
            "this_endpoint_needs_an_interactive_session_api",
            "this endpoint needs an interactive session; API keys are not accepted",
        )
    if not needed & granted_scopes(key_scopes):
        wanted = " or ".join(f"'{s}'" for s in sorted(needed))
        raise _forbidden(
            "this_api_key_lacks_the_required_scope",
            f"this API key lacks the required scope ({wanted})",
            wanted=wanted,
        )


def _refuse_account_route(request: Request) -> None:
    """403 when a workspace-bound key calls a route about the user's account."""
    from pycaret_server.auth.workspace_binding import is_account_route

    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    if is_account_route(request.method, path):
        raise _forbidden(
            "api_key_limited_to_one_workspace",
            "this API key is limited to one workspace and cannot use account endpoints",
        )


def apply_api_key_policy(request: Request, user: Any, key: Any) -> None:
    """Everything an API key adds on top of resolving its user.

    Enforces the key's scopes for the matched route, keeps a workspace-bound
    key out of account routes (the binding itself is enforced on the session,
    see ``auth.workspace_binding``), drops the superuser bypass for bound keys
    and keys without ``admin`` (:func:`drop_superuser_bypass`) and applies the
    per-key rate limit.
    """
    enforce_key_scopes(request, key.scopes)
    if key.workspace_id is not None:
        _refuse_account_route(request)
    if user.is_superuser and (
        key.workspace_id is not None or "admin" not in granted_scopes(key.scopes)
    ):
        drop_superuser_bypass(user)
    request.state.api_key_id = key.id
    request.state.api_key_workspace_id = key.workspace_id

    from pycaret_server.ratelimit import enforce_api_key_limit

    enforce_api_key_limit(request, key.id)
