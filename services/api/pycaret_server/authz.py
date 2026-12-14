"""Workspace permissions: the role matrix, each route's required permission, central enforcement.

Three pieces, the same shape as API-key scopes (``auth.scopes``):

* **Catalogue.** :data:`PERMISSIONS` (key -> tier) and the built-in roles'
  permission sets (:data:`ROLE_PERMISSIONS`). Custom roles
  (:class:`~pycaret_server.db.WorkspaceRole`) are a named subset on top of a
  built-in base role: effective = custom ∩ base, so a custom role only narrows.
* **Route permission.** Derived from the matched route: exempt families
  (account, setup, installation admin, public pages, SCIM, agent protocol),
  then ``(method, path)`` overrides, then path rules, then tag rules. A route
  nothing classifies falls back (``GET`` -> ``workspace.read``, otherwise
  ``experiment.write``) so it never fails at runtime, but
  ``tests/test_authz_routes.py`` walks ``app.routes`` and fails on any fallback.
* **Enforcement, once.** The authentication dependency every protected route
  has calls :func:`prepare_request`: it records the route's permission and the
  session's strength on the request's DB session (``db.info``, the same
  request-scoped trick as workspace-bound API keys) and checks a
  ``{workspace_id}`` path parameter right away. Routes that reach their
  workspace through an object (``/deployments/{id}``) go through the
  membership funnel every handler already calls (``_require_access``,
  ``project_access._membership``), which calls :func:`enforce_membership`.
  Handlers keep their coarse checks (admin / writer / read-only); this module
  is the finer gate under them. Body-dependent decisions (a registry version
  moved to ``production``) call :func:`require` in the handler.

The workspace two-factor policy rides on the same funnel: a member whose
session did not pass a second factor gets 403 ``workspace_requires_mfa`` on
every route of a workspace that requires it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from fastapi import Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError

# ----------------------------------------------------------------- catalogue

#: permission -> tier (``read`` < ``write`` < ``operate`` < ``admin`` < ``owner``).
PERMISSIONS: dict[str, str] = {
    # read
    "workspace.read": "read",
    "model.predict": "read",
    "comment.write": "read",
    # write (build)
    "data.write": "write",
    "experiment.write": "write",
    "analysis.write": "write",
    "model.register": "write",
    "label.write": "write",
    "llm.use": "write",
    "report.share": "write",
    # operate (ship and run)
    "deployment.manage": "operate",
    "model.production": "operate",
    "schedule.manage": "operate",
    "monitoring.manage": "operate",
    "compute.manage": "operate",
    "connection.manage": "operate",
    "llm.manage": "operate",
    "approval.decide": "operate",
    # admin
    "member.manage": "admin",
    "settings.manage": "admin",
    "audit.read": "admin",
    "apikey.manage": "admin",
    "workspace.delete": "admin",
    # owner
    "billing.manage": "owner",
}
TIERS = ("read", "write", "operate", "admin", "owner")
ALL: frozenset[str] = frozenset(PERMISSIONS)


def _tier(*tiers: str) -> frozenset[str]:
    return frozenset(p for p, t in PERMISSIONS.items() if t in tiers)


READ = _tier("read")
BUILD = _tier("write")
OPERATE = _tier("operate")

#: Built-in roles. The roles that existed before the matrix (``owner``,
#: ``admin``, ``project_admin``, ``member``, ``ml_engineer``,
#: ``data_scientist``, ``viewer``, ``service_account``) keep exactly what the
#: handlers let them do before: ``member``, ``ml_engineer`` and
#: ``data_scientist`` were the same full editor and still are (the handlers'
#: own admin / approver checks stay the ceiling). Narrower job profiles are
#: made with custom roles, or with the new ``analyst`` / ``annotator`` roles.
#: ``tests/test_authz_routes.py`` pins this.
EDITOR = READ | BUILD | OPERATE
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "owner": ALL,
    "admin": ALL,
    "project_admin": ALL - {"billing.manage"},
    "ml_engineer": EDITOR,
    "member": EDITOR,
    "data_scientist": EDITOR,
    "analyst": READ | {"analysis.write", "llm.use", "report.share"},
    "annotator": frozenset({"workspace.read", "comment.write", "label.write"}),
    "viewer": READ,
    "service_account": frozenset({"workspace.read", "model.predict"}),
}
#: Roles in the order shown to people (most to least privileged).
ROLE_ORDER: tuple[str, ...] = (
    "owner",
    "admin",
    "project_admin",
    "ml_engineer",
    "member",
    "data_scientist",
    "analyst",
    "annotator",
    "viewer",
    "service_account",
)
#: Rank used when several identity-provider groups map to different roles.
ROLE_RANK: dict[str, int] = {r: len(ROLE_ORDER) - i for i, r in enumerate(ROLE_ORDER)}
#: Roles a custom role may be based on, and a group mapping may grant (never owner).
ASSIGNABLE_BASE_ROLES: tuple[str, ...] = tuple(r for r in ROLE_ORDER if r != "owner")
#: An unknown stored role string (a newer branch's role) reads, nothing more.
_UNKNOWN_ROLE = frozenset({"workspace.read"})


def role_permissions(role: str | None) -> frozenset[str]:
    return ROLE_PERMISSIONS.get(role or "", _UNKNOWN_ROLE)


def custom_permissions(base_role: str, permissions: Iterable[str]) -> frozenset[str]:
    """Effective permissions of a custom role: its list within its base role."""
    return role_permissions(base_role) & frozenset(p for p in permissions if p in PERMISSIONS)


def best_role(roles: Iterable[str]) -> str | None:
    """The most privileged of ``roles`` (``None`` for an empty list)."""
    ranked = [r for r in roles if r in ROLE_RANK]
    return max(ranked, key=ROLE_RANK.__getitem__) if ranked else None


# ------------------------------------------------------------ route mapping

EXEMPT = None  # the route is not a workspace action (account, public, protocol)
_SAFE = frozenset({"GET", "HEAD", "OPTIONS"})
_API = "/api/v1"

#: Route families that are about the caller's account, the installation, or
#: carry their own credential (SCIM token, agent token, public link token).
_EXEMPT_PREFIXES: tuple[str, ...] = (
    f"{_API}/auth/",
    f"{_API}/setup",
    f"{_API}/admin/",
    f"{_API}/academy",
    f"{_API}/public/",
    f"{_API}/scim/",
    f"{_API}/agent/",
    f"{_API}/billing/stripe/",
    f"{_API}/billing/onvo/",
    f"{_API}/describe/",
    # inbox-activity: your own bell, settings and follows (the handlers filter by membership).
    f"{_API}/me/",
)
_EXEMPT_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", f"{_API}/workspaces"),
        # The OpenAPI document is public (it lists routes, not data).
        ("GET", f"{_API}/openapi.json"),
        ("POST", f"{_API}/workspaces"),
    }
)
#: Non-``/api/v1`` families that ARE workspace actions.
_CLASSIFIED_ROOTS: tuple[str, ...] = (f"{_API}/", "/api/2.0/mlflow/", "/api/3.0/mlflow/", "/v1/", "/llm/v1/")

#: ``(method, path) -> permission`` exceptions to the rules below.
OVERRIDES: dict[tuple[str, str], str] = {
    # INT22 (merged branches): scoring and read-style POSTs keep working for
    # prediction keys / viewers, as GET-like calls everywhere else do.
    ("POST", f"{_API}/feature-views/{{view_id}}/online"): "model.predict",
    ("POST", f"{_API}/serving-runtimes/{{runtime_id}}/predict"): "model.predict",
    ("POST", f"{_API}/deployments/{{endpoint_slug}}/predict-async"): "model.predict",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/training-sets/preview"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/training-sets/sql"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/feature-transforms/preview"): "workspace.read",
    ("POST", f"{_API}/ragops/pipelines/{{pipeline_id}}/query"): "workspace.read",
    ("POST", f"{_API}/ragops/pipelines/{{pipeline_id}}/ask"): "llm.use",
    ("POST", f"{_API}/ragops/traces/{{trace_id}}/tool-check"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/ragops/guardrails/test"): "llm.use",
    ("POST", f"{_API}/genai/traces/{{trace_pk}}/feedback"): "comment.write",
    ("POST", f"{_API}/genai/prompts/{{prompt_id}}/render"): "workspace.read",  # fills variables, stores nothing
    ("POST", "/api/3.0/mlflow/traces/search"): "workspace.read",  # genai-compat: a search is a read
    ("POST", f"{_API}/runs/estimate"): "workspace.read",  # enterprise: a time estimate, stores nothing
    # perm-coherence: groups are managed by member managers; access of one resource by its owner.
    # INT22b: bi-rls embed tokens (editors; the creator or an admin revokes).
    ("POST", f"{_API}/workspaces/{{workspace_id}}/embed-tokens"): "report.share",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}/embed-tokens/{{token_id}}"): "report.share",
    # INT22b: dashboard share links publish a snapshot.
    ("POST", f"{_API}/dashboards/{{dashboard_id}}/shares"): "report.share",
    # bi-depth: drill-through rows and exports read (the export is capped per day by PlanLimits).
    ("POST", f"{_API}/dashboards/{{dashboard_id}}/panels/{{panel_id}}/rows"): "workspace.read",
    ("POST", f"{_API}/dashboards/{{dashboard_id}}/export"): "workspace.read",
    ("DELETE", f"{_API}/dashboard-shares/{{share_id}}"): "report.share",
    # onboarding-personas: reading progress and the person's own choices are open to every member;
    # the sample pack adds data (tag rule: data.write).
    ("GET", f"{_API}/workspaces/{{workspace_id}}/onboarding/{{persona}}"): "workspace.read",
    ("PATCH", f"{_API}/workspaces/{{workspace_id}}/onboarding/{{persona}}"): "workspace.read",
    # INT22b: SQL editor runs are reads (connection SQL also needs a SQL-run role in the handler).
    ("POST", f"{_API}/workspaces/{{workspace_id}}/queries/run"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/queries/compile"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/queries/saved/{{query_id}}/run"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/datasets/{{data_source_id}}/pivot"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/pivots/{{pivot_id}}/run"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/report-schedules/preview"): "workspace.read",
    # INT22b: a semantic-model query reads (any member; row security applies to the frames).
    ("POST", f"{_API}/workspaces/{{workspace_id}}/semantic-models/{{model_id}}/query"): "workspace.read",
    # bi-depth: asking a semantic model is the same as asking a data source (llm.use, like /llm/data-sources/.../ask).
    ("POST", f"{_API}/llm/workspaces/{{workspace_id}}/semantic-models/{{model_id}}/ask"): "llm.use",
    # Reads disguised as POST.
    ("POST", f"{_API}/runs/{{run_id}}/wait"): "workspace.read",
    ("POST", f"{_API}/pipeline-specs/{{spec_id}}/validate"): "workspace.read",
    ("POST", f"{_API}/pipeline-specs/{{spec_id}}/preflight"): "workspace.read",
    # Computations that store nothing (or only the caller's own history): every
    # member could run them before roles were enforced, viewers included.
    ("POST", f"{_API}/data-sources/{{data_source_id}}/customers/analyze"): "workspace.read",
    ("POST", f"{_API}/data-sources/{{data_source_id}}/customers/export"): "workspace.read",
    ("POST", f"{_API}/analyses/run-once"): "workspace.read",
    ("POST", f"{_API}/data-sources/{{data_source_id}}/ask/run"): "workspace.read",
    ("DELETE", f"{_API}/data-sources/{{data_source_id}}/ask/turns"): "workspace.read",
    ("DELETE", f"{_API}/data-sources/{{data_source_id}}/ask/turns/{{turn_id}}"): "workspace.read",
    ("POST", f"{_API}/data-sources/{{data_source_id}}/drivers/analyze"): "workspace.read",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/data-prep/preview"): "workspace.read",
    ("POST", f"{_API}/pipeline-specs/{{spec_id}}/preview-step"): "workspace.read",
    ("POST", f"{_API}/pipeline-specs/{{spec_id}}/llm-vs/preview"): "workspace.read",
    # Own objects only (the handler checks the owner); kept as before for a
    # member whose role was lowered after starting the job.
    ("POST", f"{_API}/llm/extract-jobs/{{job_id}}/cancel"): "workspace.read",
    ("DELETE", f"{_API}/extract-jobs/{{job_id}}"): "workspace.read",
    # Owner decision 2026-12-09: a synthetic copy creates a dataset and a
    # restored finding undoes a dismissal (which already needs data.write), so
    # both need write access (viewers used to slip through the handlers).
    ("POST", f"{_API}/data-sources/{{data_source_id}}/synthetic"): "data.write",
    ("DELETE", f"{_API}/data-sources/{{data_source_id}}/doctor/dismissals"): "data.write",
    ("POST", f"{_API}/data-sources/{{data_source_id}}/customers/build"): "data.write",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/customers/example"): "data.write",
    # Calling a model.
    ("POST", f"{_API}/deployments/{{endpoint_slug}}/predict"): "model.predict",
    ("POST", f"{_API}/deployments/{{endpoint_slug}}/predict-image"): "model.predict",
    ("POST", f"{_API}/inference/{{workspace_id}}/{{model_name}}/predict"): "model.predict",
    ("POST", f"{_API}/inference/{{workspace_id}}/{{model_name}}/predict-image"): "model.predict",
    ("POST", f"{_API}/deployments/{{deployment_ref}}/batch"): "model.predict",
    ("POST", f"{_API}/recommenders/{{recommender_id}}/recommend"): "model.predict",
    ("POST", f"{_API}/recommenders/{{recommender_id}}/similar"): "model.predict",
    ("POST", f"{_API}/runs/{{run_id}}/trials/{{trial_id}}/predict"): "model.predict",
    # The OpenAI-format gateway: API-key callers (service accounts included);
    # the gateway refuses viewers and key-less service accounts itself.
    ("POST", "/llm/v1/chat/completions"): "model.predict",
    # agents-ship
    ("POST", f"{_API}/workspaces/{{workspace_id}}/agent-approvals/{{approval_id}}/decision"): "approval.decide",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/agents/{{agent_id}}/publications"): "deployment.manage",
    ("PATCH", f"{_API}/workspaces/{{workspace_id}}/agent-publications/{{publication_id}}"): "deployment.manage",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}/agent-publications/{{publication_id}}"): "deployment.manage",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/agent-publications/{{publication_id}}/embed-token"): (
        "deployment.manage"
    ),
    ("POST", f"{_API}/workspaces/{{workspace_id}}/agents/{{agent_id}}/triggers"): "schedule.manage",
    ("PATCH", f"{_API}/workspaces/{{workspace_id}}/agent-triggers/{{trigger_id}}"): "schedule.manage",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}/agent-triggers/{{trigger_id}}"): "schedule.manage",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/agent-triggers/{{trigger_id}}/fire"): "schedule.manage",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/agent-triggers/{{trigger_id}}/rotate-secret"): (
        "schedule.manage"
    ),
    ("POST", f"{_API}/workspaces/{{workspace_id}}/agent-chat/{{alias}}"): "llm.use",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/agents/{{agent_id}}/identity"): "apikey.manage",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}/agents/{{agent_id}}/identity"): "apikey.manage",
    ("POST", "/llm/v1/embeddings"): "model.predict",
    # Registry: a move to production is re-checked in the handler (body-dependent).
    ("POST", f"{_API}/registered-models/{{model_id}}/versions/{{version_id}}/promote"): (
        "model.register"
    ),
    ("POST", f"{_API}/registered-models/{{model_id}}/versions/{{version_id}}/rollback"): (
        "model.production"
    ),
    ("POST", f"{_API}/registered-models/{{model_id}}/versions/{{version_id}}/deployments"): (
        "deployment.manage"
    ),
    ("POST", f"{_API}/tracking/runs/{{run_id}}/models"): "model.register",
    # Promoting a candidate writes a pipeline + registered model version (staging).
    ("POST", f"{_API}/runs/{{run_id}}/trials/{{trial_id}}/promote"): "model.register",
    ("DELETE", f"{_API}/runs/{{run_id}}/trials/{{trial_id}}/promote"): "model.register",
    # Workspace record.
    ("PATCH", f"{_API}/workspaces/{{workspace_id}}"): "settings.manage",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}"): "workspace.delete",
    # Who may see the trail / revoke others' keys.
    ("GET", f"{_API}/workspaces/{{workspace_id}}/audit-logs"): "audit.read",
    ("GET", f"{_API}/workspaces/{{workspace_id}}/audit-logs/export"): "audit.read",
    ("GET", f"{_API}/workspaces/{{workspace_id}}/api-keys"): "apikey.manage",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}/api-keys/{{key_id}}"): "apikey.manage",
    # Querying a connection is reading data; creating one is not.
    ("POST", f"{_API}/workspaces/{{workspace_id}}/connections/{{connection_id}}/preview"): (
        "data.write"
    ),
    ("POST", f"{_API}/workspaces/{{workspace_id}}/data-sources/from-connection"): "data.write",
    ("POST", f"{_API}/data-sources/{{data_source_id}}/refresh"): "data.write",
    ("PUT", f"{_API}/data-sources/{{data_source_id}}/auto-refresh"): "schedule.manage",
    ("POST", f"{_API}/git-repositories/{{repo_id}}/publish"): "experiment.write",
    ("POST", f"{_API}/runs/{{run_id}}/promote"): "deployment.manage",
    ("DELETE", f"{_API}/pipelines/{{pipeline_id}}"): "model.register",
    ("PUT", f"{_API}/deployments/{{deployment_id}}/decision"): "deployment.manage",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/share-settings"): "settings.manage",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/approval-settings"): "settings.manage",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/agency"): "settings.manage",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/agency/logo"): "settings.manage",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}/agency/logo"): "settings.manage",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/audit-retention"): "settings.manage",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/approvals"): "model.register",
    ("POST", f"{_API}/deployments/{{deployment_id}}/approval-requests"): "model.register",
    ("POST", f"{_API}/registered-models/{{model_id}}/versions/{{version_id}}/request-promotion"): (
        "model.register"
    ),
    ("POST", f"{_API}/llm/data-sources/{{data_source_id}}/drivers/narrate"): "llm.use",
    # "Any workspace member may ask (viewers included)" (api/knowledge.py).
    ("POST", f"{_API}/llm/workspaces/{{workspace_id}}/knowledge/ask"): "workspace.read",
    ("POST", f"{_API}/data-sources/{{source_id}}/text-train"): "experiment.write",
    ("POST", f"{_API}/image-sources/{{source_id}}/train"): "experiment.write",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/llm/test-connection"): "llm.manage",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/llm/settings"): "llm.manage",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}/llm/settings"): "llm.manage",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/connections/{{connection_id}}/push"): (
        "connection.manage"
    ),
    # requests-materialize: the team triages; a comment needs only the comment permission;
    # a schedule is a schedule.
    ("POST", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/accept"): "experiment.write",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/start"): "experiment.write",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/decline"): "experiment.write",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/deliver"): "experiment.write",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/assign"): "experiment.write",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/links"): "experiment.write",
    ("POST", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/comments"): "comment.write",
    ("DELETE", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/links/{{kind}}/{{item_id}}"): "experiment.write",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/requests/{{request_id}}/brief"): "experiment.write",
    ("POST", f"{_API}/llm/workspaces/{{workspace_id}}/requests/{{request_id}}/brief-draft"): "llm.use",
    ("PUT", f"{_API}/workspaces/{{workspace_id}}/materializations/{{mat_id}}/schedule"): "schedule.manage",
}

#: Ordered ``(methods, regex on the route template, permission)``; first match
#: wins. ``methods`` ``None`` = any write method.
_W = None
PATH_RULES: tuple[tuple[frozenset[str] | None, re.Pattern[str], str], ...] = tuple(
    (m, re.compile(rx), p)
    for m, rx, p in (
        # logging from code: never "monitoring" even for .../metrics
        (_W, r"^/api/v1/tracking/", "experiment.write"),
        # Seams with parallel branches (routes not on this branch yet; the rules
        # keep their behaviour once merged). LABELING: a labeling project role
        # (annotator / reviewer) is the real gate, and workspace viewers may hold
        # one, so answering / adjudicating needs only membership.
        (_W, r"^/api/v1/labeling/projects/\{[a-z_]+\}/items/\{[a-z_]+\}/(answer|adjudicate)$", "workspace.read"),
        # VALIDATOR: "validator" is a capability any member (viewers included)
        # can hold; ``check_independent`` in the handler is the gate.
        (_W, r"^/api/v1/validations/\{[a-z_]+\}/(findings|decision)$|^/api/v1/validation-findings/\{[a-z_]+\}/(recheck|respond)$", "workspace.read"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/validation-settings$", "settings.manage"),
        # EVIDENCE (int21): membership here; the handlers' EVIDENCE_ROLES gate
        # (admin roles + the "validator" role, 403 evidence_role_required) decides.
        # INT22: audit.read here refused the validator role and hid that code.
        (_W, r"/evidence-packs(/|$)|/audit-chain/verify$", "workspace.read"),
        # platform administration of the workspace (this branch)
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/(roles|group-mappings|scim-tokens)(/|$)", "member.manage"),
        (frozenset({"GET"}), r"^/api/v1/workspaces/\{workspace_id\}/(scim-tokens)(/|$)", "member.manage"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/(saml|sso|security-policy)(/|$)", "settings.manage"),
        # perm-coherence: groups are managed by member managers; the access list of one resource is
        # changed by its owner (the handler checks the owner level), which needs the share permission.
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/access-groups(/|$)", "member.manage"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/access-settings$", "settings.manage"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/resources/\{kind\}/\{resource_id\}/access(/|$)", "report.share"),
        # INBOX-ACTIVITY: routes to chat / paging are connections (admins); the rest of the inbox is reading.
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/inbox-routes$|^/api/v1/inbox-routes/\{route_id\}(/test)?$", "connection.manage"),
        (frozenset({"GET"}), r"^/api/v1/workspaces/\{workspace_id\}/inbox-routes$", "workspace.read"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/members(/|$)", "member.manage"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/billing(/|$)", "billing.manage"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/(connections|secrets|webhooks|integrations|git-repositories)(/|$)", "connection.manage"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/compute-agents(/|$)", "compute.manage"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/(llm-endpoints|llm-providers|llm-prices)(/|$)", "llm.manage"),
        (_W, r"^/api/v1/(llm-endpoints|llm-providers)/\{[a-z_]+\}$", "llm.manage"),
        (_W, r"^/api/v1/llm-endpoints/\{endpoint_id\}/monitor/", "monitoring.manage"),
        (_W, r"^/api/v1/llm-alerts/", "monitoring.manage"),
        (_W, r"^/api/v1/action-destinations(/|$)|^/api/v1/workspaces/\{workspace_id\}/action-destinations$", "connection.manage"),
        (_W, r"^/api/v1/(action-rules|action-deliveries)/|/action-rules$", "schedule.manage"),
        (_W, r"/(prediction-schedules|batch-definitions)(/|$)|^/api/v1/(schedules|prediction-schedules|batch-definitions)/", "schedule.manage"),
        (_W, r"^/api/v1/workspaces/\{workspace_id\}/schedules$|/retrain-settings$", "schedule.manage"),
        (_W, r"/(drift-settings|drift-check|drift-reports|metrics|outcomes|actuals|predictions)$|^/api/v1/(alert-rules|drift-alerts)/|/alert-rules$", "monitoring.manage"),
        (_W, r"/(challengers|form|compliance|record-keeping)(/|$)|^/api/v1/deployments/\{deployment_id\}(/rollback)?$|/external-deployments(/|$)|^/api/v1/external-deployments/|/deployments$", "deployment.manage"),
        (_W, r"/opt-outs(/|$)", "data.write"),
        (_W, r"^/api/v1/(approvals|model-approvals)/\{approval_id\}/(approve|reject|execute)$", "approval.decide"),
        (_W, r"/shares(/|$)|^/api/v1/shares/|/clients(/|$)", "report.share"),
        (_W, r"/comments$|^/api/v1/comments/|/my-state/|/recommendation-dismissals$", "comment.write"),
        (_W, r"/whatif/(predict|sensitivity|changes)$", "model.predict"),
        (_W, r"^/api/v1/llm/|/ask/|/ask$|^/api/v1/extract-jobs/", "llm.use"),
        (_W, r"^/api/v1/analyses(/|$)|/analyses$|/drivers/analyze$", "analysis.write"),
        (_W, r"^/api/v1/registered-models/|/registered-models$|/model-library(/|$)|/decision$", "model.register"),
        (_W, r"/(data-sources|data-prep|knowledge|image-sources)(/|$)|^/api/v1/data-sources/|^/api/v1/image-sources/", "data.write"),
    )
)

#: tag -> (permission for reads, permission for writes).
TAG_RULES: dict[str, tuple[str, str]] = {
    tag: ("workspace.read", write)
    for tag, write in {
        "actions": "schedule.manage",
        "agency": "report.share",
        "agent-tools": "model.predict",
        "analyses": "analysis.write",
        "ask-data": "llm.use",
        "audit-logs": "settings.manage",
        "autofe": "experiment.write",
        "batch-predictions": "schedule.manage",
        "billing": "billing.manage",
        "challengers": "deployment.manage",
        "comments": "comment.write",
        "compliance": "deployment.manage",
        "compute-agents": "compute.manage",
        "customers": "analysis.write",
        "data-catalog": "connection.manage",
        "connectors": "connection.manage",  # w1-connectors
        "catalog": "data.write",  # w2-catalog: notes, tags, certification, glossary (reads need workspace.read)
        "data-doctor": "data.write",
        "data-import": "data.write",
        "data-prep": "data.write",
        "contracts": "data.write",
        "transforms": "data.write",
        "data-refresh": "data.write",
        "data-sources": "data.write",
        "deployments": "deployment.manage",
        "deploy-targets": "deployment.manage",  # deploytargets: targets admin-only and rollouts writer-only in the handlers
        "describe": "workspace.read",
        "drift": "monitoring.manage",
        "drift-alerts": "monitoring.manage",
        "drivers": "analysis.write",
        "ensembles": "experiment.write",
        "evaluations": "experiment.write",
        "experiment-templates": "experiment.write",
        "experiments": "experiment.write",
        "external-deployments": "deployment.manage",
        "git": "connection.manage",
        "integrations": "connection.manage",
        "governance": "model.register",
        "images": "data.write",
        "knowledge": "data.write",
        "llm": "llm.use",
        "llm-endpoints": "llm.manage",
        "llm-eval": "experiment.write",
        "llm-extract": "llm.use",
        "llm-gateway": "llm.use",
        "llm-vs": "experiment.write",
        "model-approvals": "model.register",
        "model-library": "model.register",
        "monitoring": "monitoring.manage",
        "notebooks": "experiment.write",
        "pipeline-specs": "experiment.write",
        "pipeline-steps": "experiment.write",
        "pipeline-templates": "experiment.write",
        "plots": "experiment.write",
        "prediction-schedules": "schedule.manage",
        "prediction-sink": "schedule.manage",
        "project-members": "experiment.write",
        "project-state": "comment.write",
        "projects": "experiment.write",
        "Public forms": "deployment.manage",
        "recommendations": "comment.write",
        "recommenders": "experiment.write",
        "registry": "model.register",
        "retraining": "schedule.manage",
        "runs": "experiment.write",
        "sample-datasets": "data.write",
        "onboarding": "data.write",
        "schedules": "schedule.manage",
        "Sharing": "report.share",
        "sso": "settings.manage",
        "text": "data.write",
        "tracking": "experiment.write",
        "tracking-compat": "experiment.write",
        "genai-compat": "experiment.write",
        "trials": "experiment.write",
        "use-case-templates": "experiment.write",
        "webhooks": "connection.manage",
        "workspace-members": "member.manage",
        "workspaces": "settings.manage",
        "api-keys": "apikey.manage",
        # this branch
        # inbox-activity (reads only, or own state: see the PATH_RULES above for the routes)
        "inbox": "comment.write",
        "activity": "comment.write",
        "approvals-inbox": "approval.decide",
        "workspace-roles": "member.manage",
        "resource-access": "report.share",
        "workspace-security": "settings.manage",
        "saml": "settings.manage",
        "scim": "member.manage",
        "mfa": "settings.manage",
        # parallel branches (see the PATH_RULES seams)
        "labeling": "label.write",
        "model-validation": "experiment.write",
        "evidence": "audit.read",
        # INT22: tags of the branches merged after this matrix was written (wave 11-14,
        # enterprise). Build / operate tiers, so no editor loses access; admin-only
        # handlers (costs prices / budgets, audit streams) keep their own admin check.
        # requests-materialize: asking the team is an analysis action; keeping a result as a dataset
        # writes data (the triage and schedule routes are raised in OVERRIDES).
        "requests": "analysis.write",
        "materialize": "data.write",
        "agent-evaluation": "experiment.write",
        "audit-streams": "settings.manage",
        "automl": "experiment.write",
        "backtests": "experiment.write",
        "bias-mitigation": "experiment.write",
        "costs": "settings.manage",
        "custom-estimators": "experiment.write",
        "custom-metrics": "experiment.write",
        "data-contracts": "workspace.read",  # a check that stores nothing
        "data-scale": "data.write",
        "data-validation": "data.write",
        "data-versions": "data.write",
        "explanations": "monitoring.manage",
        "fairness": "experiment.write",
        "feature-store": "data.write",
        "finetune": "experiment.write",
        "genai": "experiment.write",
        "guardrails": "llm.manage",
        # rag-connectors: document sources feed a pipeline (build work); cache / routing / cost
        # settings of an endpoint are gateway management, the cost dashboard reads.
        "rag-sources": "experiment.write",
        "llm-optimizer": "llm.manage",
        "huggingface": "connection.manage",
        "lineage-governance": "model.register",
        "lineage-graph": "data.write",
        # entity-graph: reads need workspace.read; adding or removing a link needs analysis.write
        "entity-graph": "analysis.write",
        # found unclassified on the base by test_every_route_is_classified: the handlers
        # enforce ownership themselves (owner / recipient checks), so the matrix only requires membership
        "workspace-ownership": "workspace.read",
        "managed-compute": "compute.manage",
        "metrics": "analysis.write",
        "model-monitoring": "monitoring.manage",
        # bi-rls: rules, attributes and "view as" are admin (the handlers check it too);
        # embed tokens are an editor action (overrides below).
        "bi-security": "settings.manage",
        "semantic-models": "analysis.write",
        "dashboards": "analysis.write",
        # analyst-sql: saving is a write; running is a read (overrides below).
        "queries": "analysis.write",
        # analyst-pivot: saving is a write; running is a read (overrides below).
        "pivot": "analysis.write",
        # science tools: running a tool, saving a sweep or a report is analysis work; reads fall back to workspace.read.
        "science": "analysis.write",
        # analyst-reports: schedules send mail to others (report.share); preview reads.
        "analyst-reports": "report.share",
        # byomodel: members import models; pickle/joblib also need models.upload_executable,
        # enforced by model_upload.service.require_executable (admins + operator-listed roles).
        "model-uploads": "model.register",
        "neural-networks": "experiment.write",
        "notebook-management": "experiment.write",
        "notebook-collab": "experiment.write",
        "notebook-servers": "experiment.write",
        "optimization": "experiment.write",
        "orchestration": "experiment.write",
        "rag-pipelines": "experiment.write",
        "reason-codes": "experiment.write",
        "registry-governance": "model.register",
        "reproducibility": "experiment.write",
        "responsible-ai": "experiment.write",
        "serving": "deployment.manage",
        # ops-fleet: reads are workspace reads; requesting a batch needs deployment.manage and the
        # handlers add the approver / admin checks (decisions, autoscaler, pod logs).
        "fleet-ops": "deployment.manage",
        "tracking-boards": "experiment.write",
        "tracking-import": "experiment.write",
        "tracking-reports": "experiment.write",
        "training": "experiment.write",
        "validation": "experiment.write",
        "vision-finetuning": "experiment.write",
        # agents (agentcore + agents-ship): building, running and evaluating agents is build
        # work; the decisions, publishing, triggers and identity are pinned in OVERRIDES.
        "agent-runtime": "experiment.write",
        "agent-hooks": "workspace.read",  # authenticated by the trigger's secret, not a member
        "agent-gateway": "model.predict",
    }.items()
}
_FALLBACK_READ = "workspace.read"
_FALLBACK_WRITE = "experiment.write"


def classify(method: str, path: str, tags: Iterable[str] = ()) -> tuple[str | None, str]:
    """``(permission, source)``; source is exempt / override / path / tag / fallback."""
    method = method.upper()
    if (method, path) in _EXEMPT_ROUTES:
        return EXEMPT, "exempt"
    if not path.startswith(_CLASSIFIED_ROOTS) or path.startswith(_EXEMPT_PREFIXES):
        return EXEMPT, "exempt"
    hit = OVERRIDES.get((method, path))
    if hit is not None:
        return hit, "override"
    write = method not in _SAFE
    for methods, rx, perm in PATH_RULES:
        if (methods is None and write) or (methods is not None and method in methods):
            if rx.search(path):
                return perm, "path"
    for tag in tags:
        rule = TAG_RULES.get(tag)
        if rule is not None:
            return (rule[1] if write else rule[0]), "tag"
    return (_FALLBACK_WRITE if write else _FALLBACK_READ), "fallback"


_route_cache: dict[tuple[str, str, tuple[str, ...]], str | None] = {}


def route_permission(method: str, path: str, route: Any = None) -> str | None:
    """Permission the matched route needs (``None``: not a workspace action)."""
    # Keyed by what ``classify`` reads (method, template, tags), never by ``id(route)``:
    # ids are reused after GC, so a route of a later app instance could hit an
    # earlier instance's entry (test-order-dependent results).
    tags = tuple(getattr(route, "tags", None) or ())
    key = (method.upper(), path, tags)
    if key in _route_cache:
        return _route_cache[key]
    perm, _src = classify(method, path, tags)
    if len(_route_cache) < 20_000:
        _route_cache[key] = perm
    return perm


# --------------------------------------------------------------- enforcement

_PERM_KEY = "pycaret_authz_permission"
_USER_KEY = "pycaret_authz_user_id"
_STRENGTH_KEY = "pycaret_authz_strength"
_CACHE_KEY = "pycaret_authz_cache"
_ENROLLED_KEY = "pycaret_authz_enrolled"

#: Session strength values (``db.info[_STRENGTH_KEY]``).
STRENGTH_MFA = "mfa"  # a second factor was passed at sign-in
STRENGTH_SSO = "sso"  # signed in through a workspace identity provider
STRENGTH_PASSWORD = "pwd"  # one factor only
STRENGTH_KEY_ENROLLED = "key+mfa"  # API key of a user with a second factor
STRENGTH_KEY = "key"  # API key of a user without one


def _forbidden_permission(permission: str) -> ApiError:
    return ApiError(
        status.HTTP_403_FORBIDDEN,
        "role_lacks_permission",
        f"your role in this workspace does not allow this action ({permission})",
        permission=permission,
    )


def member_permissions(db: Session, member: Any) -> frozenset[str]:
    """Effective permissions of a ``WorkspaceMember`` row (custom role applied)."""
    from pycaret_server.db import WorkspaceRole

    base = role_permissions(member.role)
    custom_id = getattr(member, "custom_role_id", None)
    if not custom_id:
        return base
    cache = db.info.setdefault(_CACHE_KEY, {})
    key = ("role", custom_id)
    if key not in cache:
        cr = db.get(WorkspaceRole, custom_id)
        cache[key] = (
            custom_permissions(cr.base_role, cr.permissions or []) & base
            if cr is not None and cr.workspace_id == member.workspace_id
            else base
        )
    return cache[key]


def _policy(db: Session, workspace_id: str) -> Any:
    from pycaret_server.db import WorkspaceSecurityPolicy

    cache = db.info.setdefault(_CACHE_KEY, {})
    key = ("policy", workspace_id)
    if key not in cache:
        cache[key] = db.scalar(
            select(WorkspaceSecurityPolicy).where(
                WorkspaceSecurityPolicy.workspace_id == workspace_id
            )
        )
    return cache[key]


def mfa_satisfied(strength: str | None, policy: Any) -> bool:
    if strength in (STRENGTH_MFA, STRENGTH_KEY_ENROLLED):
        return True
    return strength == STRENGTH_SSO and bool(getattr(policy, "sso_satisfies_mfa", True))


def _enforce_mfa_policy(db: Session, workspace_id: str) -> None:
    policy = _policy(db, workspace_id)
    if policy is None or not policy.require_mfa:
        return
    strength = db.info.get(_STRENGTH_KEY)
    if mfa_satisfied(strength, policy):
        return
    raise ApiError(
        status.HTTP_403_FORBIDDEN,
        "workspace_requires_mfa",
        "This workspace requires two-factor authentication. Set it up in your account "
        "and sign in again.",
        enrolled=bool(db.info.get(_ENROLLED_KEY)),
    )


def enforce_membership(db: Session, member: Any) -> None:
    """The route's permission and the workspace's MFA policy for the caller's membership.

    Called from the membership funnel. A no-op outside a request (no permission
    recorded on the session), for another user's row, and on exempt routes.
    """
    user_id = db.info.get(_USER_KEY)
    if user_id is None or member is None or member.user_id != user_id:
        return
    perm = db.info.get(_PERM_KEY)
    if perm is None:
        return
    if perm not in member_permissions(db, member):
        raise _forbidden_permission(perm)
    _enforce_mfa_policy(db, member.workspace_id)


def prepare_request(
    request: Request, db: Session, user: Any, *, strength: str, enrolled: bool = False
) -> None:
    """Record the route's permission for this request and check a ``{workspace_id}`` path now.

    Superusers (installation admins, never through a workspace-bound key) are
    not limited by workspace roles; the bypass is already dropped for keys
    without the ``admin`` scope before this runs.
    """
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    perm = route_permission(request.method, path, route)
    request.state.auth_strength = strength
    request.state.auth_enrolled = enrolled
    _enforce_installation_mfa(request, perm, strength, user)
    # LABELING (INT22): the annotator wall (labeling-only accounts reach the
    # labeling queue and nothing else) runs here, in the one central funnel.
    from pycaret_server.auth import annotator_policy

    annotator_policy.enforce(request, db, user)
    if getattr(user, "is_superuser", False):
        return
    db.info[_PERM_KEY] = perm
    db.info[_USER_KEY] = user.id
    db.info[_STRENGTH_KEY] = strength
    db.info[_ENROLLED_KEY] = enrolled
    workspace_id = request.path_params.get("workspace_id")
    if perm is None:
        return
    if workspace_id:
        from pycaret_server.db import WorkspaceMember

        member = db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
            )
        )
        # Not a member: the route answers its own 403 / 404, exactly as before.
        if member is not None:
            enforce_membership(db, member)
    # Resource-level access (owner / editors / viewers) of the dashboard, query, pivot, semantic
    # model, agent, workflow, notebook or dataset the path names.
    from pycaret_server.perms import central

    central.enforce(path, request.path_params, db, user, perm)


def _enforce_installation_mfa(request: Request, perm: str | None, strength: str, user: Any) -> None:
    from pycaret_server.config import get_settings

    if perm is None or not get_settings().mfa_required:
        return
    if strength in (STRENGTH_MFA, STRENGTH_KEY_ENROLLED, STRENGTH_SSO):
        return
    if getattr(user, "is_demo", False):
        return
    raise ApiError(
        status.HTTP_403_FORBIDDEN,
        "installation_requires_mfa",
        "Two-factor authentication is required on this installation. Set it up in your "
        "account and sign in again.",
    )


def require(db: Session, user: Any, workspace_id: str, permission: str) -> None:
    """403 unless ``user`` holds ``permission`` in ``workspace_id`` (in-handler checks)."""
    if getattr(user, "is_superuser", False):
        return
    from pycaret_server.db import WorkspaceMember

    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    if member is None or permission not in member_permissions(db, member):
        raise _forbidden_permission(permission)


def has(db: Session, user: Any, workspace_id: str, permission: str) -> bool:
    try:
        require(db, user, workspace_id, permission)
    except ApiError:
        return False
    return True


def effective_permissions(db: Session, user: Any, workspace_id: str) -> frozenset[str]:
    if getattr(user, "is_superuser", False):
        return ALL
    from pycaret_server.db import WorkspaceMember

    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    return member_permissions(db, member) if member is not None else frozenset()


def request_strength(request: Request) -> str | None:
    """Session strength recorded for this request (``None`` before authentication)."""
    return getattr(request.state, "auth_strength", None)


def invalidate(db: Session) -> None:
    """Drop cached roles / policies of this request (after the route changed them)."""
    db.info.pop(_CACHE_KEY, None)
