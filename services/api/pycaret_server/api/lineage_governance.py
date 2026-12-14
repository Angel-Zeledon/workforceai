"""Lineage routes: column level, across workspaces, OpenLineage export, catalog sync."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.registry import _model_access
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.crypto import encrypt
from pycaret_server.db import (
    DataSource,
    PipelineSpec,
    RegisteredModelVersion,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.govern2 import catalogs, columns, limits, openlineage
from pycaret_server.govern2.models import CatalogConnection, ModelTransfer

router = APIRouter(tags=["lineage-governance"])
Db = Annotated[Session, Depends(get_db)]


# ------------------------------------------------------------------ column level


@router.get(
    "/registered-models/{model_id}/versions/{version_id}/column-lineage",
    summary="Which source columns reach a model version",
)
def version_column_lineage(model_id: str, version_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _model_access(model_id, user, db)
    v = db.get(RegisteredModelVersion, version_id)
    if v is None or v.registered_model_id != model_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "version_not_found", "version not found")
    return columns.for_version(db, v)


@router.get("/pipeline-specs/{spec_id}/column-lineage", summary="Column lineage of a recipe")
def spec_column_lineage(spec_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    from pycaret_server.api.project_access import require_spec_role

    spec, _e, _p = require_spec_role(db, user, spec_id, "viewer")
    assert isinstance(spec, PipelineSpec)
    return columns.for_spec(db, spec)


@router.get("/workspaces/{workspace_id}/lineage/column-impact", summary="What breaks if a source column changes")
def column_impact(
    workspace_id: str, user: CurrentUser, db: Db,
    data_source_id: Annotated[str, Query(min_length=1)], column: Annotated[str, Query(min_length=1, max_length=256)],
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    ds = db.get(DataSource, data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return columns.impact_of_column(db, workspace_id, data_source_id, column)


# ------------------------------------------------------------------ across workspaces


@router.get("/workspaces/{workspace_id}/lineage/cross-workspace", summary="Where this workspace's models came from and went")
def cross_workspace(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Edges of the transfers (copies, exports, imports). A peer workspace is named only to its members."""
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ModelTransfer).where(ModelTransfer.workspace_id == workspace_id).order_by(ModelTransfer.created_at.desc()).limit(500)
    ).all()
    visible: dict[str, str | None] = {}

    def peer_name(ws_id: str | None) -> str | None:
        if not ws_id:
            return None
        if ws_id not in visible:
            ws = db.get(Workspace, ws_id)
            ok = False
            if ws is not None:
                try:
                    _require_access(user, db, ws_id)
                    ok = True
                except ApiError:
                    ok = False
            visible[ws_id] = ws.name if ws is not None and ok else None
        return visible[ws_id]

    edges = []
    for t in rows:
        inbound = t.direction == "import"
        edges.append(
            {
                "id": t.id,
                "direction": "in" if inbound else "out",
                "kind": t.direction,
                "peer_kind": t.peer_kind,
                "peer_workspace_id": t.peer_workspace_id,
                "peer_workspace_name": peer_name(t.peer_workspace_id),
                "peer_key_id": t.peer_key_id,
                "peer_model_name": t.peer_model_name,
                "peer_version": t.peer_version,
                "local_model_id": t.local_model_id,
                "local_version_id": t.local_version_id,
                "validation": t.validation,
                "at": t.created_at.isoformat() if t.created_at else None,
            }
        )
    return {"workspace_id": workspace_id, "edges": edges}


# ------------------------------------------------------------------ OpenLineage


class EmitIn(BaseModel):
    url: str = Field(min_length=8, max_length=512)
    api_key: str | None = Field(default=None, max_length=512)
    version_id: str | None = None
    limit: int = Field(default=100, ge=1, le=openlineage.MAX_EVENTS)


@router.get("/workspaces/{workspace_id}/lineage/openlineage", summary="OpenLineage events of the workspace")
def export_openlineage(
    workspace_id: str, user: CurrentUser, db: Db,
    since: datetime | None = None, limit: Annotated[int, Query(ge=1, le=openlineage.MAX_EVENTS)] = 100,
    version_id: str | None = None,
) -> list[dict[str, Any]]:
    """One ``COMPLETE`` run event per training run that produced a model version, with column lineage."""
    _require_access(user, db, workspace_id)
    return openlineage.export(db, workspace_id, since=since, limit=limit, version_id=version_id)


