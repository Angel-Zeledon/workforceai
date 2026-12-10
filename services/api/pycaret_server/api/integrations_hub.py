"""Integrations: browse and export to buckets, Hugging Face, Weights & Biases and Comet.

Connections themselves (create, test, list) are the existing ``/connections`` routes; this module
adds what the new kinds need on top:

- ``GET  /workspaces/{ws}/connections/{id}/browse``: folders and files of a bucket, or the Unity
  Catalog tree of a Databricks warehouse.
- ``POST /workspaces/{ws}/connections/{id}/export``: write a batch-prediction output or a model
  export to a bucket the connection allows writing to.
- ``/workspaces/{ws}/integrations/huggingface/...``: preview a repository (license, gating), import
  a dataset or a model, push a registered model to the user's repository.
- ``/workspaces/{ws}/integrations/wandb/...`` and ``.../runs/{id}/export``: bring runs in from
  Weights & Biases, send one of ours to W&B or Comet.

Every failure is coded (see ``errors.json``); vendor text never reaches the client.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.connections import (
    _get_connection,
    _require_sql_role,
    _resolve_secret,
    import_byte_cap,
    safe_driver_error,
    stamp_caps,
)
from pycaret_server.api.data_sources import (
    _check_name_available,
    _staging_dir,
    csv_convert,
    register_received,
)
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_dataset_count, check_storage_left
from pycaret_server.config import get_settings
from pycaret_server.datasources import get_driver
from pycaret_server.datasources.factory import OBJECT_KINDS
from pycaret_server.datasources.object_errors import IntegrationError
from pycaret_server.db import (
    BatchPrediction,
    Connection,
    RegisteredModel,
    RegisteredModelVersion,
    get_db,
)
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.interop import huggingface as hf
from pycaret_server.interop.errors import InteropError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.security.egress import EgressBlockedError

_log = logging.getLogger(__name__)
router = APIRouter(tags=["integrations"])

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,126}")


def _interop(exc: InteropError) -> ApiError:
    return from_exception(exc.status, exc)


def _limit(request: Request, user: Any, scope: str, per_minute: int) -> None:
    enforce_limit(request, f"integrations:{scope}", str(user.id), per_minute, 60)


def _token_of(
    db: Session, workspace_id: str, connection_id: str | None, kinds: tuple[str, ...], *, required: bool
) -> tuple[Connection | None, str | None]:
    """The connection (of one of ``kinds``) and its token; ``(None, None)`` when optional and absent."""
    if not connection_id:
        if required:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "integration_connection_required",
                "pick a connection that holds the access token",
            )
        return None, None
    c = _get_connection(db, workspace_id, connection_id)
    if c.kind not in kinds:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "integration_connection_wrong_kind",
            "this connection is not of the kind this action needs",
        )
    token = (_resolve_secret(db, c) or "").strip() or None
    if token is None and required:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "integration_connection_has_no_token",
            "this connection has no access token; link a secret to it",
        )
    return c, token


# ------------------------------------------------------------------ browse


@router.get(
    "/workspaces/{workspace_id}/connections/{connection_id}/browse",
    summary="Browse a bucket or a catalog",
)
def browse_connection(
    workspace_id: str,
    connection_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    path: str = "",
    cursor: str | None = None,
    limit: Annotated[int, Field(ge=1, le=1000)] = 200,
) -> dict:
    """One level of a bucket (folders and files, cursor-paged) or of a Databricks Unity Catalog.

    ``path`` is a bucket-relative folder (``data/2026/``) or ``catalog`` / ``catalog.schema``.
    Needs the role that may run SQL. Failures are coded like the connection test.
    """
    _require_sql_role(user, db, workspace_id)
    _limit(request, user, "browse", 120)
    c = _get_connection(db, workspace_id, connection_id)
    driver = get_driver(c.kind)
    browse = getattr(driver, "browse", None)
    if not callable(browse):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "connection_cannot_be_browsed",
            "this kind of connection has nothing to browse",
        )
    try:
        out = browse(
            config=stamp_caps(db, workspace_id, c.kind, dict(c.config or {})),
            secret_value=_resolve_secret(db, c),
            path=path,
            cursor=cursor,
            limit=limit,
        )
    except Exception as exc:  # noqa: BLE001
        raise _browse_error(exc) from exc
    return {"connection_id": c.id, "kind": c.kind, **out}


def _browse_error(exc: Exception) -> ApiError:
    from pycaret_server.datasources.connect_errors import classify_connect_error

    if isinstance(exc, EgressBlockedError):
        return ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc))
    fail = classify_connect_error(exc)
    if fail.code == "unknown":
        return ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", safe_driver_error(exc, "browse"))
    return ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", fail.message)


# ------------------------------------------------------------------ export


class ExportPayload(BaseModel):
    source_type: str = Field(description="`batch_prediction` or `model_version`.")
    source_id: str
    path: str = Field(min_length=1, max_length=1024, description="Bucket-relative file name.")
    format: str = Field(default="onnx", description="Model export format: onnx, joblib or bundle.")


@router.post(
    "/workspaces/{workspace_id}/connections/{connection_id}/export",
    summary="Export a result to a bucket",
)
def export_to_connection(
    workspace_id: str,
    connection_id: str,
    payload: ExportPayload,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Write a batch-prediction output file or a model export to a bucket path.

    The connection must be a bucket connection with writing turned on (``allow_write``), and the
    path must sit under its ``write_prefix`` when one is set. An existing file is replaced.
    """
    require_workspace_writer(user, db, workspace_id)
    _require_sql_role(user, db, workspace_id)
    _limit(request, user, "export", 30)
    c = _get_connection(db, workspace_id, connection_id)
    if c.kind not in OBJECT_KINDS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "connection_cannot_be_written",
            "only bucket connections can receive exported files",
        )
    data, content_type = _export_bytes(db, workspace_id, payload)
    from pycaret_server.datasources.object_driver import WriteDisabledError, WritePathError

    driver = get_driver(c.kind)
    config = dict(c.config or {})
    secret = _resolve_secret(db, c)
    try:
        key = driver.write_object(  # type: ignore[attr-defined]
            config=config, secret_value=secret, key=payload.path, data=data, content_type=content_type
        )
    except WriteDisabledError as exc:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "connection_is_read_only",
            "this connection is read-only; turn on writing in its settings to export files",
        ) from exc
    except WritePathError as exc:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "export_path_outside_write_prefix",
            f"this connection only writes under {exc.prefix}",
            prefix=exc.prefix,
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise _browse_error(exc) from exc
    return {"connection_id": c.id, "path": key, "bytes": len(data)}


