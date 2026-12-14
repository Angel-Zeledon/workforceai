"""Notebook server lifecycle: start / stop, caps, key minting, idle shutdown, metering, agent commands.

Nothing here executes user code. With the ``agent`` runtime a start is a queued ``NotebookCommand`` that
the workspace's compute agent claims; with the dev ``docker`` runtime the API host launches the container
through :class:`~pycaret_server.notebooks.runtime.DockerLauncher` (refused in production with public signup).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.billing import plans
from pycaret_server.config import PlanLimits, get_settings
from pycaret_server.crypto import decrypt, encrypt
from pycaret_server.db import (
    ApiKey,
    ComputeAgent,
    NotebookCommand,
    NotebookServer,
    NotebookUsage,
)
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import runtime as rt
from pycaret_server.notebooks import sizes as sz

ACTIVE = ("pending", "starting", "running")
LIVE = ("pending", "starting", "running", "stopping")
FLAVORS = ("jupyterlab", "code-server")
ACCESS = ("full", "read_only")
MAX_SSH_KEYS = 5
_SSH_KEY = re.compile(
    r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com|"
    r"sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/]{16,}={0,3}(?: [^\x00-\x1f\x7f]{1,128})?"
)
SSH_USER = "jovyan"


def clean_ssh_keys(keys: Any) -> list[str]:
    """Validated OpenSSH public keys (one line each, no options prefix); 422 ``notebook_ssh_key_invalid``."""
    if keys is None:
        return []
    bad = None
    out: list[str] = []
    if not isinstance(keys, (list, tuple)) or len(keys) > MAX_SSH_KEYS:
        bad = "count"
    else:
        for k in keys:
            line = k.strip() if isinstance(k, str) else ""
            if not line or len(line) > 2048 or not _SSH_KEY.fullmatch(line):
                bad = "format"
                break
            if line not in out:
                out.append(line)
    if bad:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "notebook_ssh_key_invalid",
            "the SSH public keys are not valid (up to 5 single-line OpenSSH public keys)",
            reason=bad, max=MAX_SSH_KEYS,
        )
    return out


def encode_ssh_keys(keys: list[str]) -> str:
    return base64.b64encode("\n".join(keys).encode("utf-8")).decode("ascii")
KEY_PREFIX = "pck_"
#: A claimed command nobody finished within this long goes back to the queue (agent crashed).
COMMAND_RECLAIM_SECONDS = 300
COMMAND_MAX_ATTEMPTS = 3
#: Activity is persisted at most this often (proxy traffic is chatty).
ACTIVITY_WRITE_SECONDS = 30

_launcher: rt.DockerLauncher | None = None


def set_launcher_for_tests(launcher: rt.DockerLauncher | None) -> None:
    global _launcher
    _launcher = launcher


def get_launcher() -> rt.DockerLauncher:
    global _launcher
    if _launcher is None:
        _launcher = rt.DockerLauncher()
    return _launcher


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _period(dt: datetime) -> str:
    return f"{dt.year:04d}-{dt.month:02d}"


def _month_start(now: datetime) -> datetime:
    return datetime(now.year, now.month, 1, tzinfo=UTC)


def _retry_next_month() -> dict[str, str]:
    now = _now()
    start = _month_start(now)
    nxt = datetime(start.year + (start.month == 12), start.month % 12 + 1, 1, tzinfo=UTC)
    return {"Retry-After": str(max(1, int((nxt - now).total_seconds())))}


# ------------------------------------------------------------------ settings / caps


def require_enabled() -> None:
    if not get_settings().notebook_servers_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "notebook_servers_disabled",
            "notebook servers are not enabled on this install",
        )


def runtime_name() -> str:
    return get_settings().notebook_server_runtime.strip().lower()


def _limits(db: Session, workspace_id: str) -> PlanLimits | None:
    return plans._workspace_limits(db, workspace_id)[1]


def size_catalogue() -> dict[str, sz.Size]:
    return sz.catalogue(get_settings().notebook_sizes_json)


def describe_sizes(db: Session, workspace_id: str, agent_id: str | None = None) -> list[dict[str, Any]]:
    """The catalogue with an ``available`` flag and, when not, a ``reason`` code."""
    limits = _limits(db, workspace_id)
    agent = db.get(ComputeAgent, agent_id) if agent_id else None
    info = (agent.info or {}) if agent is not None else None
    out = []
    for s in size_catalogue().values():
        reason = sz.unavailable_reason(
            s,
            max_cpu=limits.max_notebook_cpu if limits else None,
            max_memory_mb=limits.max_notebook_memory_mb if limits else None,
            allow_gpu=limits.gpu if limits else True,
            agent_info=info,
        )
        out.append({**s.to_dict(), "available": reason is None, "reason": reason})
    return out


def hours_used(db: Session, workspace_id: str) -> float:
    row = db.scalar(
        select(NotebookUsage.seconds).where(
            NotebookUsage.workspace_id == workspace_id, NotebookUsage.period == _period(_now())
        )
    )
    return float(row or 0.0) / 3600.0


def runs_used(db: Session, workspace_id: str) -> int:
    row = db.scalar(
        select(NotebookUsage.runs).where(
            NotebookUsage.workspace_id == workspace_id, NotebookUsage.period == _period(_now())
        )
    )
    return int(row or 0)


def active_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(NotebookServer)
            .where(NotebookServer.workspace_id == workspace_id, NotebookServer.status.in_(ACTIVE))
        )
        or 0
    )


def usage_summary(db: Session, workspace_id: str) -> dict[str, Any]:
    limits = _limits(db, workspace_id)
    return {
        "servers_active": active_count(db, workspace_id),
        "servers_cap": limits.max_notebook_servers if limits else None,
        "hours_used": round(hours_used(db, workspace_id), 2),
        "hours_cap": limits.max_notebook_hours_per_month if limits else None,
        "runs_used": runs_used(db, workspace_id),
        "runs_cap": limits.max_notebook_runs_per_month if limits else None,
    }


def check_start_caps(db: Session, workspace_id: str) -> None:
    limits = _limits(db, workspace_id)
    s = get_settings()
    active = active_count(db, workspace_id)
    cap = limits.max_notebook_servers if limits and limits.max_notebook_servers is not None else None
    hard = s.notebook_server_max_per_workspace
    if cap is None or cap > hard:
        cap = hard
    if active >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "notebook_server_limit_reached",
            f"This workspace already runs {active} of the {cap} notebook servers its limits allow. "
            "Stop one, or ask sales@mlflow.es for a license (no limits).",
            used=active,
            cap=cap,
        )
    if limits is not None and limits.max_notebook_hours_per_month is not None:
        used = hours_used(db, workspace_id)
        if used >= limits.max_notebook_hours_per_month:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "notebook_hours_limit_reached",
                f"This workspace used {round(used)} of the {limits.max_notebook_hours_per_month} "
                "notebook server hours the evaluation allows per month. The counter starts again on "
                "the 1st (UTC), or ask sales@mlflow.es for a license.",
                headers=_retry_next_month(),
                used=round(used),
                cap=limits.max_notebook_hours_per_month,
            )


def check_run_cap(db: Session, workspace_id: str) -> None:
    limits = _limits(db, workspace_id)
    cap = limits.max_notebook_runs_per_month if limits else None
    if cap is None:
        return
    used = runs_used(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "notebook_runs_limit_reached",
            f"This workspace ran {used} of the {cap} notebook jobs the evaluation allows per month. "
            "The counter starts again on the 1st (UTC), or ask sales@mlflow.es for a license.",
            headers=_retry_next_month(),
            used=used,
            cap=cap,
        )


def count_run(db: Session, workspace_id: str) -> None:
    row = _usage_row(db, workspace_id, _period(_now()))
    row.runs = int(row.runs or 0) + 1


def _usage_row(db: Session, workspace_id: str, period: str) -> NotebookUsage:
    row = db.scalar(
        select(NotebookUsage).where(NotebookUsage.workspace_id == workspace_id, NotebookUsage.period == period)
    )
    if row is None:
        row = NotebookUsage(workspace_id=workspace_id, period=period, seconds=0.0, runs=0)
        db.add(row)
        db.flush()
    return row


# ------------------------------------------------------------------ keys and tokens


def mint_key(
    db: Session,
    *,
    user_id: str,
    workspace_id: str,
    name: str,
    ttl_seconds: int,
    access: str = "full",
) -> tuple[ApiKey, str]:
    """A short-lived, workspace-bound API key acting as ``user_id`` (never ``admin``)."""
    plaintext = KEY_PREFIX + secrets.token_urlsafe(32)
    scopes = ["write", "track"] if access == "full" else ["read", "track"]
    key = ApiKey(
        name=name[:128],
        token_hash=hashlib.sha256(plaintext.encode("utf-8")).hexdigest(),
        prefix=plaintext[: len(KEY_PREFIX) + 8],
        user_id=user_id,
        workspace_id=workspace_id,
        expires_at=_now() + timedelta(seconds=ttl_seconds),
        scopes=scopes,
    )
    db.add(key)
    db.flush()
    return key, plaintext


def revoke_key(db: Session, key_id: str | None) -> None:
    if not key_id:
        return
    key = db.get(ApiKey, key_id)
    if key is not None and key.revoked_at is None:
        key.revoked_at = _now()


def jupyter_token(server: NotebookServer) -> str:
    return decrypt(server.jupyter_token_enc) if server.jupyter_token_enc else ""


# ------------------------------------------------------------------ commands


def enqueue_command(
    db: Session,
    *,
    agent_id: str,
    workspace_id: str,
    kind: str,
    payload: dict[str, Any],
    server_id: str | None = None,
    run_id: str | None = None,
) -> NotebookCommand:
    cmd = NotebookCommand(
        workspace_id=workspace_id,
        agent_id=agent_id,
        server_id=server_id,
        run_id=run_id,
        kind=kind,
        status="queued",
        payload_enc=encrypt(json.dumps(payload, separators=(",", ":"))),
        attempts=0,
    )
    db.add(cmd)
    db.flush()
    return cmd


def command_payload(cmd: NotebookCommand) -> dict[str, Any]:
    if not cmd.payload_enc:
        return {}
    try:
        data = json.loads(decrypt(cmd.payload_enc))
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def claim_command(db: Session, agent_id: str) -> NotebookCommand | None:
    """Oldest queued command of the agent, marked claimed; ``None`` when there is none."""
    cmd = db.scalar(
        select(NotebookCommand)
        .where(NotebookCommand.agent_id == agent_id, NotebookCommand.status == "queued")
        .order_by(NotebookCommand.created_at)
        .limit(1)
    )
    if cmd is None:
        return None
    cmd.status = "claimed"
    cmd.claimed_at = _now()
    cmd.attempts = int(cmd.attempts or 0) + 1
    if cmd.kind == "start_server" and cmd.server_id:
        srv = db.get(NotebookServer, cmd.server_id)
        if srv is not None and srv.status == "pending":
            srv.status = "starting"
    db.commit()
    return cmd


def finish_command(
    db: Session, cmd: NotebookCommand, *, ok: bool, result: dict[str, Any] | None, error: str | None
) -> None:
    """Record the agent's answer and apply it to the server."""
    cmd.status = "done" if ok else "failed"
    cmd.result = _small(result)
    cmd.error = (error or "")[:1000] or None
    cmd.finished_at = _now()
    cmd.payload_enc = None  # the kernel key leaves the database as soon as it is not needed
    if cmd.kind == "start_server" and cmd.server_id:
        srv = db.get(NotebookServer, cmd.server_id)
        if srv is not None and srv.status in ("pending", "starting"):
            if ok:
                now = _now()
                srv.status = "running"
                srv.handle = str((result or {}).get("handle") or "")[:128] or None
                srv.started_at = now
                srv.last_activity_at = now
                srv.metered_at = now
                audit.record_event(
                    db, "notebook.server.running", user_id=srv.user_id, workspace_id=srv.workspace_id,
                    target_type="notebook_server", target_id=srv.id, payload={"agent_id": srv.agent_id},
                )
            else:
                _fail(db, srv, error or "the agent could not start the server")
    elif cmd.kind == "stop_server" and cmd.server_id:
        srv = db.get(NotebookServer, cmd.server_id)
        if srv is not None and srv.status == "stopping":
            _mark_stopped(db, srv, srv.stop_reason or "user")
    db.commit()


