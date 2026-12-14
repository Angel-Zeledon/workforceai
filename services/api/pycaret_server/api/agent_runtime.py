"""AI agents: versioned specs, governed tools, runs with human approval of risky steps.

  GET   /workspaces/{ws}/agent-catalog                        tools an agent may be given
  GET   /workspaces/{ws}/agents                               agents of the workspace
  POST  /workspaces/{ws}/agents                               new agent (version 1)
  GET   /workspaces/{ws}/agents/{agent}                       one agent with its latest spec
  PATCH /workspaces/{ws}/agents/{agent}                       description / archive
  GET   /workspaces/{ws}/agents/{agent}/versions              every version (immutable)
  POST  /workspaces/{ws}/agents/{agent}/versions              new version
  POST  /workspaces/{ws}/agents/{agent}/runs                  start a run
  GET   /workspaces/{ws}/agent-runs                           runs, newest first
  GET   /workspaces/{ws}/agent-runs/{run}                     one run
  GET   /workspaces/{ws}/agent-runs/{run}/steps?after_seq=    its steps (poll with after_seq)
  GET   /workspaces/{ws}/agent-runs/{run}/trace               its spans (OTLP-like)
  POST  /workspaces/{ws}/agent-runs/{run}/cancel              stop it
  GET   /workspaces/{ws}/agent-approvals                      the approval inbox
  POST  /workspaces/{ws}/agent-approvals/{approval}/decision  approve or reject one call

The model proposes, code judges, a human approves, our handlers execute. Roles: see
``pycaret_server.agent_runtime.permissions.ROUTE_ROLES``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.agent_runtime import approvals, dispatch, limits, tools
from pycaret_server.agent_runtime import spec as spec_mod
from pycaret_server.agent_runtime.errors import AgentError
from pycaret_server.agent_runtime.models import (
    AgentRtAgent,
    AgentRtApproval,
    AgentRtRun,
    AgentRtStep,
    AgentRtVersion,
)
from pycaret_server.agent_runtime.tracing import run_spans
from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["agent-runtime"])
Db = Annotated[Session, Depends(get_db)]
P = "/workspaces/{workspace_id}"


# ------------------------------------------------------------------ access


def reader(user: Any, db: Session, workspace_id: str) -> None:
    from pycaret_server.api.workspaces import _require_access

    _require_access(user, db, workspace_id)


def writer(user: Any, db: Session, workspace_id: str) -> None:
    from pycaret_server.api.project_access import require_workspace_writer

    require_workspace_writer(user, db, workspace_id)
    if demo.is_demo(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "agent_demo_blocked",
            "Demo accounts cannot create or run agents.",
        )


def _spec_error(exc: AgentError) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.code, exc.message, **exc.params)


def _agent(db: Session, workspace_id: str, agent_id: str) -> AgentRtAgent:
    a = db.get(AgentRtAgent, agent_id)
    if a is None or a.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_not_found", "agent not found")
    return a


def _run(db: Session, workspace_id: str, run_id: str) -> AgentRtRun:
    r = db.get(AgentRtRun, run_id)
    if r is None or r.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_run_not_found", "agent run not found")
    return r


# ------------------------------------------------------------------ schemas


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$")
    description: str | None = Field(default=None, max_length=2000)
    spec: dict[str, Any]
    note: str | None = Field(default=None, max_length=500)


class AgentPatch(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    status: Literal["active", "archived"] | None = None
    #: agents-ship: spend cap per UTC month (USD); 0 or a negative value removes it.
    monthly_budget_usd: float | None = Field(default=None, le=1_000_000)


class VersionCreate(BaseModel):
    spec: dict[str, Any]
    note: str | None = Field(default=None, max_length=500)


class RunCreate(BaseModel):
    input: Any = None
    #: A pinned version; the latest when omitted.
    version: int | None = Field(default=None, ge=1)
    #: agents-ship: a conversation thread key (the run sees and extends its messages).
    thread: str | None = Field(default=None, min_length=1, max_length=100)


class Decision(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=500)


class VersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    version: int
    spec: dict[str, Any]
    spec_hash: str
    note: str | None
    created_by: str | None
    created_at: datetime


class AgentRead(BaseModel):
    id: str
    workspace_id: str
    name: str
    description: str | None
    status: str
    latest_version: int
    created_by: str | None
    created_at: datetime
    updated_at: datetime
    spec: dict[str, Any] | None = None
    runs_total: int = 0
    # agents-ship: monthly budget and this month's spend (USD).
    monthly_budget_usd: float | None = None
    month_spent_usd: float = 0.0


class RunRead(BaseModel):
    id: str
    workspace_id: str
    agent_id: str
    agent_name: str | None = None
    version: int
    status: str
    input: Any
    output: Any
    error_code: str | None
    error_params: dict[str, Any] | None
    initiated_by: str | None
    trigger: dict[str, Any] | None
    thread_id: str | None = None
    publication_id: str | None = None
    eval_run_id: str | None = None
    parent_run_id: str | None = None
    trace_id: str
    steps: int
    tool_calls: int
    write_calls: int
    tokens_in: int
    tokens_out: int
    cost_micro: int
    cancel_requested: bool
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class StepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    seq: int
    kind: str
    status: str
    tool: str | None
    risk: str | None
    input: Any
    output: Any
    error_code: str | None
    span_id: str
    started_at: datetime
    ended_at: datetime | None
    latency_ms: float | None
    tokens_in: int
    tokens_out: int


class ApprovalRead(BaseModel):
    id: str
    run_id: str
    agent_id: str | None = None
    agent_name: str | None = None
    tool: str
    risk: str
    arguments: Any
    summary: str | None
    state: str
    requested_by: str | None
    decided_by: str | None
    decided_at: datetime | None
    decision_reason: str | None
    created_at: datetime
    #: Whether the caller may decide on it (approver, and not their own run).
    can_decide: bool = False


def _agent_out(db: Session, a: AgentRtAgent, *, with_spec: bool = False) -> dict[str, Any]:
    out = {c: getattr(a, c) for c in AgentRead.model_fields if hasattr(a, c) and c != "spec"}
    from pycaret_server.agent_runtime.ship import month_spent

    out["monthly_budget_usd"] = (
        round(a.monthly_budget_micro / 1e6, 6) if a.monthly_budget_micro is not None else None
    )
    out["month_spent_usd"] = round(month_spent(db, a.id) / 1e6, 6)
    out["runs_total"] = (
        db.scalar(select(func.count()).select_from(AgentRtRun).where(AgentRtRun.agent_id == a.id))
        or 0
    )
    if with_spec:
        v = db.scalar(
            select(AgentRtVersion).where(
                AgentRtVersion.agent_id == a.id, AgentRtVersion.version == a.latest_version
            )
        )
        out["spec"] = v.spec if v is not None else None
    return out


def _run_out(db: Session, r: AgentRtRun, names: dict[str, str] | None = None) -> dict[str, Any]:
    out = {c: getattr(r, c) for c in RunRead.model_fields if hasattr(r, c)}
    if names is not None:
        out["agent_name"] = names.get(r.agent_id)
    else:
        a = db.get(AgentRtAgent, r.agent_id)
        out["agent_name"] = a.name if a is not None else None
    return out


def _new_version(db: Session, a: AgentRtAgent, raw: dict[str, Any], note: str | None,
                 user: Any) -> AgentRtVersion:  # fmt: skip
    try:
        spec = spec_mod.normalize(raw, tools.risks())
    except AgentError as exc:
        raise _spec_error(exc) from None
    if (spec.get("model") or {}).get("backend") == "endpoint":
        from pycaret_server.ragops.judges import check_endpoint

        check_endpoint(db, a.workspace_id, spec["model"]["alias"])
    a.latest_version += 1
    v = AgentRtVersion(
        agent_id=a.id,
        version=a.latest_version,
        spec=spec,
        spec_hash=spec_mod.spec_hash(spec),
        note=note,
        created_by=user.id,
        created_at=datetime.now(UTC),
    )
    db.add(v)
    return v


# ------------------------------------------------------------------ catalogue + agents


@router.get(f"{P}/agent-catalog", summary="Tools an agent may use")
def agent_catalog(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Built-in tools with their JSON schemas and risk class. Every deployed model is also a
    tool, ``deployment:<endpoint>``, described by ``GET /deployments/{slug}/tool-manifest``."""
    reader(user, db, workspace_id)
    from pycaret_server.agent_runtime.catalog import resources

    return {
        "tools": tools.catalogue(),
        # agents-ship: typed tool families and what this workspace has for each.
        "families": spec_mod.FAMILIES,
        "resources": resources(db, user, workspace_id),
        "deployment_tool_prefix": "deployment:",
        "defaults": {
            "limits": spec_mod.DEFAULT_LIMITS,
            "approval": {"write": "approve", "destructive": "approve"},
        },
    }


