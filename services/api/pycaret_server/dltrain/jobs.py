"""Training jobs: validate, place on the workspace's agents, follow, retry, cancel.

A training job is user code. It never runs on the API server: every node is a
``jobs`` row of kind ``custom_train`` assigned to one compute agent of the job's
own workspace, and the in-process worker refuses any job that carries an agent.
"""

from __future__ import annotations

import logging
import re
import shlex
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import (
    ApiKey,
    ComputeAgent,
    Connection,
    Dataset,
    DataSource,
    GitRepository,
    Job,
    Project,
    TrainingCodeBundle,
    TrainingEnvironment,
    TrainingJob,
    TrainingJobLog,
)
from pycaret_server.dltrain import builds
from pycaret_server.dltrain.package import safe_relpath
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

KIND = "custom_train"
CAPABILITY = "custom_train"
ACTIVE = ("queued", "running")
TERMINAL = ("succeeded", "failed", "cancelled")

#: Features built on training jobs (fine-tuning) follow their jobs through these hooks:
#: ``log(db, job, texts)`` sees every incoming log line, ``finish(db, job)`` the final state.
#: Registered by :mod:`pycaret_server.seams`; a failing listener never breaks the job.
_LOG_LISTENERS: list[Any] = []
_FINISH_LISTENERS: list[Any] = []


def add_log_listener(fn: Any) -> None:
    if fn not in _LOG_LISTENERS:
        _LOG_LISTENERS.append(fn)


def add_finish_listener(fn: Any) -> None:
    if fn not in _FINISH_LISTENERS:
        _FINISH_LISTENERS.append(fn)


def _notify(listeners: list[Any], *args: Any) -> None:
    for fn in list(listeners):
        try:
            fn(*args)
        except Exception:  # noqa: BLE001 - a listener problem is logged, the job goes on
            _log.warning("training job listener %s failed", getattr(fn, "__name__", fn), exc_info=True)
EXPERIMENT_NAME = "Training jobs"
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,127}$")
_REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/\-]{0,127}$")
_INPUT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_HP_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]{0,63}$")
_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
#: Variables the platform sets; a job may not override them.
RESERVED_ENV_PREFIXES = ("MLFLOW_", "HP_", "PYCARET_")
RESERVED_ENV = frozenset(
    {"MASTER_ADDR", "MASTER_PORT", "WORLD_SIZE", "NODE_RANK", "NNODES", "RANK", "LOCAL_RANK",
     "PATH", "HOME", "PYTHONPATH", "LD_PRELOAD", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES"}
)


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _invalid(field: str, reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "training_job_invalid",
        f"the training job is not valid: {reason}",
        field=field,
        reason=reason,
    )


def not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "training_job_not_found", "training job not found")


# ------------------------------------------------------------------ validation


def _text(v: Any, limit: int) -> str:
    return "".join(ch for ch in str(v) if ch.isprintable())[:limit]


def _int(body: dict[str, Any], key: str, default: int, lo: int, hi: int, field: str) -> int:
    v = body.get(key, default)
    if v is None:
        v = default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v:
        raise _invalid(field, f"{key} must be a whole number")
    v = int(v)
    if not lo <= v <= hi:
        raise _invalid(field, f"{key} must be between {lo} and {hi}")
    return v


def _source(db: Session, ws_id: str, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _invalid("source", "source must say git or upload")
    kind = raw.get("kind")
    subdir = raw.get("subdir") or ""
    if subdir:
        clean = safe_relpath(subdir)
        if clean is None:
            raise _invalid("source.subdir", "the folder must be a relative path inside the code")
        subdir = clean
    if kind == "git":
        repo = db.get(GitRepository, str(raw.get("repository_id") or ""))
        if repo is None or repo.workspace_id != ws_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "git_repository_not_found", "git repository not found")
        ref = str(raw.get("ref") or repo.default_branch or "main")
        if not _REF_RE.match(ref) or ".." in ref:
            raise _invalid("source.ref", "the branch, tag or commit name is not valid")
        return {"kind": "git", "repository_id": repo.id, "ref": ref, "subdir": subdir}
    if kind == "upload":
        b = db.get(TrainingCodeBundle, str(raw.get("bundle_id") or ""))
        if b is None or b.workspace_id != ws_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "training_code_not_found", "uploaded code not found")
        return {"kind": "upload", "bundle_id": b.id, "subdir": subdir}
    raise _invalid("source.kind", "source kind must be git or upload")


