"""Model packages: register (from a job or an import), serve on an agent, relay predictions.

The package bytes stay under the agent quarantine prefix. The server stores the
manifest it validated and never loads a model file; the only exception is an ONNX
graph, which goes through the existing sandboxed ONNX path to become a server model.
"""

from __future__ import annotations

import asyncio
import hashlib
import pickle
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.agents.trust import quarantine_key
from pycaret_server.config import get_settings
from pycaret_server.db import (
    AgentArtifact,
    ComputeAgent,
    Job,
    ModelPackage,
    PackageRequest,
    Pipeline,
    RegisteredModel,
    RegisteredModelVersion,
    TrainingJob,
    Workspace,
)
from pycaret_server.dltrain import mlmodel
from pycaret_server.dltrain import package as fmt
from pycaret_server.errors import ApiError

SERVE_KIND = "pkg_serve"
BATCH_KIND = "pkg_batch"
SERVE_CAPABILITY = "pkg_serve"


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


def not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "model_package_not_found", "model package not found")


def get_package(db: Session, package_id: str) -> ModelPackage:
    p = db.get(ModelPackage, package_id)
    if p is None:
        raise not_found()
    return p


# ------------------------------------------------------------------ serialise


def serialise(db: Session, p: ModelPackage) -> dict[str, Any]:
    m = p.manifest or {}
    rmv = db.get(RegisteredModelVersion, p.registered_model_version_id) if p.registered_model_version_id else None
    agent = db.get(ComputeAgent, p.serving_agent_id) if p.serving_agent_id else None
    sizes = m.get("_sizes") or {}
    return {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "name": p.name,
        "flavor": p.flavor,
        "framework": p.framework,
        "framework_version": p.framework_version,
        "signature": m.get("signature"),
        "requirements": m.get("requirements") or [],
        "source_format": (m.get("options") or {}).get("source"),
        "files": [{"path": f, "size": int(sizes.get(f, 0))} for f in (m.get("files") or [])],
        "size_bytes": int(p.size_bytes),
        "sha256": p.sha256,
        "gpu": bool(p.gpu),
        "environment_id": p.environment_id,
        "origin": p.origin,
        "training_job_id": p.training_job_id,
        "registered_model_id": rmv.registered_model_id if rmv else None,
        "registered_model_version": int(rmv.version) if rmv else None,
        "server_model_id": p.server_model_id,
        "serving": {
            "status": p.serving_status,
            "agent_id": p.serving_agent_id,
            "agent_name": agent.name if agent else None,
            "gpu": bool(p.serving_gpu),
            "job_id": p.serving_job_id,
            "error": p.serving_error,
        },
        "created_at": _iso(p.created_at),
        "created_by": p.created_by,
    }


# ------------------------------------------------------------------- register


def _registry_version(
    db: Session, ws_id: str, user_id: str | None, name: str, description: str | None,
    p: ModelPackage, run_id: str | None, project_id: str | None,
) -> RegisteredModelVersion:
    """A new registry version for the package (the model is created on first use)."""
    model = db.scalar(
        select(RegisteredModel).where(RegisteredModel.workspace_id == ws_id, RegisteredModel.name == name)
    )
    if model is None:
        if user_id is None:
            raise ApiError(status.HTTP_404_NOT_FOUND, "registered_model_not_found", "registered model not found")
        model = RegisteredModel(
            workspace_id=ws_id, project_id=project_id, name=name, description=description,
            tags=["code", p.flavor], owner_user_id=user_id, created_by=user_id,
        )
        db.add(model)
        db.flush()
    last = db.scalar(
        select(func.coalesce(func.max(RegisteredModelVersion.version), 0)).where(
            RegisteredModelVersion.registered_model_id == model.id
        )
    )
    v = RegisteredModelVersion(
        registered_model_id=model.id,
        version=int(last or 0) + 1,
        run_id=run_id,
        stored_path=p.stored_path,
        sha256=p.sha256,
        size_bytes=min(int(p.size_bytes), 2**31 - 1),
        params={"_package": {"id": p.id, "flavor": p.flavor, "framework": p.framework,
                             "gpu": bool(p.gpu), "origin": p.origin}},
        status="staging",
        promoted_by=user_id,
        promoted_at=_now(),
        notes=description,
    )
    db.add(v)
    db.flush()
    from pycaret_server import validation

    if model.current_version_id is None and validation.may_become_current(
        db, workspace_id=ws_id, version=v, actor_id=user_id, action="package_register", label=name,
        open_request_note="Registered from a training job or an imported model.",
    ):
        model.current_version_id = v.id
    return v


