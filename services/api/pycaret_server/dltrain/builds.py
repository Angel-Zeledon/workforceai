"""Container images of training environments: what an agent reports and what we keep.

An agent that runs a job in a container image (an ``image`` environment, or a pip / conda one
built with ``MLFLOW_AGENT_BUILD_IMAGES=1``) sends ``image = {ref, digest, source, base_image,
build_seconds, size_bytes, registry_ref, registry_digest}`` on a heartbeat and again when it finishes. This module checks it,
records one :class:`TrainingEnvironmentBuild` row per ``(environment, agent, digest)``, copies
the digest onto the job and tags the job's tracking run. The same report seen twice changes
nothing. A bad report is dropped: it never fails a heartbeat. The images stay on the agent's
Docker host; the platform keeps only references and digests.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db import Run, TrainingEnvironment, TrainingEnvironmentBuild, TrainingJob
from pycaret_server.dltrain.environments import _IMAGE_RE

_log = logging.getLogger("pycaret.dltrain.builds")

DIGEST_RE = re.compile(r"^(?:sha256:)?([0-9a-f]{64})$")
SOURCES = ("built", "pulled", "local")
#: Builds kept per environment version; older rows are pruned.
KEEP_BUILDS = 50
TAG_DIGEST = "mymlflow.image_digest"
TAG_REF = "mymlflow.image_ref"
TAG_REGISTRY = "mymlflow.image_registry"


def _now() -> datetime:
    return datetime.now(UTC)


def _recent() -> Any:
    return func.coalesce(TrainingEnvironmentBuild.last_used_at, TrainingEnvironmentBuild.created_at)


def clean_image(raw: Any) -> dict[str, Any] | None:
    """The report as stored, or ``None`` when it is not usable."""
    if not isinstance(raw, dict):
        return None
    m = DIGEST_RE.match(str(raw.get("digest") or "").strip().lower())
    ref = str(raw.get("ref") or "").strip()
    if m is None or not ref or len(ref) > 255 or not _IMAGE_RE.fullmatch(ref) or ref.startswith("-"):
        return None
    source = raw.get("source")
    base = str(raw.get("base_image") or "").strip() or None
    if base is not None and (len(base) > 255 or not _IMAGE_RE.fullmatch(base)):
        base = None
    secs = raw.get("build_seconds")
    size = raw.get("size_bytes")
    rdig = DIGEST_RE.match(str(raw.get("registry_digest") or "").strip().lower())
    rref = str(raw.get("registry_ref") or "").strip()
    if rdig is None or not rref or len(rref) > 255 or not _IMAGE_RE.fullmatch(rref) or rref.startswith("-"):
        rdig, rref = None, ""
    return {
        "registry_ref": rref or None,
        "registry_digest": f"sha256:{rdig.group(1)}" if rdig else None,
        "digest": f"sha256:{m.group(1)}",
        "ref": ref,
        "source": source if source in SOURCES else "local",
        "base_image": base,
        "build_seconds": float(secs) if isinstance(secs, (int, float)) and not isinstance(secs, bool) and 0 <= secs < 1e7 else None,
        "size_bytes": int(size) if isinstance(size, int) and not isinstance(size, bool) and 0 <= size < 1 << 50 else None,
    }


def record(db: Session, tj: TrainingJob, agent_id: str | None, raw: Any) -> bool:
    """Record the image of a job; ``True`` when something new was stored. Never raises."""
    try:
        return _record(db, tj, agent_id, raw)
    except Exception:  # noqa: BLE001 - a heartbeat must never fail because of this
        db.rollback()
        _log.warning("image report of training job %s not recorded", getattr(tj, "id", "?"), exc_info=True)
        return False


def _record(db: Session, tj: TrainingJob, agent_id: str | None, raw: Any) -> bool:
    info = clean_image(raw)
    if info is None:
        return False
    if (
        tj.image_digest == info["digest"]
        and tj.image_ref == info["ref"]
        and tj.image_registry_digest == info["registry_digest"]
    ):
        return False  # the same report again (every heartbeat repeats it)
    now = _now()
    env = db.get(TrainingEnvironment, tj.environment_id) if tj.environment_id else None
    if env is not None:
        row = db.scalar(
            select(TrainingEnvironmentBuild).where(
                TrainingEnvironmentBuild.environment_id == env.id,
                TrainingEnvironmentBuild.agent_id == agent_id,
                TrainingEnvironmentBuild.image_digest == info["digest"],
            )
        )
        if row is None:
            db.add(
                TrainingEnvironmentBuild(
                    workspace_id=tj.workspace_id,
                    environment_id=env.id,
                    agent_id=agent_id,
                    spec_hash=env.spec_hash,
                    image_ref=info["ref"],
                    image_digest=info["digest"],
                    source=info["source"],
                    base_image=info["base_image"],
                    build_seconds=info["build_seconds"],
                    size_bytes=info["size_bytes"],
                    registry_ref=info["registry_ref"],
                    registry_digest=info["registry_digest"],
                    use_count=1,
                    last_used_at=now,
                )
            )
        else:
            row.use_count = int(row.use_count or 0) + 1
            row.last_used_at = now
            row.image_ref = info["ref"]
            if info["registry_digest"]:
                row.registry_ref, row.registry_digest = info["registry_ref"], info["registry_digest"]
    tj.image_digest = info["digest"]
    tj.image_ref = info["ref"]
    tj.image_source = info["source"]
    tj.image_registry_ref = info["registry_ref"]
    tj.image_registry_digest = info["registry_digest"]
    db.flush()
    if env is not None:
        _prune(db, env.id)
    _tag_run(db, tj, info)
    db.commit()
    return True


def _prune(db: Session, environment_id: str) -> None:
    rows = db.scalars(
        select(TrainingEnvironmentBuild)
        .where(TrainingEnvironmentBuild.environment_id == environment_id)
        .order_by(_recent().desc(), TrainingEnvironmentBuild.created_at.desc())
    ).all()
    for old in rows[KEEP_BUILDS:]:
        db.delete(old)


def _tag_run(db: Session, tj: TrainingJob, info: dict[str, Any]) -> None:
    if not tj.tracking_run_id:
        return
    from pycaret_server.errors import ApiError
    from pycaret_server.tracking import service as tsvc

    try:
        tsvc.log_batch(
            db, tj.tracking_run_id, params=[],
            tags=[(TAG_DIGEST, info["digest"]), (TAG_REF, info["ref"])]
            + ([(TAG_REGISTRY, f"{info['registry_ref']}@{info['registry_digest']}")] if info["registry_digest"] else []),
            metrics=[],
        )
    except ApiError:
        _log.info("image tags not written to the tracking run", exc_info=True)
    # The repro module (a separate branch) keeps a per-run provenance record; feed it the digest
    # when it exists. Absent or failing, the tags above are the record.
    run = db.get(Run, tj.tracking_run_id)
    if run is None:
        return
    try:
        from pycaret_server.tracking.repro_hook import record_run_repro

        record_run_repro(db, run, tj.created_by, tj.workspace_id, {"image_digest": info["digest"]})
    except Exception:  # noqa: BLE001
        _log.info("repro record of the image digest skipped", exc_info=True)


def serialise_build(b: TrainingEnvironmentBuild) -> dict[str, Any]:
    return {
        "id": b.id,
        "environment_id": b.environment_id,
        "agent_id": b.agent_id,
        "image_ref": b.image_ref,
        "image_digest": b.image_digest,
        "source": b.source,
        "registry_ref": b.registry_ref,
        "registry_digest": b.registry_digest,
        "base_image": b.base_image,
        "build_seconds": b.build_seconds,
        "size_bytes": int(b.size_bytes) if b.size_bytes is not None else None,
        "use_count": int(b.use_count or 0),
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "last_used_at": b.last_used_at.isoformat() if b.last_used_at else None,
    }


def list_builds(db: Session, environment_id: str, limit: int = KEEP_BUILDS) -> list[TrainingEnvironmentBuild]:
    return list(
        db.scalars(
            select(TrainingEnvironmentBuild)
            .where(TrainingEnvironmentBuild.environment_id == environment_id)
            .order_by(_recent().desc(), TrainingEnvironmentBuild.created_at.desc())
            .limit(max(1, min(limit, KEEP_BUILDS)))
        ).all()
    )


def job_image(job: TrainingJob) -> dict[str, Any] | None:
    if not job.image_digest:
        return None
    return {
        "digest": job.image_digest,
        "ref": job.image_ref,
        "source": job.image_source,
        "registry_ref": job.image_registry_ref,
        "registry_digest": job.image_registry_digest,
    }