@router.post("/workspaces/{workspace_id}/lineage/openlineage/emit", summary="Send the OpenLineage events to a collector")
def emit_openlineage(workspace_id: str, payload: EmitIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    from pycaret_server.security.destinations import require_public_destination

    _require_admin(user, db, workspace_id)
    require_public_destination(payload.url)
    events = openlineage.export(db, workspace_id, limit=payload.limit, version_id=payload.version_id)
    result = openlineage.emit(payload.url, events, api_key=payload.api_key)
    audit.record_event(
        db, "lineage.openlineage.emit", user_id=user.id, workspace_id=workspace_id, target_type="workspace",
        target_id=workspace_id, payload={"events": len(events), "sent": result["sent"], "failed": result["failed"]},
    )
    db.commit()
    return {"events": len(events), **result}


# ------------------------------------------------------------------ catalogs


class CatalogIn(BaseModel):
    kind: str
    name: str = Field(min_length=1, max_length=80)
    config: dict[str, Any]
    secret: str = Field(min_length=1, max_length=4096)
    enabled: bool = True


class CatalogPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    config: dict[str, Any] | None = None
    secret: str | None = Field(default=None, min_length=1, max_length=4096)
    enabled: bool | None = None


def _conn_json(c: CatalogConnection) -> dict[str, Any]:
    return {
        "id": c.id,
        "workspace_id": c.workspace_id,
        "kind": c.kind,
        "name": c.name,
        "config": dict(c.config or {}),
        "has_secret": bool(c.secret_encrypted),
        "enabled": c.enabled,
        "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
        "last_status": c.last_status,
        "last_error": c.last_error,
        "last_summary": c.last_summary,
    }


def _conn(db: Session, conn_id: str) -> CatalogConnection:
    c = db.get(CatalogConnection, conn_id)
    if c is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "catalog_connection_not_found", "catalog connection not found")
    return c


def _unique(db: Session, workspace_id: str, name: str, exclude: str | None = None) -> None:
    other = db.scalar(
        select(CatalogConnection.id).where(CatalogConnection.workspace_id == workspace_id, CatalogConnection.name == name)
    )
    if other and other != exclude:
        raise ApiError(status.HTTP_409_CONFLICT, "catalog_connection_name_taken", "a connection with this name already exists", name=name)


@router.get("/workspaces/{workspace_id}/catalog-connections", summary="External catalogs this workspace publishes to")
def list_catalogs(workspace_id: str, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(CatalogConnection).where(CatalogConnection.workspace_id == workspace_id).order_by(CatalogConnection.created_at)
    ).all()
    return [_conn_json(c) for c in rows]


@router.post("/workspaces/{workspace_id}/catalog-connections", status_code=status.HTTP_201_CREATED, summary="Connect Unity Catalog or Microsoft Purview")
def create_catalog(workspace_id: str, payload: CatalogIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_admin(user, db, workspace_id)
    cfg = catalogs.clean_config(payload.kind, payload.config)
    limits.check_catalog_connections(db, workspace_id)
    name = payload.name.strip()
    _unique(db, workspace_id, name)
    row = CatalogConnection(
        workspace_id=workspace_id, kind=payload.kind, name=name, config=cfg,
        secret_encrypted=encrypt(payload.secret), enabled=payload.enabled, created_by=user.id,
    )
    db.add(row)
    audit.record_event(
        db, "catalog.connection.create", user_id=user.id, workspace_id=workspace_id, target_type="workspace",
        target_id=workspace_id, payload={"kind": payload.kind, "name": name},
    )
    db.commit()
    db.refresh(row)
    return _conn_json(row)


@router.patch("/catalog-connections/{conn_id}", summary="Change a catalog connection")
def patch_catalog(conn_id: str, payload: CatalogPatch, user: CurrentUser, db: Db) -> dict[str, Any]:
    c = _conn(db, conn_id)
    _require_admin(user, db, c.workspace_id)
    if payload.name is not None:
        _unique(db, c.workspace_id, payload.name.strip(), exclude=c.id)
        c.name = payload.name.strip()
    if payload.config is not None:
        c.config = catalogs.clean_config(c.kind, {**(c.config or {}), **payload.config})
    if payload.secret is not None:
        c.secret_encrypted = encrypt(payload.secret)
    if payload.enabled is not None:
        c.enabled = payload.enabled
    db.commit()
    return _conn_json(c)


@router.delete("/catalog-connections/{conn_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a catalog connection")
def delete_catalog(conn_id: str, user: CurrentUser, db: Db) -> None:
    c = _conn(db, conn_id)
    _require_admin(user, db, c.workspace_id)
    db.delete(c)
    db.commit()


@router.post("/catalog-connections/{conn_id}/test", summary="Check the credential of a catalog connection")
def test_catalog(conn_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    c = _conn(db, conn_id)
    _require_admin(user, db, c.workspace_id)
    try:
        return catalogs.check(c)
    except catalogs.CatalogError as exc:
        return {"ok": False, "error": str(exc)[:500]}
    except Exception as exc:  # noqa: BLE001 - network errors are an answer, not a crash
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}


@router.post("/catalog-connections/{conn_id}/sync", summary="Publish models and lineage to the catalog now")
def sync_catalog(conn_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    c = _conn(db, conn_id)
    _require_admin(user, db, c.workspace_id)
    result = catalogs.sync(db, c)
    audit.record_event(
        db, "catalog.sync", user_id=user.id, workspace_id=c.workspace_id, target_type="workspace",
        target_id=c.workspace_id, payload={"kind": c.kind, "status": result["status"]},
    )
    db.commit()
    return result