def register_from_job(db: Session, job: TrainingJob) -> ModelPackage | None:
    """Turn the package rank 0 uploaded into a ``ModelPackage`` (and a registry version)."""
    if job.package_id:
        return db.get(ModelPackage, job.package_id)
    rank0 = [j for j in _nodes(db, job) if int((j.payload or {}).get("node_rank") or 0) == 0]
    art = None
    if rank0:
        art = db.scalar(
            select(AgentArtifact).where(AgentArtifact.job_id == rank0[0].id, AgentArtifact.kind == "package")
        )
    register = (job.spec or {}).get("register") or None
    if art is None:
        if register:
            from pycaret_server.dltrain.jobs import system_log

            system_log(db, job, "no model package in the output folder: nothing was registered")
        return None
    manifest, sizes = _manifest_of_stored(art.stored_path)
    env_id = job.environment_id
    p = ModelPackage(
        workspace_id=job.workspace_id,
        name=(register or {}).get("name") or job.name,
        flavor=manifest["flavor"],
        framework=fmt.FRAMEWORK_OF.get(manifest["flavor"]),
        framework_version=manifest.get("framework_version"),
        manifest={**manifest, "_sizes": sizes},
        stored_path=art.stored_path,
        archive="tar",
        sha256=art.sha256,
        size_bytes=int(art.size_bytes),
        gpu=bool(manifest.get("gpu")),
        environment_id=env_id,
        origin="training_job",
        training_job_id=job.id,
        created_by=job.created_by,
    )
    db.add(p)
    db.flush()
    db.delete(art)  # the package row now owns (and counts) the stored file
    if register:
        v = _registry_version(db, job.workspace_id, job.created_by, register["name"],
                              register.get("description"), p, job.tracking_run_id, job.project_id)
        p.registered_model_version_id = v.id
    job.package_id = p.id
    db.commit()
    return p


def _nodes(db: Session, job: TrainingJob) -> list[Job]:
    from pycaret_server.dltrain.jobs import node_jobs

    return node_jobs(db, job)


def _manifest_of_stored(uri: str) -> tuple[dict[str, Any], dict[str, int]]:
    """Read and check the manifest inside a stored package archive (listing + JSON only)."""
    import tempfile

    from pycaret_server.storage import get_object_store

    s = get_settings()
    with tempfile.TemporaryFile() as tmp:
        with get_object_store().open(uri) as src:
            while chunk := src.read(1 << 20):
                tmp.write(chunk)
        info = fmt.inspect_archive(
            tmp, max_files=s.dltrain_max_bundle_files, max_unpacked=s.dltrain_max_package_bytes * 4,
            manifest_cap=s.dltrain_max_manifest_bytes,
        )
    if info.manifest is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "model_package_invalid",
            f"the model package is not valid: {fmt.MANIFEST_NAME} is missing",
            reason="manifest missing",
        )
    return fmt.check_manifest(info.manifest, info.members), info.sizes