def _export_bytes(db: Session, workspace_id: str, payload: ExportPayload) -> tuple[bytes, str]:
    if payload.source_type == "batch_prediction":
        b = db.get(BatchPrediction, payload.source_id)
        if b is None or b.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "batch_job_not_found", "batch job not found")
        if b.status != "succeeded" or not b.output_uri:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "batch_job_is_status_no_result_file",
                f"batch job is {b.status!r}; no result file available",
                status_=b.status,
            )
        from pycaret_server.storage import get_object_store

        try:
            blob = get_object_store().get_bytes(b.output_uri)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(
                status.HTTP_410_GONE,
                "batch_job_result_file_no_longer_exists",
                "the result file no longer exists",
            ) from exc
        from pycaret_server.batch_predictions import media_type_for

        return blob, media_type_for(b.input_format)
    if payload.source_type == "model_version":
        v = _version_in(db, workspace_id, payload.source_id)
        from pycaret_server.interop.exporting import render_version

        try:
            data, _name, media = render_version(db, v, payload.format)
        except InteropError as exc:
            raise _interop(exc) from exc
        return data, media
    raise ApiError(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        "export_source_unsupported",
        "the source must be a batch_prediction or a model_version",
    )


def _version_in(db: Session, workspace_id: str, version_id: str) -> RegisteredModelVersion:
    v = db.get(RegisteredModelVersion, version_id)
    m = db.get(RegisteredModel, v.registered_model_id) if v is not None else None
    if v is None or m is None or m.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "model_version_not_found", "model version not found"
        )
    return v


# ---------------------------------------------------------- Hugging Face


class HfPreviewPayload(BaseModel):
    connection_id: str | None = None
    repo_id: str = Field(max_length=200)
    kind: str = Field(default="dataset", description="`dataset` or `model`.")
    revision: str | None = Field(default=None, max_length=128)