def _small(result: dict[str, Any] | None) -> dict[str, Any] | None:
    if not result:
        return None
    try:
        raw = json.dumps(result)
    except (TypeError, ValueError):
        return None
    return result if len(raw) <= 4000 else None


# ------------------------------------------------------------------ lifecycle


def _fail(db: Session, srv: NotebookServer, error: str) -> None:
    now = _now()
    _meter_one(db, srv, now)
    srv.status = "failed"
    srv.error = error[:1000]
    srv.stopped_at = now
    srv.stop_reason = "failed"
    revoke_key(db, srv.api_key_id)
    audit.record_event(
        db, "notebook.server.failed", user_id=srv.user_id, workspace_id=srv.workspace_id,
        target_type="notebook_server", target_id=srv.id, payload={"error": error[:300]},
    )


def _mark_stopped(db: Session, srv: NotebookServer, reason: str) -> None:
    now = _now()
    _meter_one(db, srv, now)
    srv.status = "stopped"
    srv.stopped_at = now
    srv.stop_reason = reason[:24]
    revoke_key(db, srv.api_key_id)
    action = "notebook.server.idle_stop" if reason == "idle" else "notebook.server.stop"
    audit.record_event(
        db, action, user_id=srv.user_id, workspace_id=srv.workspace_id,
        target_type="notebook_server", target_id=srv.id, payload={"reason": reason},
    )


