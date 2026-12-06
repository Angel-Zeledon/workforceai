"""Compatibility layer: the core logging calls of the open-source MLflow tracking REST protocol.

Mounted at ``/api/2.0/mlflow`` (no ``/api/v1``), so a client that speaks that
protocol and is pointed at this server with a token works for logging:

  POST experiments/create               GET  experiments/get-by-name   GET experiments/get
  POST runs/create                      POST runs/update               GET runs/get
  POST runs/log-metric                  POST runs/log-parameter        POST runs/set-tag
  POST runs/log-batch                   GET  metrics/get-history

The token is a workspace API key (scope ``track``) sent as ``Authorization:
Bearer pck_...`` (or ``X-API-Key``). Experiment names map to this product:
``project/name`` is experiment ``name`` of the project ``project``; a plain
name goes to the project "Code runs" of the key's workspace, created on first
use. Not supported (the route does not exist, so the answer is 404): run
search / delete / restore, experiment search / update / delete, the model
registry, logged models, artifact upload through the MLflow artifact API,
basic auth. Files go through ``/api/v1/tracking``. Errors use the protocol's
``{"error_code", "message"}`` body.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role
from pycaret_server.api.tracking import _new_run_limit, _writes
from pycaret_server.auth.deps import BearerKeyUser
from pycaret_server.db import Experiment, Project, Run, TrackingRun, get_db
from pycaret_server.errors import ApiError
from pycaret_server.tracking import service as svc

_ERROR_NAMES = {
    400: "INVALID_PARAMETER_VALUE",
    401: "UNAUTHENTICATED",
    403: "PERMISSION_DENIED",
    404: "RESOURCE_DOES_NOT_EXIST",
    409: "RESOURCE_ALREADY_EXISTS",
    413: "INVALID_PARAMETER_VALUE",
    422: "INVALID_PARAMETER_VALUE",
    429: "REQUEST_LIMIT_EXCEEDED",
    402: "PERMISSION_DENIED",
}
_TO_MLFLOW = {"running": "RUNNING", "succeeded": "FINISHED", "failed": "FAILED", "cancelled": "KILLED"}
_FROM_MLFLOW = {"FINISHED": "succeeded", "FAILED": "failed", "KILLED": "cancelled"}


def _error(status_code: int, detail: Any, headers: dict[str, str] | None = None) -> JSONResponse:
    message = detail.get("message") if isinstance(detail, dict) else detail
    shown = 400 if status_code in (413, 422) else status_code  # the protocol knows only 400
    return JSONResponse(
        {
            "error_code": _ERROR_NAMES.get(status_code, "INTERNAL_ERROR"),
            "message": str(message),
        },
        status_code=shown,
        headers=headers,
    )


class _ProtocolRoute(APIRoute):
    """Answer errors in the protocol's body (also those of the auth dependencies)."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except ApiError as exc:
                return _error(exc.status_code, exc.detail, exc.headers)
            except RequestValidationError:
                return _error(400, "the request is not valid for this endpoint")

        return handler


router = APIRouter(prefix="/api/2.0/mlflow", tags=["tracking-compat"], route_class=_ProtocolRoute)
Db = Annotated[Session, Depends(get_db)]
Body_ = Annotated[dict[str, Any] | None, Body()]


# ---------------------------------------------------------------- helpers


def _split(name: Any) -> tuple[str | None, str]:
    if not isinstance(name, str) or not name.strip("/ "):
        raise ApiError(400, "tracking_key_invalid", "experiment_name is required", kind="experiment", max=128)
    name = name.strip().lstrip("/")
    if "/" in name:
        project, _, rest = name.partition("/")
        if project and rest:
            return project, rest
    return None, name


def _experiment_json(db: Session, exp: Experiment) -> dict[str, Any]:
    project = db.get(Project, exp.project_id)
    shown = exp.name if project is None or project.name == svc.DEFAULT_PROJECT else f"{project.name}/{exp.name}"
    return {
        "experiment_id": exp.id,
        "name": shown,
        "artifact_location": "",
        "lifecycle_stage": "active",
        "last_update_time": int(exp.updated_at.timestamp() * 1000) if exp.updated_at else 0,
        "creation_time": int(exp.created_at.timestamp() * 1000) if exp.created_at else 0,
        "tags": [],
    }