@router.get(f"{P}/agents", response_model=list[AgentRead], summary="List agents")
def list_agents(
    workspace_id: str, user: CurrentUser, db: Db, include_archived: bool = False
) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    q = select(AgentRtAgent).where(AgentRtAgent.workspace_id == workspace_id)
    if not include_archived:
        q = q.where(AgentRtAgent.status == "active")
    from pycaret_server.perms import service as perms

    hidden = perms.hidden_ids(db, user, workspace_id, "agent")
    if hidden:
        q = q.where(AgentRtAgent.id.notin_(sorted(hidden)))
    rows = db.scalars(q.order_by(AgentRtAgent.name)).all()
    return [_agent_out(db, a) for a in rows]


@router.post(f"{P}/agents", response_model=AgentRead, status_code=status.HTTP_201_CREATED,
             summary="Create an agent")  # fmt: skip
def create_agent(workspace_id: str, body: AgentCreate, user: CurrentUser, db: Db) -> dict[str, Any]:
    writer(user, db, workspace_id)
    limits.check_new_agent(db, workspace_id)
    name = body.name.strip()
    if db.scalar(select(AgentRtAgent.id).where(AgentRtAgent.workspace_id == workspace_id,
                                               AgentRtAgent.name == name)):  # fmt: skip
        raise ApiError(status.HTTP_409_CONFLICT, "agent_name_taken",
                       f"An agent named {name} already exists.", name=name)  # fmt: skip
    a = AgentRtAgent(workspace_id=workspace_id, name=name, description=body.description,
                     status="active", latest_version=0, created_by=user.id)  # fmt: skip
    db.add(a)
    db.flush()
    _new_version(db, a, body.spec, body.note, user)
    db.commit()
    return _agent_out(db, a, with_spec=True)


