"""Registry operations used by the protocol layer (``api/tracking_compat_registry.py``).

A version made here comes from code, so it is never deployable: its
``stored_path`` is ``tracking-model:<id>`` (a logged model) or
``tracking-run:<run_id>/<path>`` (files of a run), never an object-store URI.
The source text a client sends is parsed, never fetched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.config import get_settings
from pycaret_server.db import (
    RegisteredModel,
    RegisteredModelVersion,
    Run,
    TrackingLoggedModel,
    Workspace,
)
from pycaret_server.errors import ApiError
from pycaret_server.tracking import service as svc

__all__ = [
    "Source",
    "check_alias",
    "clean_tags",
    "create_version",
    "download_uri",
    "merge_tags",
    "parse_source",
    "touch",
]

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_RESERVED_ALIAS = re.compile(r"^(latest|v\d+)$", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
MAX_ALIAS = 256
MAX_ALIASES = 100


@dataclass(frozen=True)
class Source:
    """What a ``source`` text points at: a logged model or the files of a run."""

    model_id: str | None = None
    run_id: str | None = None
    experiment_id: str | None = None
    path: str = ""


def _bad_source(source: Any) -> ApiError:
    shown = str(source)[:200]
    return ApiError(
        status.HTTP_400_BAD_REQUEST,
        "registry_source_invalid",
        f"the source {shown} is not supported; use models:/<id>, runs:/<run_id>/<path> "
        "or mlflow-artifacts:/<experiment>/<run>/artifacts/<path>",
        source=shown,
    )


def parse_source(source: Any) -> Source:
    """The logged model or run behind ``source`` (a coded 400 for anything else)."""
    if not isinstance(source, str) or not source.strip() or _CONTROL.search(source):
        raise _bad_source(source)
    text = source.strip()
    if text.startswith("models:/"):
        model_id = text[len("models:/") :].strip("/")
        if not _ID.match(model_id):
            raise _bad_source(source)
        return Source(model_id=model_id)
    if text.startswith("runs:/"):
        rid, _, path = text[len("runs:/") :].partition("/")
        if not _ID.match(rid):
            raise _bad_source(source)
        return Source(run_id=rid, path=_clean_path(path, source))
    if text.startswith("mlflow-artifacts:/"):
        parts = [p for p in text[len("mlflow-artifacts:/") :].lstrip("/").split("/")]
        if len(parts) >= 4 and parts[1] == "models" and parts[3] == "artifacts":
            if not (_ID.match(parts[0]) and _ID.match(parts[2])):
                raise _bad_source(source)
            return Source(model_id=parts[2], experiment_id=parts[0])
        if len(parts) >= 3 and parts[2] == "artifacts":
            if not (_ID.match(parts[0]) and _ID.match(parts[1])):
                raise _bad_source(source)
            return Source(
                run_id=parts[1], experiment_id=parts[0], path=_clean_path("/".join(parts[3:]), source)
            )
    raise _bad_source(source)


def _clean_path(path: str, source: Any) -> str:
    path = path.strip("/")
    if not path:
        return ""
    try:
        return svc.clean_path(path)
    except ApiError:
        raise _bad_source(source) from None


def check_alias(alias: Any) -> str:
    """The alias text, or a coded 400 when it is empty, long, has control characters or is reserved."""
    if (
        not isinstance(alias, str)
        or not alias.strip()
        or len(alias) > MAX_ALIAS
        or _CONTROL.search(alias)
        or _RESERVED_ALIAS.match(alias.strip())
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "registry_alias_invalid",
            f"an alias must have 1 to {MAX_ALIAS} characters, no control characters, and cannot "
            "be 'latest' or 'v' followed by a number",
            max=MAX_ALIAS,
        )
    return alias.strip()


def clean_tags(items: list[tuple[Any, Any]]) -> dict[str, str]:
    """``{key: value}`` of validated tag pairs (the same limits as run tags)."""
    out: dict[str, str] = {}
    for key, value in items:
        k = svc.clean_key(key, "tag")
        out[k] = svc.clean_value(k, value, "tag")
    return out


def merge_tags(current: dict[str, Any] | None, add: dict[str, str]) -> dict[str, str]:
    """``current`` plus ``add``, refused above the per-run tag cap."""
    merged = {**(current or {}), **add}
    cap = get_settings().tracking_max_tags_per_run
    if len(merged) > cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_too_many_tags",
            f"a run holds at most {cap} tags",
            max=cap,
        )
    return merged


def touch(row: Any) -> None:
    """Mark ``row`` as changed now (the protocol's ``last_updated_timestamp``)."""
    row.updated_at = datetime.now(UTC)


def _run_of(db: Session, user: Any, workspace_id: str, run_id: str) -> Run:
    """A live code run of ``workspace_id`` the caller may read (404 for anything else)."""
    run, tr, ws = svc.code_run(db, user, run_id, "viewer")
    if ws != workspace_id or tr.deleted_at is not None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "run_not_found", "run not found")
    return run


