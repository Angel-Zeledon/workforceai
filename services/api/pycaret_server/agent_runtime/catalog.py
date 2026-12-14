"""What a workspace offers an agent builder: the resources behind each typed tool family.

Read-only listing for the tool picker (``GET /agent-catalog``): deployed models, RAG pipelines,
data sources (governed questions with their metrics and row security), analyst saved queries
(when installed), other agents (multi-agent calls) and LLM endpoints (model backend, judges).
Each list is capped; nothing here grants access: every call is authorised again when it runs.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

_log = logging.getLogger(__name__)
CAP = 200


def _safe(fn: Any) -> list[dict[str, Any]]:
    try:
        return fn()
    except Exception:  # noqa: BLE001 - one missing module must not hide the others
        _log.debug("agent catalogue section failed", exc_info=True)
        return []


def resources(db: Session, user: Any, workspace_id: str) -> dict[str, list[dict[str, Any]]]:
    from pycaret_server.agent_runtime.models import AgentRtAgent
    from pycaret_server.db import DataSource, Deployment

    def deployments() -> list[dict[str, Any]]:
        rows = db.execute(select(Deployment.endpoint_slug, Deployment.status)
                          .where(Deployment.workspace_id == workspace_id)
                          .order_by(Deployment.endpoint_slug).limit(CAP)).all()  # fmt: skip
        return [{"tool": f"deployment:{slug}", "name": slug, "status": st} for slug, st in rows]

    def rag() -> list[dict[str, Any]]:
        from pycaret_server.ragops.models import RagPipeline

        rows = db.execute(select(RagPipeline.id, RagPipeline.name, RagPipeline.status)
                          .where(RagPipeline.workspace_id == workspace_id)
                          .order_by(RagPipeline.name).limit(CAP)).all()  # fmt: skip
        return [{"tool": f"rag:{i}", "id": i, "name": n, "status": st} for i, n, st in rows]

    def data_sources() -> list[dict[str, Any]]:
        rows = db.execute(select(DataSource.id, DataSource.name)
                          .where(DataSource.workspace_id == workspace_id)
                          .order_by(DataSource.name).limit(CAP)).all()  # fmt: skip
        return [{"tool": f"ask_data:{i}", "id": i, "name": n} for i, n in rows]

    def saved_queries() -> list[dict[str, Any]]:
        from pycaret_server.agent_runtime.tools import _has_saved_queries

        if not _has_saved_queries():
            return []
        from pycaret_server import db as db_mod

        model = getattr(db_mod, "SavedQuery", None)  # analyst-sql keeps it in db.models
        if model is None:
            return []
        rows = db.execute(select(model.id, model.name).where(model.workspace_id == workspace_id)
                          .limit(CAP)).all()  # fmt: skip
        return [{"tool": f"saved_query:{i}", "id": i, "name": n} for i, n in rows]

    def agents() -> list[dict[str, Any]]:
        rows = db.execute(select(AgentRtAgent.id, AgentRtAgent.name)
                          .where(AgentRtAgent.workspace_id == workspace_id, AgentRtAgent.status == "active")
                          .order_by(AgentRtAgent.name).limit(CAP)).all()  # fmt: skip
        return [{"tool": f"agent:{n}", "id": i, "name": n} for i, n in rows]

    def endpoints() -> list[dict[str, Any]]:
        from pycaret_server.llm_endpoints.models import LlmEndpoint

        rows = db.execute(select(LlmEndpoint.name).where(LlmEndpoint.workspace_id == workspace_id,
                                                         LlmEndpoint.enabled.is_(True))
                          .order_by(LlmEndpoint.name).limit(CAP)).all()  # fmt: skip
        return [{"name": n} for (n,) in rows]

    return {
        "deployments": _safe(deployments),
        "rag_pipelines": _safe(rag),
        "data_sources": _safe(data_sources),
        "saved_queries": _safe(saved_queries),
        "agents": _safe(agents),
        "llm_endpoints": _safe(endpoints),
    }