@router.get(f"{P}/agents/{{agent_id}}", response_model=AgentRead, summary="Get an agent")
def get_agent(workspace_id: str, agent_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    reader(user, db, workspace_id)
    return _agent_out(db, _agent(db, workspace_id, agent_id), with_spec=True)


@router.patch(
    f"{P}/agents/{{agent_id}}", response_model=AgentRead, summary="Update or archive an agent"
)
def patch_agent(
    workspace_id: str, agent_id: str, body: AgentPatch, user: CurrentUser, db: Db
) -> dict[str, Any]:
    writer(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    if body.description is not None:
        a.description = body.description
    if body.status is not None:
        a.status = body.status
    if body.monthly_budget_usd is not None:
        a.monthly_budget_micro = (
            int(round(body.monthly_budget_usd * 1_000_000)) if body.monthly_budget_usd > 0 else None
        )
    db.commit()
    return _agent_out(db, a, with_spec=True)


@router.get(f"{P}/agents/{{agent_id}}/versions", response_model=list[VersionRead],
            summary="Versions of an agent")  # fmt: skip
def list_versions(workspace_id: str, agent_id: str, user: CurrentUser, db: Db) -> list[Any]:
    reader(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    return list(db.scalars(select(AgentRtVersion).where(AgentRtVersion.agent_id == a.id)
                           .order_by(AgentRtVersion.version.desc())))  # fmt: skip


@router.post(f"{P}/agents/{{agent_id}}/versions", response_model=VersionRead,
             status_code=status.HTTP_201_CREATED, summary="Save a new version")  # fmt: skip
def create_version(
    workspace_id: str, agent_id: str, body: VersionCreate, user: CurrentUser, db: Db
) -> Any:
    writer(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    v = _new_version(db, a, body.spec, body.note, user)
    db.commit()
    return v


@router.post(f"{P}/agents/{{agent_id}}/runs", response_model=RunRead,
             status_code=status.HTTP_202_ACCEPTED, summary="Start an agent run")  # fmt: skip
def start_run(
    workspace_id: str, agent_id: str, body: RunCreate, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """Queue a run of the latest (or the given) version. Poll the run and its steps."""
    writer(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    if a.status != "active":
        raise ApiError(status.HTTP_409_CONFLICT, "agent_archived", "This agent is archived.")
    number = body.version or a.latest_version
    v = db.scalar(select(AgentRtVersion).where(AgentRtVersion.agent_id == a.id,
                                               AgentRtVersion.version == number))  # fmt: skip
    if v is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_version_not_found",
                       f"Version {number} of this agent does not exist.", version=number)  # fmt: skip
    limits.check_new_run(db, workspace_id)
    from pycaret_server.agent_runtime import memory, ship

    ship.check_budget(db, a)
    thread_id = None
    if body.thread:
        thread = memory.thread_for(db, a, f"manual:{body.thread}", user.id)
        memory.append(db, thread, "user", body.input if body.input is not None else "", None)
        thread_id = thread.id
    run = dispatch.start_run(db, a, v, user, body.input, trigger={"kind": "manual"},
                             thread_id=thread_id)  # fmt: skip
    db.refresh(run)
    return _run_out(db, run)


# ------------------------------------------------------------------ runs


@router.get(f"{P}/agent-runs", response_model=list[RunRead], summary="List agent runs")
def list_runs(
    workspace_id: str,
    user: CurrentUser,
    db: Db,
    agent_id: str | None = None,
    run_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    q = select(AgentRtRun).where(AgentRtRun.workspace_id == workspace_id)
    if agent_id:
        q = q.where(AgentRtRun.agent_id == agent_id)
    if run_status:
        q = q.where(AgentRtRun.status == run_status)
    from pycaret_server.perms import service as perms

    hidden = perms.hidden_ids(db, user, workspace_id, "agent")
    if hidden:
        q = q.where(AgentRtRun.agent_id.notin_(sorted(hidden)))
    rows = db.scalars(q.order_by(AgentRtRun.created_at.desc(), AgentRtRun.id).limit(limit)).all()
    names = dict(db.execute(select(AgentRtAgent.id, AgentRtAgent.name)
                            .where(AgentRtAgent.workspace_id == workspace_id)).all())  # fmt: skip
    return [_run_out(db, r, names) for r in rows]


@router.get(f"{P}/agent-runs/{{run_id}}", response_model=RunRead, summary="Get an agent run")
def get_run(workspace_id: str, run_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    reader(user, db, workspace_id)
    return _run_out(db, _run(db, workspace_id, run_id))


@router.get(f"{P}/agent-runs/{{run_id}}/steps", response_model=list[StepRead],
            summary="Steps of an agent run")  # fmt: skip
def run_steps(
    workspace_id: str,
    run_id: str,
    user: CurrentUser,
    db: Db,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[Any]:
    """Steps with ``seq > after_seq`` in order: poll with the last ``seq`` you saw."""
    reader(user, db, workspace_id)
    r = _run(db, workspace_id, run_id)
    return list(db.scalars(select(AgentRtStep).where(AgentRtStep.run_id == r.id,
                                                     AgentRtStep.seq > after_seq)
                           .order_by(AgentRtStep.seq).limit(limit)))  # fmt: skip


@router.get(f"{P}/agent-runs/{{run_id}}/trace", summary="Trace of an agent run")
def run_trace(workspace_id: str, run_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """The run as spans: an ``agent`` root, ``llm`` decisions and ``tool`` calls."""
    reader(user, db, workspace_id)
    r = _run(db, workspace_id, run_id)
    return {"trace_id": r.trace_id, "spans": run_spans(db, r)}


@router.post(
    f"{P}/agent-runs/{{run_id}}/cancel", response_model=RunRead, summary="Cancel an agent run"
)
def cancel_run(workspace_id: str, run_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """A queued or waiting run stops now; a running one stops before its next step."""
    from pycaret_server.agent_runtime.executor import _finish

    writer(user, db, workspace_id)
    r = _run(db, workspace_id, run_id)
    if r.status in ("succeeded", "failed", "cancelled"):
        raise ApiError(status.HTTP_409_CONFLICT, "agent_run_finished",
                       "This run has already finished.")  # fmt: skip
    r.cancel_requested = True
    if r.status in ("queued", "waiting_approval"):
        _finish(db, r, "cancelled", code="agent_cancelled")
    else:
        db.commit()
    db.refresh(r)
    return _run_out(db, r)


# ------------------------------------------------------------------ approvals


def _approval_out(db: Session, user: Any, ap: AgentRtApproval,
                  runs: dict[str, AgentRtRun], names: dict[str, str]) -> dict[str, Any]:  # fmt: skip
    out = {c: getattr(ap, c) for c in ApprovalRead.model_fields if hasattr(ap, c)}
    run = runs.get(ap.run_id) or db.get(AgentRtRun, ap.run_id)
    if run is not None:
        out["agent_id"] = run.agent_id
        out["agent_name"] = names.get(run.agent_id)
        out["can_decide"] = ap.state == "pending" and approvals.can_decide(db, user, run)
    return out


@router.get(
    f"{P}/agent-approvals", response_model=list[ApprovalRead], summary="Agent approval inbox"
)
def list_approvals(
    workspace_id: str,
    user: CurrentUser,
    db: Db,
    state: Literal["pending", "approved", "rejected", "cancelled"] | None = "pending",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    q = select(AgentRtApproval).where(AgentRtApproval.workspace_id == workspace_id)
    if state:
        q = q.where(AgentRtApproval.state == state)
    rows = db.scalars(q.order_by(AgentRtApproval.created_at.desc()).limit(limit)).all()
    runs = {
        r.id: r
        for r in db.scalars(select(AgentRtRun).where(AgentRtRun.id.in_({a.run_id for a in rows})))
    }
    names = dict(db.execute(select(AgentRtAgent.id, AgentRtAgent.name)
                            .where(AgentRtAgent.workspace_id == workspace_id)).all())  # fmt: skip
    return [_approval_out(db, user, a, runs, names) for a in rows]


@router.post(f"{P}/agent-approvals/{{approval_id}}/decision", response_model=ApprovalRead,
             summary="Approve or reject an agent action")  # fmt: skip
def decide_approval(
    workspace_id: str, approval_id: str, body: Decision, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """Approvers only (admins and designated approvers), never on a run you started unless
    nobody else could. Repeating the same decision changes nothing."""
    writer(user, db, workspace_id)
    ap = db.get(AgentRtApproval, approval_id)
    if ap is None or ap.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_approval_not_found", "approval not found")
    ap, changed = approvals.decide(db, user, ap, approve=body.approve, reason=body.reason)
    if changed:
        run = db.get(AgentRtRun, ap.run_id)
        if run is not None and run.status == "queued":
            dispatch.enqueue(db, run)
    names = dict(db.execute(select(AgentRtAgent.id, AgentRtAgent.name)
                            .where(AgentRtAgent.workspace_id == workspace_id)).all())  # fmt: skip
    return _approval_out(db, user, ap, {}, names)