def start_server(
    db: Session,
    *,
    user: Any,
    workspace_id: str,
    size: str,
    flavor: str = "jupyterlab",
    agent_id: str | None = None,
    idle_timeout_seconds: int | None = None,
    access: str = "full",
    name: str | None = None,
    env: dict[str, Any] | None = None,
    request: Any = None,
    pool_id: str | None = None,
    ssh_public_keys: list[str] | None = None,
) -> NotebookServer:
    require_enabled()
    s = get_settings()
    runtime = runtime_name()
    ssh_keys = clean_ssh_keys(ssh_public_keys)
    if ssh_keys and runtime != "agent":
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_ssh_unavailable",
            "SSH is only available on servers that run on a compute agent", runtime=runtime,
        )
    if flavor not in FLAVORS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "notebook_flavor_unknown",
            f"unknown notebook flavor {flavor!r}", flavor=flavor,
        )
    if access not in ACCESS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "notebook_access_unknown",
            f"unknown access mode {access!r}", access=access,
        )
    cat = size_catalogue()
    if size not in cat:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "notebook_size_unknown",
            f"unknown notebook size {size!r}", size=size,
        )
    chosen = cat[size]
    existing = db.scalar(
        select(NotebookServer).where(
            NotebookServer.workspace_id == workspace_id,
            NotebookServer.user_id == user.id,
            NotebookServer.status.in_(LIVE),
        )
    )
    if existing is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_server_exists",
            "you already have a notebook server in this workspace; stop it first",
            server_id=existing.id,
        )
    agent: ComputeAgent | None = None
    pool = None
    if runtime == "agent":
        agent = _pick_agent(db, workspace_id, agent_id)
    elif runtime == "kubernetes":
        from pycaret_server.compute.workloads import notebook_pool

        pool = notebook_pool(db, workspace_id, pool_id, chosen.cpu, chosen.memory_mb, int(chosen.gpu or 0))
    elif runtime != "docker":
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_runtime_unavailable",
            f"the notebook runtime {runtime!r} is not available", runtime=runtime,
        )
    limits = _limits(db, workspace_id)
    reason = sz.unavailable_reason(
        chosen,
        max_cpu=limits.max_notebook_cpu if limits else None,
        max_memory_mb=limits.max_notebook_memory_mb if limits else None,
        allow_gpu=limits.gpu if limits else True,
        agent_info=(agent.info or {}) if agent is not None else None,
    )
    if reason:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "notebook_size_unavailable",
            f"the size {size!r} is not available here ({reason})", size=size, reason=reason,
        )
    check_start_caps(db, workspace_id)

    idle = idle_timeout_seconds or s.notebook_server_idle_default_seconds
    idle = max(s.notebook_server_idle_min_seconds, min(int(idle), s.notebook_server_idle_max_seconds))
    jtoken = secrets.token_urlsafe(32)
    srv = NotebookServer(
        workspace_id=workspace_id,
        user_id=user.id,
        name=(name or "My notebook server")[:128],
        status="pending",
        runtime=runtime,
        flavor=flavor,
        size=chosen.name,
        cpu=chosen.cpu,
        memory_mb=chosen.memory_mb,
        gpu=chosen.gpu,
        access=access,
        agent_id=agent.id if agent is not None else None,
        image=s.notebook_server_image,
        home_volume=rt.home_volume_name(workspace_id, user.id),
        jupyter_token_enc=encrypt(jtoken),
        idle_timeout_seconds=idle,
        last_activity_at=_now(),
        ssh_enabled=bool(ssh_keys),
    )
    db.add(srv)
    db.flush()
    key, plaintext = mint_key(
        db, user_id=user.id, workspace_id=workspace_id, name=f"notebook-server:{srv.id}",
        ttl_seconds=s.notebook_server_key_ttl_seconds, access=access,
    )
    srv.api_key_id = key.id
    srv.api_key_expires_at = key.expires_at
    spec_env = _server_env(srv, plaintext, jtoken, env)
    if ssh_keys:
        spec_env["MLFLOW_SSH_AUTHORIZED_KEYS_B64"] = encode_ssh_keys(ssh_keys)
    audit.record_event(
        db, "notebook.server.start", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="notebook_server", target_id=srv.id,
        payload={"size": chosen.name, "flavor": flavor, "runtime": runtime,
                 "agent_id": srv.agent_id, "access": access, "pool_id": pool.id if pool is not None else None,
                 "ssh": bool(ssh_keys)},
    )
    if runtime == "agent":
        assert agent is not None
        enqueue_command(
            db, agent_id=agent.id, workspace_id=workspace_id, kind="start_server", server_id=srv.id,
            payload={
                "server_id": srv.id, "image": srv.image, "flavor": flavor, "cpu": srv.cpu,
                "memory_mb": srv.memory_mb, "gpu": srv.gpu, "home_volume": srv.home_volume,
                "base_url": rt.base_url_for(srv.id), "env": spec_env, "ssh": bool(ssh_keys),
            },
        )
        db.commit()
    else:
        _start_direct(db, srv, spec_env, launcher=_pool_launcher(pool.id) if pool is not None else None)
    db.refresh(srv)
    return srv


