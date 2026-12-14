"""Real server-side notebooks: start / stop a per-user Jupyter server and open it through the API proxy.

  GET    /workspaces/{ws}/notebook-servers/sizes     CPU / RAM / GPU sizes, with what is allowed here
  GET    /workspaces/{ws}/notebook-servers/usage     servers, hours and job runs against the limits
  GET    /workspaces/{ws}/notebook-servers           yours (``?all=true``: every server, admins)
  POST   /workspaces/{ws}/notebook-servers           start (runs on a compute agent, never on the API host)
  GET    /notebook-servers/{id}                      state
  DELETE /notebook-servers/{id}                      stop
  GET    /notebook-servers/{id}/connect              VS Code (browser) and SSH details for an IDE
  POST   /notebook-servers/{id}/ssh-ticket           one-minute ticket for the SSH relay
  WS     /notebook-servers/{id}/ssh                  raw SSH bytes through the agent tunnel (ticket in the query)
  POST   /notebook-servers/{id}/open                 a one-minute ticket URL for the notebook origin
  GET    /notebook-servers/{id}/enter                trade the ticket for the proxy cookie, go to the lab
  *      /notebook-servers/{id}/proxy/{path}         the proxied server (HTTP and WebSocket)
  POST   /workspaces/{ws}/notebook-lite-key          short-lived read key for browser (JupyterLite) notebooks

Only the owner opens a server. The browser never receives the Jupyter token or the kernel's API key.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import NotebookServer, get_db
from pycaret_server.db import session as _session_mod
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import proxy, servers, tickets
from pycaret_server.notebooks import runtime as rt
from pycaret_server.notebooks.tunnel import TunnelError, clean_response_headers

router = APIRouter(tags=["notebook-servers"])
DbDep = Annotated[Session, Depends(get_db)]

#: Roles that may not start servers (read-only members).
_NO_SERVER_ROLES = frozenset({"viewer"})


class ServerStart(BaseModel):
    size: str = Field(default="small", max_length=24)
    flavor: str = Field(default="jupyterlab", max_length=16, description="jupyterlab | code-server")
    agent_id: str | None = Field(default=None, max_length=36, description="Compute agent; default: least loaded")
    pool_id: str | None = Field(
        default=None, max_length=36,
        description="Compute pool (runtime ``kubernetes``); default: the cheapest fitting notebooks pool",
    )
    idle_timeout_seconds: int | None = Field(default=None, ge=60, le=7 * 86_400)
    access: str = Field(default="full", max_length=12, description="full | read_only (the kernel's API key)")
    name: str | None = Field(default=None, max_length=128)
    env: dict[str, str] | None = Field(default=None, description="Extra USER_* environment variables")
    ssh_public_keys: list[str] | None = Field(
        default=None, max_length=5,
        description="OpenSSH public keys allowed to log in (turns SSH on; VS Code Remote-SSH, `mymlflow ssh`)",
    )


def _member(user: Any, db: Session, workspace_id: str):  # noqa: ANN202
    m = _require_access(user, db, workspace_id)
    return m


def _refuse_kernel_key(request: Request, db: Session) -> None:
    """A key minted for a notebook server / job / browser notebook cannot start or open servers
    (otherwise code running in a notebook could spawn more of them or reach other users' servers)."""
    from pycaret_server.db import ApiKey

    key_id = getattr(request.state, "audit_api_key_id", None)
    if not key_id:
        return
    key = db.get(ApiKey, key_id)
    if key is not None and key.name.startswith("notebook-"):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "notebook_kernel_key_not_allowed",
            "a notebook's own key cannot start or open notebook servers",
        )


def _can_use(user: Any, db: Session, workspace_id: str) -> None:
    m = _member(user, db, workspace_id)
    if m is not None and m.role in _NO_SERVER_ROLES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "notebook_role_not_allowed",
            "your role in this workspace cannot run notebook servers",
        )


def _server(db: Session, server_id: str) -> NotebookServer:
    srv = db.get(NotebookServer, server_id)
    if srv is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_server_not_found", "notebook server not found")
    return srv


def _owned(db: Session, user: Any, server_id: str, *, admin_ok: bool = False) -> NotebookServer:
    """The server when ``user`` owns it (or is a workspace admin, where ``admin_ok``); else 404."""
    srv = _server(db, server_id)
    if srv.user_id == user.id:
        return srv
    if admin_ok:
        m = _member(user, db, srv.workspace_id)
        if user.is_superuser or (m is not None and m.role in ADMIN_ROLES):
            return srv
    raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_server_not_found", "notebook server not found")


