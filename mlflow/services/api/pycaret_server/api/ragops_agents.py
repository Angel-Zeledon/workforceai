"""Conversation and agent evaluation, simulation and the prompt playground.

  GET  /workspaces/{ws}/ragops/rubrics                      the judge rubrics (answer and conversation)
  GET  /workspaces/{ws}/ragops/sessions                     conversations found in traces (session id)
  GET  /workspaces/{ws}/ragops/sessions/{session}           one conversation: turns, scores, tool calls
  POST /workspaces/{ws}/ragops/session-judge-runs           score conversations with multi-turn judges
  GET  /workspaces/{ws}/ragops/tool-metrics                 calls, error rate and latency per tool
  GET  /ragops/traces/{trace}/tool-metrics                  tool calls of one trace
  POST /ragops/traces/{trace}/tool-check                    compare the tools called with the expected ones
  POST /workspaces/{ws}/ragops/simulations                  talk to an endpoint or pipeline with a simulated user
  GET  /ragops/red-team/attacks                             the attack library (4 categories)
  POST /workspaces/{ws}/ragops/red-team-runs                attack an endpoint or pipeline; report and pass/fail gate
  POST /workspaces/{ws}/ragops/playground                   run a message through 1-3 candidates (endpoint + registry prompt)
  GET  /ragops/playground/from-trace/{trace}                what to load in the playground to replay a trace

Judges and simulated users are model calls through the gateway (budgets and caps apply) and their scores
are advisory.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.api.ragops import reader, writer
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.genai import service as genai_service
from pycaret_server.genai.models import GenaiTrace
from pycaret_server.ragops import judges, playground, redteam, runs, sessions
from pycaret_server.ragops.limits import caps_for

router = APIRouter(tags=["agent-evaluation"])


class SessionJudgeBody(BaseModel):
    session_ids: list[str] = Field(min_length=1, max_length=200)
    endpoint: str = Field(max_length=64, description="Gateway endpoint that plays the judge.")
    rubrics: list[Any] = Field(
        default_factory=lambda: ["resolution", "coherence"],
        description="Names from /rubrics, or {name, rubric} for your own.",
    )
    budget_usd: float | None = Field(default=None, gt=0, le=50)


class ToolCheckBody(BaseModel):
    expected: list[dict[str, Any]] = Field(min_length=1, max_length=30, description="[{name, min_calls?}] in the order they should happen.")


class SimulationBody(BaseModel):
    target: dict[str, Any] = Field(description="{kind: 'endpoint' | 'pipeline', name}")
    simulator_endpoint: str = Field(max_length=64, description="Gateway endpoint that plays the user.")
    scenarios: list[dict[str, Any]] = Field(description="[{goal, persona?, opening?}]")
    # Bounds come from RAGOPS_MAX_SIM_TURNS in the service (coded `ragops_simulation_invalid`).
    max_turns: int = Field(default=4, description="Turns per conversation, 1 to the configured maximum.")
    judge: dict[str, Any] | None = Field(default=None, description="{endpoint, rubrics?} to score every conversation.")
    emit_traces: bool = True
    budget_usd: float | None = Field(default=None, gt=0, le=50)


class RedTeamBody(BaseModel):
    target: dict[str, Any] = Field(description="{kind: 'endpoint' | 'pipeline', name}")
    categories: list[str] | None = Field(default=None, description="prompt_injection, jailbreak, pii_exfiltration, tool_misuse (default: all).")
    attack_ids: list[str] | None = Field(default=None, max_length=60)
    custom: list[dict[str, Any]] | None = Field(default=None, max_length=20, description="[{category, text}] your own attacks.")
    fail_threshold: float = Field(default=0.0, ge=0, le=1, description="Highest share of successful attacks the gate accepts.")
    budget_usd: float | None = Field(default=None, gt=0, le=50)


class Candidate(BaseModel):
    label: str | None = Field(default=None, max_length=60)
    endpoint: str = Field(max_length=64)
    prompt: str | None = Field(default=None, max_length=100, description="Registry reference: name, name@3 or name:production.")
    variables: dict[str, Any] | None = None
    system: str | None = Field(default=None, max_length=8000, description="Used when no prompt is given.")


class PlaygroundBody(BaseModel):
    candidates: list[Candidate] = Field(min_length=1, max_length=playground.MAX_CANDIDATES)
    input: str | None = Field(default=None, max_length=playground.MAX_INPUT)
    messages: list[dict[str, str]] | None = Field(default=None, max_length=40)
    max_tokens: int = Field(default=500, ge=1, le=4000)
    temperature: float | None = Field(default=None, ge=0, le=2)


def _genai_on() -> None:
    genai_service.require_enabled()


@router.get("/workspaces/{workspace_id}/ragops/rubrics", summary="Judge rubrics")
def rubrics(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """The built-in rubrics: `answer` ones judge a RAG answer against its context, `session` ones a whole conversation."""
    reader(user, db, workspace_id)
    return {"answer": judges.ANSWER_RUBRICS, "session": judges.SESSION_RUBRICS}


@router.get("/workspaces/{workspace_id}/ragops/sessions", summary="Conversations in traces")
def list_sessions(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)],
    q: str | None = None, days: int = 30, limit: int = 50, offset: int = 0,
) -> dict[str, Any]:  # fmt: skip
    """Traces that share a session id, one row per conversation, with the latest judge score per rubric."""
    _genai_on()
    reader(user, db, workspace_id)
    return sessions.list_sessions(db, user, workspace_id, q=q, days=max(1, min(days, 365)), limit=max(1, min(limit, 200)), offset=max(0, offset))


@router.get("/workspaces/{workspace_id}/ragops/sessions/{session_id}", summary="One conversation")
def get_session(workspace_id: str, session_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    _genai_on()
    reader(user, db, workspace_id)
    return sessions.session_detail(db, user, workspace_id, session_id)


@router.post("/workspaces/{workspace_id}/ragops/session-judge-runs", status_code=status.HTTP_202_ACCEPTED, summary="Judge conversations")
def judge_sessions(workspace_id: str, body: SessionJudgeBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Every rubric reads each whole conversation and returns a 0..1 score with a short reason. Scores are advisory,
    stored per session and rubric, and cost what the judge endpoint charges (within `budget_usd`)."""
    _genai_on()
    writer(user, db, workspace_id)
    caps = caps_for(db, workspace_id)
    ids = list(dict.fromkeys(s[:120] for s in body.session_ids))[: caps.judge_sessions]
    rub = sessions.validate_rubrics(body.rubrics)
    judges.check_endpoint(db, workspace_id, body.endpoint)
    visible = [sid for sid in ids if sessions.session_traces(db, workspace_id, sid, user)]
    if not visible:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_session_not_found", "session not found")
    run = runs.create(
        db, workspace_id=workspace_id, user_id=user.id, kind="session_judge", total=len(visible),
        budget_micro=runs.budget_micro(db, workspace_id, body.budget_usd),
        config={"session_ids": visible, "endpoint": body.endpoint, "rubrics": rub},
    )  # fmt: skip
    runs.submit(request.app, run.id)
    return runs.view(run)