def _command(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 4000:
        raise _invalid("command", "the command must have 1 to 4000 characters")
    if any(not ch.isprintable() for ch in raw):
        raise _invalid("command", "the command has control characters")
    try:
        argv = shlex.split(raw)
    except ValueError as exc:
        raise _invalid("command", "the command has an unclosed quote") from exc
    if not argv:
        raise _invalid("command", "the command is empty")
    return raw.strip()


def _inputs(db: Session, ws_id: str, raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 20:
        raise _invalid("inputs", "at most 20 inputs")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for it in raw:
        if not isinstance(it, dict):
            raise _invalid("inputs", "each input needs name, kind and id")
        name = str(it.get("name") or "")
        if not _INPUT_RE.match(name) or name in seen:
            raise _invalid("inputs.name", "input names are unique, start with a letter, letters digits and _")
        seen.add(name)
        kind, ref = it.get("kind"), str(it.get("id") or "")
        if kind == "dataset":
            row = db.get(Dataset, ref)
            if row is None or row.workspace_id != ws_id:
                raise ApiError(status.HTTP_404_NOT_FOUND, "dataset_not_found", "dataset not found")
            if not row.snapshot_uri:
                raise _invalid("inputs", "this dataset version has no stored copy; use its data source")
        elif kind == "data_source":
            ds = db.get(DataSource, ref)
            if ds is None or ds.workspace_id != ws_id:
                raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
            if not (ds.config or {}).get("path"):
                raise _invalid("inputs", "only uploaded files can be job inputs")
        else:
            raise _invalid("inputs.kind", "input kind must be dataset or data_source")
        out.append({"name": name, "kind": kind, "id": ref})
    return out


def _scalars(raw: Any, field: str, key_re: re.Pattern[str], limit: int) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > limit:
        raise _invalid(field, f"at most {limit} entries")
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not key_re.match(k):
            raise _invalid(field, f"{_text(k, 40)} is not a valid name")
        if isinstance(v, bool) or (isinstance(v, (int, float)) and v == v and abs(v) != float("inf")):
            out[k] = v
        elif isinstance(v, str) and len(v) <= 4096 and all(ch.isprintable() for ch in v):
            out[k] = v
        else:
            raise _invalid(field, f"{k} must be text, a number or true/false")
    return out


def _env(raw: Any) -> dict[str, str]:
    vals = _scalars(raw, "env", _ENV_RE, 50)
    for k in vals:
        if k in RESERVED_ENV or k.startswith(RESERVED_ENV_PREFIXES):
            raise _invalid("env", f"{k} is set by the platform")
    return {k: str(v) for k, v in vals.items()}


def _connections(db: Session, ws_id: str, raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 10:
        raise _invalid("connection_ids", "at most 10 connections")
    out = []
    for cid in raw:
        c = db.get(Connection, str(cid))
        if c is None or c.workspace_id != ws_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "connection_not_found", "connection not found")
        if c.id not in out:
            out.append(c.id)
    return out


def _resources(raw: Any) -> dict[str, Any]:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise _invalid("resources", "resources must be an object")
    s = get_settings()
    cpu = raw.get("cpu")
    mem = raw.get("memory_gb")
    gpu_type = raw.get("gpu_type")
    out = {
        "cpu": _int(raw, "cpu", 0, 0, 1024, "resources.cpu") or None if cpu is not None else None,
        "memory_gb": None,
        "gpu_count": _int(raw, "gpu_count", 0, 0, s.dltrain_max_gpus_per_node, "resources.gpu_count"),
        "gpu_type": None,
    }
    if mem is not None:
        if isinstance(mem, bool) or not isinstance(mem, (int, float)) or not 0 <= float(mem) <= 65536:
            raise _invalid("resources.memory_gb", "memory must be between 0 and 65536 GB")
        out["memory_gb"] = float(mem) or None
    if gpu_type not in (None, ""):
        if not isinstance(gpu_type, str) or len(gpu_type) > 64 or not all(ch.isprintable() for ch in gpu_type):
            raise _invalid("resources.gpu_type", "GPU type is a short name like A100")
        out["gpu_type"] = gpu_type.strip()
    return out


def _distribution(raw: Any, gpu_count: int) -> dict[str, Any]:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise _invalid("distribution", "distribution must be an object")
    kind = raw.get("kind") or "none"
    if kind == "none":
        return {"kind": "none", "nodes": 1, "processes_per_node": 1, "master_port": 29500}
    if kind != "torchrun":
        raise _invalid("distribution.kind", "distribution must be none or torchrun")
    s = get_settings()
    nodes = _int(raw, "nodes", 1, 1, s.dltrain_max_nodes, "distribution.nodes")
    ppn = _int(raw, "processes_per_node", max(1, gpu_count), 1, 64, "distribution.processes_per_node")
    port = _int(raw, "master_port", 29500, 1024, 65535, "distribution.master_port")
    return {"kind": "torchrun", "nodes": nodes, "processes_per_node": ppn, "master_port": port}


# --------------------------------------------------------------- agent placement


def agent_capable(agent: ComputeAgent) -> bool:
    return CAPABILITY in ((agent.info or {}).get("capabilities") or [])


def fits(agent: ComputeAgent, res: dict[str, Any]) -> bool:
    """Does what the agent reported cover the job's resource request?"""
    info = agent.info or {}
    gpus = info.get("gpus") or []
    need = int(res.get("gpu_count") or 0)
    if need:
        if len(gpus) < need:
            return False
        want = (res.get("gpu_type") or "").lower()
        if want and sum(1 for g in gpus if want in str(g.get("name", "")).lower()) < need:
            return False
    if res.get("cpu") and int(info.get("cpu_count") or 0) < int(res["cpu"]):
        return False
    if res.get("memory_gb") and float(info.get("ram_gb") or 0) < float(res["memory_gb"]):
        return False
    return True


def _active_load(db: Session, agent_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(Job).where(Job.agent_id == agent_id, Job.status.in_(ACTIVE))
        )
        or 0
    )


def place(db: Session, ws_id: str, pins: Any, res: dict[str, Any], nodes: int) -> list[ComputeAgent]:
    """One agent per node: the pinned ones (checked) or the least busy matching online ones."""
    from pycaret_server.agents.auth import status_of

    if pins:
        if not isinstance(pins, list) or len(set(map(str, pins))) != len(pins) or len(pins) != nodes:
            raise _invalid("agent_ids", "pick one different agent per machine (node)")
        chosen = []
        for aid in pins:
            a = db.get(ComputeAgent, str(aid))
            if a is None or a.workspace_id != ws_id or a.revoked_at is not None:
                raise ApiError(status.HTTP_404_NOT_FOUND, "compute_agent_not_found", "compute agent not found")
            if not agent_capable(a):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "training_agent_unsupported",
                    "this compute agent cannot run training jobs yet; update and restart it",
                    agent=a.name,
                )
            if not fits(a, res):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "training_agent_too_small",
                    "this compute agent does not have the CPUs, memory or GPUs the job asks for",
                    agent=a.name,
                )
            chosen.append(a)
    else:
        rows = db.scalars(
            select(ComputeAgent).where(ComputeAgent.workspace_id == ws_id, ComputeAgent.revoked_at.is_(None))
        ).all()
        ok = [a for a in rows if status_of(a) == "online" and agent_capable(a) and fits(a, res)]
        ok.sort(key=lambda a: (_active_load(db, a.id), a.created_at))
        if len(ok) < nodes:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "training_no_matching_agent",
                f"no {nodes} online compute agents match what the job asks for (found {len(ok)})",
                needed=nodes,
                found=len(ok),
            )
        chosen = ok[:nodes]
    if nodes > 1 and not (chosen[0].info or {}).get("advertise_addr"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "training_agent_no_address",
            "the first machine of a multi-machine job must report the address the others reach it on",
            agent=chosen[0].name,
        )
    return chosen