def _find_experiment(db: Session, user: Any, name: Any, *, create: bool) -> Experiment | None:
    ws = svc.workspace_for_user(db, user)
    project_name, exp_name = _split(name)
    if project_name is None:
        project_name = svc.DEFAULT_PROJECT
        project = svc_project(db, user, ws, project_name, create=create)
    else:
        project = svc_project(db, user, ws, project_name, create=False)
    if project is None:
        return None
    if create:
        exp, _ = svc.get_or_create_experiment(db, user, project.id, exp_name)
        return exp
    require_project_role(db, user, project.id, "viewer")
    from sqlalchemy import select

    exp = db.scalar(
        select(Experiment).where(
            Experiment.project_id == project.id,
            Experiment.name == exp_name,
            Experiment.task == svc.TASK,
        )
    )
    return exp


def svc_project(db: Session, user: Any, ws: str, name: str, *, create: bool) -> Project | None:
    try:
        return svc.project_by_name(db, user, ws, name, create=create)
    except ApiError as exc:
        if exc.code == "tracking_project_not_found" and not create and name == svc.DEFAULT_PROJECT:
            return None
        raise


def _run_json(db: Session, run: Run, tr: TrackingRun) -> dict[str, Any]:
    tags = svc.kv_of(db, run.id, "tag")
    if tr.name:
        tags.setdefault("mlflow.runName", tr.name)
    metrics = [
        {"key": k, "value": m["value"], "timestamp": m["timestamp"], "step": m["step"]}
        for k, m in svc.final_metrics(db, run.id).items()
    ]
    started = run.started_at
    ended = run.finished_at
    return {
        "info": {
            "run_id": run.id,
            "run_uuid": run.id,
            "run_name": tr.name or "",
            "experiment_id": run.experiment_id,
            "user_id": run.created_by,
            "status": _TO_MLFLOW.get(run.status, "RUNNING"),
            "start_time": round(svc.utc(started).timestamp() * 1000) if started else 0,
            "end_time": round(svc.utc(ended).timestamp() * 1000) if ended else None,
            "artifact_uri": "",
            "lifecycle_stage": "active",
        },
        "data": {
            "metrics": metrics,
            "params": [{"key": k, "value": v} for k, v in svc.kv_of(db, run.id, "param").items()],
            "tags": [{"key": k, "value": v} for k, v in tags.items()],
        },
        "inputs": {"dataset_inputs": []},
    }


def _need(payload: dict[str, Any] | None, *names: str) -> dict[str, Any]:
    body = payload or {}
    for n in names:
        if body.get(n) in (None, ""):
            raise ApiError(400, "tracking_key_invalid", f"{n} is required", kind=n, max=250)
    return body


def _run_id(body: dict[str, Any]) -> str:
    rid = body.get("run_id") or body.get("run_uuid")
    if not isinstance(rid, str) or not rid:
        raise ApiError(400, "tracking_key_invalid", "run_id is required", kind="run_id", max=64)
    return rid


def _pairs(items: Any) -> list[tuple[str, Any]]:
    if items is None:
        return []
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ApiError(400, "tracking_key_invalid", "expected a list of key/value objects", kind="entry", max=250)
    return [(i.get("key"), i.get("value")) for i in items]  # type: ignore[misc]


def _whole(v: Any) -> Any:
    """A whole number sent as text (``"12"``) as an int; anything else is left for the caller to refuse."""
    if isinstance(v, str) and v.isascii() and len(v) <= 18 and v.lstrip("-").isdigit():
        return int(v)
    return v


def _metric(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "key": item.get("key"),
        "value": item.get("value"),
        "step": _whole(item.get("step", 0)),
        "timestamp": _whole(item.get("timestamp")),
    }


# ------------------------------------------------------------ experiments


@router.post("/experiments/create")
def experiments_create(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name")
    _writes(request, user)
    exp = _find_experiment(db, user, body["name"], create=True)
    assert exp is not None
    return {"experiment_id": exp.id}


@router.get("/experiments/get-by-name")
def experiments_get_by_name(
    user: BearerKeyUser, db: Db, experiment_name: Annotated[str, Query(max_length=300)]
) -> dict[str, Any]:
    exp = _find_experiment(db, user, experiment_name, create=False)
    if exp is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "tracking_experiment_not_found",
            f"No experiment named {experiment_name} was found",
        )
    return {"experiment": _experiment_json(db, exp)}