def import_model(
    db: Session, user: Any, ws_id: str, *, name: str, flavor: str | None, filename: str,
    tmp_path: str, size: int, sha: str, signature_raw: str | None, gpu: bool, register: bool,
    environment_id: str | None = None,
) -> ModelPackage:
    """Keep an externally trained model as a package. The file is stored, never opened.

    An archive is listed (not extracted); a single file only has its name checked.
    """
    from pycaret_server.model_names import clean_model_name
    from pycaret_server.storage import get_object_store

    s = get_settings()
    clean_name = clean_model_name(name)
    env_id = _environment_id(db, ws_id, environment_id)
    lower = filename.lower()
    is_archive = lower.endswith(fmt.ARCHIVE_EXTENSIONS)
    signature = fmt.read_signature_param(signature_raw)
    sizes: dict[str, int] = {}
    with open(tmp_path, "rb") as fh:
        if is_archive:
            info = fmt.inspect_archive(
                fh, max_files=s.dltrain_max_bundle_files, max_unpacked=s.dltrain_max_package_bytes * 4,
                manifest_cap=s.dltrain_max_manifest_bytes,
            )
            ml_root = mlmodel.find_root(info.members) if info.manifest is None else None
            if info.manifest is not None:
                manifest = fmt.check_manifest(info.manifest, info.members)
            elif ml_root is not None and (not flavor or flavor == "mlflow"):
                # a model folder in the open MLflow format: read its MLmodel file (no code is run)
                doc = mlmodel.parse(mlmodel.read_member(fh, f"{ml_root}/MLmodel".lstrip("/")) or b"")
                manifest = mlmodel.manifest_from_mlmodel(
                    doc, info.members, ml_root, mlmodel.requirements_member(fh, ml_root)
                )
                if signature is not None:
                    manifest["signature"] = fmt.check_signature(signature)
            else:
                manifest = fmt.manifest_for_import(
                    flavor=str(flavor or ""), filename=filename, info=info, signature=signature, gpu=gpu
                )
            sizes = info.sizes
            archive = "tar" if info.kind == "tar" else "zip"
        else:
            manifest = fmt.manifest_for_import(
                flavor=str(flavor or ""), filename=filename, info=None, signature=signature, gpu=gpu
            )
            sizes = {manifest["files"][0]: size}
            archive = "file"
        if signature is not None and manifest.get("signature") is None:
            manifest["signature"] = fmt.check_signature(signature)
        from pycaret_server.billing.plans import check_storage_left

        check_storage_left(db, ws_id, adding=size)
        fh.seek(0)
        ext = {"tar": "tar", "zip": "zip"}.get(archive, "bin")
        uri = get_object_store().put_file(quarantine_key(ws_id, "imports", f"{uuid.uuid4().hex}.{ext}"), fh)
    p = ModelPackage(
        workspace_id=ws_id,
        name=clean_name,
        flavor=manifest["flavor"],
        framework=fmt.FRAMEWORK_OF.get(manifest["flavor"]),
        framework_version=manifest.get("framework_version"),
        manifest={**manifest, "_sizes": sizes, "_filename": "".join(ch for ch in filename if ch.isprintable())[:200]},
        stored_path=uri,
        archive=archive,
        sha256=sha,
        size_bytes=size,
        gpu=bool(manifest.get("gpu")) or gpu,
        environment_id=env_id,
        origin="import",
        created_by=user.id,
    )
    db.add(p)
    db.flush()
    if register:
        v = _registry_version(db, ws_id, user.id, clean_name, None, p, None, None)
        p.registered_model_version_id = v.id
    db.commit()
    db.refresh(p)
    return p


# --------------------------------------------------------------------- serving


