"""Logged models of the MLflow REST protocol (3.x): ``/api/2.0/mlflow/logged-models``.

  POST   /logged-models                       create (status pending; files follow)
  GET    /logged-models/{id}                  read
  PATCH  /logged-models/{id}                  finalize: LOGGED_MODEL_READY | LOGGED_MODEL_UPLOAD_FAILED
  DELETE /logged-models/{id}                  delete (soft)
  POST   /logged-models/search                filter on name / params / metrics / tags, order, page
  PATCH  /logged-models/{id}/tags             set tags
  DELETE /logged-models/{id}/tags/{key}       remove a tag
  POST   /logged-models/{id}/params           add params (a param cannot change)
  GET    /logged-models/{id}/artifacts/directories   one folder level of the model's files
  GET    /logged-models/{id}/artifacts/files         download one file

The files themselves go up through ``/api/2.0/mlflow-artifacts`` under
``<experiment_id>/models/<model_id>/artifacts``. The server never loads a model file.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status
from sqlalchemy import select

from pycaret_server.api.tracking import _reads, _writes
from pycaret_server.api.tracking_compat import (
    Body_,
    Db,
    _bad_request,
    _need,
    _page_fingerprint,
    _pairs,
    _ProtocolRoute,
    _strings,
    _token_of,
    file_entries,
    limit_of,
    ms_of,
)
from pycaret_server.api.tracking_v2 import attachment
from pycaret_server.auth.deps import BearerKeyUser
from pycaret_server.config import get_settings
from pycaret_server.db import TrackingLoggedModel, TrackingModelFile
from pycaret_server.errors import ApiError
from pycaret_server.tracking import search as search_mod
from pycaret_server.tracking import service as svc

router = APIRouter(prefix="/api/2.0/mlflow", tags=["tracking-compat"], route_class=_ProtocolRoute)

_TO_STATUS = {
    "pending": "LOGGED_MODEL_PENDING",
    "ready": "LOGGED_MODEL_READY",
    "failed": "LOGGED_MODEL_UPLOAD_FAILED",
}
_FROM_STATUS = {"LOGGED_MODEL_READY": "ready", "LOGGED_MODEL_UPLOAD_FAILED": "failed"}
#: Attributes a model filter may use bare or as ``attributes.<name>`` (name -> is numeric).
_MODEL_ATTRS = {
    "name": False,
    "model_id": False,
    "model_type": False,
    "source_run_id": False,
    "creation_timestamp": True,
    "last_updated_timestamp": True,
}
_NUMERIC = frozenset({"creation_timestamp", "last_updated_timestamp"})


def model_artifact_uri(experiment_id: str, model_id: str) -> str:
    return f"mlflow-artifacts:/{experiment_id}/models/{model_id}/artifacts"


def _metrics_of(m: TrackingLoggedModel) -> list[dict[str, Any]]:
    out = []
    for e in m.metrics or []:
        if isinstance(e, dict) and "key" in e and "value" in e:
            out.append(
                {
                    "key": e["key"],
                    "value": e["value"],
                    "timestamp": e.get("timestamp", 0),
                    "step": e.get("step", 0),
                    "model_id": m.id,
                    "run_id": e.get("run_id") or m.run_id or "",
                }
            )
    return out


def model_json(m: TrackingLoggedModel) -> dict[str, Any]:
    return {
        "info": {
            "model_id": m.id,
            "experiment_id": m.experiment_id,
            "name": m.name,
            "artifact_uri": model_artifact_uri(m.experiment_id, m.id),
            "creation_timestamp_ms": ms_of(m.created_at),
            "last_updated_timestamp_ms": ms_of(m.updated_at),
            "status": _TO_STATUS.get(m.status, "LOGGED_MODEL_PENDING"),
            "creator_id": m.created_by,
            "model_type": m.model_type or "",
            "source_run_id": m.run_id or "",
            "tags": [{"key": k, "value": v} for k, v in (m.tags or {}).items()],
        },
        "data": {
            "params": [{"key": k, "value": v} for k, v in (m.params or {}).items()],
            "metrics": _metrics_of(m),
        },
    }


def _model_for(db: Db, user: Any, model_id: str, role: str) -> TrackingLoggedModel:
    m = svc.logged_model(db, user, model_id, role)  # type: ignore[arg-type]
    if m.deleted_at is not None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_model_not_found", "model not found")
    return m


def _dict_of(items: list[tuple[str, Any]]) -> dict[str, Any]:
    return {k: v for k, v in items}


@router.post("/logged-models", summary="Create a logged model")
def create_model(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "experiment_id")
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, str(body["experiment_id"]))
    tr = None
    if body.get("source_run_id"):
        run, tr, _ws = svc.code_run(db, user, str(body["source_run_id"]), "editor")
        if run.experiment_id != exp.id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "tracking_model_run_mismatch",
                "the run does not belong to this experiment",
            )
    m = svc.create_logged_model(
        db,
        user,
        exp,
        run=tr,
        name=str(body.get("name") or "model"),
        model_type=body.get("model_type"),
        params=_dict_of(_pairs(body.get("params"))),
        tags=_dict_of(_pairs(body.get("tags"))),
    )
    return {"model": model_json(m)}


@router.get("/logged-models/{model_id}", summary="A logged model")
def get_model(model_id: str, user: BearerKeyUser, db: Db) -> dict[str, Any]:
    return {"model": model_json(_model_for(db, user, model_id, "viewer"))}


@router.patch("/logged-models/{model_id}", summary="Finalize a logged model (ready or upload failed)")
def finalize_model(
    model_id: str, user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    body = _need(payload, "status")
    _writes(request, user)
    m = _model_for(db, user, model_id, "editor")
    target = _FROM_STATUS.get(str(body["status"]).upper())
    if target is None:
        raise _bad_request("the status must be LOGGED_MODEL_READY or LOGGED_MODEL_UPLOAD_FAILED")
    svc.finalize_model(db, m, target)
    return {"model": model_json(m)}


@router.delete("/logged-models/{model_id}", summary="Delete a logged model")
def delete_model(model_id: str, user: BearerKeyUser, db: Db, request: Request) -> dict[str, Any]:
    _writes(request, user)
    m = _model_for(db, user, model_id, "editor")
    m.deleted_at = datetime.now(UTC)
    db.commit()
    return {}


@router.post("/logged-models/search", summary="Search logged models")
def search_models(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    """Filter such as ``params.lr = '0.1' and metrics.acc > 0.9``; order by ``field_name`` / ``ascending``."""
    body = payload or {}
    _reads(request, user)
    experiment_ids = _strings(body.get("experiment_ids"), "experiment_ids")
    if not experiment_ids:
        raise _bad_request("experiment_ids must list at least one experiment")
    if len(experiment_ids) > 50:
        raise _bad_request("a search covers at most 50 experiments")
    filter_string = body.get("filter")
    if filter_string is not None and not isinstance(filter_string, str):
        raise _bad_request("the filter must be text")
    cap = get_settings().tracking_max_search_results
    limit = limit_of(body.get("max_results"), 100, cap)
    raw_order = body.get("order_by") or []
    if not isinstance(raw_order, list) or not all(isinstance(o, dict) and o.get("field_name") for o in raw_order):
        raise _bad_request("order_by must list objects with a field_name")
    if len(raw_order) > search_mod.MAX_ORDER_BY:
        raise _bad_request(f"at most {search_mod.MAX_ORDER_BY} sort keys are allowed")
    orders = _model_orders(raw_order)
    clauses = search_mod.parse_filter(filter_string, _MODEL_ATTRS)
    ids = [svc.experiment_for_read(db, user, e).id for e in dict.fromkeys(experiment_ids)]
    fingerprint = _page_fingerprint(
        "models", ",".join(sorted(ids)), filter_string or "", json.dumps(raw_order, sort_keys=True)
    )
    token = _token_of(body)
    offset = search_mod._decode_token(token, fingerprint) if token else 0

    rows = []
    for m in db.scalars(
        select(TrackingLoggedModel).where(
            TrackingLoggedModel.experiment_id.in_(ids), TrackingLoggedModel.deleted_at.is_(None)
        )
    ):
        info = model_json(m)["info"]
        attrs = {
            "name": m.name,
            "model_id": m.id,
            "model_type": m.model_type or "",
            "source_run_id": m.run_id or "",
            "creation_timestamp": info["creation_timestamp_ms"],
            "last_updated_timestamp": info["last_updated_timestamp_ms"],
        }
        metrics = {e["key"]: e["value"] for e in _metrics_of(m)}
        params = dict(m.params or {})
        tags = dict(m.tags or {})
        if search_mod.match_clauses(
            clauses, metrics=metrics, params=params, tags=tags, attributes=attrs, numeric_attrs=_NUMERIC
        ):
            rows.append({"m": m, "attrs": attrs, "metrics": metrics, "params": params, "tags": tags})
    rows.sort(key=lambda r: (r["attrs"]["creation_timestamp"], r["attrs"]["model_id"]), reverse=True)
    for o in reversed(orders):
        def pick(r: dict[str, Any], o: search_mod.Order = o) -> Any:
            if o.kind == "attribute":
                return r["attrs"].get(o.key)
            return r[{"metric": "metrics", "param": "params", "tag": "tags"}[o.kind]].get(o.key)

        present = [r for r in rows if pick(r) is not None]
        present.sort(key=pick, reverse=o.desc)
        rows = present + [r for r in rows if pick(r) is None]
    page = rows[offset : offset + limit]
    out: dict[str, Any] = {"models": [model_json(r["m"]) for r in page]}
    if offset + limit < len(rows):
        out["next_page_token"] = search_mod._encode_token(offset + limit, fingerprint)
    return out


def _model_orders(raw: list[dict[str, Any]]) -> list[search_mod.Order]:
    out = []
    for o in raw:
        field = str(o["field_name"])
        desc = o.get("ascending") is False
        prefix, _, rest = field.partition(".")
        kind = {"metrics": "metric", "params": "param", "tags": "tag"}.get(prefix)
        if kind and rest:
            out.append(search_mod.Order(kind, rest, desc))
        elif field in _MODEL_ATTRS:
            out.append(search_mod.Order("attribute", field, desc))
        else:
            raise _bad_request(f"cannot sort by '{field}'")
    return out


@router.patch("/logged-models/{model_id}/tags", summary="Set tags of a logged model")
def set_model_tags(
    model_id: str, user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    body = payload or {}
    _writes(request, user)
    m = _model_for(db, user, model_id, "editor")
    svc.update_model_tags(db, m, _dict_of([(k, "" if v is None else v) for k, v in _pairs(body.get("tags"))]))
    return {}


@router.delete("/logged-models/{model_id}/tags/{key:path}", summary="Remove a tag of a logged model")
def delete_model_tag(model_id: str, key: str, user: BearerKeyUser, db: Db, request: Request) -> dict[str, Any]:
    _writes(request, user)
    m = _model_for(db, user, model_id, "editor")
    svc.update_model_tags(db, m, {key: None})
    return {}


@router.post("/logged-models/{model_id}/params", summary="Add params to a logged model")
def log_model_params(
    model_id: str, user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    body = payload or {}
    _writes(request, user)
    m = _model_for(db, user, model_id, "editor")
    svc.update_model_params(db, m, _dict_of(_pairs(body.get("params"))))
    return {}


@router.get("/logged-models/{model_id}/artifacts/directories", summary="One folder level of a model's files")
def model_directories(
    model_id: str,
    user: BearerKeyUser,
    db: Db,
    request: Request,
    artifact_directory_path: Annotated[str | None, Query(max_length=512)] = None,
) -> dict[str, Any]:
    _reads(request, user)
    m = _model_for(db, user, model_id, "viewer")
    names = [(f.name, f.size_bytes) for f in svc.model_files(db, m.id)]
    return {
        "root_uri": model_artifact_uri(m.experiment_id, m.id),
        "files": file_entries(svc.list_dir(names, artifact_directory_path)),
    }


@router.get("/logged-models/{model_id}/artifacts/files", summary="Download one file of a logged model")
def model_file(
    model_id: str,
    user: BearerKeyUser,
    db: Db,
    request: Request,
    artifact_file_path: Annotated[str, Query(max_length=512)],
) -> Any:
    _reads(request, user)
    m = _model_for(db, user, model_id, "viewer")
    row = db.scalar(
        select(TrackingModelFile).where(
            TrackingModelFile.model_id == m.id, TrackingModelFile.name == artifact_file_path
        )
    )
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
    return attachment(row.uri, artifact_file_path)