@router.get("/experiments/get")
def experiments_get(
    user: BearerKeyUser, db: Db, experiment_id: Annotated[str, Query(max_length=64)]
) -> dict[str, Any]:
    exp = db.get(Experiment, experiment_id)
    if exp is None or exp.task != svc.TASK:
        raise ApiError(404, "tracking_experiment_not_found", "experiment not found")
    require_project_role(db, user, exp.project_id, "viewer", not_found="experiment not found")
    return {"experiment": _experiment_json(db, exp)}


# ------------------------------------------------------------------- runs


@router.post("/runs/create")
def runs_create(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "experiment_id")
    _writes(request, user)
    _new_run_limit(request, user)
    exp = svc.experiment_for_write(db, user, str(body["experiment_id"]))
    tags = _pairs(body.get("tags"))
    name = body.get("run_name") or dict(tags).get("mlflow.runName")
    start = body.get("start_time")
    run, tr = svc.create_run(
        db, user, exp, name=str(name) if name else None, start_ms=start if isinstance(start, int) else None
    )
    if tags:
        try:
            svc.log_batch(db, run.id, tags=tags)
        except ApiError:
            svc.delete_rows_of_runs(db, [run.id])
            db.delete(db.get(Run, run.id))
            db.commit()
            raise
    db.refresh(tr)
    return {"run": _run_json(db, run, tr)}


@router.get("/runs/get")
def runs_get(
    user: BearerKeyUser, db: Db, run_id: Annotated[str | None, Query(max_length=64)] = None,
    run_uuid: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    run, tr, _ws = svc.code_run(db, user, run_id or run_uuid or "", "viewer")
    return {"run": _run_json(db, run, tr)}


@router.post("/runs/update")
def runs_update(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = payload or {}
    rid = _run_id(body)
    _writes(request, user)
    run, tr, _ws = svc.code_run(db, user, rid, "editor")
    if body.get("run_name"):
        tr.name = svc.clean_name(str(body["run_name"]), "run")
        db.commit()
    final = _FROM_MLFLOW.get(str(body.get("status", "")).upper())
    if final:
        end = body.get("end_time")
        svc.finish_run(db, run, final, end if isinstance(end, int) else None)
    db.refresh(tr)
    return {"run_info": _run_json(db, run, tr)["info"]}


@router.post("/runs/log-metric")
def runs_log_metric(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "key")
    rid = _run_id(body)
    _writes(request, user)
    svc.code_run(db, user, rid, "editor")
    svc.log_batch(db, rid, metrics=[_metric(body)])
    return {}


@router.post("/runs/log-parameter")
def runs_log_parameter(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "key")
    rid = _run_id(body)
    _writes(request, user)
    svc.code_run(db, user, rid, "editor")
    svc.log_batch(db, rid, params=[(body["key"], body.get("value"))])
    return {}


@router.post("/runs/set-tag")
def runs_set_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "key")
    rid = _run_id(body)
    _writes(request, user)
    run, tr, _ws = svc.code_run(db, user, rid, "editor")
    if body["key"] == "mlflow.runName":
        tr.name = svc.clean_name(str(body.get("value") or ""), "run")
        db.commit()
        return {}
    svc.log_batch(db, rid, tags=[(body["key"], body.get("value"))])
    return {}


@router.post("/runs/log-batch")
def runs_log_batch(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = payload or {}
    rid = _run_id(body)
    _writes(request, user)
    svc.code_run(db, user, rid, "editor")
    metrics = body.get("metrics") or []
    if not isinstance(metrics, list) or not all(isinstance(m, dict) for m in metrics):
        raise ApiError(400, "tracking_key_invalid", "metrics must be a list of objects", kind="metric", max=250)
    svc.log_batch(
        db,
        rid,
        params=_pairs(body.get("params")),
        tags=_pairs(body.get("tags")),
        metrics=[_metric(m) for m in metrics],
    )
    return {}


@router.get("/metrics/get-history")
def metrics_get_history(
    user: BearerKeyUser,
    db: Db,
    metric_key: Annotated[str, Query(max_length=250)],
    run_id: Annotated[str | None, Query(max_length=64)] = None,
    run_uuid: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    rid = run_id or run_uuid or ""
    svc.code_run(db, user, rid, "viewer")
    points = svc.metric_history(db, rid, metric_key, max_points=10_000).get(metric_key, [])
    return {
        "metrics": [
            {"key": metric_key, "value": p["value"], "timestamp": p["timestamp"], "step": p["step"]}
            for p in points
        ]
    }