# ---------------------------------------------------------------------- limits


def _month_start() -> datetime:
    now = _now()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def gpu_hours_this_month(db: Session, ws_id: str) -> float:
    secs = db.scalar(
        select(func.coalesce(func.sum(TrainingJob.gpu_seconds), 0.0)).where(
            TrainingJob.workspace_id == ws_id, TrainingJob.created_at >= _month_start()
        )
    )
    return float(secs or 0.0) / 3600.0


def active_jobs(db: Session, ws_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(TrainingJob).where(
                TrainingJob.workspace_id == ws_id, TrainingJob.status.in_(ACTIVE)
            )
        )
        or 0
    )


def check_limits(db: Session, ws_id: str, gpus_total: int, timeout: int) -> int:
    """Refuse a job past the caps; returns the timeout cut to the GPU hours left."""
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, ws_id)  # noqa: SLF001
    active = active_jobs(db, ws_id)
    cap = getattr(limits, "max_concurrent_training_jobs", None) if limits else None
    if cap is not None and active >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "training_job_limit",
            f"this workspace already has {active} of the {cap} training jobs the evaluation runs at once",
            current=active,
            max=cap,
        )
    safety = get_settings().dltrain_max_active_jobs_per_workspace
    if active >= safety:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "training_jobs_busy",
            f"this workspace already has {active} training jobs queued or running",
            max=safety,
        )
    hours_cap = getattr(limits, "max_training_gpu_hours_per_month", None) if limits else None
    if gpus_total and hours_cap is not None:
        used = gpu_hours_this_month(db, ws_id)
        left = hours_cap - used
        if left <= 0:
            raise ApiError(
                status.HTTP_402_PAYMENT_REQUIRED,
                "training_gpu_hours_limit",
                f"this workspace used {round(used, 1)} of the {hours_cap} GPU hours the evaluation allows this month",
                used=round(used, 1),
                max=hours_cap,
            )
        timeout = min(timeout, max(60, int(left * 3600 / gpus_total)))
    return timeout