def _pool_launcher(pool_id: str | None = None) -> Any:
    from pycaret_server.compute.workloads import KubeNotebookLauncher
    from pycaret_server.db import session as _sess

    return KubeNotebookLauncher(_sess.session_factory, pool_id)


def launcher_for(handle: str | None) -> Any:
    """The launcher that owns ``handle`` (a pool pod or a local container)."""
    if handle and str(handle).startswith("k8s:"):
        return _pool_launcher()
    return get_launcher()


def _pick_agent(db: Session, workspace_id: str, agent_id: str | None) -> ComputeAgent:
    from pycaret_server.agents import service as agent_service
    from pycaret_server.agents.auth import status_of

    if agent_id:
        return agent_service.resolve_agent_for_dispatch(db, workspace_id, agent_id)
    agents = db.scalars(
        select(ComputeAgent)
        .where(ComputeAgent.workspace_id == workspace_id, ComputeAgent.revoked_at.is_(None))
        .order_by(ComputeAgent.created_at)
    ).all()
    online = [a for a in agents if status_of(a) == "online"]
    if not online:
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_no_agent",
            "notebooks run on a compute agent of this workspace and none is online; add and start one",
        )

    def load(a: ComputeAgent) -> int:
        return int(
            db.scalar(
                select(func.count()).select_from(NotebookServer)
                .where(NotebookServer.agent_id == a.id, NotebookServer.status.in_(LIVE))
            )
            or 0
        )

    return min(online, key=load)


