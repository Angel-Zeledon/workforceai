"""Training environments (named, versioned) and uploaded code folders."""

from __future__ import annotations

import hashlib
import re
import tempfile
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import TrainingCodeBundle, TrainingEnvironment, TrainingJob
from pycaret_server.errors import ApiError

KINDS = ("pip", "conda", "image")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,127}$")
_PY_RE = re.compile(r"^3\.\d{1,2}(\.\d{1,2})?$")
#: ``registry/path/name:tag`` or ``...@sha256:<hex>``; no scheme, no spaces.
_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/:@+]{0,254}$")
ACTIVE = ("queued", "running")


def _invalid(field: str, reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "training_environment_invalid",
        f"the environment is not valid: {reason}",
        field=field,
        reason=reason,
    )


def canonical_spec(kind: str, spec: str) -> str:
    """The spec as the cache key sees it: no comments, blank lines or trailing spaces.

    pip lines are also sorted (their order does not change what gets installed);
    conda YAML and image references keep their order.
    """
    lines = [ln.rstrip() for ln in spec.replace("\r\n", "\n").split("\n")]
    if kind == "image":
        return spec.strip()
    lines = [ln for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    if kind == "pip":
        lines = sorted(ln.strip() for ln in lines)
    return "\n".join(lines)


def spec_hash(kind: str, spec: str, python_version: str | None) -> str:
    text = f"{kind}\n{python_version or ''}\n{canonical_spec(kind, spec)}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean_input(body: dict[str, Any]) -> dict[str, Any]:
    """Validated ``{name, kind, spec, python_version, gpu, description}``."""
    s = get_settings()
    name = str(body.get("name") or "").strip()
    if not _NAME_RE.match(name):
        raise _invalid("name", "use 1 to 128 letters, digits, spaces, dots, dashes or underscores")
    kind = body.get("kind")
    if kind not in KINDS:
        raise _invalid("kind", "kind must be pip, conda or image")
    spec = body.get("spec")
    if not isinstance(spec, str):
        raise _invalid("spec", "spec must be text")
    if len(spec.encode("utf-8")) > s.dltrain_max_spec_bytes:
        raise _invalid("spec", "spec is too long")
    if any(not (ch.isprintable() or ch in "\n\r\t") for ch in spec):
        raise _invalid("spec", "spec has control characters")
    if kind == "image":
        spec = spec.strip()
        if not _IMAGE_RE.match(spec) or "://" in spec:
            raise _invalid("spec", "an image reference looks like registry/name:tag")
    elif not canonical_spec(kind, spec):
        raise _invalid("spec", "the spec is empty")
    py = body.get("python_version")
    py = str(py).strip() if py not in (None, "") else None
    if py is not None and not _PY_RE.match(py):
        raise _invalid("python_version", "python version looks like 3.12")
    desc = body.get("description")
    if desc is not None:
        desc = "".join(ch for ch in str(desc) if ch.isprintable() or ch == "\n")[:2000] or None
    return {
        "name": name,
        "kind": kind,
        "spec": spec,
        "python_version": py,
        "gpu": bool(body.get("gpu", False)),
        "description": desc,
    }


def create_version(db: Session, ws_id: str, user_id: str | None, body: dict[str, Any]) -> tuple[TrainingEnvironment, bool]:
    """A new version of ``name`` (``(row, True)``) or the latest one when the spec is unchanged."""
    data = clean_input(body)
    h = spec_hash(data["kind"], data["spec"], data["python_version"])
    latest = db.scalar(
        select(TrainingEnvironment)
        .where(TrainingEnvironment.workspace_id == ws_id, TrainingEnvironment.name == data["name"])
        .order_by(TrainingEnvironment.version.desc())
        .limit(1)
    )
    if (
        latest is not None
        and latest.archived_at is None
        and latest.spec_hash == h
        and latest.kind == data["kind"]
        and bool(latest.gpu) == data["gpu"]
    ):
        return latest, False
    count = int(
        db.scalar(
            select(func.count()).select_from(TrainingEnvironment).where(TrainingEnvironment.workspace_id == ws_id)
        )
        or 0
    )
    cap = get_settings().dltrain_max_environments_per_workspace
    if count >= cap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "training_environment_limit",
            f"this workspace already has {count} environment versions; archive some first",
            max=cap,
        )
    env = TrainingEnvironment(
        workspace_id=ws_id,
        name=data["name"],
        version=(latest.version + 1) if latest is not None else 1,
        kind=data["kind"],
        python_version=data["python_version"],
        spec=data["spec"],
        spec_hash=h,
        gpu=data["gpu"],
        description=data["description"],
        created_by=user_id,
    )
    db.add(env)
    db.commit()
    db.refresh(env)
    return env, True


