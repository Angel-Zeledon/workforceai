"""The kinds of resource that carry an access list, and where their rows live."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ShareKind:
    kind: str
    #: ``"module:Class"`` of the SQLAlchemy model.
    model: str
    #: Column of the creator (the owner until ownership is transferred).
    owner_attr: str | None
    #: Workspace permission that lets a member change this kind at all.
    write_perm: str
    #: ``True``: with no restriction every member who may write the kind may edit any row
    #: (dashboards, datasets...). ``False``: only the owner, grantees and admins edit (saved
    #: queries and pivots were always owner-only).
    workspace_edit: bool = True
    project_attr: str | None = None
    archived_attr: str | None = None
    name_attr: str = "name"

    def cls(self) -> Any | None:
        module, _, name = self.model.partition(":")
        try:
            return getattr(importlib.import_module(module), name, None)
        except Exception:  # noqa: BLE001  an optional package missing from this build
            return None


KINDS: dict[str, ShareKind] = {
    k.kind: k
    for k in (
        ShareKind("dashboard", "pycaret_server.db:Dashboard", "created_by", "analysis.write",
                  archived_attr="archived_at"),
        ShareKind("query", "pycaret_server.db:SavedQuery", "owner_id", "analysis.write", workspace_edit=False),
        ShareKind("pivot", "pycaret_server.pivot.models:SavedPivot", "owner_id", "analysis.write", workspace_edit=False),
        ShareKind("semantic_model", "pycaret_server.db:SemanticModel", "created_by", "analysis.write",
                  archived_attr="archived_at"),
        ShareKind("agent", "pycaret_server.agent_runtime.models:AgentRtAgent", "created_by", "experiment.write"),
        ShareKind("workflow", "pycaret_server.pipedag.models:PipedagPipeline", "created_by", "experiment.write"),
        ShareKind("notebook", "pycaret_server.db:Notebook", "created_by", "experiment.write",
                  project_attr="project_id"),
        ShareKind("data_source", "pycaret_server.db:DataSource", "created_by", "data.write"),
    )
}


def get(kind: str) -> ShareKind | None:
    return KINDS.get(kind)