def _pick_serving_agent(db: Session, ws_id: str, agent_id: str | None, gpu: bool) -> ComputeAgent:
    from pycaret_server.agents.auth import status_of

    if agent_id:
        a = db.get(ComputeAgent, agent_id)
        if a is None or a.workspace_id != ws_id or a.revoked_at is not None:
            raise ApiError(status.HTTP_404_NOT_FOUND, "compute_agent_not_found", "compute agent not found")
        cands = [a]
    else:
        cands = list(db.scalars(
            select(ComputeAgent).where(ComputeAgent.workspace_id == ws_id, ComputeAgent.revoked_at.is_(None))
        ).all())
        cands = [a for a in cands if status_of(a) == "online"]
    ok = [
        a for a in cands
        if SERVE_CAPABILITY in ((a.info or {}).get("capabilities") or [])
        and (not gpu or (a.info or {}).get("gpus"))
    ]
    if not ok:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "package_no_serving_agent",
            "no online compute agent can serve this model"
            + (" on a GPU" if gpu else ""),
            gpu=gpu,
        )
    return ok[0]


def _environment_id(db: Session, ws_id: str, env_id: str | None) -> str | None:
    """An environment of the workspace a package runs in (checked), or None."""
    if not env_id:
        return None
    from pycaret_server.dltrain.environments import get_env

    env = get_env(db, env_id, ws_id)
    if env.archived_at is not None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "training_environment_invalid",
            "this environment version is archived",
            field="environment_id",
            reason="archived",
        )
    return env.id


def serve(db: Session, p: ModelPackage, agent_id: str | None, gpu: bool, environment_id: str | None = None) -> None:
    """Queue serving on an agent; the model runs in ``environment_id``, else the package's own one."""
    if p.serving_status in ("starting", "ready"):
        raise ApiError(status.HTTP_409_CONFLICT, "package_already_serving", "this model is already being served")
    env_id = _environment_id(db, p.workspace_id, environment_id) or p.environment_id
    agent = _pick_serving_agent(db, p.workspace_id, agent_id, gpu)
    job = Job(
        kind=SERVE_KIND, status="queued", run_id=None,
        payload={"package_id": p.id, "gpu": gpu, "environment_id": env_id}, attempts=0, max_attempts=1,
        queue="agent",
        correlation_id=p.id, requested_resources={"gpu": 1 if gpu else 0}, agent_id=agent.id,
    )
    db.add(job)
    db.flush()
    p.serving_status, p.serving_job_id, p.serving_agent_id = "starting", job.id, agent.id
    p.serving_gpu, p.serving_error = gpu, None
    db.commit()


def stop(db: Session, p: ModelPackage, error: str | None = None) -> None:
    job = db.get(Job, p.serving_job_id) if p.serving_job_id else None
    if job is not None and job.status in ("queued", "running"):
        job.status = "cancelled"
        job.finished_at = _now()
        job.locked_by = None
    for r in db.scalars(select(PackageRequest).where(PackageRequest.package_id == p.id)).all():
        db.delete(r)
    p.serving_status = "failed" if error else "off"
    p.serving_error = error[:300] if error else None
    db.commit()