# ------------------------------------------------------------------ catalogue and usage


@router.get("/workspaces/{workspace_id}/notebook-servers/sizes", summary="Notebook server sizes")
def list_sizes(workspace_id: str, user: CurrentUser, db: DbDep, agent_id: str | None = None) -> dict:
    """Sizes with ``available`` and a ``reason`` code (plan_cpu, plan_memory, plan_gpu, agent_cpu, ...)."""
    servers.require_enabled()
    _member(user, db, workspace_id)
    return {
        "sizes": servers.describe_sizes(db, workspace_id, agent_id),
        "flavors": list(servers.FLAVORS),
        "idle": {
            "default": get_settings().notebook_server_idle_default_seconds,
            "min": get_settings().notebook_server_idle_min_seconds,
            "max": get_settings().notebook_server_idle_max_seconds,
        },
    }


@router.get("/workspaces/{workspace_id}/notebook-servers/usage", summary="Notebook server usage and limits")
def usage(workspace_id: str, user: CurrentUser, db: DbDep) -> dict:
    servers.require_enabled()
    _member(user, db, workspace_id)
    return servers.usage_summary(db, workspace_id)


# ------------------------------------------------------------------ lifecycle


@router.get("/workspaces/{workspace_id}/notebook-servers", summary="List notebook servers")
def list_servers(workspace_id: str, user: CurrentUser, db: DbDep, all: bool = False) -> list[dict]:
    servers.require_enabled()
    m = _member(user, db, workspace_id)
    q = select(NotebookServer).where(NotebookServer.workspace_id == workspace_id)
    is_admin = user.is_superuser or (m is not None and m.role in ADMIN_ROLES)
    if not (all and is_admin):
        q = q.where(NotebookServer.user_id == user.id)
    rows = db.scalars(q.order_by(NotebookServer.created_at.desc()).limit(100)).all()
    return [servers.server_view(db, s) for s in rows]


@router.post(
    "/workspaces/{workspace_id}/notebook-servers",
    status_code=status.HTTP_201_CREATED,
    summary="Start a notebook server",
)
def start(workspace_id: str, payload: ServerStart, request: Request, user: CurrentUser, db: DbDep) -> dict:
    """Start your server on a compute agent of the workspace. 409 when you already have one."""
    servers.require_enabled()
    _refuse_kernel_key(request, db)
    _can_use(user, db, workspace_id)
    # Refused (402 ``cost_budget_blocks_new_jobs``) while a blocking cost budget is used up.
    from pycaret_server.costs.notebook_hook import check_notebook_start

    check_notebook_start(db, workspace_id, user.id)
    srv = servers.start_server(
        db,
        user=user,
        workspace_id=workspace_id,
        size=payload.size,
        flavor=payload.flavor,
        agent_id=payload.agent_id,
        pool_id=payload.pool_id,
        idle_timeout_seconds=payload.idle_timeout_seconds,
        access=payload.access,
        name=payload.name,
        env=payload.env,
        request=request,
        ssh_public_keys=payload.ssh_public_keys,
    )
    return servers.server_view(db, srv)


@router.get("/notebook-servers/{server_id}", summary="Get a notebook server")
def get_server(server_id: str, user: CurrentUser, db: DbDep) -> dict:
    servers.require_enabled()
    return servers.server_view(db, _owned(db, user, server_id, admin_ok=True))


@router.delete("/notebook-servers/{server_id}", summary="Stop a notebook server")
def stop(server_id: str, request: Request, user: CurrentUser, db: DbDep) -> dict:
    """Stop it (owner or a workspace admin). The home volume is kept for the next start."""
    servers.require_enabled()
    srv = _owned(db, user, server_id, admin_ok=True)
    servers.stop_server(db, srv, reason="user" if srv.user_id == user.id else "admin", request=request)
    db.refresh(srv)
    return servers.server_view(db, srv)


# ------------------------------------------------------------------ connect (VS Code / SSH)


@router.get("/notebook-servers/{server_id}/connect", summary="How to connect an IDE to a notebook server")
def connect(server_id: str, request: Request, user: CurrentUser, db: DbDep) -> dict:
    """VS Code in the browser (code-server) and SSH details (ready-to-paste config for VS Code Remote-SSH)."""
    servers.require_enabled()
    _refuse_kernel_key(request, db)
    return servers.connect_info(_owned(db, user, server_id))