# ---------------------------------------------------------------------- submit


def submit(db: Session, user: Any, ws_id: str, body: dict[str, Any], *, retry_of: str | None = None) -> TrainingJob:
    """Validate a job, open its tracking run, put one queued node job per agent."""
    from pycaret_server.api.project_access import require_project_role
    from pycaret_server.dltrain.environments import get_env

    s = get_settings()
    if not isinstance(body, dict):
        raise _invalid("body", "send a JSON object")
    project = require_project_role(db, user, str(body.get("project_id") or ""), "editor")
    if project.workspace_id != ws_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    name = str(body.get("name") or "").strip()
    if not _NAME_RE.match(name):
        raise _invalid("name", "use 1 to 128 letters, digits, spaces, dots, dashes or underscores")
    source = _source(db, ws_id, body.get("source"))
    command = _command(body.get("command"))
    env_row: TrainingEnvironment | None = None
    if body.get("environment_id"):
        env_row = get_env(db, str(body["environment_id"]), ws_id)
        if env_row.archived_at is not None:
            raise _invalid("environment_id", "this environment version is archived")
    inputs = _inputs(db, ws_id, body.get("inputs"))
    hp = _scalars(body.get("hyperparameters"), "hyperparameters", _HP_RE, 100)
    env_vars = _env(body.get("env"))
    conns = _connections(db, ws_id, body.get("connection_ids"))
    res = _resources(body.get("resources"))
    if env_row is not None and env_row.gpu and not res["gpu_count"]:
        res["gpu_count"] = 1
    dist = _distribution(body.get("distribution"), res["gpu_count"])
    retries = _int(body, "max_retries", 0, 0, 5, "max_retries")
    timeout = _int(body, "timeout_minutes", 240, 1, s.dltrain_max_timeout_seconds // 60, "timeout_minutes") * 60
    register = body.get("register")
    if register:
        if not isinstance(register, dict) or not str(register.get("name") or "").strip():
            raise _invalid("register", "register needs a model name")
        from pycaret_server.model_names import clean_model_name

        register = {
            "name": clean_model_name(register.get("name")),
            "description": _text(register.get("description") or "", 2000) or None,
        }
    else:
        register = None
    compute = _compute(db, ws_id, body.get("compute"), res, bool(body.get("agent_ids")))
    agents = [] if compute else place(db, ws_id, body.get("agent_ids"), res, dist["nodes"])
    timeout = check_limits(db, ws_id, res["gpu_count"] * dist["nodes"], timeout)

    run_id = _open_run(db, user, project, name, hp)
    job = TrainingJob(
        workspace_id=ws_id,
        project_id=project.id,
        name=name,
        status="queued",
        spec={
            "source": source,
            "command": command,
            "inputs": inputs,
            "hyperparameters": hp,
            "env": env_vars,
            "connection_ids": conns,
            "resources": res,
            "distribution": dist,
            "agent_ids": [a.id for a in agents],
            "register": register,
            "pinned": bool(body.get("agent_ids")),
            "compute": compute,
        },
        environment_id=env_row.id if env_row else None,
        nodes=dist["nodes"],
        gpu_count=res["gpu_count"],
        max_retries=retries,
        attempt=1,
        timeout_seconds=timeout,
        tracking_run_id=run_id,
        retry_of=retry_of,
        created_by=user.id,
    )
    db.add(job)
    db.flush()
    _queue_nodes(db, job, agents)
    if compute:
        from pycaret_server.compute.models import ComputePool

        pool = db.get(ComputePool, compute["pool_id"])
        system_log(db, job, f"queued on the compute pool {pool.name if pool else compute['pool_id']}")
    else:
        system_log(db, job, f"queued on {', '.join(a.name for a in agents)}")
    _audit(db, ws_id, user.id, "training_job.submitted", job.id, {"nodes": job.nodes, "gpus": job.gpu_count})
    db.commit()
    db.refresh(job)
    return job


def _open_run(db: Session, user: Any, project: Project, name: str, hp: dict[str, Any]) -> str | None:
    """The tracking run the job's code logs into (hyperparameters already logged as params)."""
    from pycaret_server.tracking import service as tsvc

    exp, _ = tsvc.get_or_create_experiment(db, user, project.id, EXPERIMENT_NAME)
    run, _tr = tsvc.create_run(db, user, exp, name=name)
    if hp:
        try:
            tsvc.log_batch(db, run.id, params=[(k, str(v)) for k, v in hp.items()], tags=[], metrics=[])
        except ApiError:
            _log.info("hyperparameters not logged as params", exc_info=True)
    try:
        tsvc.log_batch(db, run.id, params=[], tags=[("mymlflow.source", "training_job")], metrics=[])
    except ApiError:
        pass
    return run.id


def _compute(db: Session, ws_id: str, raw: Any, res: dict[str, Any], pinned: bool) -> dict[str, Any] | None:
    """Managed compute for the job: a pool (asked, or picked for ``spot``), spot and checkpoints.

    ``None`` keeps the bring-your-own placement on the workspace's agents.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise _invalid("compute", "compute must be an object")
    spot = raw.get("spot") or "never"
    if spot not in ("never", "prefer", "require"):
        raise _invalid("compute.spot", "spot must be never, prefer or require")
    ck = raw.get("checkpoint") or {}
    if not isinstance(ck, dict):
        raise _invalid("compute.checkpoint", "checkpoint must be an object")
    s = get_settings()
    interval = _int(ck, "interval_seconds", s.k8s_checkpoint_interval_seconds, 30, 86400,
                    "compute.checkpoint.interval_seconds")
    pool_id = raw.get("pool_id")
    if not pool_id and spot == "never":
        if ck.get("enabled"):
            raise _invalid("compute.checkpoint", "checkpoints need a compute pool")
        return None
    if pinned:
        raise _invalid("compute", "pick machines (agent_ids) or a compute pool, not both")
    from pycaret_server.compute import service as csvc

    if pool_id:
        pool = csvc.usable_pool(db, ws_id, str(pool_id), "training")
        if spot == "require" and not pool.spot:
            raise _invalid("compute.spot", "this pool does not use spot nodes")
    else:
        pool = csvc.pick_pool(db, ws_id, "training", res, spot=spot)
    if not csvc.pool_fits(pool, res):
        raise ApiError(
            status.HTTP_409_CONFLICT, "compute_pool_too_small",
            f"a node of the pool {pool.name!r} has fewer CPUs, less memory or fewer GPUs than the job asks for",
            pool=pool.name,
        )
    return {
        "pool_id": pool.id,
        "spot": spot,
        "checkpoint": {"enabled": bool(ck.get("enabled", pool.spot)), "interval_seconds": interval},
    }


def _queue_nodes(db: Session, job: TrainingJob, agents: list[ComputeAgent]) -> None:
    res = (job.spec or {}).get("resources") or {}
    compute = (job.spec or {}).get("compute")
    if compute:
        # Managed compute: unbound node jobs; the pool scaler places the whole gang at once.
        for rank in range(int(job.nodes or 1)):
            db.add(
                Job(
                    kind=KIND,
                    status="queued",
                    run_id=job.tracking_run_id,
                    payload={"training_job_id": job.id, "node_rank": rank, "attempt": job.attempt},
                    attempts=0,
                    max_attempts=1,
                    queue="pool",
                    correlation_id=job.id,
                    requested_resources={
                        "gpu": int(res.get("gpu_count") or 0),
                        "pool_id": compute["pool_id"],
                        "workspace_id": job.workspace_id,
                        "project_id": job.project_id,
                        "gang": f"{job.id}:{job.attempt}",
                        "gang_size": int(job.nodes or 1),
                    },
                    agent_id=None,
                )
            )
        return
    for rank, agent in enumerate(agents):
        db.add(
            Job(
                kind=KIND,
                status="queued",
                run_id=job.tracking_run_id,
                payload={"training_job_id": job.id, "node_rank": rank, "attempt": job.attempt},
                attempts=0,
                max_attempts=1,
                queue="agent",
                correlation_id=job.id,
                requested_resources={"gpu": int(res.get("gpu_count") or 0)},
                agent_id=agent.id,
            )
        )


def node_jobs(db: Session, job: TrainingJob, attempt: int | None = None) -> list[Job]:
    rows = db.scalars(
        select(Job).where(Job.kind == KIND, Job.correlation_id == job.id).order_by(Job.created_at)
    ).all()
    a = job.attempt if attempt is None else attempt
    return [r for r in rows if int((r.payload or {}).get("attempt") or 0) == a]


def _audit(db: Session, ws_id: str, user_id: str | None, action: str, target: str, payload: dict | None) -> None:
    from pycaret_server.db import AuditLog

    db.add(
        AuditLog(
            workspace_id=ws_id,
            user_id=user_id,
            action=action[:64],
            method="SYSTEM" if user_id is None else "API",
            path=f"training/{action}"[:512],
            target_type="training_job",
            target_id=target,
            status_code=200,
            payload=payload or None,
        )
    )


# ------------------------------------------------------------------------ logs


def system_log(db: Session, job: TrainingJob, text: str, node: int = 0) -> None:
    db.add(
        TrainingJobLog(
            training_job_id=job.id, node=node, attempt=job.attempt, stream="system",
            text=_text(text, 2000), at=_now(),
        )
    )


def add_logs(db: Session, job: TrainingJob, node: int, lines: list[dict[str, Any]]) -> int:
    """Store log lines within the job's caps and the workspace's daily log budget."""
    from pycaret_server.billing.account_limits import claim_log_bytes

    s = get_settings()
    if _LOG_LISTENERS:
        texts = [str(ln.get("text") or "") for ln in lines[:500] if isinstance(ln, dict)]
        _notify(_LOG_LISTENERS, db, job, texts)
    stats = dict((job.spec or {}).get("_log") or {"lines": 0, "bytes": 0})
    kept = 0
    for ln in lines[:500]:
        if not isinstance(ln, dict):
            continue
        text = _text(ln.get("text") or "", 4000)
        stream = ln.get("stream") if ln.get("stream") in ("stdout", "stderr") else "stdout"
        size = len(text) + 32
        if stats["lines"] >= s.dltrain_max_log_lines_per_job or stats["bytes"] + size > s.dltrain_max_log_bytes_per_job:
            if not stats.get("capped"):
                stats["capped"] = True
                system_log(db, job, "log limit reached: later lines are not kept", node)
            break
        if not claim_log_bytes(db, job.workspace_id, size):
            break
        ts = ln.get("ts")
        try:
            at = datetime.fromtimestamp(float(ts), tz=UTC) if ts is not None else _now()
        except (TypeError, ValueError, OverflowError, OSError):
            at = _now()
        db.add(TrainingJobLog(training_job_id=job.id, node=node, attempt=job.attempt, stream=stream,
                              text=text, at=at))
        stats["lines"] += 1
        stats["bytes"] += size
        kept += 1
    spec = dict(job.spec or {})
    spec["_log"] = stats
    job.spec = spec
    return kept


def read_logs(db: Session, job: TrainingJob, after: int, limit: int) -> dict[str, Any]:
    rows = db.scalars(
        select(TrainingJobLog)
        .where(TrainingJobLog.training_job_id == job.id, TrainingJobLog.id > after)
        .order_by(TrainingJobLog.id)
        .limit(limit)
    ).all()
    nxt = rows[-1].id if rows else after
    return {
        "lines": [
            {"seq": r.id, "node": r.node, "stream": r.stream, "text": r.text,
             "at": _aware(r.at).isoformat() if r.at else None}
            for r in rows
        ],
        "next": int(nxt),
        "done": job.status in TERMINAL and len(rows) < limit,
    }


# --------------------------------------------------------------- lifecycle


def revoke_keys(db: Session, job: TrainingJob) -> None:
    ids = list((job.spec or {}).get("_key_ids") or [])
    if job.api_key_id and job.api_key_id not in ids:
        ids.append(job.api_key_id)
    now = _now()
    for kid in ids:
        k = db.get(ApiKey, kid)
        if k is not None and k.revoked_at is None:
            k.revoked_at = now


def _end_run(db: Session, job: TrainingJob, status_name: str) -> None:
    from pycaret_server.db import Run
    from pycaret_server.tracking import service as tsvc

    run = db.get(Run, job.tracking_run_id) if job.tracking_run_id else None
    if run is not None and run.status == "running":
        try:
            tsvc.finish_run(db, run, status_name)
        except Exception:  # noqa: BLE001 - the job's own state matters more
            _log.warning("could not close the tracking run of %s", job.id, exc_info=True)


def finish_job(db: Session, job: TrainingJob, status_name: str, code: str | None = None, error: str | None = None) -> None:
    """Final state for the whole job: nodes stopped, key revoked, tracking run closed."""
    if job.status in TERMINAL:
        return
    now = _now()
    for j in node_jobs(db, job):
        if j.status in ACTIVE:
            j.status = "cancelled"
            j.finished_at = now
            j.locked_by = None
    job.status = status_name
    job.finished_at = now
    if status_name == "succeeded" and (job.spec or {}).get("_checkpoint"):
        from pycaret_server.compute import checkpoints

        checkpoints.purge(db, job)
    if code:
        job.error_code = code
        job.error = _text(error or "", 2000) or None
    revoke_keys(db, job)
    system_log(db, job, f"job {status_name}" + (f": {error}" if error else ""))
    _audit(db, job.workspace_id, None, f"training_job.{status_name}", job.id, {"code": code} if code else None)
    db.commit()
    _end_run(db, job, {"succeeded": "succeeded", "failed": "failed"}.get(status_name, "cancelled"))
    _notify(_FINISH_LISTENERS, db, job)


def node_failed(db: Session, job: TrainingJob, node: Job, code: str, message: str) -> None:
    """A node of the current attempt failed: retry the whole gang or fail the job."""
    if job.status in TERMINAL:
        return
    attempt = int((node.payload or {}).get("attempt") or 0)
    if attempt != job.attempt:
        return  # a node of an older attempt: already handled
    now = _now()
    for j in node_jobs(db, job):
        if j.id != node.id and j.status in ACTIVE:
            j.status = "cancelled"
            j.finished_at = now
            j.locked_by = None
    rank = int((node.payload or {}).get("node_rank") or 0)
    spec0 = job.spec or {}
    preemptions = int(spec0.get("_preemptions") or 0)
    resumable = (
        code == "training_node_preempted"
        and bool(spec0.get("compute"))
        and preemptions < get_settings().k8s_max_preemptions
    )
    if resumable or job.attempt - preemptions <= job.max_retries:
        what = "was preempted; resuming" if resumable else f"failed ({message}); retrying"
        system_log(db, job, f"node {rank} {what}, attempt {job.attempt + 1}", rank)
        revoke_keys(db, job)
        job.attempt += 1
        job.status = "queued"
        spec = dict(job.spec or {})
        spec["_key_ids"] = []
        if resumable:
            spec["_preemptions"] = preemptions + 1
        if spec.get("compute"):
            spec["agent_ids"] = []
        job.spec = spec
        job.api_key_id = None
        agents = [db.get(ComputeAgent, aid) for aid in (job.spec or {}).get("agent_ids") or []]
        _queue_nodes(db, job, [a for a in agents if a is not None])
        db.commit()
        return
    finish_job(db, job, "failed", code, f"node {rank}: {message}")


def cancel(db: Session, job: TrainingJob, user_id: str | None) -> None:
    if job.status in TERMINAL:
        raise ApiError(status.HTTP_409_CONFLICT, "training_job_finished", "this training job already ended")
    _audit(db, job.workspace_id, user_id, "training_job.cancel", job.id, None)
    finish_job(db, job, "cancelled")


def reconcile(db: Session, job: TrainingJob) -> None:
    """After a node finished: the job is done when every node of the attempt succeeded."""
    nodes = node_jobs(db, job)
    if nodes and all(j.status == "succeeded" for j in nodes) and job.status not in TERMINAL:
        from pycaret_server.dltrain import packages

        try:
            packages.register_from_job(db, job)
        except ApiError as exc:
            finish_job(db, job, "failed", "training_package_invalid", str(exc.detail))
            return
        finish_job(db, job, "succeeded")


def sweep(db: Session) -> dict[str, int]:
    """Nodes that went silent, jobs past their timeout, agents removed or long offline."""
    s = get_settings()
    now = _now()
    out = {"lost": 0, "timeout": 0, "offline": 0}
    stale_before = now - timedelta(seconds=s.agent_heartbeat_timeout_seconds)
    for job in db.scalars(select(TrainingJob).where(TrainingJob.status.in_(ACTIVE))).all():
        started = _aware(job.started_at)
        if started is not None and job.status == "running" and (now - started).total_seconds() > job.timeout_seconds:
            finish_job(db, job, "failed", "training_job_timeout", "the job ran longer than its time limit")
            out["timeout"] += 1
            continue
        for node in node_jobs(db, job):
            if job.status in TERMINAL:
                break
            if node.status == "running":
                beat = _aware(node.heartbeat_at or node.locked_at or node.started_at)
                if beat is not None and beat < stale_before:
                    node.status = "failed"
                    node.finished_at = now
                    node.locked_by = None
                    node.error = "the compute agent stopped responding"
                    node_failed(db, job, node, "training_node_lost", "the compute agent stopped responding")
                    out["lost"] += 1
            elif node.status == "queued":
                if node.queue == "pool":
                    continue  # managed compute: the pool scaler binds, expires or re-queues it
                agent = db.get(ComputeAgent, node.agent_id) if node.agent_id else None
                if agent is None or agent.revoked_at is not None:
                    finish_job(db, job, "failed", "training_agent_revoked", "a compute agent of this job was removed")
                    out["offline"] += 1
                    break
                seen = _aware(agent.last_seen_at) or _aware(agent.created_at)
                queued_at = _aware(node.created_at) or now
                if (
                    seen is not None
                    and seen < now - timedelta(seconds=s.agent_queue_timeout_seconds)
                    and queued_at < now - timedelta(seconds=s.agent_queue_timeout_seconds)
                ):
                    finish_job(db, job, "failed", "training_agent_offline",
                               "a compute agent of this job has been offline too long")
                    out["offline"] += 1
                    break
    db.commit()
    return out


# ----------------------------------------------------------------- reading


def get_job(db: Session, job_id: str) -> TrainingJob:
    job = db.get(TrainingJob, job_id)
    if job is None:
        raise not_found()
    return job


def serialise(db: Session, job: TrainingJob) -> dict[str, Any]:
    from pycaret_server.db import ModelPackage, RegisteredModelVersion

    spec = job.spec or {}
    env = db.get(TrainingEnvironment, job.environment_id) if job.environment_id else None
    pkg = db.get(ModelPackage, job.package_id) if job.package_id else None
    rmv = (
        db.get(RegisteredModelVersion, pkg.registered_model_version_id)
        if pkg is not None and pkg.registered_model_version_id
        else None
    )
    nodes = []
    for j in node_jobs(db, job):
        agent = db.get(ComputeAgent, j.agent_id) if j.agent_id else None
        p = j.payload or {}
        nodes.append({
            "rank": int(p.get("node_rank") or 0),
            "job_id": j.id,
            "agent_id": j.agent_id,
            "agent_name": agent.name if agent else None,
            "status": j.status,
            "started_at": _aware(j.started_at).isoformat() if j.started_at else None,
            "finished_at": _aware(j.finished_at).isoformat() if j.finished_at else None,
            "exit_code": p.get("exit_code"),
        })
    nodes.sort(key=lambda n: n["rank"])
    dist = spec.get("distribution") or {"kind": "none", "nodes": 1, "processes_per_node": 1, "master_port": 29500}
    return {
        "id": job.id,
        "workspace_id": job.workspace_id,
        "project_id": job.project_id,
        "name": job.name,
        "status": job.status,
        "source": spec.get("source"),
        "command": spec.get("command"),
        "environment": (
            {"id": env.id, "name": env.name, "version": int(env.version), "kind": env.kind, "gpu": bool(env.gpu)}
            if env else None
        ),
        "inputs": spec.get("inputs") or [],
        "hyperparameters": spec.get("hyperparameters") or {},
        "env": spec.get("env") or {},
        "connection_ids": spec.get("connection_ids") or [],
        "resources": spec.get("resources") or {"cpu": None, "memory_gb": None, "gpu_count": 0, "gpu_type": None},
        "distribution": dist,
        "agent_ids": spec.get("agent_ids") or [],
        "max_retries": int(job.max_retries),
        "attempt": int(job.attempt),
        "timeout_seconds": int(job.timeout_seconds),
        "tracking_run_id": job.tracking_run_id,
        "image": builds.job_image(job),
        "register": spec.get("register"),
        "compute": spec.get("compute"),
        "preemptions": int(spec.get("_preemptions") or 0),
        "checkpoint": _checkpoint_view(spec),
        "package_id": job.package_id,
        "registered_model_id": rmv.registered_model_id if rmv else None,
        "registered_model_version": int(rmv.version) if rmv else None,
        "gpu_hours": round(float(job.gpu_seconds or 0.0) / 3600.0, 3),
        "error_code": job.error_code,
        "error": job.error,
        "retry_of": job.retry_of,
        "created_at": _aware(job.created_at).isoformat() if job.created_at else None,
        "started_at": _aware(job.started_at).isoformat() if job.started_at else None,
        "finished_at": _aware(job.finished_at).isoformat() if job.finished_at else None,
        "created_by": job.created_by,
        "nodes": nodes,
    }


def _checkpoint_view(spec: dict[str, Any]) -> dict[str, Any] | None:
    ck = spec.get("_checkpoint")
    if not isinstance(ck, dict):
        return None
    return {"size_bytes": ck.get("size_bytes"), "at": ck.get("at"), "attempt": ck.get("attempt")}


def retry_body(job: TrainingJob) -> dict[str, Any]:
    spec = job.spec or {}
    dist = spec.get("distribution") or {}
    return {
        "project_id": job.project_id,
        "name": job.name,
        "source": spec.get("source"),
        "command": spec.get("command"),
        "environment_id": job.environment_id,
        "inputs": spec.get("inputs"),
        "hyperparameters": spec.get("hyperparameters"),
        "env": spec.get("env"),
        "connection_ids": spec.get("connection_ids"),
        "resources": spec.get("resources"),
        "distribution": dist,
        "agent_ids": spec.get("agent_ids") if spec.get("pinned") else None,
        "max_retries": job.max_retries,
        "timeout_minutes": max(1, int(job.timeout_seconds) // 60),
        "register": spec.get("register"),
        "compute": spec.get("compute"),
    }


def mark_running(db: Session, job: TrainingJob) -> None:
    if job.status == "queued":
        job.status = "running"
        job.started_at = job.started_at or _now()


def bump_gpu_seconds(db: Session, job: TrainingJob, node: Job, now: datetime) -> None:
    """Charge GPUs x time since the node's last beat (called on every stored heartbeat)."""
    last = _aware(node.heartbeat_at) or _aware(node.started_at)
    if last is None or not job.gpu_count:
        return
    delta = max(0.0, min((now - last).total_seconds(), 600.0))
    db.execute(
        update(TrainingJob)
        .where(TrainingJob.id == job.id)
        .values(gpu_seconds=TrainingJob.gpu_seconds + delta * job.gpu_count)
        .execution_options(synchronize_session=False)
    )