async def predict(p_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Queue the rows for the serving agent and wait for its answer (bounded)."""
    from fastapi.concurrency import run_in_threadpool

    from pycaret_server.db import session as _sess

    s = get_settings()
    started = time.monotonic()

    def enqueue() -> tuple[str, str]:
        with _sess.session_factory() as db:
            p = get_package(db, p_id)
            job = db.get(Job, p.serving_job_id) if p.serving_job_id else None
            if p.serving_status != "ready" or job is None or job.status != "running":
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "package_not_serving",
                    "this model is not being served right now; start serving it on a compute agent",
                )
            r = PackageRequest(
                package_id=p.id, job_id=job.id, status="pending", payload={"rows": rows},
                expires_at=_now() + timedelta(seconds=s.dltrain_predict_timeout_seconds),
            )
            db.add(r)
            db.commit()
            return r.id, job.agent_id or ""

    def poll(rid: str) -> dict[str, Any] | None:
        with _sess.session_factory() as db:
            r = db.get(PackageRequest, rid)
            if r is None:
                return {"status": "failed", "response": {"error": "the model stopped serving"}}
            if r.status in ("done", "failed"):
                out = {"status": r.status, "response": r.response or {}}
                db.delete(r)
                db.commit()
                return out
            return None

    def drop(rid: str) -> None:
        with _sess.session_factory() as db:
            r = db.get(PackageRequest, rid)
            if r is not None:
                db.delete(r)
                db.commit()

    rid, agent_id = await run_in_threadpool(enqueue)
    deadline = started + s.dltrain_predict_timeout_seconds
    delay = 0.05
    while time.monotonic() < deadline:
        res = await run_in_threadpool(poll, rid)
        if res is not None:
            if res["status"] != "done":
                raise ApiError(
                    status.HTTP_502_BAD_GATEWAY,
                    "package_predict_failed",
                    "the compute agent could not score these rows",
                    reason=str((res["response"] or {}).get("error") or "")[:300],
                )
            preds = (res["response"] or {}).get("predictions")
            return {
                "predictions": preds if isinstance(preds, list) else [],
                "agent_id": agent_id,
                "latency_ms": round((time.monotonic() - started) * 1000, 1),
            }
        await asyncio.sleep(delay)
        delay = min(0.25, delay * 1.5)
    await run_in_threadpool(drop, rid)
    raise ApiError(
        status.HTTP_504_GATEWAY_TIMEOUT,
        "package_predict_timeout",
        "the compute agent did not answer in time",
        seconds=s.dltrain_predict_timeout_seconds,
    )


# ----------------------------------------------------------------------- batch


def start_batch(db: Session, p: ModelPackage, inp: dict[str, Any], agent_id: str | None) -> Job:
    from pycaret_server.dltrain.jobs import _inputs

    clean = _inputs(db, p.workspace_id, [{"name": "data", **(inp or {})}])[0]
    agent = _pick_serving_agent(db, p.workspace_id, agent_id, False)
    job = Job(
        kind=BATCH_KIND, status="queued", run_id=None,
        payload={"package_id": p.id, "input": clean, "environment_id": p.environment_id}, attempts=0,
        max_attempts=1, queue="agent",
        correlation_id=p.id, agent_id=agent.id,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def batches(db: Session, p: ModelPackage) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Job).where(Job.kind == BATCH_KIND, Job.correlation_id == p.id).order_by(Job.created_at.desc()).limit(100)
    ).all()
    return [
        {"job_id": j.id, "status": j.status, "rows": (j.payload or {}).get("rows"),
         "created_at": _iso(j.created_at), "finished_at": _iso(j.finished_at), "error": j.error}
        for j in rows
    ]


def batch_output(db: Session, job: Job) -> AgentArtifact | None:
    return db.scalar(
        select(AgentArtifact).where(AgentArtifact.job_id == job.id, AgentArtifact.kind == "batch_output")
    )


# -------------------------------------------------------------- server model


def onnx_bytes(p: ModelPackage) -> bytes:
    """The ONNX graph of an ONNX package (one member of the archive, or the file itself)."""
    import io
    import tarfile
    import zipfile

    from pycaret_server.storage import get_object_store

    if p.flavor != "onnx":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "package_not_onnx",
            "only an ONNX model can run on the server; serve this one on a compute agent",
        )
    if int(p.size_bytes) > 4 * get_settings().tracking_max_model_bytes:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "package_onnx_too_large",
            "this ONNX file is larger than the server serves",
            max=get_settings().tracking_max_model_bytes,
        )
    data = get_object_store().get_bytes(p.stored_path)
    if p.archive == "file":
        return data
    files = [f for f in (p.manifest or {}).get("files") or [] if str(f).lower().endswith(".onnx")]
    if not files:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "model_package_invalid",
            "the model package is not valid: no .onnx file listed",
            reason="no onnx file",
        )
    want = files[0]
    cap = get_settings().tracking_max_model_bytes
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for zi in zf.infolist():
                if fmt.safe_relpath(zi.filename) == want and zi.file_size <= cap:
                    return zf.read(zi)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tf:
            for m in tf:
                if m.isfile() and fmt.safe_relpath(m.name) == want and m.size <= cap:
                    ex = tf.extractfile(m)
                    return ex.read() if ex else b""
    raise ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "model_package_invalid",
        "the model package is not valid: the .onnx file is missing or too large",
        reason="onnx file",
    )


def _counted_elsewhere(db: Session, p: ModelPackage, pipeline_id: str) -> bool:
    """Another package already counts this server model's bytes."""
    return bool(db.scalar(
        select(func.count()).select_from(ModelPackage).where(
            ModelPackage.server_model_id == pipeline_id, ModelPackage.id != p.id,
            ModelPackage.server_model_bytes > 0,
        )
    ))


# ---------------------------------------------------------------------- delete


def _in_use(reason: str, message: str) -> ApiError:
    return ApiError(status.HTTP_409_CONFLICT, "model_package_in_use", message, reason=reason)


def delete(db: Session, user: Any, p: ModelPackage) -> None:
    """Remove a package and its stored file (and its registry version).

    Refused while it is served on an agent, while its server model or registry
    version is deployed, while that version is in production, or while a server
    model built from it exists (delete that model first). Audited.
    """
    from pycaret_server.db import AuditLog, Deployment
    from pycaret_server.storage import get_object_store

    if p.serving_status in ("starting", "ready"):
        raise _in_use("serving", "stop serving this model first")
    rmv = db.get(RegisteredModelVersion, p.registered_model_version_id) if p.registered_model_version_id else None
    deployed = select(func.count()).select_from(Deployment)
    conds = []
    if p.server_model_id:
        conds.append(Deployment.pipeline_id == p.server_model_id)
    if rmv is not None:
        conds.append(Deployment.registered_model_version_id == rmv.id)
    if conds:
        from sqlalchemy import or_

        if int(db.scalar(deployed.where(or_(*conds))) or 0):
            raise _in_use("deployed", "this model is deployed; remove its deployments first")
    if rmv is not None and rmv.status == "production":
        raise _in_use("production", "this registry version is in production; move it out of production first")
    if p.server_model_id and db.get(Pipeline, p.server_model_id) is not None:
        raise _in_use("server_model", "a server model was built from this package; delete that model first")
    uris = [p.stored_path]
    for job in db.scalars(select(Job).where(Job.correlation_id == p.id, Job.kind.in_((SERVE_KIND, BATCH_KIND)))).all():
        for art in db.scalars(select(AgentArtifact).where(AgentArtifact.job_id == job.id)).all():
            uris.append(art.stored_path)
            db.delete(art)
        if job.status in ("queued", "running"):
            job.status, job.finished_at, job.locked_by = "cancelled", _now(), None
    for r in db.scalars(select(PackageRequest).where(PackageRequest.package_id == p.id)).all():
        db.delete(r)
    if rmv is not None:
        model = db.get(RegisteredModel, rmv.registered_model_id)
        p.registered_model_version_id = None
        db.flush()
        if model is not None and model.current_version_id == rmv.id:
            other = db.scalar(
                select(RegisteredModelVersion).where(
                    RegisteredModelVersion.registered_model_id == model.id, RegisteredModelVersion.id != rmv.id
                ).order_by(RegisteredModelVersion.version.desc()).limit(1)
            )
            model.current_version_id = other.id if other else None
            db.flush()
        db.delete(rmv)
    db.add(AuditLog(
        workspace_id=p.workspace_id, user_id=getattr(user, "id", None), action="model_package.delete",
        method="DELETE", path=f"/model-packages/{p.id}", target_type="model_package", target_id=p.id,
        status_code=204, payload={"name": p.name, "flavor": p.flavor, "size_bytes": int(p.size_bytes)},
    ))
    db.delete(p)
    db.commit()
    store = get_object_store()
    for uri in uris:
        try:
            store.delete(uri)
        except Exception:  # noqa: BLE001 - the rows are gone; a leftover object is only space
            pass


def make_server_model(db: Session, user: Any, p: ModelPackage, body: dict[str, Any]) -> Pipeline:
    """Build a server-servable model from an ONNX package through the sandboxed ONNX path."""
    from pycaret_server.billing.plans import check_storage_left
    from pycaret_server.model_names import clean_model_name
    from pycaret_server.storage import get_object_store
    from pycaret_server.tracking import onnx_check, onnx_model

    onnx_check.require_enabled()
    data = onnx_bytes(p)
    if len(data) > get_settings().tracking_max_model_bytes:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "package_onnx_too_large",
            "this ONNX file is larger than the server serves",
            max=get_settings().tracking_max_model_bytes,
        )
    kept = int(db.scalar(
        select(func.count()).select_from(Pipeline).where(Pipeline.workspace_id == p.workspace_id,
                                                         Pipeline.model_id == "onnx")
    ) or 0)
    try:
        info = onnx_model.inspect_onnx(data, user_key=str(user.id), kept_models=kept)
    except onnx_model.OnnxUnavailable as exc:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "tracking_onnx_unavailable",
            "ONNX models cannot be registered on this server",
        ) from exc
    except onnx_model.OnnxRejected as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "tracking_model_invalid",
            f"the ONNX file cannot be used as a model: {exc}", reason=str(exc),
        ) from exc
    sig_inputs = [c["name"] for c in ((p.manifest or {}).get("signature") or {}).get("inputs") or []]
    columns = [c for c in (body.get("input_columns") or sig_inputs) if isinstance(c, str) and c]
    if info.single_tensor and (not columns or (info.n_features is not None and len(columns) != info.n_features)):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_model_columns_required",
            "this model has one input tensor: send input_columns with one name per feature",
            n_features=info.n_features,
        )
    task = body.get("task") if body.get("task") in ("classification", "regression") else None
    model = onnx_model.build(data, info, columns or None, body.get("classes"), task)
    blob = pickle.dumps(model)
    digest = hashlib.sha256(blob).hexdigest()
    name = clean_model_name(body.get("name") or p.name)
    db.execute(select(Workspace.id).where(Workspace.id == p.workspace_id).with_for_update())
    prior = db.scalar(
        select(Pipeline).where(Pipeline.workspace_id == p.workspace_id, Pipeline.name == name)
        .order_by(Pipeline.version.desc()).limit(1)
    )
    if prior is not None and prior.sha256 == digest:
        if p.server_model_id != prior.id:
            p.server_model_id = prior.id
            p.server_model_bytes = 0 if _counted_elsewhere(db, p, prior.id) else len(blob)
        db.commit()
        return prior  # the same model again: no new blob, no new version
    from pycaret_server.api.tracking import cfg_versions

    versions = int(db.scalar(
        select(func.count()).select_from(Pipeline).where(Pipeline.workspace_id == p.workspace_id,
                                                         Pipeline.name == name)
    ) or 0)
    if versions >= cfg_versions():
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_workspace_limit",
            f"this model already has {versions} versions, the limit for models logged from code",
            what="model versions",
            max=cfg_versions(),
        )
    check_storage_left(db, p.workspace_id, adding=len(blob))
    uri = get_object_store().put_bytes(f"packages/{p.workspace_id}/{p.id}/server-{uuid.uuid4().hex}.pkl", blob)
    pipe = Pipeline(
        workspace_id=p.workspace_id, name=name, description=f"From model package {p.name}",
        tags=["model-package", "onnx"], model_id="onnx", stored_path=uri, sha256=digest, params={},
        family_id=(prior.family_id or prior.id) if prior else str(uuid.uuid4()),
        version=((prior.version or 1) + 1) if prior else 1, created_by=user.id,
    )
    db.add(pipe)
    db.flush()
    p.server_model_id = pipe.id
    p.server_model_bytes = len(blob)
    db.commit()
    db.refresh(pipe)
    return pipe
