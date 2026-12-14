"""Compatibility layer: the tracking calls of the open-source MLflow REST protocol.

Mounted at ``/api/2.0/mlflow`` (no ``/api/v1``), so a client that speaks that
protocol and is pointed at this server with a token works for logging, search
and browsing:

  experiments   create, get, get-by-name, search, update, delete, restore,
                set-experiment-tag, delete-experiment-tag
  runs          create, get, update, search, delete, restore, delete-tag,
                log-metric, log-parameter, set-tag, log-batch, log-inputs,
                log-model, outputs
  metrics       get-history (paged), get-history-bulk-interval
  artifacts     list (the files themselves go through ``/api/2.0/mlflow-artifacts``,
                see ``tracking_compat_artifacts.py``; logged models are in
                ``tracking_compat_models.py``)

The token is a workspace API key (scope ``track``; ``read`` is enough for the
searches and reads) sent as ``Authorization: Bearer pck_...`` (or ``X-API-Key``).
Experiment names map to this product: ``project/name`` is experiment ``name`` of
the project ``project``; a plain name goes to the project "Code runs" of the
key's workspace, created on first use. Special tags are mapped to fields:
``mlflow.runName`` is the run name, ``mlflow.parentRunId`` the parent of a nested
run and ``mlflow.note.content`` the notes. The model registry lives in its own
module; basic auth is not supported. Errors use the protocol's
``{"error_code", "message"}`` body (a deleted run or experiment answers
``INVALID_STATE``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role
from pycaret_server.api.tracking import _new_run_limit, _reads, _writes
from pycaret_server.auth.deps import BearerKeyUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Experiment,
    Project,
    Run,
    TrackingInput,
    TrackingLoggedModel,
    TrackingMetricLatest,
    TrackingRun,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.tracking import search as search_mod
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
#: Our conflict codes for "this run / experiment is deleted": the protocol's INVALID_STATE (HTTP 400).
_INVALID_STATE_CODES = frozenset({"tracking_run_deleted", "tracking_experiment_deleted"})
_TO_MLFLOW = {"running": "RUNNING", "succeeded": "FINISHED", "failed": "FAILED", "cancelled": "KILLED"}
_FROM_MLFLOW = {"FINISHED": "succeeded", "FAILED": "failed", "KILLED": "cancelled"}
_VIEW_TYPES = {"ACTIVE_ONLY": "active", "DELETED_ONLY": "deleted", "ALL": "all"}

TAG_RUN_NAME = "mlflow.runName"
TAG_PARENT = "mlflow.parentRunId"
TAG_NOTE = "mlflow.note.content"
TAG_MODEL_HISTORY = "mlflow.log-model.history"
TAG_DATA_CONTEXT = "mlflow.data.context"
_SPECIAL_TAGS = frozenset({TAG_RUN_NAME, TAG_PARENT, TAG_NOTE})
#: Attributes an experiment search may use (name -> is numeric).
_EXPERIMENT_ATTRS = {"name": False, "creation_time": True, "last_update_time": True}
_HISTORY_PAGE = 25_000
_BULK_RUNS = 100
_BULK_POINTS = 2500
_BULK_DEFAULT = 320


def _error(
    status_code: int, detail: Any, headers: dict[str, str] | None = None, code: str | None = None
) -> JSONResponse:
    message = detail.get("message") if isinstance(detail, dict) else detail
    invalid_state = code in _INVALID_STATE_CODES
    name = "INVALID_STATE" if invalid_state else _ERROR_NAMES.get(status_code, "INTERNAL_ERROR")
    # the protocol answers 400 for invalid state, an existing name and every refused value
    shown = 400 if invalid_state or status_code in (409, 413, 422) else status_code
    return JSONResponse(
        {"error_code": name, "message": str(message)},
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
                return _error(exc.status_code, exc.detail, exc.headers, getattr(exc, "code", None))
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


def ms_of(dt: Any) -> int:
    d = svc.utc(dt)
    return round(d.timestamp() * 1000) if d is not None else 0


def _shown_name(exp: Experiment, project: Project | None) -> str:
    return exp.name if project is None or project.name == svc.DEFAULT_PROJECT else f"{project.name}/{exp.name}"


def run_artifact_uri(experiment_id: str, run_id: str) -> str:
    return f"mlflow-artifacts:/{experiment_id}/{run_id}/artifacts"


def _experiment_json(db: Session, exp: Experiment, project: Project | None = None) -> dict[str, Any]:
    project = project or db.get(Project, exp.project_id)
    meta = svc.experiment_meta(db, exp)
    tags = dict((meta.tags if meta else None) or {})
    return {
        "experiment_id": exp.id,
        "name": _shown_name(exp, project),
        "artifact_location": f"mlflow-artifacts:/{exp.id}",
        "lifecycle_stage": "deleted" if meta is not None and meta.deleted_at is not None else "active",
        "last_update_time": ms_of(exp.updated_at),
        "creation_time": ms_of(exp.created_at),
        "tags": [{"key": k, "value": v} for k, v in tags.items()],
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


def _jtext(value: Any) -> str:
    """A stored JSON value as the text the protocol carries (``{"text": s}`` is the raw text)."""
    if value is None:
        return ""
    if isinstance(value, dict) and set(value) == {"text"} and isinstance(value["text"], str):
        return value["text"]
    return json.dumps(value, separators=(",", ":"), default=str)


def _dataset_json(row: dict[str, Any]) -> dict[str, Any]:
    ctx = row.get("context") or ""
    return {
        "tags": [{"key": TAG_DATA_CONTEXT, "value": ctx}] if ctx else [],
        "dataset": {
            "name": row["name"],
            "digest": row["digest"],
            "source_type": row.get("source_type") or "",
            "source": row.get("source") or "",
            "schema": _jtext(row.get("schema")),
            "profile": _jtext(row.get("profile")),
        },
    }


def runs_json(db: Session, run_ids: list[str]) -> list[dict[str, Any]]:
    """Protocol run objects for ``run_ids`` in order (a handful of queries for the whole list)."""
    if not run_ids:
        return []
    runs = {r.id: r for r in db.scalars(select(Run).where(Run.id.in_(run_ids)))}
    trs = {t.run_id: t for t in db.scalars(select(TrackingRun).where(TrackingRun.run_id.in_(run_ids)))}
    params = svc.kv_of_many(db, run_ids, "param")
    tags = svc.kv_of_many(db, run_ids, "tag")
    latest: dict[str, list[dict[str, Any]]] = {rid: [] for rid in run_ids}
    for rid, key, value, step, ts in db.execute(
        select(
            TrackingMetricLatest.run_id,
            TrackingMetricLatest.key,
            TrackingMetricLatest.value,
            TrackingMetricLatest.step,
            TrackingMetricLatest.ts_ms,
        )
        .where(TrackingMetricLatest.run_id.in_(run_ids))
        .order_by(TrackingMetricLatest.key)
    ):
        latest[rid].append({"key": key, "value": value, "timestamp": ts, "step": step})
    inputs: dict[str, list[dict[str, Any]]] = {rid: [] for rid in run_ids}
    for row in db.scalars(
        select(TrackingInput).where(TrackingInput.run_id.in_(run_ids)).order_by(TrackingInput.id)
    ):
        inputs[row.run_id].append(svc.input_view(row))
    outputs: dict[str, list[dict[str, Any]]] = {rid: [] for rid in run_ids}
    for model_id, rid in db.execute(
        select(TrackingLoggedModel.id, TrackingLoggedModel.run_id)
        .where(TrackingLoggedModel.run_id.in_(run_ids), TrackingLoggedModel.deleted_at.is_(None))
        .order_by(TrackingLoggedModel.created_at)
    ):
        outputs[rid].append({"model_id": model_id, "step": 0})

    out = []
    for rid in run_ids:
        run, tr = runs.get(rid), trs.get(rid)
        if run is None or tr is None:
            continue
        metrics = latest[rid]
        if not metrics and tr.metric_keys:  # points logged before the latest-value table existed
            metrics = [
                {"key": k, "value": m["value"], "timestamp": m["timestamp"], "step": m["step"]}
                for k, m in svc.final_metrics(db, rid).items()
            ]
        shown = dict(tags[rid])
        for special in _SPECIAL_TAGS:
            shown.pop(special, None)
        if tr.name:
            shown[TAG_RUN_NAME] = tr.name
        if tr.parent_run_id:
            shown[TAG_PARENT] = tr.parent_run_id
        if tr.notes:
            shown[TAG_NOTE] = tr.notes
        body: dict[str, Any] = {
            "info": {
                "run_id": run.id,
                "run_uuid": run.id,
                "run_name": tr.name or "",
                "experiment_id": run.experiment_id,
                "user_id": run.created_by,
                "status": _TO_MLFLOW.get(run.status, "RUNNING"),
                "start_time": ms_of(run.started_at) if run.started_at else 0,
                "end_time": ms_of(run.finished_at) if run.finished_at else None,
                "artifact_uri": run_artifact_uri(run.experiment_id, run.id),
                "lifecycle_stage": "deleted" if tr.deleted_at is not None else "active",
            },
            "data": {
                "metrics": metrics,
                "params": [{"key": k, "value": v} for k, v in params[rid].items()],
                "tags": [{"key": k, "value": v} for k, v in shown.items()],
            },
            "inputs": {"dataset_inputs": [_dataset_json(r) for r in inputs[rid]]},
        }
        if outputs[rid]:
            body["outputs"] = {"model_outputs": outputs[rid]}
        out.append(body)
    return out


def _run_json(db: Session, run: Run, tr: TrackingRun) -> dict[str, Any]:
    rows = runs_json(db, [run.id])
    assert rows
    return rows[0]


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


def _bad_request(reason: str) -> ApiError:
    return ApiError(400, "tracking_search_invalid", reason, position=0, reason=reason)


def limit_of(value: Any, default: int, cap: int) -> int:
    """A ``max_results`` value: whole number >= 1, silently capped."""
    if value in (None, ""):
        return min(default, cap)
    v = _whole(value)
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        raise _bad_request("max_results must be a whole number of at least 1")
    return min(v, cap)


def view_of(value: Any) -> str:
    if value in (None, ""):
        return "active"
    view = _VIEW_TYPES.get(str(value).upper())
    if view is None:
        raise _bad_request("the view type must be ACTIVE_ONLY, DELETED_ONLY or ALL")
    return view


def _token_of(body: dict[str, Any]) -> str | None:
    token = body.get("page_token")
    if token is not None and not isinstance(token, str):
        raise _bad_request("the page token must be text")
    return token or None


def _strings(value: Any, what: str) -> list[str] | None:
    if value in (None, ""):
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _bad_request(f"{what} must be a list of text values")
    return value


def _special(pairs: list[tuple[str, Any]]) -> tuple[dict[str, Any], list[tuple[str, Any]]]:
    """Split tags into the protocol's special ones (kept in fields) and plain ones."""
    special: dict[str, Any] = {}
    plain: list[tuple[str, Any]] = []
    for k, v in pairs:
        if isinstance(k, str) and k in _SPECIAL_TAGS:
            special[k] = v
        else:
            plain.append((k, v))
    return special, plain