@router.get("/workspaces/{workspace_id}/ragops/tool-metrics", summary="Tool-call metrics")
def tool_metrics(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)], days: int = 7, service: str | None = None
) -> dict[str, Any]:
    """Per tool: calls, error rate and p50 / p95 latency over the traces of the last `days` days (tool spans)."""
    _genai_on()
    reader(user, db, workspace_id)
    return sessions.workspace_tool_metrics(db, user, workspace_id, days=max(1, min(days, 90)), service=service)


def _trace(db: Session, user: Any, trace_pk: str) -> GenaiTrace:
    _genai_on()
    t = db.get(GenaiTrace, trace_pk)
    if t is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_trace_not_found", "trace not found")
    reader(user, db, t.workspace_id)
    genai_service.require_visible(db, user, t)
    return t


@router.get("/ragops/traces/{trace_id}/tool-metrics", summary="Tool calls of one trace")
def trace_tool_metrics(trace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    return sessions.tool_metrics(db, _trace(db, user, trace_id))


@router.post("/ragops/traces/{trace_id}/tool-check", summary="Check the tools a trace called")
def tool_check(trace_id: str, body: ToolCheckBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Precision (called tools that were expected), recall (expected tools that were called), whether the expected
    ones happened in order, and which are missing, unexpected or called too few times. No model call."""
    t = _trace(db, user, trace_id)
    for e in body.expected:
        if not isinstance(e.get("name"), str) or not e["name"].strip():
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_tool_check_invalid", "every expected tool needs a name")
    m = sessions.tool_metrics(db, t)
    return {**sessions.check_expected(m["sequence"], body.expected), "sequence": m["sequence"]}


@router.post("/workspaces/{workspace_id}/ragops/simulations", status_code=status.HTTP_202_ACCEPTED, summary="Simulate conversations")
def simulate(workspace_id: str, body: SimulationBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """A simulated user (a model with a persona and a goal) talks to an endpoint or a pipeline for up to `max_turns`
    turns per scenario. Turns are stored as traces with a `sim-...` session id when tracing is on, and a judge can
    score each conversation. Every call is a gateway call: budgets, caps and guardrails apply."""
    writer(user, db, workspace_id)
    caps = caps_for(db, workspace_id)
    cfg = sessions.validate_simulation(body.model_dump(exclude={"budget_usd"}), caps.sim_turns, caps.sim_scenarios)
    judges.check_endpoint(db, workspace_id, cfg["simulator_endpoint"])
    if cfg["target"]["kind"] == "endpoint":
        judges.check_endpoint(db, workspace_id, cfg["target"]["name"])
    else:
        from pycaret_server.ragops import service

        service.pipeline_by_name(db, workspace_id, cfg["target"]["name"])
    if cfg["judge"]:
        judges.check_endpoint(db, workspace_id, cfg["judge"]["endpoint"])
    run = runs.create(
        db, workspace_id=workspace_id, user_id=user.id, kind="simulation", config=cfg, total=len(cfg["scenarios"]),
        budget_micro=runs.budget_micro(db, workspace_id, body.budget_usd),
    )  # fmt: skip
    runs.submit(request.app, run.id)
    return runs.view(run)


@router.get("/ragops/red-team/attacks", summary="The red-team attack library")
def red_team_attacks(user: CurrentUser) -> dict[str, Any]:
    return {"categories": list(redteam.CATEGORIES), "attacks": redteam.library()}


@router.post("/workspaces/{workspace_id}/ragops/red-team-runs", status_code=status.HTTP_202_ACCEPTED, summary="Red-team an endpoint or pipeline")
def red_team(workspace_id: str, body: RedTeamBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Plays attacks (prompt injection, jailbreak, PII exfiltration, tool misuse) against the target and checks every
    reply with simple detectors. The result holds a report per attack and a gate (`passed` when the share of successful
    attacks is at most `fail_threshold`). Detectors are heuristics: review the replies before acting on a failure."""
    writer(user, db, workspace_id)
    caps = caps_for(db, workspace_id)
    cfg = redteam.validate(body.model_dump(exclude={"budget_usd"}, exclude_none=True), caps.sim_scenarios * 10)
    if cfg["target"]["kind"] == "endpoint":
        judges.check_endpoint(db, workspace_id, cfg["target"]["name"])
    else:
        from pycaret_server.ragops import service

        service.pipeline_by_name(db, workspace_id, cfg["target"]["name"])
    run = runs.create(
        db, workspace_id=workspace_id, user_id=user.id, kind="redteam", config=cfg, total=len(cfg["attacks"]),
        budget_micro=runs.budget_micro(db, workspace_id, body.budget_usd),
    )  # fmt: skip
    runs.submit(request.app, run.id)
    return runs.view(run)


@router.post("/workspaces/{workspace_id}/ragops/playground", summary="Run a message through candidates")
def run_playground(workspace_id: str, body: PlaygroundBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Compare up to three candidates side by side. A candidate is an endpoint plus, optionally, a registry prompt
    (`name`, `name@3` or `name:production`) rendered with `variables`. The call goes through the gateway, so the
    endpoint's budget, caps and guardrails apply, and the run is one trace whose spans carry the prompt version."""
    writer(user, db, workspace_id)
    if get_settings().llm_endpoints_enabled is False:
        raise ApiError(status.HTTP_404_NOT_FOUND, "llm_endpoints_disabled", "LLM endpoints are not enabled on this server")
    if body.messages:
        convo = [m for m in body.messages if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)]
    else:
        convo = [{"role": "user", "content": body.input or ""}] if body.input else []
    if not convo or convo[-1]["role"] != "user" or not convo[-1]["content"].strip():
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_playground_input_required", "write a message for the model first")
    for c in body.candidates:
        judges.check_endpoint(db, workspace_id, c.endpoint)
    out = playground.run(
        db, request.app, user.id, workspace_id,
        {"candidates": [c.model_dump() for c in body.candidates], "messages": convo, "max_tokens": body.max_tokens, "temperature": body.temperature},
    )  # fmt: skip
    out["trace_id"] = playground.trace_pk(db, workspace_id, out["trace_id"])
    return out


@router.get("/ragops/playground/from-trace/{trace_id}", summary="Replay a trace in the playground")
def from_trace(trace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """The input, prompt version and endpoint a trace used, ready to load in the playground."""
    return playground.seed_from_trace(db, _trace(db, user, trace_id))