def _server_env(srv: NotebookServer, api_key: str, jtoken: str, extra: dict[str, Any] | None) -> dict[str, str]:
    env = rt.clean_user_env(extra)
    env.update(
        {
            "MLFLOW_ES_API_KEY": api_key,
            "MLFLOW_ES_WORKSPACE_ID": srv.workspace_id,
            "JUPYTER_TOKEN": jtoken,
            "JUPYTER_BASE_URL": rt.base_url_for(srv.id),
            # Only the API proxy can reach the server, and it checks Origin itself before relaying.
            "JUPYTER_ALLOW_ORIGIN_PAT": ".*",
            "NB_FLAVOR": srv.flavor,
            "PYCARET_NOTEBOOK_SERVER_ID": srv.id,
        }
    )
    api_url = get_settings().public_base_url
    if api_url:
        env["MLFLOW_ES_URL"] = api_url
    return env


def _start_direct(db: Session, srv: NotebookServer, env: dict[str, str], *, launcher: Any = None) -> None:
    s = get_settings()
    spec = rt.ServerSpec(
        server_id=srv.id, image=srv.image or s.notebook_server_image, flavor=srv.flavor, cpu=srv.cpu,
        memory_mb=srv.memory_mb, gpu=srv.gpu, home_volume=srv.home_volume, env=env,
    )
    try:
        info = (launcher or get_launcher()).start(spec)
    except Exception as exc:  # noqa: BLE001
        _fail(db, srv, f"{type(exc).__name__}: {exc}")
        db.commit()
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY, "notebook_server_start_failed",
            "the notebook server could not be started", error=str(exc)[:200],
        ) from exc
    now = _now()
    srv.handle = info["handle"]
    srv.upstream = info["upstream"]
    srv.status = "running"
    srv.started_at = now
    srv.metered_at = now
    srv.last_activity_at = now
    db.commit()


def stop_server(db: Session, srv: NotebookServer, *, reason: str = "user", request: Any = None) -> NotebookServer:
    if srv.status in ("stopped", "failed", "stopping"):
        return srv
    if srv.runtime == "agent" and srv.agent_id and srv.status in ("starting", "running"):
        srv.status = "stopping"
        srv.stop_reason = reason[:24]
        enqueue_command(
            db, agent_id=srv.agent_id, workspace_id=srv.workspace_id, kind="stop_server", server_id=srv.id,
            payload={"server_id": srv.id, "handle": srv.handle},
        )
        revoke_key(db, srv.api_key_id)  # the kernel loses API access at once, even if the agent is slow
        audit.record_event(
            db, "notebook.server.stopping", request=request, user_id=srv.user_id,
            workspace_id=srv.workspace_id, target_type="notebook_server", target_id=srv.id,
            payload={"reason": reason},
        )
        db.commit()
        return srv
    if srv.runtime in ("docker", "kubernetes") and srv.handle:
        try:
            launcher_for(srv.handle).stop(srv.handle)
        except Exception:  # noqa: BLE001 - the row still ends; the container is reaped by label
            pass
    # pending (never claimed) and direct runtimes end right away; cancel any queued start.
    for cmd in db.scalars(
        select(NotebookCommand).where(
            NotebookCommand.server_id == srv.id,
            NotebookCommand.status == "queued",
            NotebookCommand.kind == "start_server",
        )
    ).all():
        cmd.status = "failed"
        cmd.error = "cancelled"
        cmd.payload_enc = None
        cmd.finished_at = _now()
    _mark_stopped(db, srv, reason)
    db.commit()
    return srv