def _apply_special(db: Session, user: Any, tr: TrackingRun, special: dict[str, Any]) -> None:
    """Set the run name, notes and parent (not committed: the caller commits)."""
    if TAG_RUN_NAME in special:
        value = special[TAG_RUN_NAME]
        tr.name = svc.clean_name("" if value is None else str(value), "run")
    if TAG_NOTE in special:
        svc.set_notes(tr, special[TAG_NOTE])
    if TAG_PARENT in special:
        value = special[TAG_PARENT]
        svc.set_parent(db, user, tr, str(value) if value else None)


def _write(
    db: Session,
    user: Any,
    tr: TrackingRun,
    *,
    tags: list[tuple[str, Any]] = (),  # type: ignore[assignment]
    params: list[tuple[str, Any]] = (),  # type: ignore[assignment]
    metrics: list[dict[str, Any]] = (),  # type: ignore[assignment]
) -> None:
    """Log params / tags / metrics of a live run; the special tags go to their fields."""
    svc.require_live_run(tr)
    special, plain = _special(list(tags))
    _apply_special(db, user, tr, special)
    if plain or params or metrics:
        db.commit()  # log_batch re-reads the counters row and would drop pending field changes
        svc.log_batch(db, tr.run_id, params=params, tags=plain, metrics=metrics)
    else:
        db.commit()


