"""Registry governance routes: aliases, promotion between workspaces and installations, CI status.

Aliases (``@champion``) have been readable through the tracking-compatible API; these routes
are the same table for the web app and the SDK. Every alias move is a registry event (webhook
and, when linked, a commit status). Transfers copy a version to another workspace of this
installation, or export and import a signed bundle between installations; the validator gate
runs on import.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.registry import _model_access, _model_write
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    GitRepository,
    RegisteredModel,
    RegisteredModelAlias,
    RegisteredModelVersion,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.evidence import signing
from pycaret_server.govern2 import ci, events, limits, transfer
from pycaret_server.govern2.models import ModelTransfer, RegistryCiLink, TransferTrustedKey
from pycaret_server.tracking import registry_compat as rc

router = APIRouter(tags=["registry-governance"])
Db = Annotated[Session, Depends(get_db)]


def _version(db: Session, model_id: str, version_id: str) -> RegisteredModelVersion:
    v = db.get(RegisteredModelVersion, version_id)
    if v is None or v.registered_model_id != model_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    return v


# ------------------------------------------------------------------ aliases


class AliasSet(BaseModel):
    version_id: str | None = None
    version: int | None = Field(default=None, ge=1)


def _alias_json(db: Session, rm: RegisteredModel) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(RegisteredModelAlias).where(RegisteredModelAlias.registered_model_id == rm.id).order_by(RegisteredModelAlias.alias)
    ).all()
    numbers = {
        vid: n
        for vid, n in db.execute(
            select(RegisteredModelVersion.id, RegisteredModelVersion.version).where(
                RegisteredModelVersion.registered_model_id == rm.id
            )
        ).all()
    }
    return [{"alias": a.alias, "version_id": a.version_id, "version": numbers.get(a.version_id)} for a in rows]


@router.get("/registered-models/{model_id}/aliases", summary="Aliases of a registered model")
def list_aliases(model_id: str, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    return _alias_json(db, _model_access(model_id, user, db))


@router.put("/registered-models/{model_id}/aliases/{alias}", summary="Point an alias at a version")
def set_alias(model_id: str, alias: str, payload: AliasSet, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    """Create the alias or move it. Pass ``version_id`` or the version ``version`` number."""
    rm = _model_write(model_id, user, db)
    name = rc.check_alias(alias)
    if payload.version_id:
        v = _version(db, rm.id, payload.version_id)
    elif payload.version:
        v = db.scalar(
            select(RegisteredModelVersion).where(
                RegisteredModelVersion.registered_model_id == rm.id, RegisteredModelVersion.version == payload.version
            )
        )
        if v is None:
            raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    else:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "alias_version_required", "give a version to point the alias at")
    row = db.get(RegisteredModelAlias, (rm.id, name))
    if row is not None:
        row.version_id = v.id
    else:
        n = len(_alias_json(db, rm))
        if n >= rc.MAX_ALIASES:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "tracking_workspace_limit",
                f"this model already has {n} aliases", what="aliases", max=rc.MAX_ALIASES,
            )
        db.add(RegisteredModelAlias(registered_model_id=rm.id, alias=name, version_id=v.id))
    rc.touch(rm)
    audit.record_event(
        db, "registry.alias.set", user_id=user.id, workspace_id=rm.workspace_id, target_type="registered_model",
        target_id=rm.id, payload={"alias": name, "version": v.version},
    )
    db.commit()
    return _alias_json(db, rm)


@router.delete("/registered-models/{model_id}/aliases/{alias}", summary="Remove an alias")
def delete_alias(model_id: str, alias: str, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    rm = _model_write(model_id, user, db)
    row = db.get(RegisteredModelAlias, (rm.id, alias.strip()))
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "registry_alias_not_found", f"alias {alias} does not exist on this model",
            alias=alias[:256],
        )
    db.delete(row)
    rc.touch(rm)
    audit.record_event(
        db, "registry.alias.remove", user_id=user.id, workspace_id=rm.workspace_id, target_type="registered_model",
        target_id=rm.id, payload={"alias": alias},
    )
    db.commit()
    return _alias_json(db, rm)


@router.get("/registry-events", summary="Registry events a webhook or CI link can listen to")
def registry_event_names(user: CurrentUser) -> dict[str, list[str]]:  # noqa: ARG001
    return {"events": list(events.EVENTS), "ci_events": list(ci.LINK_EVENTS)}


# ------------------------------------------------------------------ transfers


class CopyIn(BaseModel):
    workspace_id: str
    name: str | None = Field(default=None, max_length=128)


class TrustedKeyIn(BaseModel):
    public_key: str = Field(min_length=40, max_length=64)
    label: str = Field(min_length=1, max_length=120)


class TransferSettings(BaseModel):
    require_validated_source: bool


def _transfer_json(t: ModelTransfer) -> dict[str, Any]:
    return {
        "id": t.id,
        "workspace_id": t.workspace_id,
        "direction": t.direction,
        "peer_kind": t.peer_kind,
        "peer_key_id": t.peer_key_id,
        "peer_workspace_id": t.peer_workspace_id,
        "peer_model_name": t.peer_model_name,
        "peer_version": t.peer_version,
        "peer_version_id": t.peer_version_id,
        "local_model_id": t.local_model_id,
        "local_version_id": t.local_version_id,
        "bundle_sha256": t.bundle_sha256,
        "size_bytes": t.size_bytes,
        "signature_ok": t.signature_ok,
        "validation": t.validation,
        "note": t.note,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "created_by": t.created_by,
    }


@router.post(
    "/registered-models/{model_id}/versions/{version_id}/copy",
    status_code=status.HTTP_201_CREATED,
    summary="Copy a version to another workspace of this installation",
)
def copy_version(model_id: str, version_id: str, payload: CopyIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    """The target workspace gets a staging version (never current) and, when it requires
    independent validation, a validation request. Needs write access in both workspaces."""
    rm = _model_write(model_id, user, db)
    v = _version(db, rm.id, version_id)
    if db.get(Workspace, payload.workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, payload.workspace_id)
    result = transfer.copy_to_workspace(db, v, payload.workspace_id, user_id=user.id, name=payload.name)
    audit.record_event(
        db, "registry.version.copy", user_id=user.id, workspace_id=rm.workspace_id, target_type="registered_model",
        target_id=rm.id, payload={"version": v.version, "to_workspace": payload.workspace_id},
    )
    db.commit()
    return result


@router.get(
    "/registered-models/{model_id}/versions/{version_id}/bundle",
    summary="Export a version as a signed bundle",
)
def export_bundle(model_id: str, version_id: str, user: CurrentUser, db: Db) -> Response:
    rm = _model_write(model_id, user, db)
    v = _version(db, rm.id, version_id)
    data, _manifest = transfer.build_bundle(db, v, actor_id=user.id)
    transfer.record_export(
        db, v, rm, bundle_sha=hashlib.sha256(data).hexdigest(), size=len(data), user_id=user.id,
    )
    audit.record_event(
        db, "registry.version.export", user_id=user.id, workspace_id=rm.workspace_id, target_type="registered_model",
        target_id=rm.id, payload={"version": v.version},
    )
    db.commit()
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in rm.name)[:60]
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe}-v{v.version}.mlbundle.zip"'},
    )


async def _read_upload(file: UploadFile) -> bytes:
    from pycaret_server.config import get_settings

    cap = get_settings().transfer_max_bytes + 4 * 1024 * 1024
    data = await file.read(cap + 1)
    if len(data) > cap:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "bundle_too_large",
            "the bundle is larger than this installation accepts", max_bytes=cap,
        )
    return data


@router.post("/workspaces/{workspace_id}/model-bundles/inspect", summary="Check a bundle without importing it")
async def inspect_bundle(workspace_id: str, user: CurrentUser, db: Db, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    data = await _read_upload(file)
    return transfer.inspect_bundle(db, workspace_id, data)


@router.post(
    "/workspaces/{workspace_id}/model-bundles",
    status_code=status.HTTP_201_CREATED,
    summary="Import a signed bundle as a new staging version",
)
async def import_bundle(
    workspace_id: str, user: CurrentUser, db: Db, file: Annotated[UploadFile, File()], name: str | None = None
) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    data = await _read_upload(file)
    result = transfer.import_bundle(db, workspace_id, user.id, data, name=name)
    audit.record_event(
        db, "registry.version.import", user_id=user.id, workspace_id=workspace_id, target_type="registered_model",
        target_id=result["model_id"], payload={"version": result["version"], "validation": result["validation"]},
    )
    db.commit()
    return result


@router.get("/workspaces/{workspace_id}/model-transfers", summary="Copies, exports and imports of a workspace")
def list_transfers(
    workspace_id: str, user: CurrentUser, db: Db, model_id: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    _require_access(user, db, workspace_id)
    q = select(ModelTransfer).where(ModelTransfer.workspace_id == workspace_id)
    if model_id:
        q = q.where(ModelTransfer.local_model_id == model_id)
    rows = db.scalars(q.order_by(ModelTransfer.created_at.desc()).limit(max(1, min(limit, 500)))).all()
    return [_transfer_json(t) for t in rows]


@router.get("/workspaces/{workspace_id}/transfer-settings", summary="Transfer settings and this installation's key")
def get_transfer_settings(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    ws = db.get(Workspace, workspace_id)
    assert ws is not None
    return {
        "require_validated_source": bool((ws.config or {}).get(transfer.REQUIRE_SOURCE_KEY)),
        "public_key": signing.public_info(),
        "imports_today": limits.transfers_today(db, workspace_id),
    }


@router.put("/workspaces/{workspace_id}/transfer-settings", summary="Change the transfer settings")
def put_transfer_settings(workspace_id: str, payload: TransferSettings, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_admin(user, db, workspace_id)
    ws = db.get(Workspace, workspace_id)
    assert ws is not None
    cfg = dict(ws.config or {})
    cfg[transfer.REQUIRE_SOURCE_KEY] = payload.require_validated_source
    ws.config = cfg
    audit.record_event(
        db, "registry.transfer.settings", user_id=user.id, workspace_id=workspace_id, target_type="workspace",
        target_id=workspace_id, payload={"require_validated_source": payload.require_validated_source},
    )
    db.commit()
    return get_transfer_settings(workspace_id, user, db)


def _key_json(k: TransferTrustedKey) -> dict[str, Any]:
    return {
        "id": k.id, "key_id": k.key_id, "public_key": k.public_key, "label": k.label,
        "created_at": k.created_at.isoformat() if k.created_at else None,
    }


@router.get("/workspaces/{workspace_id}/transfer-keys", summary="Installations whose bundles this workspace trusts")
def list_keys(workspace_id: str, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(TransferTrustedKey).where(TransferTrustedKey.workspace_id == workspace_id).order_by(TransferTrustedKey.created_at)
    ).all()
    return [_key_json(k) for k in rows]


@router.post("/workspaces/{workspace_id}/transfer-keys", status_code=status.HTTP_201_CREATED, summary="Trust an installation's key")
def add_key(workspace_id: str, payload: TrustedKeyIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_admin(user, db, workspace_id)
    row = transfer.add_trusted_key(db, workspace_id, user.id, payload.public_key, payload.label)
    audit.record_event(
        db, "registry.transfer.trust", user_id=user.id, workspace_id=workspace_id, target_type="workspace",
        target_id=workspace_id, payload={"key_id": row.key_id, "label": row.label},
    )
    db.commit()
    return _key_json(row)


@router.delete("/workspaces/{workspace_id}/transfer-keys/{key_row_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Stop trusting a key")
def delete_key(workspace_id: str, key_row_id: str, user: CurrentUser, db: Db) -> None:
    _require_admin(user, db, workspace_id)
    row = db.get(TransferTrustedKey, key_row_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "trusted_key_not_found", "trusted key not found")
    audit.record_event(
        db, "registry.transfer.untrust", user_id=user.id, workspace_id=workspace_id, target_type="workspace",
        target_id=workspace_id, payload={"key_id": row.key_id},
    )
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ CI links


class CiLinkIn(BaseModel):
    git_repository_id: str
    registered_model_id: str | None = None
    context: str = Field(default="mymlflow/registry", min_length=1, max_length=120)
    events: list[str] | None = None
    enabled: bool = True


class CiLinkPatch(BaseModel):
    context: str | None = Field(default=None, min_length=1, max_length=120)
    events: list[str] | None = None
    enabled: bool | None = None


class CiTest(BaseModel):
    sha: str = Field(min_length=7, max_length=64)


def _link_json(link: RegistryCiLink) -> dict[str, Any]:
    return {
        "id": link.id,
        "workspace_id": link.workspace_id,
        "git_repository_id": link.git_repository_id,
        "registered_model_id": link.registered_model_id,
        "context": link.context,
        "events": list(link.events or []),
        "enabled": link.enabled,
        "last_at": link.last_at.isoformat() if link.last_at else None,
        "last_state": link.last_state,
        "last_sha": link.last_sha,
        "last_error": link.last_error,
    }


def _clean_events(raw: list[str] | None) -> list[str]:
    names = list(raw) if raw else list(ci.LINK_EVENTS)
    bad = [n for n in names if n not in ci.LINK_EVENTS]
    if bad:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "registry_event_unknown", f"unknown registry event: {bad[0]}", event=bad[0]
        )
    return names


@router.get("/workspaces/{workspace_id}/registry-ci-links", summary="Commit-status links of the registry")
def list_links(workspace_id: str, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(RegistryCiLink).where(RegistryCiLink.workspace_id == workspace_id).order_by(RegistryCiLink.created_at)
    ).all()
    return [_link_json(r) for r in rows]


@router.post("/workspaces/{workspace_id}/registry-ci-links", status_code=status.HTTP_201_CREATED, summary="Report registry events as a GitHub commit status")
def create_link(workspace_id: str, payload: CiLinkIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_admin(user, db, workspace_id)
    repo = db.get(GitRepository, payload.git_repository_id)
    if repo is None or repo.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "git_repository_not_found", "git repository not found")
    if repo.provider != "github":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "ci_link_provider_unsupported",
            "commit statuses are only sent to GitHub repositories", provider=repo.provider,
        )
    if payload.registered_model_id:
        m = db.get(RegisteredModel, payload.registered_model_id)
        if m is None or m.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "registered_model_not_found", "registered model not found")
    link = RegistryCiLink(
        workspace_id=workspace_id, git_repository_id=repo.id, registered_model_id=payload.registered_model_id,
        context=payload.context.strip(), events=_clean_events(payload.events), enabled=payload.enabled, created_by=user.id,
    )
    db.add(link)
    audit.record_event(
        db, "registry.ci_link.create", user_id=user.id, workspace_id=workspace_id, target_type="workspace",
        target_id=workspace_id, payload={"repository": repo.url, "model": payload.registered_model_id},
    )
    db.commit()
    db.refresh(link)
    return _link_json(link)


def _link(db: Session, link_id: str) -> RegistryCiLink:
    link = db.get(RegistryCiLink, link_id)
    if link is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ci_link_not_found", "link not found")
    return link


@router.patch("/registry-ci-links/{link_id}", summary="Change a commit-status link")
def patch_link(link_id: str, payload: CiLinkPatch, user: CurrentUser, db: Db) -> dict[str, Any]:
    link = _link(db, link_id)
    _require_admin(user, db, link.workspace_id)
    if payload.context is not None:
        link.context = payload.context.strip()
    if payload.events is not None:
        link.events = _clean_events(payload.events)
    if payload.enabled is not None:
        link.enabled = payload.enabled
    db.commit()
    return _link_json(link)


@router.delete("/registry-ci-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a commit-status link")
def delete_link(link_id: str, user: CurrentUser, db: Db) -> None:
    link = _link(db, link_id)
    _require_admin(user, db, link.workspace_id)
    db.delete(link)
    db.commit()


@router.post("/registry-ci-links/{link_id}/test", summary="Send a test commit status")
def test_link(link_id: str, payload: CiTest, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Posts a ``pending`` status on ``sha`` so the repository and token can be checked."""
    link = _link(db, link_id)
    _require_admin(user, db, link.workspace_id)
    repo = db.get(GitRepository, link.git_repository_id)
    assert repo is not None
    ok, error = ci.post_status(repo, ci._token(db, repo), payload.sha.lower(), "pending", "mymlflow connection test", link.context)
    link.last_at = datetime.now(UTC)
    link.last_state = "pending" if ok else "error"
    link.last_sha = payload.sha.lower()
    link.last_error = error
    db.commit()
    return {"ok": ok, "error": error}