@router.post("/notebook-servers/{server_id}/ssh-ticket", summary="Get a one-minute ticket for the SSH relay")
def ssh_ticket(server_id: str, request: Request, user: CurrentUser, db: DbDep) -> dict:
    """Used by ``mymlflow ssh-proxy``: the ticket opens the SSH WebSocket once, within a minute."""
    servers.require_enabled()
    _refuse_kernel_key(request, db)
    srv = _owned(db, user, server_id)
    if not srv.ssh_enabled:
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_ssh_not_enabled",
            "this notebook server was started without SSH keys; start it again with an SSH key",
        )
    if srv.runtime != "agent":
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_ssh_unavailable",
            "SSH is only available on servers that run on a compute agent",
        )
    if srv.status != "running":
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_server_not_running", "the notebook server is not running yet",
            status=srv.status,
        )
    ticket = tickets.make_ticket(srv.id, user.id, tickets.SSH, tickets.SSH_TTL)
    return {"ticket": ticket, "expires_in": tickets.SSH_TTL, "path": f"/api/v1/notebook-servers/{srv.id}/ssh"}


# ------------------------------------------------------------------ open / proxy


def _origin_netloc() -> str | None:
    origin = get_settings().notebook_server_origin
    return urlsplit(origin).netloc.lower() if origin else None


def _app_origin() -> str | None:
    base = get_settings().public_base_url or get_settings().public_url
    if not base:
        return None
    p = urlsplit(base)
    return f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else None


def _check_host(host: str | None) -> None:
    """With a notebook origin configured the proxy answers on that host only (cookies stay off the app origin)."""
    want = _origin_netloc()
    if want is not None and (host or "").lower() != want:
        raise ApiError(status.HTTP_403_FORBIDDEN, "notebook_proxy_forbidden", "this address cannot open notebooks")


@router.post("/notebook-servers/{server_id}/open", summary="Open a notebook server")
def open_server(server_id: str, request: Request, user: CurrentUser, db: DbDep) -> dict:
    """Returns the URL to load in a new tab / iframe. It is valid for one minute."""
    servers.require_enabled()
    _refuse_kernel_key(request, db)
    srv = _owned(db, user, server_id)
    if srv.status != "running":
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_server_not_running", "the notebook server is not running yet",
            status=srv.status,
        )
    ticket = tickets.make_ticket(srv.id, user.id, tickets.ENTER, tickets.ENTER_TTL)
    origin = get_settings().notebook_server_origin or ""
    url = f"{origin}/api/v1/notebook-servers/{srv.id}/enter?ticket={quote(ticket)}"
    audit.record_event(
        db, "notebook.server.open", request=request, user_id=user.id, workspace_id=srv.workspace_id,
        target_type="notebook_server", target_id=srv.id,
    )
    db.commit()
    return {"url": url, "expires_in": tickets.ENTER_TTL, "origin": origin or None}


@router.get("/notebook-servers/{server_id}/enter", include_in_schema=True, summary="Enter a notebook server")
def enter(server_id: str, request: Request, ticket: str, db: DbDep) -> Response:
    """Trade the one-minute ticket for the proxy cookie (scoped to this server's proxy path)."""
    servers.require_enabled()
    _check_host(request.headers.get("host"))
    uid = tickets.verify_ticket(ticket, server_id, tickets.ENTER)
    srv = db.get(NotebookServer, server_id)
    if uid is None or srv is None or srv.user_id != uid or srv.status != "running":
        raise ApiError(status.HTTP_403_FORBIDDEN, "notebook_proxy_forbidden", "this link is not valid any more")
    ttl = get_settings().notebook_proxy_ticket_ttl_seconds
    cookie = tickets.make_ticket(server_id, uid, tickets.PROXY, ttl)
    base = rt.base_url_for(server_id)
    resp = RedirectResponse(base + ("lab" if srv.flavor == "jupyterlab" else ""), status_code=303)
    resp.set_cookie(
        tickets.cookie_name(server_id), cookie, max_age=ttl, path=base, httponly=True,
        secure=request.url.scheme == "https" or get_settings().environment == "prod",
        samesite="strict",
    )
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _proxy_server(db: Session, server_id: str, cookie: str | None, host: str | None) -> NotebookServer:
    servers.require_enabled()
    _check_host(host)
    uid = tickets.verify_ticket(cookie, server_id, tickets.PROXY)
    srv = db.get(NotebookServer, server_id)
    if uid is None or srv is None or srv.user_id != uid:
        raise ApiError(status.HTTP_403_FORBIDDEN, "notebook_proxy_forbidden", "open the notebook server again")
    if srv.status != "running":
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_server_not_running", "the notebook server is not running",
            status=srv.status,
        )
    return srv


