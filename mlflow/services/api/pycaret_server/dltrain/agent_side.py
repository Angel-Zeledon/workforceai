"""Server side of the agent protocol for training jobs, package serving and batch scoring.

Every function takes the calling agent and re-checks that the job is assigned to it
and belongs to its workspace; anything else answers the same "not found".
Secrets (git token, connection secrets, the job's tracking key) appear only in the
claim answer sent to the pinned agent and are never stored on the job.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.agents import signing
from pycaret_server.agents.auth import AgentPrincipal
from pycaret_server.config import get_settings
from pycaret_server.db import (
    AgentArtifact,
    ApiKey,
    ComputeAgent,
    Connection,
    Dataset,
    DataSource,
    GitRepository,
    Job,
    ModelPackage,
    PackageRequest,
    TrainingCodeBundle,
    TrainingEnvironment,
    TrainingJob,
)
from pycaret_server.dltrain import builds as buildsvc
from pycaret_server.dltrain import jobs as jobsvc
from pycaret_server.dltrain import packages as pkgsvc
from pycaret_server.errors import ApiError

API = "/api/v1/agent/work"
KINDS = (jobsvc.KIND, pkgsvc.SERVE_KIND, pkgsvc.BATCH_KIND)
#: Kind -> capability an agent must report in ``hello`` to receive it.
CAPABILITY_OF = {
    jobsvc.KIND: jobsvc.CAPABILITY,
    pkgsvc.SERVE_KIND: pkgsvc.SERVE_CAPABILITY,
    pkgsvc.BATCH_KIND: pkgsvc.SERVE_CAPABILITY,
}


def _now() -> datetime:
    return datetime.now(UTC)


def not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "agent_job_not_found", "job not found")


def kinds_for(db: Session, agent: AgentPrincipal) -> tuple[str, ...]:
    """The new job kinds this agent said it can run."""
    row = db.get(ComputeAgent, agent.id)
    caps = set(((row.info or {}).get("capabilities") or []) if row is not None else [])
    return tuple(k for k in KINDS if CAPABILITY_OF[k] in caps)


def own_work(db: Session, agent: AgentPrincipal, job_id: str, *, running: bool = True) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.agent_id != agent.id or job.kind not in KINDS:
        raise not_found()
    if _workspace_of(db, job) != agent.workspace_id:
        raise not_found()
    if running and (job.status != "running" or job.locked_by != f"agent:{agent.id}"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "agent_job_not_active",
            "this job is not running on your agent any more",
        )
    return job


def _workspace_of(db: Session, job: Job) -> str | None:
    p = job.payload or {}
    if job.kind == jobsvc.KIND:
        tj = db.get(TrainingJob, str(p.get("training_job_id") or ""))
        return tj.workspace_id if tj else None
    pkg = db.get(ModelPackage, str(p.get("package_id") or ""))
    return pkg.workspace_id if pkg else None


def _signed(agent: AgentPrincipal, job: Job, resource: str) -> str:
    return signing.sign_path(f"{API}/{job.id}/files/{resource}", agent.id, job.id, resource)


def _upload_url(agent: AgentPrincipal, job: Job, kind: str) -> str:
    return signing.sign_path(f"{API}/{job.id}/uploads/{kind}", agent.id, job.id, f"upload:{kind}")


# ----------------------------------------------------------------- describe


def describe(db: Session, agent: AgentPrincipal, job: Job) -> dict[str, Any]:
    """The claim answer for a new-kind job (already marked running by the claim)."""
    if job.kind == jobsvc.KIND:
        return _describe_train(db, agent, job)
    return _describe_package(db, agent, job)


def _env_payload(env: TrainingEnvironment | None) -> dict[str, Any] | None:
    if env is None:
        return None
    return {"id": env.id, "name": env.name, "version": int(env.version), "kind": env.kind,
            "spec": env.spec, "python_version": env.python_version, "spec_hash": env.spec_hash,
            "gpu": bool(env.gpu)}


def _train_env(db: Session, tj: TrainingJob) -> dict[str, Any] | None:
    """The job's environment, plus the workspace registry (credentials, known image) when one is set."""
    from pycaret_server.dltrain import registry as regsvc

    env = db.get(TrainingEnvironment, tj.environment_id) if tj.environment_id else None
    out = _env_payload(env)
    if out is not None:
        reg = regsvc.claim_payload(db, env)
        if reg is not None:
            out["registry"] = reg
    return out