def jobs_using(db: Session, env_id: str, *, active_only: bool = False) -> int:
    q = select(func.count()).select_from(TrainingJob).where(TrainingJob.environment_id == env_id)
    if active_only:
        q = q.where(TrainingJob.status.in_(ACTIVE))
    return int(db.scalar(q) or 0)


def serialise(db: Session, env: TrainingEnvironment) -> dict[str, Any]:
    return {
        "id": env.id,
        "workspace_id": env.workspace_id,
        "name": env.name,
        "version": int(env.version),
        "kind": env.kind,
        "python_version": env.python_version,
        "spec": env.spec,
        "gpu": bool(env.gpu),
        "description": env.description,
        "spec_hash": env.spec_hash,
        "archived_at": env.archived_at.isoformat() if env.archived_at else None,
        "created_at": env.created_at.isoformat() if env.created_at else None,
        "created_by": env.created_by,
        "jobs_using": jobs_using(db, env.id),
        "latest_build": _latest_build(db, env.id),
    }


def _latest_build(db: Session, env_id: str) -> dict[str, Any] | None:
    from pycaret_server.dltrain import builds

    rows = builds.list_builds(db, env_id, 1)
    return builds.serialise_build(rows[0]) if rows else None


def get_env(db: Session, env_id: str, ws_id: str | None = None) -> TrainingEnvironment:
    env = db.get(TrainingEnvironment, env_id)
    if env is None or (ws_id is not None and env.workspace_id != ws_id):
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "training_environment_not_found", "environment not found"
        )
    return env


def archive(db: Session, env: TrainingEnvironment) -> None:
    if jobs_using(db, env.id, active_only=True):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "training_environment_in_use",
            "a queued or running training job uses this environment; wait for it or cancel it",
        )
    if env.archived_at is None:
        env.archived_at = datetime.now(UTC)
        db.commit()


# ----------------------------------------------------------------- code bundles


def store_bundle(
    db: Session, ws_id: str, user_id: str | None, filename: str, tmp_path: str, size: int, sha: str
) -> TrainingCodeBundle:
    """Check an uploaded archive (listing only) and keep it in the object store."""
    from pycaret_server.dltrain.package import inspect_archive
    from pycaret_server.storage import get_object_store

    s = get_settings()
    with open(tmp_path, "rb") as fh:
        info = inspect_archive(
            fh, max_files=s.dltrain_max_bundle_files, max_unpacked=s.dltrain_max_bundle_unpacked_bytes
        )
        if not info.members:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "training_archive_invalid",
                "the archive is empty",
                reason="empty",
            )
        fh.seek(0)
        uri = get_object_store().put_file(f"training-code/{ws_id}/{uuid.uuid4().hex}.{info.kind}", fh)
    clean = "".join(ch for ch in filename if ch.isprintable() and ch not in "/\\")[:200] or "code"
    row = TrainingCodeBundle(
        workspace_id=ws_id,
        filename=clean,
        archive=info.kind,
        stored_path=uri,
        sha256=sha,
        size_bytes=size,
        file_count=info.files,
        created_by=user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def serialise_bundle(b: TrainingCodeBundle) -> dict[str, Any]:
    return {
        "id": b.id,
        "filename": b.filename,
        "sha256": b.sha256,
        "size_bytes": int(b.size_bytes),
        "file_count": int(b.file_count),
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


def spool_dir() -> str | None:
    root = get_settings().artifact_dir / "training-tmp"
    try:
        root.mkdir(parents=True, exist_ok=True)
        return str(root)
    except OSError:
        return tempfile.gettempdir()
