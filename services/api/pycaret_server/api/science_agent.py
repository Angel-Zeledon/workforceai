"""Compute agents run sweep points of the science tools (``/agent/science/*``).

Same bearer token and workspace scoping as ``/agent/*``. Only agents that advertise
``frameworks.science_v1`` may claim. Results are numbers (metrics), never code or files.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.agents.auth import CurrentAgent
from pycaret_server.db import get_db
from pycaret_server.science import agent_tasks

router = APIRouter(prefix="/agent/science", tags=["compute-agent"])
DbDep = Annotated[Session, Depends(get_db)]


class ResultBody(BaseModel):
    metrics: dict[str, float] = Field(default_factory=dict, max_length=200)


class FailBody(BaseModel):
    code: str = Field(default="science_tool_failed", max_length=40)
    detail: str = Field(default="", max_length=400)
    detail_es: str = Field(default="", max_length=400)


@router.post("/claim")
def science_claim(agent: CurrentAgent, db: DbDep) -> Response:
    """Lease the next point of an ``agents`` sweep of this workspace: 200 with the task, or 204."""
    from fastapi.responses import JSONResponse

    task = agent_tasks.claim_next(db, agent)
    if task is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return JSONResponse(task)


@router.post("/tasks/{task_id}/heartbeat")
def science_heartbeat(task_id: str, agent: CurrentAgent, db: DbDep) -> dict[str, Any]:
    """Extend the lease. ``cancel: true`` means stop."""
    return agent_tasks.heartbeat(db, agent, task_id)


@router.post("/tasks/{task_id}/result")
def science_result(task_id: str, body: ResultBody, agent: CurrentAgent, db: DbDep) -> dict[str, Any]:
    """Post the metrics of a finished point."""
    return agent_tasks.accept_result(db, agent, task_id, dict(body.metrics))


@router.post("/tasks/{task_id}/fail")
def science_fail(task_id: str, body: FailBody, agent: CurrentAgent, db: DbDep) -> dict[str, Any]:
    """Report a failed point (the sweep shows it; it is not retried)."""
    return agent_tasks.fail(db, agent, task_id, body.code, body.detail, body.detail_es)
