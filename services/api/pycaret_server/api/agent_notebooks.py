"""The notebook half of the compute-agent protocol (``/api/v1/agent/notebooks/*``). Agent tokens only.

  POST /agent/notebooks/commands/claim            long poll: start / stop / refresh a server, run a notebook
  POST /agent/notebooks/commands/{id}/finish      the outcome (``ok`` or an ``error``)
  GET  /agent/notebooks/commands/{id}/input       the notebook of a ``run_notebook`` command, parameters injected
  PUT  /agent/notebooks/commands/{id}/output      the executed notebook (raw ``.ipynb`` JSON body)
  POST /agent/notebooks/servers/{id}/status       activity of a running server (idle shutdown)
  WS   /agent/notebooks/servers/{id}/tunnel       the outbound tunnel the API proxies browser traffic through
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, WebSocket, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.agents.auth import TOKEN_PREFIX, AgentPrincipal, CurrentAgent, hash_token
from pycaret_server.config import get_settings
from pycaret_server.db import ComputeAgent, NotebookCommand, NotebookRun, NotebookServer, get_db
from pycaret_server.db import session as _session_mod
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import jobs, servers
from pycaret_server.notebooks import content as nbc
from pycaret_server.notebooks.tunnel import TunnelConnection, broker
from pycaret_server.storage import get_object_store

router = APIRouter(prefix="/agent/notebooks", tags=["compute-agent"])
DbDep = Annotated[Session, Depends(get_db)]
API = "/api/v1/agent/notebooks"


class FinishBody(BaseModel):
    ok: bool
    error: str | None = Field(default=None, max_length=2000)
    result: dict[str, Any] | None = None
    error_cells: int = Field(default=0, ge=0, le=100_000)
    duration_ms: float | None = Field(default=None, ge=0)


class StatusBody(BaseModel):
    state: str = Field(default="running", max_length=16)
    busy_kernels: int = Field(default=0, ge=0, le=1000)
    last_activity: str | None = Field(default=None, max_length=40)
    error: str | None = Field(default=None, max_length=500)


def _own_command(db: Session, agent: AgentPrincipal, command_id: str) -> NotebookCommand:
    cmd = db.get(NotebookCommand, command_id)
    if cmd is None or cmd.agent_id != agent.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_notebook_command_not_found", "command not found")
    return cmd


def _own_server(db: Session, agent_id: str, server_id: str) -> NotebookServer:
    srv = db.get(NotebookServer, server_id)
    if srv is None or srv.agent_id != agent_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_server_not_found", "notebook server not found")
    return srv


def _describe(db: Session, cmd: NotebookCommand) -> dict[str, Any]:
    out: dict[str, Any] = {"id": cmd.id, "kind": cmd.kind, "server_id": cmd.server_id, "run_id": cmd.run_id,
                           "payload": servers.command_payload(cmd)}
    if cmd.kind == "run_notebook":
        out["input_url"] = f"{API}/commands/{cmd.id}/input"
        out["output_url"] = f"{API}/commands/{cmd.id}/output"
    if cmd.kind == "start_server":
        out["tunnel_path"] = f"{API}/servers/{cmd.server_id}/tunnel"
    return out


@router.post("/commands/claim", summary="Claim the next notebook command")
async def claim(agent: CurrentAgent) -> dict:
    """Long poll (up to ``agent_long_poll_seconds``); ``{"command": null}`` when there is nothing to do."""
    deadline = time.monotonic() + get_settings().agent_long_poll_seconds

    def once() -> dict | None:
        with _session_mod.session_factory() as db:
            cmd = servers.claim_command(db, agent.id)
            if cmd is None:
                return None
            if cmd.kind == "run_notebook" and cmd.run_id:
                run = db.get(NotebookRun, cmd.run_id)
                if run is not None:
                    jobs.mark_running(db, run)
            return _describe(db, cmd)

    while True:
        found = await run_in_threadpool(once)
        if found is not None:
            return {"command": found}
        if time.monotonic() >= deadline:
            return {"command": None}
        await asyncio.sleep(1.0)


@router.post("/commands/{command_id}/finish", summary="Finish a notebook command")
def finish(command_id: str, body: FinishBody, agent: CurrentAgent, db: DbDep) -> dict:
    cmd = _own_command(db, agent, command_id)
    if cmd.status in ("done", "failed"):
        return {"ok": True, "already": True}
    if cmd.kind == "run_notebook" and cmd.run_id:
        run = db.get(NotebookRun, cmd.run_id)
        if run is not None:
            jobs.finish_run(
                db, run, ok=body.ok, error=body.error, error_cells=body.error_cells, duration_ms=body.duration_ms
            )
    servers.finish_command(db, cmd, ok=body.ok, result=body.result, error=body.error)
    return {"ok": True}


@router.get("/commands/{command_id}/input", summary="Notebook input of a run command")
def command_input(command_id: str, agent: CurrentAgent, db: DbDep) -> dict:
    cmd = _own_command(db, agent, command_id)
    run = db.get(NotebookRun, cmd.run_id) if cmd.kind == "run_notebook" and cmd.run_id else None
    if run is None or cmd.status != "claimed":
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_notebook_command_not_found", "command not found")
    return jobs.input_notebook(db, run)


@router.put("/commands/{command_id}/output", summary="Upload the executed notebook")
async def command_output(command_id: str, request: Request, agent: CurrentAgent) -> dict:
    cap = get_settings().notebook_job_max_output_bytes
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > cap:
        raise ApiError(413, "notebook_output_too_large", "the executed notebook is too large")
    blob = await request.body()
    if len(blob) > cap:
        raise ApiError(413, "notebook_output_too_large", "the executed notebook is too large")

    def store() -> dict:
        with _session_mod.session_factory() as db:
            cmd = _own_command(db, agent, command_id)
            run = db.get(NotebookRun, cmd.run_id) if cmd.run_id else None
            if run is None or cmd.kind != "run_notebook" or cmd.status != "claimed":
                raise ApiError(status.HTTP_404_NOT_FOUND, "agent_notebook_command_not_found", "command not found")
            try:
                nbc.validate(json.loads(blob.decode("utf-8")))
            except (ValueError, UnicodeDecodeError, nbc.NotebookContentError) as exc:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, "notebook_output_invalid",
                    "the executed notebook is not a valid .ipynb",
                ) from exc
            uri = get_object_store().put_bytes(f"notebooks/{run.notebook_id}/runs/{run.id}.ipynb", blob)
            run.output_uri = uri
            run.output_sha256 = hashlib.sha256(blob).hexdigest()
            run.output_bytes = len(blob)
            db.commit()
            return {"sha256": run.output_sha256, "size_bytes": len(blob)}

    return await run_in_threadpool(store)


@router.post("/servers/{server_id}/status", summary="Report the activity of a notebook server")
def server_status(server_id: str, body: StatusBody, agent: CurrentAgent, db: DbDep) -> dict:
    srv = _own_server(db, agent.id, server_id)
    if srv.status == "running":
        if body.busy_kernels > 0:
            servers.touch(db, srv, force=False)
        elif body.last_activity:
            try:
                when = datetime.fromisoformat(body.last_activity.replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
                servers.touch(db, srv, when=min(when, datetime.now(UTC)))
            except ValueError:
                pass
        if body.state == "failed":
            servers._fail(db, srv, body.error or "the notebook server stopped unexpectedly")
            db.commit()
    return {"ok": True, "status": srv.status}


# ------------------------------------------------------------------ tunnel


def _agent_from_headers(headers: Any) -> AgentPrincipal | None:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token.startswith(TOKEN_PREFIX) or len(token) >= 200:
        return None
    with _session_mod.session_factory() as db:
        agent = db.scalar(select(ComputeAgent).where(ComputeAgent.token_hash == hash_token(token)))
        if agent is None or agent.revoked_at is not None:
            return None
        return AgentPrincipal(agent.id, agent.workspace_id, agent.name)


@router.websocket("/servers/{server_id}/tunnel")
async def tunnel(websocket: WebSocket, server_id: str) -> None:
    """One outbound WebSocket per running server; the API relays browser traffic through it."""
    agent = _agent_from_headers(websocket.headers)
    if agent is None:
        await websocket.close(code=4401)
        return
    with _session_mod.session_factory() as db:
        srv = db.get(NotebookServer, server_id)
        ok = srv is not None and srv.agent_id == agent.id and srv.status in ("starting", "running")
    if not ok:
        await websocket.close(code=4404)
        return
    await websocket.accept()

    async def send(frame: dict[str, Any]) -> None:
        await websocket.send_text(json.dumps(frame, separators=(",", ":")))

    conn = TunnelConnection(server_id, send)
    await broker.aregister(conn)
    try:
        while True:
            text = await websocket.receive_text()
            if len(text) > 64 * 1024 * 1024:
                break
            try:
                frame = json.loads(text)
            except ValueError:
                continue
            if isinstance(frame, dict) and frame.get("t") != "ping":
                conn.deliver(frame)
    except Exception:  # noqa: BLE001 - a dropped socket ends the tunnel; the agent reconnects
        pass
    finally:
        await broker.aunregister(conn)