def _model_of(db: Session, user: Any, workspace_id: str, model_id: str) -> TrackingLoggedModel:
    m = svc.logged_model(db, user, model_id, "viewer")
    if m.workspace_id != workspace_id or m.deleted_at is not None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_model_not_found", "model not found")
    if m.status != "ready":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_model_not_ready",
            "the model's files are not complete yet (finalize it first)",
        )
    return m


def create_version(
    db: Session,
    user: Any,
    rm: RegisteredModel,
    *,
    source: Any,
    run_id: Any = None,
    model_id: Any = None,
    description: str | None = None,
    tags: dict[str, str] | None = None,
) -> RegisteredModelVersion:
    """A new, never deployable, ``staging`` version of ``rm`` from a logged model or a run's files."""
    require_workspace_writer(user, db, rm.workspace_id)
    if isinstance(model_id, str) and model_id:
        parsed = Source(model_id=model_id)
        if isinstance(source, str) and source.strip():
            other = parse_source(source)
            if other.model_id not in (None, model_id):
                raise _bad_source(source)
    else:
        parsed = parse_source(source)
    if run_id is not None and not (isinstance(run_id, str) and _ID.match(run_id)):
        raise _bad_source(source)

    ws = rm.workspace_id
    logged: TrackingLoggedModel | None = None
    src_run: Run | None = None
    if parsed.model_id:
        logged = _model_of(db, user, ws, parsed.model_id)
        if parsed.experiment_id and parsed.experiment_id != logged.experiment_id:
            raise _bad_source(source)
        rid = run_id or logged.run_id
        if rid:
            src_run = _run_of(db, user, ws, rid)
    else:
        assert parsed.run_id is not None
        if run_id and run_id != parsed.run_id:
            raise _bad_source(source)
        src_run = _run_of(db, user, ws, parsed.run_id)
        if parsed.experiment_id and parsed.experiment_id != src_run.experiment_id:
            raise _bad_source(source)

    db.execute(select(Workspace.id).where(Workspace.id == ws).with_for_update())
    n = int(
        db.scalar(
            select(func.count())
            .select_from(RegisteredModelVersion)
            .where(RegisteredModelVersion.registered_model_id == rm.id)
        )
        or 0
    )
    cap = get_settings().tracking_max_model_versions
    if n >= cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_workspace_limit",
            f"this model already has {n} versions, the limit for models logged from code",
            what="model versions",
            max=cap,
        )
    top = db.scalar(
        select(func.max(RegisteredModelVersion.version)).where(
            RegisteredModelVersion.registered_model_id == rm.id
        )
    )
    if logged is not None:
        stored = f"tracking-model:{logged.id}"
        size: int | None = logged.file_bytes
        shown_source = f"models:/{logged.id}"
    else:
        stored = f"tracking-run:{parsed.run_id}/{parsed.path}"
        size = None
        shown_source = f"runs:/{parsed.run_id}/{parsed.path}" if parsed.path else f"runs:/{parsed.run_id}"
    metrics = {k: v["value"] for k, v in svc.final_metrics(db, src_run.id).items()} if src_run else {}
    params = (
        svc.kv_of(db, src_run.id, "param") if src_run else dict((logged.params if logged else None) or {})
    )
    v = RegisteredModelVersion(
        registered_model_id=rm.id,
        version=int(top or 0) + 1,
        run_id=src_run.id if src_run else None,
        stored_path=stored,
        sha256=None,
        size_bytes=size,
        params=params,
        metrics=metrics,
        status="staging",
        notes=description,
        deployable=False,
        source=shown_source[:1024],
        logged_model_id=logged.id if logged else None,
        kv_tags=dict(tags or {}),
    )
    db.add(v)
    touch(rm)
    db.commit()
    db.refresh(v)
    return v


def download_uri(db: Session, v: RegisteredModelVersion) -> str:
    """Where the files of a version live in the artifact URI form, or ``""`` when they do not.

    Versions made by an AutoML run keep their model in our own storage, which the protocol
    cannot download: the answer is empty for them.
    """
    if v.logged_model_id:
        m = db.get(TrackingLoggedModel, v.logged_model_id)
        if m is not None:
            return f"mlflow-artifacts:/{m.experiment_id}/models/{m.id}/artifacts"
    path = v.stored_path or ""
    if path.startswith("tracking-run:"):
        rid, _, sub = path[len("tracking-run:") :].partition("/")
        run = db.get(Run, rid)
        if run is not None:
            base = f"mlflow-artifacts:/{run.experiment_id}/{run.id}/artifacts"
            return f"{base}/{sub}" if sub else base
    return ""