def touch(db: Session, srv: NotebookServer, *, when: datetime | None = None, force: bool = False) -> bool:
    """Record activity (proxy traffic or an agent report). Writes at most every 30 s."""
    now = when or _now()
    last = _aware(srv.last_activity_at)
    if not force and last is not None and (now - last).total_seconds() < ACTIVITY_WRITE_SECONDS:
        return False
    if last is None or now > last:
        srv.last_activity_at = now
        db.commit()
        return True
    return False


# ------------------------------------------------------------------ SSH keep-alive

#: server id -> when SSH sessions became continuously open (this API process; with several
#: replicas each one tracks the streams it relays, and the cap is applied per replica).
_ssh_since: dict[str, datetime] = {}


def ssh_opened(server_id: str, now: datetime | None = None) -> None:
    """An SSH relay opened; remember when the first of a continuous run of sessions started."""
    _ssh_since.setdefault(server_id, now or _now())


def ssh_closed(server_id: str, still_open: int) -> None:
    """An SSH relay closed; once none is left the next session starts a new run."""
    if still_open <= 0:
        _ssh_since.pop(server_id, None)


def ssh_open_since(server_id: str) -> datetime | None:
    return _ssh_since.get(server_id)


def ssh_keeps_alive(srv: NotebookServer, now: datetime | None = None, since: datetime | None = None) -> bool:
    """True while an open SSH session may still count as activity for ``srv``.

    The rule: sessions keep a server alive for at most ``idle_timeout_seconds`` plus
    ``notebook_ssh_keepalive_max_hours`` after they first opened without a break (0 hours = never).
    Every idle stop (the reaper, ``stop_idle_notebooks`` and the cost controls that call it) works
    from ``last_activity_at``, so they all respect it as long as SSH activity goes through
    :func:`touch_ssh` instead of :func:`touch`.
    """
    cap = get_settings().notebook_ssh_keepalive_max_hours
    if cap <= 0:
        return False
    start = since or _ssh_since.get(srv.id)
    if start is None:
        return True  # the first moment of a session: nothing to measure yet
    now = now or _now()
    return (now - _aware(start)).total_seconds() < srv.idle_timeout_seconds + cap * 3600


def touch_ssh(db: Session, srv: NotebookServer, *, when: datetime | None = None) -> bool:
    """Record SSH activity, but only while :func:`ssh_keeps_alive` allows it."""
    now = when or _now()
    if not ssh_keeps_alive(srv, now):
        return False
    return touch(db, srv, when=now)


# ------------------------------------------------------------------ metering and reaping


def _meter_one(db: Session, srv: NotebookServer, now: datetime) -> float:
    start = _aware(srv.metered_at)
    if start is None or srv.status not in ("running", "starting", "stopping"):
        return 0.0
    if now <= start:
        return 0.0
    first_of_month = _month_start(now)
    total = 0.0
    if start < first_of_month:
        prev = _month_start(first_of_month - timedelta(days=1))
        part = (first_of_month - start).total_seconds()
        _usage_row(db, srv.workspace_id, _period(prev)).seconds += part
        total += part
        start = first_of_month
    part = (now - start).total_seconds()
    _usage_row(db, srv.workspace_id, _period(now)).seconds += part
    srv.metered_at = now
    return total + part