def _page_fingerprint(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------ experiments


@router.post("/experiments/create", summary="Create an experiment")
def experiments_create(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    """A taken name (deleted experiments included) is RESOURCE_ALREADY_EXISTS, as in the
    protocol; "get or create" clients look the name up with ``get-by-name`` first."""
    body = _need(payload, "name")
    _writes(request, user)
    ws = svc.workspace_for_user(db, user)
    project_name, exp_name = _split(body["name"])
    project = svc_project(
        db, user, ws, project_name or svc.DEFAULT_PROJECT, create=project_name is None
    )
    assert project is not None
    exp, created = svc.get_or_create_experiment(db, user, project.id, exp_name)
    if not created:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_experiment_exists",
            f"an experiment named {body['name']} already exists",
            name=str(body["name"])[:300],
        )
    if body.get("tags"):
        svc.set_experiment_tags(db, exp, dict(_pairs(body["tags"])))
    return {"experiment_id": exp.id}


@router.get("/experiments/get-by-name", summary="An experiment by its name")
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


@router.get("/experiments/get", summary="An experiment by id")
def experiments_get(
    user: BearerKeyUser, db: Db, experiment_id: Annotated[str, Query(max_length=64)]
) -> dict[str, Any]:
    exp = db.get(Experiment, experiment_id)
    if exp is None or exp.task != svc.TASK:
        raise ApiError(404, "tracking_experiment_not_found", "experiment not found")
    require_project_role(db, user, exp.project_id, "viewer", not_found="experiment not found")
    return {"experiment": _experiment_json(db, exp)}


@router.post("/experiments/search", summary="Search the experiments of the key's workspace")
def experiments_search(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    """Filter on ``name`` / ``attribute.name`` / ``tags.<key>``, order, page and view (active / deleted / all)."""
    body = payload or {}
    _reads(request, user)
    cap = get_settings().tracking_max_search_results
    limit = limit_of(body.get("max_results"), cap, cap)
    view = view_of(body.get("view_type"))
    filter_string = body.get("filter")
    if filter_string is not None and not isinstance(filter_string, str):
        raise _bad_request("the filter must be text")
    order_by = _strings(body.get("order_by"), "order_by")
    clauses = search_mod.parse_filter(filter_string, _EXPERIMENT_ATTRS)
    orders = search_mod.parse_order_by(order_by, _EXPERIMENT_ATTRS) if order_by else []
    ws = svc.workspace_for_user(db, user)
    ids = svc.readable_experiment_ids(db, user, ws)
    fingerprint = _page_fingerprint("experiments", ws, filter_string or "", json.dumps(order_by or []), view)
    token = body.get("page_token")
    if token is not None and not isinstance(token, str):
        raise _bad_request("the page token must be text")
    offset = search_mod._decode_token(token, fingerprint) if token else 0

    rows: list[dict[str, Any]] = []
    projects: dict[str, Project | None] = {}
    for exp in db.scalars(select(Experiment).where(Experiment.id.in_(ids))) if ids else []:
        if exp.project_id not in projects:
            projects[exp.project_id] = db.get(Project, exp.project_id)
        info = _experiment_json(db, exp, projects[exp.project_id])
        deleted = info["lifecycle_stage"] == "deleted"
        if view != "all" and (view == "deleted") != deleted:
            continue
        tags = {t["key"]: t["value"] for t in info["tags"]}
        attrs = {
            "name": info["name"],
            "creation_time": info["creation_time"],
            "last_update_time": info["last_update_time"],
        }
        if search_mod.match_clauses(
            clauses,
            metrics={},
            params={},
            tags=tags,
            attributes=attrs,
            numeric_attrs=frozenset({"creation_time", "last_update_time"}),
        ):
            rows.append({"info": info, "tags": tags, "attrs": attrs})
    rows.sort(key=lambda r: (r["attrs"]["creation_time"], r["info"]["experiment_id"]))
    for o in reversed(orders):
        def pick(r: dict[str, Any], o: search_mod.Order = o) -> Any:
            return r["tags"].get(o.key) if o.kind == "tag" else r["attrs"].get(o.key)

        present = [r for r in rows if pick(r) is not None]
        present.sort(key=pick, reverse=o.desc)
        rows = present + [r for r in rows if pick(r) is None]
    page = rows[offset : offset + limit]
    out: dict[str, Any] = {"experiments": [r["info"] for r in page]}
    if offset + limit < len(rows):
        out["next_page_token"] = search_mod._encode_token(offset + limit, fingerprint)
    return out


@router.post("/experiments/update", summary="Rename an experiment")
def experiments_update(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "experiment_id", "new_name")
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, str(body["experiment_id"]))
    project = db.get(Project, exp.project_id)
    prefix, name = _split(body["new_name"])
    if prefix is not None and project is not None and prefix != project.name:
        raise ApiError(
            400,
            "tracking_key_invalid",
            "an experiment cannot move to another project; keep the project prefix",
            kind="experiment",
            max=128,
        )
    svc.rename_experiment(db, exp, name)
    return {}


@router.post("/experiments/delete", summary="Delete an experiment (it can be restored)")
def experiments_delete(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "experiment_id")
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, str(body["experiment_id"]))
    svc.set_experiment_deleted(db, exp, True)
    return {}