def _env_name(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", text.upper()).strip("_")[:40] or "CONN"


def _connections(db: Session, ws_id: str, ids: list[str]) -> dict[str, str]:
    """``MLFLOW_CONN_<NAME>_<FIELD>`` variables of the job's connections (secret included)."""
    from pycaret_server.api.connections import decrypt_workspace_secret

    out: dict[str, str] = {}
    for cid in ids:
        c = db.get(Connection, cid)
        if c is None or c.workspace_id != ws_id:
            continue
        base = f"MLFLOW_CONN_{_env_name(c.name)}"
        out[f"{base}_KIND"] = c.kind
        for k, v in (c.config or {}).items():
            if isinstance(v, (str, int, float, bool)) and len(str(v)) <= 2048:
                out[f"{base}_{_env_name(str(k))}"] = str(v)
        secret = decrypt_workspace_secret(db, c.secret_id, ws_id)
        if secret:
            out[f"{base}_SECRET"] = secret
    return out


def _mint_job_key(db: Session, tj: TrainingJob, rank: int) -> str | None:
    """A ``track``-only key bound to the workspace, valid until the job's deadline."""
    from datetime import timedelta

    from pycaret_server.api.api_keys import _mint_token

    if not tj.created_by or not tj.tracking_run_id:
        return None
    plaintext, prefix, token_hash = _mint_token()
    key = ApiKey(
        name=f"training job {tj.name[:60]} node {rank}",
        token_hash=token_hash,
        prefix=prefix,
        user_id=tj.created_by,
        workspace_id=tj.workspace_id,
        expires_at=_now() + timedelta(seconds=int(tj.timeout_seconds) + 3600),
        scopes=["track"],
    )
    db.add(key)
    db.flush()
    spec = dict(tj.spec or {})
    spec["_key_ids"] = [*(spec.get("_key_ids") or []), key.id]
    tj.spec = spec
    if rank == 0:
        tj.api_key_id = key.id
    return plaintext


def _describe_train(db: Session, agent: AgentPrincipal, job: Job) -> dict[str, Any]:
    from pycaret_server.api.connections import decrypt_workspace_secret

    p = job.payload or {}
    tj = db.get(TrainingJob, str(p.get("training_job_id") or ""))
    if tj is None or tj.workspace_id != agent.workspace_id:
        raise not_found()
    if tj.status in jobsvc.TERMINAL or int(p.get("attempt") or 0) != tj.attempt:
        raise ApiError(status.HTTP_409_CONFLICT, "agent_job_unusable", "the training job already ended")
    spec = tj.spec or {}
    rank = int(p.get("node_rank") or 0)
    src = spec.get("source") or {}
    if src.get("kind") == "git":
        repo = db.get(GitRepository, str(src.get("repository_id") or ""))
        if repo is None or repo.workspace_id != tj.workspace_id:
            raise ApiError(status.HTTP_409_CONFLICT, "agent_job_unusable", "the git repository was removed")
        source = {"kind": "git", "url": repo.url, "ref": src.get("ref"), "subdir": src.get("subdir") or "",
                  "token": decrypt_workspace_secret(db, repo.secret_id, tj.workspace_id)}
    else:
        b = db.get(TrainingCodeBundle, str(src.get("bundle_id") or ""))
        if b is None or b.workspace_id != tj.workspace_id:
            raise ApiError(status.HTTP_409_CONFLICT, "agent_job_unusable", "the uploaded code was removed")
        source = {"kind": "upload", "url": _signed(agent, job, "code"), "archive": b.archive,
                  "sha256": b.sha256, "subdir": src.get("subdir") or ""}
    dist = dict(spec.get("distribution") or {})
    if dist.get("kind") == "torchrun":
        first = db.get(ComputeAgent, (spec.get("agent_ids") or [agent.id])[0])
        dist["master_addr"] = ((first.info or {}).get("advertise_addr") if first else None) or "127.0.0.1"
        dist["node_rank"] = rank
    s = get_settings()
    token = _mint_job_key(db, tj, rank)
    jobsvc.mark_running(db, tj)
    jobsvc.system_log(db, tj, f"node {rank} started on {agent.name}", rank)
    jobsvc._audit(db, tj.workspace_id, None, "training_job.node_claim", tj.id,  # noqa: SLF001
                  {"agent_id": agent.id, "rank": rank, "attempt": tj.attempt})
    db.commit()
    out: dict[str, Any] = {
        "kind": jobsvc.KIND,
        "job_id": job.id,
        "training_job_id": tj.id,
        "name": tj.name,
        "attempt": int(tj.attempt),
        "node_rank": rank,
        "nodes": int(tj.nodes),
        "command": spec.get("command"),
        "source": source,
        "environment": _train_env(db, tj),
        "inputs": [
            {"name": i["name"], "url": _signed(agent, job, f"input:{i['name']}"), "format": _input_format(db, i)}
            for i in spec.get("inputs") or []
        ],
        "hyperparameters": spec.get("hyperparameters") or {},
        "env": spec.get("env") or {},
        "connections": _connections(db, tj.workspace_id, list(spec.get("connection_ids") or [])),
        "resources": spec.get("resources") or {},
        "distribution": dist,
        "tracking": {"run_id": tj.tracking_run_id, "token": token},
        "timeout_seconds": int(tj.timeout_seconds),
        "heartbeat_interval_seconds": max(5, s.agent_heartbeat_timeout_seconds // 6),
        "lease_seconds": s.agent_heartbeat_timeout_seconds,
        "uploads": (
            {"package": {"url": _upload_url(agent, job, "package"), "max_bytes": s.dltrain_max_package_bytes}}
            if rank == 0 else {}
        ),
    }
    from pycaret_server.compute import checkpoints

    ck = checkpoints.claim_info(tj, rank)
    if ck is not None:
        out["checkpoint"] = ck
    return out


def _input_format(db: Session, item: dict[str, Any]) -> str:
    uri = ""
    if item.get("kind") == "dataset":
        d = db.get(Dataset, item.get("id"))
        uri = (d.snapshot_uri or "") if d else ""
    else:
        ds = db.get(DataSource, item.get("id"))
        uri = str((ds.config or {}).get("path") or "") if ds else ""
    low = uri.lower()
    for ext in ("parquet", "xlsx", "json", "jsonl", "tsv"):
        if low.endswith("." + ext):
            return ext
    return "csv"


def _describe_package(db: Session, agent: AgentPrincipal, job: Job) -> dict[str, Any]:
    p = job.payload or {}
    pkg = db.get(ModelPackage, str(p.get("package_id") or ""))
    if pkg is None or pkg.workspace_id != agent.workspace_id:
        raise not_found()
    s = get_settings()
    env_id = p.get("environment_id") or pkg.environment_id
    env = db.get(TrainingEnvironment, env_id) if env_id else None
    if env is not None and env.workspace_id != pkg.workspace_id:
        env = None
    manifest = {k: v for k, v in (pkg.manifest or {}).items() if not k.startswith("_")}
    out: dict[str, Any] = {
        "kind": job.kind,
        "job_id": job.id,
        "package_id": pkg.id,
        "package": {"url": _signed(agent, job, "package"), "archive": pkg.archive, "sha256": pkg.sha256,
                    "manifest": manifest, "filename": (pkg.manifest or {}).get("_filename")},
        "environment": _env_payload(env),
        "gpu": bool(p.get("gpu")),
        "heartbeat_interval_seconds": max(5, s.agent_heartbeat_timeout_seconds // 6),
        "lease_seconds": s.agent_heartbeat_timeout_seconds,
    }
    if job.kind == pkgsvc.BATCH_KIND:
        inp = p.get("input") or {}
        out["input"] = {"url": _signed(agent, job, "batch-input"), "format": _input_format(db, inp)}
        out["uploads"] = {"output": {"url": _upload_url(agent, job, "batch_output"),
                                     "max_bytes": s.dltrain_max_package_bytes}}
        out["max_rows"] = 5_000_000
    else:
        out["predict_timeout_seconds"] = s.dltrain_predict_timeout_seconds
        out["max_rows"] = s.dltrain_predict_max_rows
    return out


def unusable(db: Session, job: Job, message: str) -> None:
    """A claimed new-kind job could not be described: end it with a coded reason."""
    job.status = "failed"
    job.error = message[:2000]
    job.finished_at = _now()
    job.locked_by = None
    if job.kind == jobsvc.KIND:
        tj = db.get(TrainingJob, str((job.payload or {}).get("training_job_id") or ""))
        if tj is not None:
            jobsvc.node_failed(db, tj, job, "training_job_unusable", message)
    elif job.kind == pkgsvc.SERVE_KIND:
        pkg = db.get(ModelPackage, str((job.payload or {}).get("package_id") or ""))
        if pkg is not None and pkg.serving_job_id == job.id:
            pkg.serving_status, pkg.serving_error = "failed", message[:300]
    db.commit()


# ------------------------------------------------------------------- files


def open_file(db: Session, agent: AgentPrincipal, job_id: str, resource: str):
    """``(file object, media type)`` of a signed download; the resource is looked up from the job."""
    from pycaret_server.storage import get_object_store

    job = own_work(db, agent, job_id)
    p = job.payload or {}
    store = get_object_store()
    if job.kind == jobsvc.KIND:
        tj = db.get(TrainingJob, str(p.get("training_job_id") or ""))
        spec = (tj.spec or {}) if tj else {}
        if resource == "code":
            src = spec.get("source") or {}
            b = db.get(TrainingCodeBundle, str(src.get("bundle_id") or ""))
            if src.get("kind") != "upload" or b is None or b.workspace_id != agent.workspace_id:
                raise not_found()
            return store.open(b.stored_path), "application/octet-stream"
        if resource.startswith("input:"):
            name = resource.split(":", 1)[1]
            item = next((i for i in spec.get("inputs") or [] if i.get("name") == name), None)
            if item is None:
                raise not_found()
            return _open_input(db, agent.workspace_id, item), "application/octet-stream"
        raise not_found()
    pkg = db.get(ModelPackage, str(p.get("package_id") or ""))
    if pkg is None or pkg.workspace_id != agent.workspace_id:
        raise not_found()
    if resource == "package":
        return store.open(pkg.stored_path), "application/octet-stream"
    if resource == "batch-input" and job.kind == pkgsvc.BATCH_KIND:
        return _open_input(db, agent.workspace_id, p.get("input") or {}), "application/octet-stream"
    raise not_found()


def _open_input(db: Session, ws_id: str, item: dict[str, Any]):
    from pycaret_server.datasources.uploads import authorize_upload, open_upload
    from pycaret_server.storage import get_object_store

    if item.get("kind") == "dataset":
        d = db.get(Dataset, item.get("id"))
        if d is None or d.workspace_id != ws_id or not d.snapshot_uri:
            raise not_found()
        return get_object_store().open(d.snapshot_uri)
    ds = db.get(DataSource, item.get("id"))
    path = str((ds.config or {}).get("path") or "") if ds else ""
    if ds is None or ds.workspace_id != ws_id or not path or not authorize_upload(path, ws_id, db=db):
        raise not_found()
    return open_upload({"path": path}, workspace_id=ws_id, db=db)


# --------------------------------------------------------------- heartbeat


def heartbeat(db: Session, agent: AgentPrincipal, job_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Extend the lease, charge GPU time, report ``cancel`` when the work was stopped."""
    s = get_settings()
    job = own_work(db, agent, job_id, running=False)
    if job.status != "running" or job.locked_by != f"agent:{agent.id}":
        return {"cancel": True, "status": job.status}
    now = _now()
    p = job.payload or {}
    if job.kind == jobsvc.KIND:
        tj = db.get(TrainingJob, str(p.get("training_job_id") or ""))
        if tj is None or tj.status in jobsvc.TERMINAL or int(p.get("attempt") or 0) != tj.attempt:
            return {"cancel": True, "status": "cancelled"}
        if body.get("image"):
            buildsvc.record(db, tj, agent.id, body["image"])
        if body.get("registry_deleted") or body.get("registry_delete_failed"):
            buildsvc.record_registry_deletes(db, tj, body)
        last = job.heartbeat_at
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        if last is not None and (now - last).total_seconds() < s.agent_min_heartbeat_seconds:
            return {"cancel": False, "status": job.status}
        jobsvc.bump_gpu_seconds(db, tj, job, now)
    else:
        pkg = db.get(ModelPackage, str(p.get("package_id") or ""))
        if pkg is None:
            return {"cancel": True, "status": "cancelled"}
        if job.kind == pkgsvc.SERVE_KIND:
            if pkg.serving_job_id != job.id:
                return {"cancel": True, "status": "cancelled"}
            if body.get("ready") and pkg.serving_status == "starting":
                pkg.serving_status = "ready"
    job.heartbeat_at = now
    job.locked_at = now
    db.commit()
    return {"cancel": False, "status": job.status}


def post_logs(db: Session, agent: AgentPrincipal, job_id: str, lines: list[dict[str, Any]]) -> int:
    job = own_work(db, agent, job_id)
    if job.kind != jobsvc.KIND:
        return 0
    p = job.payload or {}
    tj = db.get(TrainingJob, str(p.get("training_job_id") or ""))
    if tj is None or tj.status in jobsvc.TERMINAL:
        return 0
    n = jobsvc.add_logs(db, tj, int(p.get("node_rank") or 0), lines)
    db.commit()
    return n


# ------------------------------------------------------------------ uploads


def check_upload(db: Session, agent: AgentPrincipal, job_id: str, kind: str, length: int) -> Job:
    from pycaret_server.billing.plans import check_storage_left

    job = own_work(db, agent, job_id)
    allowed = {jobsvc.KIND: "package", pkgsvc.BATCH_KIND: "batch_output"}.get(job.kind)
    if kind != allowed:
        raise not_found()
    if job.kind == jobsvc.KIND and int((job.payload or {}).get("node_rank") or 0) != 0:
        raise not_found()
    cap = get_settings().dltrain_max_package_bytes
    if length > cap:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "agent_upload_too_large",
            "the upload is too large",
            max_bytes=cap,
        )
    check_storage_left(db, agent.workspace_id, adding=length)
    return job


def store_upload(db: Session, agent: AgentPrincipal, job_id: str, kind: str, fh: Any, sha: str, size: int) -> dict[str, Any]:
    """Keep the upload under the quarantine prefix. A package is listed and its manifest checked."""
    from pycaret_server.agents.trust import quarantine_key
    from pycaret_server.dltrain import package as fmt
    from pycaret_server.storage import get_object_store

    job = own_work(db, agent, job_id)
    s = get_settings()
    if kind == "package":
        fh.seek(0)
        info = fmt.inspect_archive(
            fh, max_files=s.dltrain_max_bundle_files, max_unpacked=s.dltrain_max_package_bytes * 4,
            manifest_cap=s.dltrain_max_manifest_bytes,
        )
        if info.manifest is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "model_package_invalid",
                f"the model package is not valid: {fmt.MANIFEST_NAME} is missing",
                reason="manifest missing",
            )
        fmt.check_manifest(info.manifest, info.members)
    import uuid

    fh.seek(0)
    folder = str((job.payload or {}).get("training_job_id") or (job.payload or {}).get("package_id") or job.id)
    uri = get_object_store().put_file(
        quarantine_key(agent.workspace_id, folder, f"{kind}-{uuid.uuid4().hex[:12]}.bin"), fh
    )
    for old in db.scalars(select(AgentArtifact).where(AgentArtifact.job_id == job.id, AgentArtifact.kind == kind)).all():
        try:
            get_object_store().delete(old.stored_path)
        except Exception:  # noqa: BLE001
            pass
        db.delete(old)
    art = AgentArtifact(
        workspace_id=agent.workspace_id, agent_id=agent.id, job_id=job.id, trial_id=None, kind=kind,
        status="quarantined", stored_path=uri, sha256=sha, size_bytes=size,
    )
    db.add(art)
    db.commit()
    return {"artifact_id": art.id, "sha256": sha, "size_bytes": size}


# ------------------------------------------------------------------- finish


def finish(db: Session, agent: AgentPrincipal, job_id: str, body: dict[str, Any]) -> dict[str, Any]:
    job = own_work(db, agent, job_id, running=False)
    if job.status in ("succeeded", "failed", "cancelled") and job.locked_by is None:
        return {"ok": True, "already_finished": True}
    if job.status != "running" or job.locked_by != f"agent:{agent.id}":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "agent_job_not_active",
            "this job is not running on your agent any more",
        )
    ok = body.get("status") == "succeeded"
    now = _now()
    p = dict(job.payload or {})
    exit_code = body.get("exit_code")
    if isinstance(exit_code, int) and not isinstance(exit_code, bool) and -1024 < exit_code < 1024:
        p["exit_code"] = exit_code
    if isinstance(body.get("rows"), int) and not isinstance(body.get("rows"), bool):
        p["rows"] = max(0, int(body["rows"]))
    error = "".join(ch for ch in str(body.get("error") or "") if ch.isprintable())[:500]
    db.execute(
        update(Job)
        .where(Job.id == job.id, Job.status == "running")
        .values(status="succeeded" if ok else "failed", finished_at=now, locked_by=None,
                error=None if ok else (error or "failed"), payload=p)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.expire_all()
    job = db.get(Job, job.id)
    assert job is not None
    if job.kind == jobsvc.KIND:
        tj = db.get(TrainingJob, str(p.get("training_job_id") or ""))
        if tj is not None:
            if body.get("image"):
                buildsvc.record(db, tj, agent.id, body["image"])
                db.refresh(tj)
            if body.get("registry_deleted") or body.get("registry_delete_failed"):
                buildsvc.record_registry_deletes(db, tj, body)
            if tj.gpu_count and job.heartbeat_at is not None:
                jobsvc.bump_gpu_seconds(db, tj, job, now)
                db.commit()
                db.refresh(tj)
            if ok:
                jobsvc.reconcile(db, tj)
            elif body.get("reason") == "preempted" and job.queue == "pool":
                # A pool node told us its pod is being taken away (spot reclaim / eviction):
                # resumable, it does not use one of the job's retries.
                jobsvc.node_failed(db, tj, job, "training_node_preempted", "the node was preempted")
            else:
                code = "training_command_failed" if "exit_code" in p else "training_node_failed"
                jobsvc.node_failed(db, tj, job, code,
                                   f"exit code {p['exit_code']}" if "exit_code" in p else (error or "failed"))
    elif job.kind == pkgsvc.SERVE_KIND:
        pkg = db.get(ModelPackage, str(p.get("package_id") or ""))
        if pkg is not None and pkg.serving_job_id == job.id:
            pkgsvc.stop(db, pkg, None if ok else (error or "the compute agent stopped serving"))
    else:
        if not ok:
            for art in db.scalars(select(AgentArtifact).where(AgentArtifact.job_id == job.id)).all():
                db.delete(art)
            db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ serving


def next_requests(db: Session, agent: AgentPrincipal, job_id: str, limit: int = 8) -> list[dict[str, Any]] | None:
    """Pending predictions for the serving job (taken atomically); ``None`` means stop."""
    job = own_work(db, agent, job_id, running=False)
    if job.kind != pkgsvc.SERVE_KIND:
        raise not_found()
    if job.status != "running":
        return None
    now = _now()
    out = []
    rows = db.scalars(
        select(PackageRequest)
        .where(PackageRequest.job_id == job.id, PackageRequest.status == "pending")
        .order_by(PackageRequest.created_at)
        .limit(limit)
    ).all()
    for r in rows:
        exp = r.expires_at if r.expires_at.tzinfo else r.expires_at.replace(tzinfo=UTC)
        if exp < now:
            db.delete(r)
            continue
        res = db.execute(
            update(PackageRequest)
            .where(PackageRequest.id == r.id, PackageRequest.status == "pending")
            .values(status="taken")
            .execution_options(synchronize_session=False)
        )
        if res.rowcount:
            out.append({"id": r.id, "rows": (r.payload or {}).get("rows") or []})
    db.commit()
    return out


def answer(db: Session, agent: AgentPrincipal, job_id: str, request_id: str, body: dict[str, Any]) -> None:
    job = own_work(db, agent, job_id, running=False)
    r = db.get(PackageRequest, request_id)
    if r is None or r.job_id != job.id:
        raise not_found()
    preds = body.get("predictions")
    from pycaret_server.agents.service import _bounded

    if isinstance(preds, list):
        r.response = {"predictions": _bounded(preds, "predictions")}
        r.status = "done"
    else:
        r.response = {"error": "".join(ch for ch in str(body.get("error") or "failed") if ch.isprintable())[:300]}
        r.status = "failed"
    db.commit()


def sweep(db: Session) -> None:
    """Serving / batch jobs whose agent went silent; expired relayed predictions."""
    from datetime import timedelta

    s = get_settings()
    stale = _now() - timedelta(seconds=s.agent_heartbeat_timeout_seconds)
    for job in db.scalars(
        select(Job).where(Job.kind.in_((pkgsvc.SERVE_KIND, pkgsvc.BATCH_KIND)), Job.status == "running")
    ).all():
        beat = job.heartbeat_at or job.locked_at or job.started_at
        if beat is not None and beat.tzinfo is None:
            beat = beat.replace(tzinfo=UTC)
        if beat is not None and beat < stale:
            job.status, job.finished_at, job.locked_by = "failed", _now(), None
            job.error = "the compute agent stopped responding"
            pkg = db.get(ModelPackage, str((job.payload or {}).get("package_id") or ""))
            if pkg is not None and pkg.serving_job_id == job.id:
                pkg.serving_status, pkg.serving_error = "failed", "the compute agent stopped responding"
    for r in db.scalars(select(PackageRequest).where(PackageRequest.expires_at < _now() - timedelta(minutes=5))).all():
        db.delete(r)
    db.commit()
    jobsvc.sweep(db)