def reap(db: Session, now: datetime | None = None) -> dict[str, int]:
    """One housekeeping tick: meter, stop idle / old / over-cap servers, fail stuck starts, requeue lost commands."""
    from pycaret_server.agents.auth import status_of

    now = now or _now()
    s = get_settings()
    out = {
        "metered": 0, "idle_stopped": 0, "expired": 0, "start_failed": 0, "agent_lost": 0,
        "limit_stopped": 0, "commands_requeued": 0, "refreshed": 0,
    }
    rows = db.scalars(select(NotebookServer).where(NotebookServer.status.in_(LIVE))).all()
    caps: dict[str, int | None] = {}
    for srv in rows:
        if srv.status in ("running", "starting", "stopping"):
            _meter_one(db, srv, now)
            out["metered"] += 1
    db.flush()
    for srv in rows:
        created = _aware(srv.created_at) or now
        if srv.status in ("pending", "starting"):
            if (now - created).total_seconds() > s.notebook_server_start_timeout_seconds:
                _fail(db, srv, "the server did not start in time")
                out["start_failed"] += 1
            continue
        if srv.status == "stopping":
            if (now - (_aware(srv.updated_at) or now)).total_seconds() > 300:
                _mark_stopped(db, srv, srv.stop_reason or "user")
            continue
        if srv.status != "running":
            continue
        last = _aware(srv.last_activity_at) or _aware(srv.started_at) or now
        if srv.runtime == "agent":
            agent = db.get(ComputeAgent, srv.agent_id) if srv.agent_id else None
            lost = agent is None or agent.revoked_at is not None
            if not lost and agent is not None and status_of(agent, now) != "online":
                lost = (now - last).total_seconds() > 300
            if lost:
                _mark_stopped(db, srv, "agent_lost")
                out["agent_lost"] += 1
                continue
        started = _aware(srv.started_at) or now
        if (now - started).total_seconds() > s.notebook_server_max_hours * 3600:
            _request_stop(db, srv, "max_age")
            out["expired"] += 1
            continue
        if (now - last).total_seconds() > srv.idle_timeout_seconds:
            _request_stop(db, srv, "idle")
            out["idle_stopped"] += 1
            continue
        if srv.workspace_id not in caps:
            lim = _limits(db, srv.workspace_id)
            caps[srv.workspace_id] = lim.max_notebook_hours_per_month if lim else None
        cap = caps[srv.workspace_id]
        if cap is not None and hours_used(db, srv.workspace_id) >= cap:
            _request_stop(db, srv, "hours_limit")
            out["limit_stopped"] += 1
            continue
        exp = _aware(srv.api_key_expires_at)
        if exp is not None and (exp - now).total_seconds() < s.notebook_server_key_ttl_seconds * 0.2:
            if refresh_credentials(db, srv):
                out["refreshed"] += 1
    out["commands_requeued"] = _requeue_lost(db, now)
    db.commit()
    return out


def stop_idle_notebooks(
    db: Session, older_than: timedelta, *, workspace_id: str | None = None, now: datetime | None = None
) -> list[str]:
    """Stop running notebook servers idle for longer than ``older_than``; returns the stopped server ids.

    The seam for cost controls (repro/costs): it applies a stricter threshold than each server's own
    ``idle_timeout_seconds`` (it never lengthens it), records the stop as ``idle`` (audit ``idle_stop``)
    and commits. Safe to call from any replica or scheduler tick; the agent stop command is queued, not run inline.
    """
    now = now or _now()
    q = select(NotebookServer).where(NotebookServer.status == "running")
    if workspace_id is not None:
        q = q.where(NotebookServer.workspace_id == workspace_id)
    stopped: list[str] = []
    for srv in db.scalars(q).all():
        last = _aware(srv.last_activity_at) or _aware(srv.started_at) or now
        if (now - last) > older_than:
            _request_stop(db, srv, "idle")
            stopped.append(srv.id)
    if stopped:
        db.commit()
    return stopped


def _request_stop(db: Session, srv: NotebookServer, reason: str) -> None:
    if srv.runtime == "agent" and srv.agent_id:
        srv.status = "stopping"
        srv.stop_reason = reason
        enqueue_command(
            db, agent_id=srv.agent_id, workspace_id=srv.workspace_id, kind="stop_server",
            server_id=srv.id, payload={"server_id": srv.id, "handle": srv.handle},
        )
        revoke_key(db, srv.api_key_id)
        audit.record_event(
            db, "notebook.server.idle_stop" if reason == "idle" else "notebook.server.stopping",
            user_id=srv.user_id, workspace_id=srv.workspace_id, target_type="notebook_server",
            target_id=srv.id, payload={"reason": reason},
        )
    else:
        if srv.handle:
            try:
                launcher_for(srv.handle).stop(srv.handle)
            except Exception:  # noqa: BLE001
                pass
        _mark_stopped(db, srv, reason)


def refresh_credentials(db: Session, srv: NotebookServer) -> bool:
    """Swap the kernel's API key for a new one before the old expires (agent runtime)."""
    if srv.status != "running" or srv.runtime != "agent" or not srv.agent_id:
        return False
    old = srv.api_key_id
    key, plaintext = mint_key(
        db, user_id=srv.user_id, workspace_id=srv.workspace_id, name=f"notebook-server:{srv.id}",
        ttl_seconds=get_settings().notebook_server_key_ttl_seconds, access=srv.access,
    )
    srv.api_key_id = key.id
    srv.api_key_expires_at = key.expires_at
    enqueue_command(
        db, agent_id=srv.agent_id, workspace_id=srv.workspace_id, kind="refresh_credentials",
        server_id=srv.id,
        payload={"server_id": srv.id, "handle": srv.handle, "env": {"MLFLOW_ES_API_KEY": plaintext}},
    )
    # The old key lives on for a short grace so the swap cannot cut a running cell off.
    if old:
        prev = db.get(ApiKey, old)
        if prev is not None and prev.revoked_at is None:
            grace = _now() + timedelta(minutes=10)
            prev.expires_at = min(_aware(prev.expires_at) or grace, grace)
    return True