@router.post("/experiments/restore", summary="Restore a deleted experiment")
def experiments_restore(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "experiment_id")
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, str(body["experiment_id"]))
    svc.set_experiment_deleted(db, exp, False)
    return {}


@router.post("/experiments/set-experiment-tag", summary="Set a tag of an experiment")
def experiments_set_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "experiment_id", "key")
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, str(body["experiment_id"]))
    svc.set_experiment_tags(db, exp, {body["key"]: body.get("value") if body.get("value") is not None else ""})
    return {}


@router.post("/experiments/delete-experiment-tag", summary="Remove a tag of an experiment")
def experiments_delete_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "experiment_id", "key")
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, str(body["experiment_id"]))
    svc.set_experiment_tags(db, exp, {body["key"]: None})
    return {}


# ------------------------------------------------------------------- runs


@router.post("/runs/create", summary="Start a run")
def runs_create(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "experiment_id")
    _writes(request, user)
    _new_run_limit(request, user)
    exp = svc.experiment_for_write(db, user, str(body["experiment_id"]))
    special, plain = _special(_pairs(body.get("tags")))
    name = body.get("run_name") or special.pop(TAG_RUN_NAME, None)
    start = _whole(body.get("start_time"))
    run, tr = svc.create_run(
        db, user, exp, name=str(name) if name else None, start_ms=start if isinstance(start, int) else None
    )
    try:
        _apply_special(db, user, tr, special)
        # Commit first: log_batch re-reads the counters row (populate_existing) and would
        # discard the pending name / notes / parent.
        db.commit()
        if plain:
            svc.log_batch(db, run.id, tags=plain)
    except ApiError:
        db.rollback()
        svc.delete_rows_of_runs(db, [run.id])
        db.delete(db.get(Run, run.id))
        db.commit()
        raise
    if isinstance(body.get("repro"), dict) and body["repro"]:
        # mymlflow extension: provenance recorded with the run, best effort (never fails it).
        from pycaret_server.tracking.repro_hook import record_on_create

        record_on_create(db, run, user.id, tr.workspace_id, body["repro"])
    db.refresh(tr)
    return {"run": _run_json(db, run, tr)}