def _security_headers() -> list[tuple[str, str]]:
    app = _app_origin()
    ancestors = f"'self' {app}" if app else "'self'"
    return [
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy", f"frame-ancestors {ancestors}"),
        ("Cache-Control", "no-store"),
    ]


@router.api_route(
    "/notebook-servers/{server_id}/proxy/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    include_in_schema=False,
)
async def proxy_http(server_id: str, path: str, request: Request, db: DbDep) -> Response:
    srv = _proxy_server(db, server_id, request.cookies.get(tickets.cookie_name(server_id)), request.headers.get("host"))
    cap = get_settings().notebook_proxy_max_body_bytes
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > cap:
        raise ApiError(413, "notebook_proxy_body_too_large", "the request is too large for the notebook proxy")
    body = await request.body()
    if len(body) > cap:
        raise ApiError(413, "notebook_proxy_body_too_large", "the request is too large for the notebook proxy")
    await asyncio.to_thread(servers.touch, db, srv)
    headers = [(k, v) for k, v in request.headers.items()]
    # Jupyter must see the public host (its origin check) but never the platform's cookie.
    try:
        up = await proxy.http(
            srv, request.method, rt.base_url_for(server_id) + path, request.url.query, headers, body or None
        )
    except TunnelError as exc:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "notebook_server_not_connected",
            "the notebook server is not reachable yet; try again in a few seconds",
            headers={"Retry-After": "3"},
        ) from exc
    out = StreamingResponse(up.body, status_code=up.status)
    for k, v in clean_response_headers(list(up.headers)):
        if k.lower() in ("set-cookie",):
            out.headers.append(k, v)
        else:
            out.headers[k] = v
    for k, v in _security_headers():
        out.headers[k] = v
    return out