def _requeue_lost(db: Session, now: datetime) -> int:
    n = 0
    cutoff = now - timedelta(seconds=COMMAND_RECLAIM_SECONDS)
    for cmd in db.scalars(select(NotebookCommand).where(NotebookCommand.status == "claimed")).all():
        claimed = _aware(cmd.claimed_at) or now
        if claimed > cutoff or cmd.kind == "run_notebook":
            continue
        if int(cmd.attempts or 0) >= COMMAND_MAX_ATTEMPTS:
            cmd.status = "failed"
            cmd.error = "the agent never answered"
            cmd.payload_enc = None
            cmd.finished_at = now
        else:
            cmd.status = "queued"
        n += 1
    return n


# ------------------------------------------------------------------ views


def server_view(db: Session, srv: NotebookServer) -> dict[str, Any]:
    """The API shape of a server. Never carries the Jupyter token or the kernel key."""
    from pycaret_server.notebooks.tunnel import broker

    now = _now()
    last = _aware(srv.last_activity_at)
    idle_for = int((now - last).total_seconds()) if last else None
    agent = db.get(ComputeAgent, srv.agent_id) if srv.agent_id else None
    return {
        "id": srv.id,
        "workspace_id": srv.workspace_id,
        "user_id": srv.user_id,
        "name": srv.name,
        "status": srv.status,
        "runtime": srv.runtime,
        "flavor": srv.flavor,
        "size": srv.size,
        "cpu": srv.cpu,
        "memory_mb": srv.memory_mb,
        "gpu": srv.gpu,
        "access": srv.access,
        "ssh_enabled": bool(srv.ssh_enabled),
        "agent_id": srv.agent_id,
        "agent_name": agent.name if agent is not None else None,
        "home_volume": srv.home_volume,
        "idle_timeout_seconds": srv.idle_timeout_seconds,
        "idle_for_seconds": idle_for,
        "idle_stop_in_seconds": (
            max(0, srv.idle_timeout_seconds - idle_for)
            if idle_for is not None and srv.status == "running"
            else None
        ),
        "started_at": srv.started_at.isoformat() if srv.started_at else None,
        "stopped_at": srv.stopped_at.isoformat() if srv.stopped_at else None,
        "stop_reason": srv.stop_reason,
        "connected": (
            broker.connected(srv.id)
            if srv.runtime == "agent" and not broker.distributed
            else srv.status == "running"
        ),
        "error": srv.error,
        "created_at": srv.created_at.isoformat() if srv.created_at else None,
    }


# ------------------------------------------------------------------ connect (VS Code / SSH)


def host_alias(server_id: str) -> str:
    return "mymlflow-" + server_id.replace("-", "")[:8]


def connect_info(srv: NotebookServer) -> dict[str, Any]:
    """How to reach a server from an IDE: VS Code in the browser (code-server) and SSH (VS Code Remote-SSH)."""
    alias = host_alias(srv.id)
    running = srv.status == "running"
    vscode_reason = None
    if srv.flavor != "code-server":
        vscode_reason = "notebook_flavor_not_code_server"
    elif not running:
        vscode_reason = "notebook_server_not_running"
    ssh_reason = None
    if not srv.ssh_enabled:
        ssh_reason = "notebook_ssh_not_enabled"
    elif srv.runtime != "agent":
        ssh_reason = "notebook_ssh_unavailable"
    elif not running:
        ssh_reason = "notebook_server_not_running"
    cfg = (
        f"Host {alias}\n"
        f"    HostName {alias}\n"
        f"    User {SSH_USER}\n"
        f"    ProxyCommand mymlflow ssh-proxy {srv.id}\n"
        "    StrictHostKeyChecking accept-new\n"
        "    ServerAliveInterval 30\n"
    )
    return {
        "server_id": srv.id,
        "status": srv.status,
        "flavor": srv.flavor,
        "vscode": {"available": vscode_reason is None, "reason_code": vscode_reason},
        "ssh": {
            "enabled": bool(srv.ssh_enabled),
            "available": ssh_reason is None,
            "reason_code": ssh_reason,
            "user": SSH_USER,
            "host_alias": alias,
            "proxy_command": f"mymlflow ssh-proxy {srv.id}",
            "ssh_config": cfg,
            "vscode_remote_uri": f"vscode://vscode-remote/ssh-remote+{alias}/home/jovyan/work",
        },
        "open_endpoint": f"/notebook-servers/{srv.id}/open",
    }