@router.get("/runs/get", summary="A run with its params, tags, metrics and inputs")
def runs_get(
    user: BearerKeyUser, db: Db, run_id: Annotated[str | None, Query(max_length=64)] = None,
    run_uuid: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    run, tr, _ws = svc.code_run(db, user, run_id or run_uuid or "", "viewer")
    return {"run": _run_json(db, run, tr)}


@router.post("/runs/update", summary="Rename or end a run")
def runs_update(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = payload or {}
    rid = _run_id(body)
    _writes(request, user)
    run, tr, _ws = svc.code_run(db, user, rid, "editor")
    svc.require_live_run(tr)
    if body.get("run_name"):
        tr.name = svc.clean_name(str(body["run_name"]), "run")
        db.commit()
    final = _FROM_MLFLOW.get(str(body.get("status", "")).upper())
    if final:
        end = _whole(body.get("end_time"))
        svc.finish_run(db, run, final, end if isinstance(end, int) else None)
    db.refresh(tr)
    return {"run_info": _run_json(db, run, tr)["info"]}


@router.post("/runs/search", summary="Search runs (filter, order, page)")
def runs_search(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    """Filter such as ``metrics.acc > 0.8 and tags.mlflow.runName = 'x'``; order such as ``metrics.acc DESC``."""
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
    order_by = _strings(body.get("order_by"), "order_by")
    cap = get_settings().tracking_max_search_results
    limit = limit_of(body.get("max_results"), 1000, cap)
    view = view_of(body.get("run_view_type"))
    ids = [svc.experiment_for_read(db, user, e).id for e in dict.fromkeys(experiment_ids)]
    res = search_mod.search_runs(
        db,
        experiment_ids=ids,
        filter_string=filter_string,
        order_by=order_by,
        max_results=limit,
        page_token=_token_of(body),
        view=view,
        clauses=_protocol_clauses(search_mod.parse_filter(filter_string)),
        orders=_protocol_orders(search_mod.parse_order_by(order_by)),
    )
    out: dict[str, Any] = {"runs": runs_json(db, res.run_ids)}
    if res.next_page_token:
        out["next_page_token"] = res.next_page_token
    return out


_TAG_ATTRS = {TAG_RUN_NAME: "run_name", TAG_PARENT: "parent_run_id"}


def _protocol_clauses(clauses: list[search_mod.Clause]) -> list[search_mod.Clause]:
    """``tags.mlflow.runName`` / ``tags.mlflow.parentRunId`` are columns here, not tag rows."""
    out = []
    for c in clauses:
        if c.kind == "tag" and c.key in _TAG_ATTRS:
            c = search_mod.Clause("attribute", _TAG_ATTRS[c.key], c.op, c.value, c.pos)
        out.append(c)
    return out


def _protocol_orders(orders: list[search_mod.Order]) -> list[search_mod.Order]:
    return [
        search_mod.Order("attribute", _TAG_ATTRS[o.key], o.desc) if o.kind == "tag" and o.key in _TAG_ATTRS else o
        for o in orders
    ]


@router.post("/runs/delete", summary="Delete a run (it can be restored)")
def runs_delete(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    rid = _run_id(payload or {})
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    svc.set_run_deleted(db, tr, True)
    return {}


@router.post("/runs/restore", summary="Restore a deleted run")
def runs_restore(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    rid = _run_id(payload or {})
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    svc.set_run_deleted(db, tr, False)
    return {}


@router.post("/runs/delete-tag", summary="Remove a tag from a run")
def runs_delete_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "key")
    rid = _run_id(body)
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    svc.require_live_run(tr)
    key = body["key"]
    if key == TAG_PARENT:
        svc.set_parent(db, user, tr, None)
        db.commit()
    elif key == TAG_NOTE:
        svc.set_notes(tr, None)
        db.commit()
    elif key == TAG_RUN_NAME:
        raise ApiError(400, "tracking_key_invalid", "the run name cannot be removed", kind="tag", max=250)
    else:
        svc.delete_tag(db, tr, str(key))
    return {}


@router.post("/runs/log-metric", summary="Log one metric point")
def runs_log_metric(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "key")
    rid = _run_id(body)
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    _write(db, user, tr, metrics=[_metric(body)])
    return {}


@router.post("/runs/log-parameter", summary="Log one param (it cannot change afterwards)")
def runs_log_parameter(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "key")
    rid = _run_id(body)
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    _write(db, user, tr, params=[(body["key"], body.get("value"))])
    return {}


@router.post("/runs/set-tag", summary="Set a tag (run name, parent and notes have special tags)")
def runs_set_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "key")
    rid = _run_id(body)
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    _write(db, user, tr, tags=[(body["key"], body.get("value"))])
    return {}


@router.post("/runs/log-batch", summary="Log params, tags and metrics in one call")
def runs_log_batch(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = payload or {}
    rid = _run_id(body)
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    metrics = body.get("metrics") or []
    if not isinstance(metrics, list) or not all(isinstance(m, dict) for m in metrics):
        raise ApiError(400, "tracking_key_invalid", "metrics must be a list of objects", kind="metric", max=250)
    _write(
        db,
        user,
        tr,
        params=_pairs(body.get("params")),
        tags=_pairs(body.get("tags")),
        metrics=[_metric(m) for m in metrics],
    )
    return {}


def _json_or_text(value: Any) -> Any:
    """A schema / profile that arrives as JSON text: stored parsed when it is JSON, else as ``{"text": ...}``."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return {"text": value}
    return value


@router.post("/runs/log-inputs", summary="Record the datasets a run used")
def runs_log_inputs(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = payload or {}
    rid = _run_id(body)
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    svc.require_live_run(tr)
    datasets = body.get("datasets") or []
    if not isinstance(datasets, list) or not all(isinstance(d, dict) for d in datasets):
        raise ApiError(400, "tracking_key_invalid", "datasets must be a list of objects", kind="dataset", max=256)
    items = []
    for entry in datasets:
        ds = entry.get("dataset")
        if not isinstance(ds, dict):
            raise ApiError(400, "tracking_key_invalid", "every input needs a dataset object", kind="dataset", max=256)
        context = dict(_pairs(entry.get("tags"))).get(TAG_DATA_CONTEXT)
        items.append(
            {
                "name": ds.get("name"),
                "digest": ds.get("digest"),
                "source_type": ds.get("source_type"),
                "source": ds.get("source"),
                "schema": _json_or_text(ds.get("schema")),
                "profile": _json_or_text(ds.get("profile")),
                "context": context,
            }
        )
    if items:
        svc.log_inputs(db, tr, items)
    return {}


@router.post("/runs/log-model", summary="Record a model description on a run (kept as a tag)")
def runs_log_model(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    """The model description is appended to the history tag ``mlflow.log-model.history`` (a JSON list)."""
    body = _need(payload, "model_json")
    rid = _run_id(body)
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, rid, "editor")
    svc.require_live_run(tr)
    try:
        entry = json.loads(body["model_json"]) if isinstance(body["model_json"], str) else body["model_json"]
    except ValueError:
        entry = None
    if not isinstance(entry, dict):
        raise ApiError(400, "tracking_key_invalid", "model_json must be a JSON object", kind="model", max=250)
    cap = get_settings().tracking_max_tag_value_length
    try:
        history = json.loads(svc.kv_of(db, rid, "tag").get(TAG_MODEL_HISTORY, "[]"))
    except ValueError:
        history = []
    if not isinstance(history, list):
        history = []

    def fits(items: list[Any]) -> bool:
        return len(json.dumps(items, separators=(",", ":"))) <= cap

    items = [*history, entry]
    while len(items) > 1 and not fits(items):
        items.pop(0)  # the oldest descriptions go first
    if not fits(items):
        keep = ("run_id", "artifact_path", "utc_time_created", "model_uuid", "model_id")
        items = [{k: entry[k] for k in keep if k in entry}]
    if fits(items):
        _write(db, user, tr, tags=[(TAG_MODEL_HISTORY, json.dumps(items, separators=(",", ":")))])
    return {}


@router.post("/runs/outputs", summary="Link logged models to a run as its outputs")
def runs_outputs(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = payload or {}
    rid = _run_id(body)
    _writes(request, user)
    run, tr, _ws = svc.code_run(db, user, rid, "editor")
    svc.require_live_run(tr)
    models = body.get("models") or []
    if not isinstance(models, list) or not all(isinstance(m, dict) and m.get("model_id") for m in models):
        raise ApiError(400, "tracking_key_invalid", "models must list objects with a model_id", kind="model", max=64)
    for entry in models:
        m = svc.logged_model(db, user, str(entry["model_id"]), "editor")
        if m.experiment_id != run.experiment_id or (m.run_id not in (None, run.id)):
            raise ApiError(
                400,
                "tracking_model_run_mismatch",
                "the run does not belong to this experiment",
            )
        m.run_id = run.id
    db.commit()
    return {}


# ---------------------------------------------------------------- metrics


@router.get("/metrics/get-history", summary="Points of one metric, in pages")
def metrics_get_history(
    user: BearerKeyUser,
    db: Db,
    metric_key: Annotated[str, Query(max_length=250)],
    run_id: Annotated[str | None, Query(max_length=64)] = None,
    run_uuid: Annotated[str | None, Query(max_length=64)] = None,
    max_results: Annotated[int | None, Query()] = None,
    page_token: Annotated[str | None, Query(max_length=512)] = None,
) -> dict[str, Any]:
    rid = run_id or run_uuid or ""
    svc.code_run(db, user, rid, "viewer")
    limit = limit_of(max_results, _HISTORY_PAGE, _HISTORY_PAGE)
    fingerprint = _page_fingerprint("history", rid, metric_key)
    offset = search_mod._decode_token(page_token, fingerprint) if page_token else 0
    points = svc.metric_points_page(db, rid, metric_key, offset, limit + 1)
    out: dict[str, Any] = {
        "metrics": [
            {"key": metric_key, "value": p["value"], "timestamp": p["timestamp"], "step": p["step"]}
            for p in points[:limit]
        ]
    }
    if len(points) > limit:
        out["next_page_token"] = search_mod._encode_token(offset + limit, fingerprint)
    return out


@router.get("/metrics/get-history-bulk-interval", summary="Evenly sampled points of one metric for many runs")
def metrics_get_history_bulk_interval(
    user: BearerKeyUser,
    db: Db,
    run_ids: Annotated[list[str], Query(max_length=_BULK_RUNS)],
    metric_key: Annotated[str, Query(max_length=250)],
    start_step: Annotated[int | None, Query()] = None,
    end_step: Annotated[int | None, Query()] = None,
    max_results: Annotated[int | None, Query()] = None,
) -> dict[str, Any]:
    """At most ``max_results`` (2500) points per run between the steps, first and last included."""
    limit = _BULK_DEFAULT if max_results is None else max_results
    if limit < 1 or limit > _BULK_POINTS:
        raise _bad_request(f"max_results must be between 1 and {_BULK_POINTS}")
    out: list[dict[str, Any]] = []
    for rid in dict.fromkeys(run_ids):
        svc.code_run(db, user, rid, "viewer")
        points = svc.metric_history(
            db, rid, metric_key, max_points=limit, start_step=start_step, end_step=end_step
        ).get(metric_key, [])
        if len(points) > limit:
            points = svc.thin(points, limit)
        out.extend(
            {"key": metric_key, "value": p["value"], "timestamp": p["timestamp"], "step": p["step"], "run_id": rid}
            for p in points
        )
    return {"metrics": out}


# -------------------------------------------------------------- artifacts


def file_entries(items: list[dict[str, Any]], *, name_only: bool = False) -> list[dict[str, Any]]:
    """``svc.list_dir`` rows as the protocol's file infos (a folder has no size)."""
    out = []
    for i in items:
        path = i["path"].rsplit("/", 1)[-1] if name_only else i["path"]
        entry: dict[str, Any] = {"path": path, "is_dir": bool(i["is_dir"])}
        if not i["is_dir"]:
            entry["file_size"] = int(i["size_bytes"])
        out.append(entry)
    return out


@router.get("/artifacts/list", summary="One folder level of a run's files")
def artifacts_list(
    user: BearerKeyUser,
    db: Db,
    run_id: Annotated[str | None, Query(max_length=64)] = None,
    run_uuid: Annotated[str | None, Query(max_length=64)] = None,
    path: Annotated[str | None, Query(max_length=512)] = None,
    page_token: Annotated[str | None, Query(max_length=512)] = None,
) -> dict[str, Any]:
    rid = run_id or run_uuid or ""
    run, _tr, _ws = svc.code_run(db, user, rid, "viewer")
    names = [(f.name, f.size_bytes) for f in svc.files_of(db, rid)]
    return {
        "root_uri": run_artifact_uri(run.experiment_id, run.id),
        "files": file_entries(svc.list_dir(names, path)),
    }
