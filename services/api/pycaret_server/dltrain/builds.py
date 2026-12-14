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
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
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
        if old.registry_digest and old.registry_deleted_at is None:
            continue  # retention owns rows whose image still sits in the registry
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
        "registry_deleted_at": b.registry_deleted_at.isoformat() if b.registry_deleted_at else None,
        "registry_delete_error": b.registry_delete_error,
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


# ----------------------------------------------------------------- retention

#: Deletions offered to an agent per job claim.
MAX_DELETES_PER_CLAIM = 5
#: A refused delete is offered again after this long.
RETRY_AFTER = timedelta(days=1)


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def stale_registry_digests(
    db: Session, environment_id: str, now: datetime | None = None, *, limit: int | None = None
) -> list[dict[str, str]]:
    """Registry copies to delete for one environment: ``[{registry_ref, registry_digest}]``, oldest first.

    The newest ``training_registry_keep_digests`` pushed digests stay. A digest that a training job
    created in the last ``training_registry_protect_days`` days refers to (as its image digest or its
    registry digest; the job's tracking run goes with the job) is never offered. A delete the registry
    refused is retried at most once a day. Pure: it only reads.
    """
    s = get_settings()
    now = now or _now()
    rows = db.scalars(
        select(TrainingEnvironmentBuild).where(
            TrainingEnvironmentBuild.environment_id == environment_id,
            TrainingEnvironmentBuild.registry_digest.is_not(None),
            TrainingEnvironmentBuild.registry_ref.is_not(None),
            TrainingEnvironmentBuild.registry_deleted_at.is_(None),
        )
    ).all()
    newest: dict[str, tuple[datetime, TrainingEnvironmentBuild]] = {}
    for r in rows:
        when = _aware(r.last_used_at or r.created_at) or datetime.min.replace(tzinfo=UTC)
        cur = newest.get(r.registry_digest)
        if cur is None or when > cur[0]:
            newest[r.registry_digest] = (when, r)
    ordered = sorted(newest.values(), key=lambda x: x[0], reverse=True)
    older = ordered[s.training_registry_keep_digests :]
    if not older:
        return []
    cutoff = now - timedelta(days=s.training_registry_protect_days)
    digests = [r.registry_digest for _, r in older]
    ws = older[0][1].workspace_id
    protected: set[str] = set()
    jobs = db.execute(
        select(TrainingJob.image_digest, TrainingJob.image_registry_digest).where(
            TrainingJob.workspace_id == ws,
            TrainingJob.created_at >= cutoff,
            (TrainingJob.image_registry_digest.in_(digests)) | (TrainingJob.image_digest.in_(digests)),
        )
    ).all()
    for a, b in jobs:
        protected.update(x for x in (a, b) if x)
    protected |= _digests_in_recent_runs(db, older, cutoff)
    out: list[dict[str, str]] = []
    for _, r in reversed(older):
        if r.registry_digest in protected:
            continue
        tried = _aware(r.registry_delete_tried_at)
        if r.registry_delete_error and tried is not None and now - tried < RETRY_AFTER:
            continue
        out.append({"registry_ref": str(r.registry_ref), "registry_digest": str(r.registry_digest)})
        if limit is not None and len(out) >= limit:
            break
    return out


def _digests_in_recent_runs(
    db: Session, older: list[tuple[datetime, TrainingEnvironmentBuild]], cutoff: datetime
) -> set[str]:
    """Digests a tracking run created since ``cutoff`` refers to (INT22 seam).

    A run logged from code (``mymlflow run``, the SDK, an MLflow client) carries the image in its
    tags (``mymlflow.image_digest`` / ``mymlflow.image_registry``) even when no training job of
    this server made it, e.g. a run that was imported or whose job was deleted. Content digests are
    global, so the lookup is not limited to the workspace: at worst a copy is kept a little longer.
    """
    from pycaret_server.db import TrackingKV

    by_value: dict[str, str] = {}
    for _, r in older:
        by_value[str(r.registry_digest)] = str(r.registry_digest)
        by_value[f"{r.registry_ref}@{r.registry_digest}"] = str(r.registry_digest)
    if not by_value:
        return set()
    try:
        values = db.scalars(
            select(TrackingKV.value)
            .join(Run, Run.id == TrackingKV.run_id)
            .where(
                TrackingKV.kind == "tag",
                TrackingKV.key.in_((TAG_DIGEST, TAG_REGISTRY)),
                TrackingKV.value.in_(list(by_value)),
                Run.created_at >= cutoff,
            )
        ).all()
    except Exception:  # noqa: BLE001 - when in doubt, keep everything
        _log.warning("tracking-run digest check failed; no registry copy offered for deletion", exc_info=True)
        return set(by_value.values())
    return {by_value[v] for v in values if v in by_value}


def record_registry_deletes(db: Session, tj: TrainingJob, body: dict[str, Any]) -> int:
    """Apply an agent's ``registry_deleted`` / ``registry_delete_failed`` report; returns rows changed. Never raises."""
    try:
        deleted = [str(d).strip().lower() for d in (body.get("registry_deleted") or [])[:20]]
        failed = [f for f in (body.get("registry_delete_failed") or [])[:20] if isinstance(f, dict)]
        if not deleted and not failed:
            return 0
        now = _now()
        changed = 0

        def rows_of(digest: str) -> list[TrainingEnvironmentBuild]:
            m = DIGEST_RE.match(digest)
            if m is None:
                return []
            return list(db.scalars(
                select(TrainingEnvironmentBuild).where(
                    TrainingEnvironmentBuild.workspace_id == tj.workspace_id,
                    TrainingEnvironmentBuild.registry_digest == f"sha256:{m.group(1)}",
                )
            ).all())

        for d in deleted:
            for row in rows_of(d):
                if row.registry_deleted_at is None:
                    row.registry_deleted_at, row.registry_delete_error = now, None
                    changed += 1
        for f in failed:
            reason = "".join(c for c in str(f.get("reason") or "failed") if c.isprintable())[:120] or "failed"
            for row in rows_of(str(f.get("digest") or "").strip().lower()):
                if row.registry_deleted_at is None:
                    row.registry_delete_tried_at, row.registry_delete_error = now, reason
                    changed += 1
        db.commit()
        return changed
    except Exception:  # noqa: BLE001 - never fail a heartbeat
        db.rollback()
        _log.warning("registry delete report of training job %s not recorded", getattr(tj, "id", "?"), exc_info=True)
        return 0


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
