"""What the inbox and the activity feed know: categories, severities, entity kinds, links."""

from __future__ import annotations

import re

CATEGORIES = ("mention", "approval", "failure", "request", "watch", "system")
SEVERITIES = ("info", "warning", "error")
DIGESTS = ("off", "instant", "daily")
WATCH_LEVELS = ("all", "failures", "mute")

#: Per category: delivered in the app / mentioned in the email digest, until the person changes it.
DEFAULT_CHANNELS: dict[str, dict[str, bool]] = {
    "mention": {"in_app": True, "email": True},
    "approval": {"in_app": True, "email": True},
    "failure": {"in_app": True, "email": True},
    "request": {"in_app": True, "email": True},
    "watch": {"in_app": True, "email": False},
    "system": {"in_app": True, "email": False},
}

#: Hard stops that keep one noisy source from filling the tables.
MAX_SUMMARY = 300
MAX_PAYLOAD_BYTES = 8_000
DEFAULT_RETENTION_DAYS = 365
MAX_FEED_PAGE = 100
DIGEST_MIN_HOURS = 20
DIGEST_MAX_ITEMS = 50

KIND_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
VERB_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+){0,3}$")

_FAILURE_ENDS = (".failed", ".error", ".alert", ".breach", ".breached", ".exceeded", ".flag", ".rolled_back")


def infer_category(verb: str, severity: str = "info") -> str:
    """The category of an event when the caller did not say: by verb, then by severity."""
    v = verb.lower()
    if v.startswith("mention") or v.endswith(".mentioned"):
        return "mention"
    if v.startswith(("approval.requested", "validation.requested")) or v.endswith(
        (".approval_requested", ".awaiting_approval")
    ):
        return "approval"
    if v.startswith("request."):
        return "request"
    if severity == "error" or v.endswith(_FAILURE_ENDS):
        return "failure"
    return "watch"


def infer_severity(verb: str) -> str:
    v = verb.lower()
    if v.endswith((".failed", ".error", ".breached", ".rolled_back")):
        return "error"
    if v.endswith((".alert", ".breach", ".exceeded", ".flag", ".warning", ".rejected")):
        return "warning"
    return "info"


#: ``entity_kind`` -> web path (``{ws}``, ``{id}``, ``{project}`` are filled; missing parts drop the link).
WEB_PATHS: dict[str, str] = {
    "workspace": "/workspaces/{ws}",
    "project": "/workspaces/{ws}/projects/{id}",
    "experiment": "/workspaces/{ws}/projects/{project}/experiments/{id}",
    "run": "/runs/{id}",
    "deployment": "/deployments/{id}",
    "registered_model": "/workspaces/{ws}/models/{id}",
    "data_source": "/workspaces/{ws}/datasets/{id}",
    "pipeline": "/workspaces/{ws}/orchestration/{id}",
    "pipeline_run": "/workspaces/{ws}/orchestration",
    "labeling_project": "/workspaces/{ws}/labeling/{id}",
    "model_validation": "/workspaces/{ws}/models?tab=approvals",
    "model_approval": "/workspaces/{ws}/models?tab=approvals",
}

#: Words a person sees for each kind in the feed (the web app has its own translated copy).
KINDS = tuple(sorted(WEB_PATHS)) + ("schedule", "cost_budget", "comment", "dashboard", "agent", "prompt")