@router.websocket("/notebook-servers/{server_id}/proxy/{path:path}")
async def proxy_ws(websocket: WebSocket, server_id: str, path: str) -> None:
    factory = _session_mod.session_factory
    try:
        with factory() as db:
            srv = _proxy_server(db, server_id, websocket.cookies.get(tickets.cookie_name(server_id)),
                                websocket.headers.get("host"))
            want = _origin_netloc()
            origin = websocket.headers.get("origin")
            if want is not None and (not origin or urlsplit(origin).netloc.lower() != want):
                raise ApiError(status.HTTP_403_FORBIDDEN, "notebook_proxy_forbidden", "origin not allowed")
            servers.touch(db, srv)
            db.expunge(srv)
    except ApiError:
        await websocket.close(code=4403)
        return
    subprotocols = list(websocket.scope.get("subprotocols") or [])
    headers = [(k, v) for k, v in websocket.headers.items()]
    try:
        up = await proxy.open_ws(
            srv, rt.base_url_for(server_id) + path, websocket.url.query, headers, subprotocols
        )
    except TunnelError:
        await websocket.close(code=1013)
        return
    await websocket.accept(subprotocol=up.subprotocol if up.subprotocol in subprotocols else None)

    async def browser_to_server() -> None:
        try:
            while True:
                msg = await websocket.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                if msg.get("text") is not None:
                    await up.send_text(msg["text"])
                elif msg.get("bytes") is not None:
                    await up.send_bytes(msg["bytes"])
        except (WebSocketDisconnect, TunnelError):
            return

    async def server_to_browser() -> None:
        import base64

        while True:
            frame = await up.recv()
            kind = frame.get("t")
            if kind == "ws_close" or kind == "err":
                return
            if kind == "ws_msg":
                if frame.get("text") is not None:
                    await websocket.send_text(frame["text"])
                elif frame.get("data") is not None:
                    await websocket.send_bytes(base64.b64decode(frame["data"]))

    tasks = [asyncio.create_task(browser_to_server()), asyncio.create_task(server_to_browser())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await up.close()
        try:
            await websocket.close()
        except RuntimeError:
            pass


#: One SSH relay frame (bytes of the SSH stream) and the open relays per server.
SSH_MAX_FRAME_BYTES = 64 * 1024
SSH_MAX_STREAMS = 4
_ssh_open: dict[str, int] = {}


@router.websocket("/notebook-servers/{server_id}/ssh")
async def ssh_relay(websocket: WebSocket, server_id: str, ticket: str = "") -> None:
    """Raw SSH bytes (binary frames) between the client and the server's sshd, through the agent tunnel."""
    import base64

    factory = _session_mod.session_factory
    try:
        with factory() as db:
            servers.require_enabled()
            uid = tickets.verify_ticket(ticket, server_id, tickets.SSH)
            srv = db.get(NotebookServer, server_id)
            if (
                uid is None or srv is None or srv.user_id != uid or srv.status != "running"
                or not srv.ssh_enabled or srv.runtime != "agent"
            ):
                raise ApiError(status.HTTP_403_FORBIDDEN, "notebook_proxy_forbidden", "this ticket is not valid")
            servers.touch_ssh(db, srv)
            audit.record_event(
                db, "notebook.server.ssh", user_id=uid, workspace_id=srv.workspace_id,
                target_type="notebook_server", target_id=srv.id,
            )
            db.commit()
            db.expunge(srv)
    except ApiError:
        await websocket.close(code=4403)
        return
    if _ssh_open.get(server_id, 0) >= SSH_MAX_STREAMS:
        await websocket.close(code=1013)
        return
    try:
        up = await proxy.open_ws(srv, "/", "", [], [], target="ssh")
    except (TunnelError, proxy.NotConnected):
        await websocket.close(code=1013)
        return
    _ssh_open[server_id] = _ssh_open.get(server_id, 0) + 1
    servers.ssh_opened(server_id)
    await websocket.accept()
    last_touch = [0.0]

    async def client_to_sshd() -> None:
        try:
            while True:
                msg = await websocket.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                data = msg.get("bytes")
                if data is None or len(data) > SSH_MAX_FRAME_BYTES:
                    return
                await up.send_bytes(data)
        except (WebSocketDisconnect, TunnelError):
            return

    async def sshd_to_client() -> None:
        while True:
            frame = await up.recv()
            kind = frame.get("t")
            if kind in ("ws_close", "err"):
                return
            if kind == "ws_msg" and frame.get("data") is not None:
                await websocket.send_bytes(base64.b64decode(frame["data"]))
                now = asyncio.get_running_loop().time()
                if now - last_touch[0] > 60:  # an open SSH session counts as activity, up to the cap
                    last_touch[0] = now
                    with factory() as db2:
                        s2 = db2.get(NotebookServer, server_id)
                        if s2 is not None:
                            await asyncio.to_thread(servers.touch_ssh, db2, s2)

    tasks = [asyncio.create_task(client_to_sshd()), asyncio.create_task(sshd_to_client())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        _ssh_open[server_id] = max(0, _ssh_open.get(server_id, 1) - 1)
        servers.ssh_closed(server_id, _ssh_open[server_id])
        await up.close()
        try:
            await websocket.close()
        except RuntimeError:
            pass


# ------------------------------------------------------------------ JupyterLite key


@router.post(
    "/workspaces/{workspace_id}/notebook-lite-key",
    status_code=status.HTTP_201_CREATED,
    summary="Create a short-lived key for browser notebooks",
)
def lite_key(workspace_id: str, request: Request, user: CurrentUser, db: DbDep) -> dict:
    """A read + tracking key bound to this workspace, valid for a few hours, for ``mlflow_es_lite.connect``.

    Paste it into a browser (JupyterLite) notebook yourself: anything that runs in that notebook can read it,
    so it is read-only, short-lived and limited to this workspace. Interactive sessions only.
    """
    _member(user, db, workspace_id)
    ttl = get_settings().notebook_lite_key_ttl_seconds
    key, plaintext = servers.mint_key(
        db, user_id=user.id, workspace_id=workspace_id, name="notebook-lite", ttl_seconds=ttl, access="read_only"
    )
    audit.record_event(
        db, "notebook.lite_key.create", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="api_key", target_id=key.id,
    )
    db.commit()
    return {"key": plaintext, "expires_at": key.expires_at.isoformat(), "scopes": key.scopes}