@router.post(
    "/workspaces/{workspace_id}/integrations/huggingface/preview",
    summary="Preview a Hugging Face repository",
)
def hf_preview(
    workspace_id: str,
    payload: HfPreviewPayload,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """The repository's license (classified), gating, size hints and configurations.

    The token of the connection (when one is given) is used, so private and gated repos you
    can read show up. Nothing is downloaded.
    """
    require_workspace_writer(user, db, workspace_id)
    _limit(request, user, "hf", 60)
    _c, token = _token_of(db, workspace_id, payload.connection_id, ("huggingface",), required=False)
    try:
        if payload.kind == "model":
            return hf.model_card_info(payload.repo_id, token=token, revision=payload.revision)
        return hf.dataset_card(payload.repo_id, token=token, revision=payload.revision)
    except InteropError as exc:
        raise _interop(exc) from exc


class HfDatasetImport(BaseModel):
    connection_id: str | None = None
    repo_id: str = Field(max_length=200)
    config_name: str | None = Field(default=None, max_length=128)
    split: str | None = Field(default="train", max_length=64)
    revision: str | None = Field(default=None, max_length=128)
    name: str | None = Field(default=None, max_length=255)
    accept_license: bool = Field(
        default=False,
        description="Confirm the license when it is not plainly permissive (other, unknown, "
        "non-commercial or share-alike).",
    )


@router.post(
    "/workspaces/{workspace_id}/integrations/huggingface/datasets/import",
    status_code=status.HTTP_201_CREATED,
    summary="Import a Hugging Face dataset",
)
async def hf_import_dataset(
    workspace_id: str,
    payload: HfDatasetImport,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Stream a dataset split into a new data source (at most ``hf_import_max_rows`` rows).

    License rules: a plainly permissive license imports directly; any other needs
    ``accept_license``. A gated repo needs a connection whose token already has access. Image,
    audio and binary columns are dropped and listed in the answer. The license and the exact
    revision are stored on the source.
    """
    require_workspace_writer(user, db, workspace_id)
    _limit(request, user, "hf", 20)
    _c, token = _token_of(db, workspace_id, payload.connection_id, ("huggingface",), required=False)
    check_dataset_count(db, workspace_id)
    check_storage_left(db, workspace_id)
    s = get_settings()
    try:
        card = await run_in_threadpool(
            lambda: hf.dataset_card(payload.repo_id, token=token, revision=payload.revision)
        )
        hf.require_acceptance(card, accept_license=payload.accept_license)
        df, meta = await run_in_threadpool(
            lambda: hf.load_dataset_frame(
                payload.repo_id,
                config_name=payload.config_name,
                split=payload.split,
                revision=card.get("sha") or payload.revision,
                token=token,
                max_rows=s.hf_import_max_rows,
            )
        )
    except InteropError as exc:
        raise _interop(exc) from exc
    base = (payload.name or "").strip() or payload.repo_id.replace("/", "-")
    name = _check_name_available(db, workspace_id, base) if payload.name else _free_name(db, workspace_id, base)
    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        received = staging / f"{file_id}.download"
        await run_in_threadpool(lambda: df.to_csv(received, index=False))
        out = await register_received(
            workspace_id=workspace_id,
            user=user,
            db=db,
            staging=staging,
            received=received,
            total=received.stat().st_size,
            file_id=file_id,
            name=name,
            description=f"Imported from Hugging Face: {payload.repo_id}",
            source_format="csv",
            source_filename=f"{payload.repo_id.replace('/', '-')}.csv",
            convert=csv_convert,
            extra_config={
                "source": "huggingface",
                "hf_provenance": {
                    "repo_id": payload.repo_id,
                    "revision": card.get("sha"),
                    "config_name": payload.config_name,
                    "split": payload.split,
                    "license": card.get("license"),
                    "license_class": card.get("license_class"),
                    "gated": card.get("gated"),
                    "truncated": meta["truncated"],
                },
            },
        )
    out["hugging_face"] = {**meta, "license": card.get("license"), "license_class": card.get("license_class")}
    return out


def _free_name(db: Session, workspace_id: str, base: str) -> str:
    from pycaret_server.api.data_import import _free_name as free

    return free(db, workspace_id, base)


class HfModelImport(BaseModel):
    connection_id: str | None = None
    repo_id: str = Field(max_length=200)
    revision: str | None = Field(default=None, max_length=128)
    name: str | None = Field(default=None, max_length=128)
    accept_license: bool = False


@router.post(
    "/workspaces/{workspace_id}/integrations/huggingface/models/import",
    status_code=status.HTTP_201_CREATED,
    summary="Import a Hugging Face model into the registry",
)
async def hf_import_model(
    workspace_id: str,
    payload: HfModelImport,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Download the safe files of a model repo and register them as a new model version.

    Only non-pickle files are imported (safetensors, ONNX, JSON, text, GGUF ...). The version
    is marked ``flavor = huggingface`` with the repo, the exact commit and the license; it is
    stored, versioned and governed like any model, but our own serving runtime does not run it.
    """
    require_workspace_writer(user, db, workspace_id)
    _limit(request, user, "hf", 10)
    _c, token = _token_of(db, workspace_id, payload.connection_id, ("huggingface",), required=False)
    s = get_settings()
    cap = min(s.hf_model_max_bytes, import_byte_cap(db, workspace_id) or s.hf_model_max_bytes)
    try:
        card = await run_in_threadpool(
            lambda: hf.model_card_info(payload.repo_id, token=token, revision=payload.revision)
        )
        hf.require_acceptance(card, accept_license=payload.accept_license)
        files = hf.pick_model_files(card, max_bytes=cap)
    except InteropError as exc:
        raise _interop(exc) from exc
    check_storage_left(db, workspace_id, adding=sum(int(f.get("size") or 0) for f in files))
    tmp = Path(tempfile.mkdtemp(prefix="pycaret-hf-"))
    try:
        try:
            names = await run_in_threadpool(
                lambda: hf.download_model_files(
                    payload.repo_id,
                    files=files,
                    revision=card.get("sha") or payload.revision,
                    token=token,
                    local_dir=str(tmp),
                )
            )
        except InteropError as exc:
            raise _interop(exc) from exc
        return await run_in_threadpool(
            lambda: _register_model(db, user, workspace_id, payload, card, tmp, names)
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _register_model(
    db: Session, user: Any, workspace_id: str, payload: HfModelImport, card: dict[str, Any], root: Path, names: list[str]
) -> dict:
    from pycaret_server.storage import get_object_store

    name = (payload.name or payload.repo_id.replace("/", "-")).strip()[:128]
    if not _NAME.fullmatch(name):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "model_name_invalid",
            "a model name may only contain letters, digits, spaces, '.', '-' and '_'",
        )
    model = db.scalar(
        select(RegisteredModel).where(
            RegisteredModel.workspace_id == workspace_id, RegisteredModel.name == name
        )
    )
    if model is None:
        model = RegisteredModel(
            workspace_id=workspace_id,
            name=name,
            description=f"Imported from Hugging Face: {payload.repo_id}",
            tags=["huggingface"],
            created_by=user.id,
            owner_user_id=user.id,
        )
        db.add(model)
        db.flush()
    number = int(
        db.scalar(
            select(func.coalesce(func.max(RegisteredModelVersion.version), 0)).where(
                RegisteredModelVersion.registered_model_id == model.id
            )
        )
        or 0
    ) + 1
    store = get_object_store()
    base = f"hf-models/{workspace_id}/{model.id}/{number}"
    total = 0
    listing = []
    for rel in names:
        data = (root / rel).read_bytes()
        store.put_bytes(f"{base}/{rel}", data)
        total += len(data)
        listing.append({"name": rel, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {
        "flavor": "huggingface",
        "repo_id": payload.repo_id,
        "revision": card.get("sha"),
        "license": card.get("license"),
        "license_class": card.get("license_class"),
        "files": listing,
    }
    blob = json.dumps(manifest, indent=1).encode("utf-8")
    uri = store.put_bytes(f"{base}/manifest.json", blob)
    version = RegisteredModelVersion(
        registered_model_id=model.id,
        version=number,
        stored_path=uri,
        sha256=hashlib.sha256(blob).hexdigest(),
        size_bytes=min(total, 2**31 - 1),
        params={
            "flavor": "huggingface",
            "repo_id": payload.repo_id,
            "revision": card.get("sha"),
            "license": card.get("license"),
            "license_class": card.get("license_class"),
        },
        metrics={},
        status="staging",
        promoted_by=user.id,
        notes=f"Imported from huggingface.co/{payload.repo_id} ({len(listing)} files).",
    )
    db.add(version)
    db.flush()
    if model.current_version_id is None:
        model.current_version_id = version.id
    db.commit()
    return {
        "registered_model_id": model.id,
        "version_id": version.id,
        "version": number,
        "name": name,
        "files": len(listing),
        "bytes": total,
        "license": card.get("license"),
        "license_class": card.get("license_class"),
    }


class HfModelPush(BaseModel):
    connection_id: str
    version_id: str
    repo_id: str = Field(max_length=200, description="`owner/name` under the token's account.")
    format: str = Field(default="onnx", description="onnx, joblib or bundle.")
    license: str = Field(max_length=64, description="License id for the model card, for example apache-2.0.")
    private: bool = True
    commit_message: str = Field(default="Upload from mymlflow", max_length=200)


@router.post(
    "/workspaces/{workspace_id}/integrations/huggingface/models/push",
    summary="Push a registered model to Hugging Face",
)
async def hf_push_model(
    workspace_id: str,
    payload: HfModelPush,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Export a registered model version and upload it, with a model card, to the user's repo.

    The repo is created private unless ``private`` is false. A version that was itself imported
    from the Hub under a license that is not plainly permissive cannot be pushed back. Needs a
    Hugging Face connection whose token can write.
    """
    require_workspace_writer(user, db, workspace_id)
    _limit(request, user, "hf-push", 10)
    if not re.fullmatch(r"[a-z0-9][a-z0-9.+-]{1,63}", payload.license.strip().lower()):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "hf_license_invalid",
            "give the license as a Hugging Face license id, for example apache-2.0 or mit",
        )
    _c, token = _token_of(db, workspace_id, payload.connection_id, ("huggingface",), required=True)
    version = _version_in(db, workspace_id, payload.version_id)
    params = version.params or {}
    if params.get("flavor") == "huggingface" and params.get("license_class") != "permissive":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "hf_license_forbids_push",
            "this model was imported under a license that does not clearly allow redistribution, "
            "so it cannot be pushed back",
            license=str(params.get("license")),
        )
    model = db.get(RegisteredModel, version.registered_model_id)
    from pycaret_server.interop.exporting import render_version

    try:
        data, fname, _media = await run_in_threadpool(lambda: render_version(db, version, payload.format))
        card = hf.render_model_card(
            name=model.name if model else payload.repo_id,
            license_id=payload.license.strip().lower(),
            task=None,
            metrics={k: v for k, v in (version.metrics or {}).items() if isinstance(v, int | float)},
            params={k: v for k, v in (version.params or {}).items() if isinstance(v, str | int | float | bool)},
            export_format=payload.format,
            source_note="Exported from mymlflow.",
        )
        out = await run_in_threadpool(
            lambda: hf.push_files(
                payload.repo_id,
                files={fname: data, "README.md": card.encode("utf-8")},
                token=token,
                private=payload.private,
                commit_message=payload.commit_message,
            )
        )
    except InteropError as exc:
        raise _interop(exc) from exc
    return {**out, "file": fname, "bytes": len(data), "private": payload.private}


# -------------------------------------------------------------- trackers


@router.get(
    "/workspaces/{workspace_id}/integrations/wandb/projects",
    summary="List Weights & Biases projects",
)
def wandb_projects(
    workspace_id: str,
    connection_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    entity: str | None = None,
) -> dict:
    """Projects of a W&B entity (the token's own when ``entity`` is empty)."""
    require_workspace_writer(user, db, workspace_id)
    _limit(request, user, "wandb", 30)
    c, token = _token_of(db, workspace_id, connection_id, ("wandb",), required=True)
    from pycaret_server.interop import wandb_source

    try:
        return {"projects": wandb_source.list_projects(dict(c.config or {}), token or "", entity)}
    except InteropError as exc:
        raise _interop(exc) from exc
    except IntegrationError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc
    except EgressBlockedError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc


class WandbImport(BaseModel):
    connection_id: str
    entity: str = Field(max_length=128)
    project: str = Field(max_length=128)
    project_id: str = Field(description="Our project that receives the runs.")
    experiment_name: str | None = Field(default=None, max_length=128)
    run_ids: list[str] | None = Field(default=None, max_length=200)
    limit: int = Field(default=50, ge=1, le=500)


@router.post(
    "/workspaces/{workspace_id}/integrations/wandb/import",
    summary="Import Weights & Biases runs",
)
async def wandb_import(
    workspace_id: str,
    payload: WandbImport,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Bring runs of a W&B project in as tracked runs (params, tags, metric history, summary).

    At most ``wandb_import_max_runs`` runs per call and ``wandb_import_max_points`` points per
    run (thinned evenly). Runs already imported are skipped, so the call can be repeated. Files
    and artifacts are not downloaded; their names are kept on the run as a tag.
    """
    require_workspace_writer(user, db, workspace_id)
    _limit(request, user, "wandb", 6)
    c, token = _token_of(db, workspace_id, payload.connection_id, ("wandb",), required=True)
    from pycaret_server.interop import runs as run_import
    from pycaret_server.interop import wandb_source
    from pycaret_server.tracking import service as svc

    s = get_settings()
    limit = min(payload.limit, s.wandb_import_max_runs)
    exp_name = (payload.experiment_name or f"wandb {payload.entity}/{payload.project}")[:128]

    def fetch() -> list[Any]:
        src = wandb_source.WandbSource(
            dict(c.config or {}), token or "", payload.entity, payload.project, max_points=s.wandb_import_max_points
        )
        return list(src.iter_runs(limit=limit, run_ids=payload.run_ids))

    try:
        ext = await run_in_threadpool(fetch)
    except InteropError as exc:
        raise _interop(exc) from exc
    except (IntegrationError, EgressBlockedError) as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc
    project = db.get(svc.Project, payload.project_id)
    if project is None or project.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    report = await run_in_threadpool(
        lambda: run_import.import_runs(
            db, user, payload.project_id, exp_name, ext, source="wandb", max_points=s.wandb_import_max_points
        )
    )
    report.truncated = len(ext) >= limit and not payload.run_ids
    return report.as_dict()


class RunExportPayload(BaseModel):
    connection_id: str
    project: str = Field(max_length=128, description="Project name on the tracker.")
    entity: str | None = Field(default=None, max_length=128, description="W&B entity or Comet workspace.")


@router.post(
    "/workspaces/{workspace_id}/integrations/runs/{run_id}/export",
    summary="Export a run to Weights & Biases or Comet",
)
async def export_run(
    workspace_id: str,
    run_id: str,
    payload: RunExportPayload,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Send a tracked run (params, tags, metric history, final values) to W&B or Comet.

    The target follows the connection kind. Reading the run needs the viewer role; the export
    never changes it.
    """
    require_workspace_writer(user, db, workspace_id)
    _limit(request, user, "export-run", 10)
    c, token = _token_of(db, workspace_id, payload.connection_id, ("wandb", "comet"), required=True)
    from pycaret_server.interop import run_export

    s = get_settings()
    run = run_export.exportable_from_tracking(db, user, run_id, max_points=s.wandb_import_max_points)
    cfg = dict(c.config or {})
    try:
        if c.kind == "wandb":
            entity = payload.entity or cfg.get("entity")
            if not entity:
                raise InteropError(
                    "wandb_name_invalid", "Give the W&B entity (user or team) to export to."
                )
            return await run_in_threadpool(
                lambda: run_export.export_to_wandb(
                    run, config=cfg, token=token or "", entity=str(entity), project=payload.project
                )
            )
        return await run_in_threadpool(
            lambda: run_export.export_to_comet(
                run, config=cfg, token=token or "", workspace=payload.entity or cfg.get("workspace"), project=payload.project
            )
        )
    except InteropError as exc:
        raise _interop(exc) from exc
    except (IntegrationError, EgressBlockedError) as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        _log.warning("run export to %s failed: %s", c.kind, type(exc).__name__)
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY,
            "tracker_export_failed",
            "the tracker did not accept the run; check the token and the project name",
        ) from exc
