"""Central enforcement of resource access, called from ``authz.prepare_request``.

A route whose path names a resource (``/dashboards/{dashboard_id}``, ``/data-sources/{data_source_id}``,
``/orchestration/runs/{run_id}``...) is mapped here to ``(kind, id)``; the caller must reach the row
(404 otherwise, the same answer as a missing id) and, for routes that change something, hold
``editor`` on it. Handlers keep their own checks; this is the gate under them, so a new route on a
mapped path is covered without touching it. A caller who is not a workspace member is left to the
handler's own 403.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server import authz
from pycaret_server.perms import kinds, service

_API = "/api/v1"
_WS = _API + r"/workspaces/\{workspace_id\}"

Resolver = Callable[[Session, str], "tuple[str, str] | None"]


def _via(model_path: str, attr: str, kind: str) -> Resolver:
    def resolve(db: Session, value: str) -> tuple[str, str] | None:
        module, _, name = model_path.partition(":")
        import importlib

        try:
            cls = getattr(importlib.import_module(module), name)
        except Exception:  # noqa: BLE001
            return None
        row = db.get(cls, value)
        target = getattr(row, attr, None) if row is not None else None
        return (kind, target) if target else None

    return resolve


@dataclass(frozen=True)
class Rule:
    rx: re.Pattern[str]
    param: str
    kind: str
    resolve: Resolver | None = None


def _r(rx: str, param: str, kind: str, resolve: Resolver | None = None) -> Rule:
    return Rule(re.compile(rx), param, kind, resolve)


RULES: tuple[Rule, ...] = (
    _r(rf"^{_API}/dashboards/\{{dashboard_id\}}", "dashboard_id", "dashboard"),
    _r(rf"^{_API}/dashboard-shares/\{{share_id\}}", "share_id", "dashboard",
       _via("pycaret_server.db:DashboardShare", "dashboard_id", "dashboard")),
    _r(rf"^{_WS}/queries/saved/\{{query_id\}}", "query_id", "query"),
    _r(rf"^{_WS}/pivots/\{{pivot_id\}}", "pivot_id", "pivot"),
    _r(rf"^{_WS}/semantic-models/\{{model_id\}}", "model_id", "semantic_model"),
    _r(rf"^{_WS}/agents/\{{agent_id\}}", "agent_id", "agent"),
    _r(rf"^{_WS}/agent-runs/\{{run_id\}}", "run_id", "agent",
       _via("pycaret_server.agent_runtime.models:AgentRtRun", "agent_id", "agent")),
    _r(rf"^{_API}/orchestration/pipelines/\{{pipeline_id\}}", "pipeline_id", "workflow"),
    _r(rf"^{_API}/orchestration/runs/\{{run_id\}}", "run_id", "workflow",
       _via("pycaret_server.pipedag.models:PipedagRun", "pipeline_id", "workflow")),
    _r(rf"^{_API}/orchestration/triggers/\{{trigger_id\}}", "trigger_id", "workflow",
       _via("pycaret_server.pipedag.models:PipedagTrigger", "pipeline_id", "workflow")),
    _r(rf"^{_API}/notebooks/\{{notebook_id\}}", "notebook_id", "notebook"),
    _r(rf"^{_API}/sessions/\{{session_id\}}", "session_id", "notebook",
       _via("pycaret_server.db:NotebookSession", "notebook_id", "notebook")),
    _r(rf"^{_API}/data-sources/\{{data_source_id\}}", "data_source_id", "data_source"),
    _r(rf"^{_API}/data-sources/\{{source_id\}}", "source_id", "data_source"),
    _r(rf"^{_WS}/datasets/\{{data_source_id\}}", "data_source_id", "data_source"),
    # INT22c: science reads a dataset's columns by id (its run body is checked in science.datasets).
    _r(rf"^{_WS}/science/datasets/\{{data_source_id\}}", "data_source_id", "data_source"),
)


def match(path: str) -> Rule | None:
    for rule in RULES:
        if rule.rx.search(path):
            return rule
    return None


def target_of(path: str, path_params: dict[str, Any], db: Session) -> tuple[str, str] | None:
    """``(kind, resource_id)`` the route names, or ``None``."""
    rule = match(path)
    if rule is None:
        return None
    value = path_params.get(rule.param)
    if not value:
        return None
    if rule.resolve is not None:
        return rule.resolve(db, str(value))
    return rule.kind, str(value)


def needed_level(perm: str) -> int:
    """Reads (and read-style POSTs) need ``viewer``; everything else ``editor``."""
    return service.VIEWER if authz.PERMISSIONS.get(perm) == "read" else service.EDITOR


def enforce(path: str, path_params: dict[str, Any], db: Session, user: Any, perm: str) -> None:
    """Raise 404 / 403 when the route's resource is out of the caller's reach."""
    hit = target_of(path, path_params, db)
    if hit is None:
        return
    kind, rid = hit
    spec = kinds.get(kind)
    row = service.load(db, kind, rid)
    if spec is None or row is None:
        return  # missing: the handler answers its own 404
    if service._member(db, user.id, service.workspace_of(row)) is None:  # noqa: SLF001
        return  # not a member: the handler answers its own 403
    need = needed_level(perm)
    # Kinds that were always owner-only (queries, pivots) keep their handler's rule
    # for the workspace default; grants and restrictions are enforced here either way.
    if need == service.EDITOR and not spec.workspace_edit:
        need = service.VIEWER
    service.require_level(db, user, kind, row, need)
