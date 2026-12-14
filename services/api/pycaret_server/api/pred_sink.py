"""Predictions and model health as data.

  GET    /deployments/{id}/prediction-sink                       sink settings, status and caps
  PUT    /deployments/{id}/prediction-sink                       turn publishing on / change it
  DELETE /deployments/{id}/prediction-sink                       turn it off (rows and data sources stay)
  POST   /deployments/{id}/prediction-sink/sync                  fold in online rows, republish, write back
  GET    /deployments/{id}/prediction-sink/rows                  newest rows (row security applied)
  GET    /deployments/{id}/health                                daily health table and headline numbers
  POST   /deployments/{id}/prediction-sink/dashboard             create the "Model in production" dashboard
  GET    /deployments/{id}/prediction-sink/destinations          write-back destinations
  POST   /deployments/{id}/prediction-sink/destinations          add one (insert or merge on keys)
  PATCH  /prediction-sink-destinations/{id}                      change it
  DELETE /prediction-sink-destinations/{id}                      remove it (the customer's table is never touched)
  POST   /prediction-sink-destinations/{id}/push                 write the pending rows now
  GET    /workspaces/{id}/prediction-sinks                       every sink of a workspace
  GET    /workspaces/{id}/connections/{cid}/write-back           is writing through this connection allowed
  PUT    /workspaces/{id}/connections/{cid}/write-back           allow / forbid it (admin)
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import bi_security
from pycaret_server.api.connections import SQL_RUN_ROLES
from pycaret_server.api.deployments import _get_internal_deployment
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.audit import record_event
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Connection, get_db
from pycaret_server.errors import ApiError
from pycaret_server.pred_sink import health, limits, service, writeback
from pycaret_server.pred_sink.models import PredSink, PredSinkDestination, PredWriteOptIn

router = APIRouter(tags=["prediction-sink"])
DB = Annotated[Session, Depends(get_db)]


class SinkBody(BaseModel):
    enabled: bool | None = None
    sources: list[Literal["batch", "schedule", "online"]] | None = Field(
        default=None, description="Which predictions are kept."
    )
    id_column: str | None = Field(default=None, max_length=120, description="Input column that identifies the person or thing scored.")
    extra_columns: list[str] | None = Field(default=None, max_length=service.MAX_EXTRA_COLUMNS)
    retention_days: int | None = Field(default=None, ge=1, le=3650)


class DestinationBody(BaseModel):
    connection_id: str = Field(max_length=36)
    target_table: str = Field(min_length=1, max_length=300)
    mode: Literal["append", "merge"] = "append"
    keys: list[str] = Field(default_factory=list, max_length=8)
    create_table: bool = True
    enabled: bool = True


class DestinationPatch(BaseModel):
    target_table: str | None = Field(default=None, min_length=1, max_length=300)
    mode: Literal["append", "merge"] | None = None
    keys: list[str] | None = Field(default=None, max_length=8)
    create_table: bool | None = None
    enabled: bool | None = None


class WriteBackBody(BaseModel):
    enabled: bool
    allowed_schema: str | None = Field(default=None, max_length=128)


def _sink_of(db: Session, d_id: str) -> PredSink:
    sink = service.get_sink(db, d_id)
    if sink is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pred_sink_not_found", "this deployment does not publish its predictions yet")
    return sink


def _dest_row(x: PredSinkDestination) -> dict[str, Any]:
    return {
        "id": x.id,
        "sink_id": x.sink_id,
        "connection_id": x.connection_id,
        "target_table": x.target_table,
        "mode": x.mode,
        "keys": x.keys or [],
        "create_table": x.create_table,
        "enabled": x.enabled,
        "pushed_flush": x.pushed_flush,
        "last_status": x.last_status,
        "last_error_code": x.last_error_code,
        "last_error_params": x.last_error_params,
        "last_rows": x.last_rows,
        "last_at": x.last_at.isoformat() if x.last_at else None,
    }


def _caps(db: Session, workspace_id: str) -> dict[str, Any]:
    out = {}
    for name in ("max_pred_sinks", "max_pred_sink_rows_per_day", "max_pred_sink_retention_days", "max_pred_sink_destinations"):
        out[name] = limits._cap(db, workspace_id, name)  # noqa: SLF001
    return out


def _full(db: Session, sink: PredSink) -> dict[str, Any]:
    dests = db.scalars(select(PredSinkDestination).where(PredSinkDestination.sink_id == sink.id).order_by(PredSinkDestination.created_at)).all()
    return {**service.dump_status(db, sink), "destinations": [_dest_row(x) for x in dests], "limits": _caps(db, sink.workspace_id)}


@router.get("/deployments/{deployment_id}/prediction-sink", summary="Prediction publishing of a deployment")
def get_sink(deployment_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    sink = service.get_sink(db, d.id)
    if sink is None:
        return {"configured": False, "table_name": service.table_name(d), "limits": _caps(db, d.workspace_id),
                "columns": service.predictions_columns(PredSink(extra_columns=[]))}
    return {"configured": True, **_full(db, sink)}


@router.put("/deployments/{deployment_id}/prediction-sink", summary="Publish the predictions of a deployment as data")
def put_sink(deployment_id: str, body: SinkBody, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    sink = service.configure(
        db, d, user.id,
        enabled=body.enabled, sources=body.sources, id_column=body.id_column,
        extra_columns=body.extra_columns, retention_days=body.retention_days,
    )
    if sink.enabled:
        try:
            service.materialize(db, sink)
        except Exception:  # noqa: BLE001 - settings are saved; the next sync retries
            db.rollback()
    record_event(db, "prediction_sink.configure", request=request, user_id=user.id, workspace_id=d.workspace_id,
                 target_type="deployment", target_id=d.id, payload={"sources": sink.sources, "enabled": sink.enabled})
    db.commit()
    return {"configured": True, **_full(db, sink)}


@router.delete("/deployments/{deployment_id}/prediction-sink", summary="Stop publishing predictions")
def disable_sink(deployment_id: str, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    sink = _sink_of(db, d.id)
    sink.enabled = False
    record_event(db, "prediction_sink.disable", request=request, user_id=user.id, workspace_id=d.workspace_id,
                 target_type="deployment", target_id=d.id, payload={})
    db.commit()
    return {"configured": True, **_full(db, sink)}


@router.post("/deployments/{deployment_id}/prediction-sink/sync", summary="Fold in new predictions and republish")
def sync_sink(deployment_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    sink = _sink_of(db, d.id)
    result = service.sync(db, sink)
    return {"result": result, **_full(db, sink)}


@router.get("/deployments/{deployment_id}/prediction-sink/rows", summary="Newest published predictions")
def sink_rows(deployment_id: str, user: CurrentUser, db: DB, limit: Annotated[int, Query(ge=1, le=200)] = 20) -> dict[str, Any]:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    sink = _sink_of(db, d.id)
    frame = service.rows_frame(db, sink, limit=2000)
    if sink.data_source_id:
        viewer = bi_security.viewer_for(db, user, d.workspace_id)
        frame = bi_security.secure_frame(db, viewer, "data_source", sink.data_source_id, frame)
    frame = frame.tail(limit).iloc[::-1]
    rows = [[None if v != v else v for v in r] for r in frame.astype(object).where(frame.notna(), None).values.tolist()]
    return {"columns": [str(c) for c in frame.columns], "rows": rows}


@router.get("/deployments/{deployment_id}/health", summary="Daily model health of a deployment")
def deployment_health(deployment_id: str, user: CurrentUser, db: DB, days: Annotated[int, Query(ge=1, le=365)] = 30) -> dict[str, Any]:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    rows = health.health_rows(db, d, days)
    return {
        "deployment_id": d.id,
        "days": days,
        "columns": service.HEALTH_COLUMNS,
        "rows": rows,
        "kpis": {m: health.kpi(db, d, m, days)["value"] for m in health.MEASURES},
    }


@router.post("/deployments/{deployment_id}/prediction-sink/dashboard", status_code=status.HTTP_201_CREATED,
             summary="Create the Model in production dashboard")
def make_dashboard(deployment_id: str, request: Request, user: CurrentUser, db: DB, language: Literal["en", "es"] = "en") -> dict[str, Any]:
    from pycaret_server.api import dashboards as dashboards_api
    from pycaret_server.dashboards import limits as dash_limits
    from pycaret_server.dashboards import service as dash_service
    from pycaret_server.pred_sink import template

    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    sink = _sink_of(db, d.id)
    dash_limits.check_dashboard_quota(db, d.workspace_id)
    service.materialize(db, sink)
    raw = template.model_in_production(sink, d.endpoint_slug, with_predictions=bool(service.count_rows(db, sink)), language=language)
    spec = dashboards_api._validated(db, user, d.workspace_id, raw)  # noqa: SLF001
    dash = dash_service.create(db, d.workspace_id, user.id, spec, "Model in production")
    service.link_lineage(db, d.workspace_id, "deployment", d.id, "dashboard", dash.id, "monitored_by", None)
    record_event(db, "prediction_sink.dashboard", request=request, user_id=user.id, workspace_id=d.workspace_id,
                 target_type="dashboard", target_id=dash.id, payload={"deployment_id": d.id})
    db.commit()
    return {"dashboard_id": dash.id, "title": spec["title"]}


# ------------------------------------------------------------------ destinations


@router.get("/deployments/{deployment_id}/prediction-sink/destinations", summary="Write-back destinations")
def list_destinations(deployment_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    sink = _sink_of(db, d.id)
    return {"items": _full(db, sink)["destinations"], "kinds": list(writeback.KINDS)}


def _clean_keys(keys: list[str]) -> list[str]:
    from pycaret_server.datasources.write_frame import clean_column

    return list(dict.fromkeys(clean_column(k) for k in keys))


@router.post("/deployments/{deployment_id}/prediction-sink/destinations", status_code=status.HTTP_201_CREATED,
             summary="Write predictions to a table of a customer database")
def add_destination(deployment_id: str, body: DestinationBody, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    _require_sql(user, db, d.workspace_id)
    sink = _sink_of(db, d.id)
    keys = _clean_keys(body.keys) or (list(writeback.DEFAULT_KEYS) if body.mode == "merge" else [])
    cols = service.predictions_columns(sink)
    if body.mode == "merge" and any(k not in cols for k in keys):
        raise service.sink_error("write_keys_missing", "a key column is not one of the published columns", columns=", ".join(k for k in keys if k not in cols))
    limits.check_destination_quota(db, d.workspace_id)
    c = writeback.check_destination(db, d.workspace_id, body.connection_id, body.target_table, body.mode, keys)
    dest = PredSinkDestination(
        sink_id=sink.id, workspace_id=d.workspace_id, connection_id=c.id, target_table=body.target_table.strip(),
        mode=body.mode, keys=keys, create_table=body.create_table, enabled=body.enabled, created_by=user.id,
    )
    db.add(dest)
    db.flush()
    service.link_lineage(db, d.workspace_id, "deployment", d.id, "connection", c.id, "writes_to", {"table": dest.target_table})
    record_event(db, "prediction_sink.destination.add", request=request, user_id=user.id, workspace_id=d.workspace_id,
                 target_type="deployment", target_id=d.id, payload={"table": dest.target_table, "mode": dest.mode})
    db.commit()
    return _dest_row(dest)


def _dest(db: Session, destination_id: str) -> tuple[PredSinkDestination, PredSink]:
    x = db.get(PredSinkDestination, destination_id)
    if x is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pred_sink_destination_not_found", "destination not found")
    return x, db.get(PredSink, x.sink_id)  # type: ignore[return-value]


def _require_sql(user: Any, db: Session, workspace_id: str) -> None:
    m = _require_access(user, db, workspace_id)
    if not user.is_superuser and (m is None or m.role not in SQL_RUN_ROLES):
        raise ApiError(status.HTTP_403_FORBIDDEN, "your_workspace_role_cannot_run_queries_against",
                       "your workspace role cannot run queries against connections")


@router.patch("/prediction-sink-destinations/{destination_id}", summary="Change a write-back destination")
def patch_destination(destination_id: str, body: DestinationPatch, user: CurrentUser, db: DB) -> dict[str, Any]:
    x, _sink = _dest(db, destination_id)
    require_workspace_writer(user, db, x.workspace_id)
    _require_sql(user, db, x.workspace_id)
    table = body.target_table.strip() if body.target_table else x.target_table
    mode = body.mode or x.mode
    keys = _clean_keys(body.keys) if body.keys is not None else list(x.keys or [])
    if mode == "merge" and not keys:
        keys = list(writeback.DEFAULT_KEYS)
    writeback.check_destination(db, x.workspace_id, x.connection_id, table, mode, keys)
    if table != x.target_table or mode != x.mode:
        x.pushed_flush = 0 if table != x.target_table else x.pushed_flush
    x.target_table, x.mode, x.keys = table, mode, keys
    if body.create_table is not None:
        x.create_table = body.create_table
    if body.enabled is not None:
        x.enabled = body.enabled
    db.commit()
    return _dest_row(x)


@router.delete("/prediction-sink-destinations/{destination_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Remove a write-back destination")
def delete_destination(destination_id: str, user: CurrentUser, db: DB) -> None:
    x, _sink = _dest(db, destination_id)
    require_workspace_writer(user, db, x.workspace_id)
    db.delete(x)
    db.commit()


@router.post("/prediction-sink-destinations/{destination_id}/push", summary="Write the pending rows now")
def push_destination(destination_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    x, sink = _dest(db, destination_id)
    require_workspace_writer(user, db, x.workspace_id)
    _require_sql(user, db, x.workspace_id)
    result = writeback.push(db, sink, x)
    db.refresh(x)
    return {"result": result, "destination": _dest_row(x)}


# ------------------------------------------------------------------ workspace + opt-in


@router.get("/workspaces/{workspace_id}/prediction-sinks", summary="Prediction sinks of a workspace")
def list_sinks(workspace_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    sinks = db.scalars(select(PredSink).where(PredSink.workspace_id == workspace_id).order_by(PredSink.created_at)).all()
    return {"items": [service.dump_status(db, s) for s in sinks], "limits": _caps(db, workspace_id)}


def _connection(db: Session, workspace_id: str, connection_id: str) -> Connection:
    c = db.get(Connection, connection_id)
    if c is None or c.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "connection_not_found", "connection not found")
    return c


def _opt_row(c: Connection, row: PredWriteOptIn | None) -> dict[str, Any]:
    return {
        "connection_id": c.id,
        "kind": c.kind,
        "supported": c.kind in writeback.KINDS,
        "enabled": bool(row and row.enabled),
        "allowed_schema": row.allowed_schema if row else None,
    }


@router.get("/workspaces/{workspace_id}/connections/{connection_id}/write-back", summary="May predictions be written through this connection")
def get_write_back(workspace_id: str, connection_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    c = _connection(db, workspace_id, connection_id)
    return _opt_row(c, writeback.opt_in_for(db, c.id))


@router.put("/workspaces/{workspace_id}/connections/{connection_id}/write-back", summary="Allow or forbid writing through a connection")
def put_write_back(workspace_id: str, connection_id: str, body: WriteBackBody, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    _require_admin(user, db, workspace_id)
    c = _connection(db, workspace_id, connection_id)
    if c.kind not in writeback.KINDS:
        raise service.sink_error("pred_sink_destination_kind", "this kind of connection cannot be written to", kind=c.kind)
    schema = (body.allowed_schema or "").strip() or None
    if schema is not None:
        from pycaret_server.datasources.write_frame import WriteFrameError, split_table

        try:
            if len(split_table(schema)) != 1:
                raise WriteFrameError("write_bad_identifier", "a schema name has no dots")
        except WriteFrameError as exc:
            raise service.sink_error(exc.code, str(exc), **exc.params) from exc
    row = writeback.opt_in_for(db, c.id)
    if row is None:
        row = PredWriteOptIn(workspace_id=workspace_id, connection_id=c.id)
        db.add(row)
    row.enabled, row.allowed_schema, row.enabled_by = body.enabled, schema, user.id
    record_event(db, "prediction_sink.write_back", request=request, user_id=user.id, workspace_id=workspace_id,
                 target_type="connection", target_id=c.id, payload={"enabled": body.enabled, "schema": schema})
    db.commit()
    return _opt_row(c, row)
