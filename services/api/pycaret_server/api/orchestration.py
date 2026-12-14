"""DAG pipelines: definitions, versions, runs, triggers, exports.

  GET    /workspaces/{ws}/orchestration/step-types | pipelines | runs | scheduler | limits
  POST   /workspaces/{ws}/orchestration/pipelines         create (spec or yaml)
  POST   /orchestration/validate                          check a definition without saving
  GET    /orchestration/pipelines/{id}                    PATCH, DELETE same path
  POST   /orchestration/pipelines/{id}/versions           new version (same definition: no-op)
  GET    /orchestration/pipelines/{id}/versions           GET .../versions/{n}
  GET    /orchestration/pipelines/{id}/export?format=...  yaml | airflow | prefect | kubeflow | github-actions | gitlab-ci
  POST   /orchestration/pipelines/{id}/runs               start a run (202)
  POST   /orchestration/pipelines/{id}/cache/clear
  GET    /orchestration/pipelines/{id}/runs
  GET    /orchestration/runs/{id}                         GET .../steps/{key}/logs
  POST   /orchestration/runs/{id}/cancel | rerun
  GET|POST /orchestration/pipelines/{id}/triggers         PATCH|DELETE /orchestration/triggers/{id}
  POST   /orchestration/triggers/{id}/rotate-secret
  POST   /orchestration/hooks/{trigger_id}                public: authenticated by the trigger's secret

Viewers read; workspace writers define, run and cancel; an admin deletes pipelines. Demo accounts
cannot write.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import demo, scheduler_lock
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.pipedag import catalog, codegen, engine, triggers
from pycaret_server.pipedag import service as svc
from pycaret_server.pipedag import spec as sp
from pycaret_server.pipedag.models import (
    PipedagPipeline,
    PipedagRun,
    PipedagStepRun,
    PipedagTrigger,
    PipedagVersion,
)
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["orchestration"])
DbDep = Annotated[Session, Depends(get_db)]


class DefinitionBody(BaseModel):
    spec: dict[str, Any] | None = None
    yaml: str | None = Field(default=None, max_length=400_000)
    source: str | None = Field(default=None, max_length=8)
    note: str | None = Field(default=None, max_length=300)


class PatchBody(BaseModel):
    description: str | None = Field(default=None, max_length=1000)
    enabled: bool | None = None


class RunBody(BaseModel):
    params: dict[str, Any] | None = None
    version: int | None = Field(default=None, ge=1)


class RerunBody(BaseModel):
    from_step: str | None = Field(default=None, max_length=64)
    params: dict[str, Any] | None = None


class TriggerBody(BaseModel):
    kind: str = Field(max_length=16)
    config: dict[str, Any] | None = None
    params: dict[str, Any] | None = None
    enabled: bool = True
    min_interval_seconds: int = Field(default=60, ge=0, le=86400)


class TriggerPatch(BaseModel):
    config: dict[str, Any] | None = None
    params: dict[str, Any] | None = None
    enabled: bool | None = None
    min_interval_seconds: int | None = Field(default=None, ge=0, le=86400)


def _writer(user: Any, db: Session, ws: str) -> None:
    require_workspace_writer(user, db, ws)
    if demo.is_demo(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "pipeline_demo_blocked", "demo accounts cannot change pipelines"
        )


def _pipeline_for(db: Session, user: Any, pipeline_id: str, *, write: bool = False) -> PipedagPipeline:
    p = svc.get_pipeline(db, pipeline_id)
    if write:
        _writer(user, db, p.workspace_id)
    else:
        _require_access(user, db, p.workspace_id)
    return p


def _run_for(db: Session, user: Any, run_id: str, *, write: bool = False) -> PipedagRun:
    run = db.get(PipedagRun, run_id)
    if run is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_run_not_found", "pipeline run not found")
    if write:
        _writer(user, db, run.workspace_id)
    else:
        _require_access(user, db, run.workspace_id)
    return run


def _trigger_for(db: Session, user: Any, trigger_id: str) -> PipedagTrigger:
    t = db.get(PipedagTrigger, trigger_id)
    if t is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_trigger_not_found", "trigger not found")
    _writer(user, db, t.workspace_id)
    return t


def _page(total: int, items: list[Any]) -> dict[str, Any]:
    return {"items": items, "total": total}


# --------------------------------------------------------------- workspace


@router.get("/workspaces/{workspace_id}/orchestration/step-types", summary="List the step types a pipeline can use")
def step_types(workspace_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return {"items": catalog.step_type_catalog()}


@router.get("/workspaces/{workspace_id}/orchestration/pipelines", summary="List the DAG pipelines of a workspace")
def list_pipelines(
    workspace_id: str,
    user: CurrentUser,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    q = select(PipedagPipeline).where(PipedagPipeline.workspace_id == workspace_id)
    from pycaret_server.perms import service as perms

    hidden = perms.hidden_ids(db, user, workspace_id, "workflow")
    if hidden:
        q = q.where(PipedagPipeline.id.notin_(sorted(hidden)))
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(q.order_by(PipedagPipeline.name).limit(limit).offset(offset)).all()
    return _page(total, [svc.pipeline_json(db, p) for p in rows])


@router.post(
    "/workspaces/{workspace_id}/orchestration/pipelines",
    status_code=status.HTTP_201_CREATED,
    summary="Create a DAG pipeline from a definition (spec or YAML)",
)
def create_pipeline(workspace_id: str, body: DefinitionBody, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _writer(user, db, workspace_id)
    spec, source = svc.read_definition(body.model_dump(), db, workspace_id)
    p = svc.create_pipeline(db, workspace_id, user.id, spec, source=source, note=body.note)
    return svc.pipeline_json(db, p, with_spec=True)


@router.get("/workspaces/{workspace_id}/orchestration/runs", summary="List the pipeline runs of a workspace")
def list_runs(
    workspace_id: str,
    user: CurrentUser,
    db: DbDep,
    status_filter: Annotated[str | None, Query(alias="status", max_length=12)] = None,
    pipeline_id: Annotated[str | None, Query(max_length=36)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    q = select(PipedagRun).where(PipedagRun.workspace_id == workspace_id)
    from pycaret_server.perms import service as perms

    hidden = perms.hidden_ids(db, user, workspace_id, "workflow")
    if hidden:
        q = q.where(PipedagRun.pipeline_id.notin_(sorted(hidden)))
    if status_filter:
        q = q.where(PipedagRun.status == status_filter)
    if pipeline_id:
        q = q.where(PipedagRun.pipeline_id == pipeline_id)
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(q.order_by(PipedagRun.created_at.desc()).limit(limit).offset(offset)).all()
    names = {p.id: p.name for p in db.scalars(select(PipedagPipeline).where(PipedagPipeline.workspace_id == workspace_id))}
    return _page(total, [svc.run_json(db, r, pipeline_name=names.get(r.pipeline_id)) for r in rows])


@router.get("/workspaces/{workspace_id}/orchestration/scheduler", summary="Which API replica runs the schedules")
def scheduler_state(workspace_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _require_admin(user, db, workspace_id)
    cur = scheduler_lock.current()
    return {
        "enabled": scheduler_lock.enabled(),
        "leader": cur["holder"] if cur["active"] else None,
        "is_me": cur["is_me"],
        "expires_at": cur["expires_at"],
    }


@router.get("/workspaces/{workspace_id}/orchestration/limits", summary="Pipeline volume caps and what is used")
def limits(workspace_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    raw = svc.limits_view(db, workspace_id)
    return {k: {**v, "cap": v.get("limit")} for k, v in raw.items()}


@router.post("/orchestration/validate", summary="Check a pipeline definition without saving it")
def validate(body: DefinitionBody, user: CurrentUser) -> dict[str, Any]:
    del user
    try:
        raw = sp.load_yaml(body.yaml) if body.yaml is not None else body.spec
    except ValueError as exc:
        return {
            "valid": False,
            "errors": [{"code": "pipeline_yaml_invalid", "message": str(exc), "params": {"detail": str(exc)}}],
            "spec": None,
            "yaml": None,
        }
    res = sp.validate_spec(raw)
    return {
        "valid": res.valid,
        "errors": res.errors,
        "spec": res.spec,
        "yaml": sp.dump_yaml(res.spec) if res.valid and res.spec else None,
    }


# ------------------------------------------------------------- pipelines


@router.get("/orchestration/pipelines/{pipeline_id}", summary="Read a DAG pipeline with its current definition")
def read_pipeline(pipeline_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    return svc.pipeline_json(db, _pipeline_for(db, user, pipeline_id), with_spec=True)


@router.patch("/orchestration/pipelines/{pipeline_id}", summary="Switch a pipeline on or off, or edit its description")
def patch_pipeline(pipeline_id: str, body: PatchBody, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    p = _pipeline_for(db, user, pipeline_id, write=True)
    if body.description is not None:
        p.description = body.description or None
    if body.enabled is not None:
        p.enabled = body.enabled
    db.commit()
    return svc.pipeline_json(db, p)


@router.delete("/orchestration/pipelines/{pipeline_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a pipeline with its runs")
def delete_pipeline(pipeline_id: str, user: CurrentUser, db: DbDep) -> None:
    p = svc.get_pipeline(db, pipeline_id)
    _require_admin(user, db, p.workspace_id)
    if demo.is_demo(user):
        raise ApiError(status.HTTP_403_FORBIDDEN, "pipeline_demo_blocked", "demo accounts cannot change pipelines")
    for t in db.scalars(select(PipedagTrigger).where(PipedagTrigger.pipeline_id == p.id)).all():
        triggers.delete_trigger(db, t)
    run_ids = list(db.scalars(select(PipedagRun.id).where(PipedagRun.pipeline_id == p.id)))
    for rid in run_ids:
        engine.request_cancel(rid)
    for row in db.scalars(select(PipedagStepRun).where(PipedagStepRun.run_id.in_(run_ids))).all() if run_ids else []:
        db.delete(row)
    for run in db.scalars(select(PipedagRun).where(PipedagRun.pipeline_id == p.id)).all():
        db.delete(run)
    for v in db.scalars(select(PipedagVersion).where(PipedagVersion.pipeline_id == p.id)).all():
        db.delete(v)
    db.delete(p)
    db.commit()


@router.post("/orchestration/pipelines/{pipeline_id}/versions", summary="Save a new version of a pipeline")
def add_version(pipeline_id: str, body: DefinitionBody, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    p = _pipeline_for(db, user, pipeline_id, write=True)
    spec, source = svc.read_definition(body.model_dump(), db, p.workspace_id)
    v, created = svc.add_version(db, p, user.id, spec, source=source, note=body.note)
    return {**svc.version_json(v, with_spec=True), "created": created}


@router.get("/orchestration/pipelines/{pipeline_id}/versions", summary="List the versions of a pipeline")
def list_versions(pipeline_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    p = _pipeline_for(db, user, pipeline_id)
    rows = db.scalars(
        select(PipedagVersion).where(PipedagVersion.pipeline_id == p.id).order_by(PipedagVersion.version.desc())
    ).all()
    return _page(len(rows), [svc.version_json(v) for v in rows])


@router.get("/orchestration/pipelines/{pipeline_id}/versions/{number}", summary="Read one version of a pipeline")
def read_version(pipeline_id: str, number: int, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    p = _pipeline_for(db, user, pipeline_id)
    return svc.version_json(svc.get_version(db, p, number), with_spec=True)


@router.get("/orchestration/pipelines/{pipeline_id}/export", summary="Export a pipeline as YAML, Airflow, Prefect, Kubeflow or CI code")
def export_pipeline(
    pipeline_id: str,
    request: Request,
    user: CurrentUser,
    db: DbDep,
    format: Annotated[str, Query(max_length=20)] = "yaml",  # noqa: A002
    version: Annotated[int | None, Query(ge=1)] = None,
) -> dict[str, str]:
    p = _pipeline_for(db, user, pipeline_id)
    if format not in codegen.EXPORTERS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pipeline_export_format_unknown",
            f"unknown export format {format!r}",
            format=format,
        )
    v = svc.get_version(db, p, version)
    trigs = db.scalars(select(PipedagTrigger).where(PipedagTrigger.pipeline_id == p.id)).all()
    crons = tuple(t.config["cron"] for t in trigs if t.kind == "schedule" and t.config.get("cron"))
    branches: tuple[str, ...] = ("main",)
    for t in trigs:
        if t.kind == "git_push" and t.config.get("branches"):
            branches = tuple(t.config["branches"])
    ctx = codegen.ExportContext(
        pipeline_id=p.id,
        workspace_id=p.workspace_id,
        version=v.version,
        base_url=str(request.base_url).rstrip("/"),
        branches=branches,
        crons=crons,
    )
    return codegen.export(v.spec, format, ctx)


# ------------------------------------------------------------------ runs


@router.post("/orchestration/pipelines/{pipeline_id}/runs", status_code=status.HTTP_202_ACCEPTED, summary="Start a run of a pipeline")
def start_pipeline_run(
    pipeline_id: str, body: RunBody, request: Request, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    p = _pipeline_for(db, user, pipeline_id, write=True)
    enforce_limit(request, "pipedag_run", user.id, 30, 60)
    v = svc.get_version(db, p, body.version)
    run = svc.create_run(db, p, v, body.params, user_id=user.id, trigger_kind="manual")
    engine.start_run(run.id)
    db.refresh(run)
    return svc.run_json(db, run, with_steps=True, pipeline_name=p.name)


@router.get("/orchestration/pipelines/{pipeline_id}/runs", summary="List the runs of one pipeline")
def pipeline_runs(
    pipeline_id: str,
    user: CurrentUser,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    p = _pipeline_for(db, user, pipeline_id)
    q = select(PipedagRun).where(PipedagRun.pipeline_id == p.id)
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(q.order_by(PipedagRun.created_at.desc()).limit(limit).offset(offset)).all()
    return _page(total, [svc.run_json(db, r, pipeline_name=p.name) for r in rows])


@router.post("/orchestration/pipelines/{pipeline_id}/cache/clear", summary="Forget the cached step outputs of a pipeline")
def clear_pipeline_cache(pipeline_id: str, user: CurrentUser, db: DbDep) -> dict[str, int]:
    p = _pipeline_for(db, user, pipeline_id, write=True)
    return {"cleared": engine.clear_cache(p.workspace_id, p.id)}


@router.get("/orchestration/runs/{run_id}", summary="Read a pipeline run with the state of every step")
def read_run(run_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    return svc.run_json(db, _run_for(db, user, run_id), with_steps=True)


@router.get("/orchestration/runs/{run_id}/steps/{key}/logs", summary="Read the log of one step of a run")
def step_logs(run_id: str, key: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    run = _run_for(db, user, run_id)
    row = db.scalars(
        select(PipedagStepRun).where(PipedagStepRun.run_id == run.id, PipedagStepRun.key == key)
    ).first()
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "pipeline_step_not_found", f"step {key!r} is not part of this run", step_id=key
        )
    return {"key": key, "status": row.status, "logs": row.logs or ""}


@router.post("/orchestration/runs/{run_id}/cancel", summary="Cancel a running pipeline run")
def cancel_run(run_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    run = _run_for(db, user, run_id, write=True)
    if run.status in ("succeeded", "failed", "cancelled"):
        raise ApiError(
            status.HTTP_409_CONFLICT, "pipeline_run_finished", "this run has already finished", status=run.status
        )
    engine.request_cancel(run.id)
    db.expire_all()
    return svc.run_json(db, db.get(PipedagRun, run_id), with_steps=True)


@router.post("/orchestration/runs/{run_id}/rerun", status_code=status.HTTP_202_ACCEPTED, summary="Run again from a failed or chosen step")
def rerun(run_id: str, body: RerunBody, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    old = _run_for(db, user, run_id, write=True)
    if old.status in ("queued", "running", "waiting"):
        raise ApiError(
            status.HTTP_409_CONFLICT, "pipeline_run_active", "this run is still active", status=old.status
        )
    new = svc.rerun_run(db, old, user.id, from_step=body.from_step, params=body.params)
    engine.start_run(new.id)
    db.refresh(new)
    return svc.run_json(db, new, with_steps=True)


# -------------------------------------------------------------- triggers


@router.get("/orchestration/pipelines/{pipeline_id}/triggers", summary="List what starts a pipeline")
def list_triggers(pipeline_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    p = _pipeline_for(db, user, pipeline_id)
    rows = db.scalars(
        select(PipedagTrigger).where(PipedagTrigger.pipeline_id == p.id).order_by(PipedagTrigger.created_at)
    ).all()
    return _page(len(rows), [triggers.trigger_json(t) for t in rows])


def _with_secret(row: PipedagTrigger, secret: str | None, request: Request) -> dict[str, Any]:
    out = triggers.trigger_json(row)
    if secret:
        out["secret"] = secret
        out["hook_url"] = str(request.base_url).rstrip("/") + out["hook_path"]
    return out


@router.post(
    "/orchestration/pipelines/{pipeline_id}/triggers",
    status_code=status.HTTP_201_CREATED,
    summary="Add a trigger: schedule, new data, drift alert, webhook or git push",
)
def create_trigger(
    pipeline_id: str, body: TriggerBody, request: Request, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    p = _pipeline_for(db, user, pipeline_id, write=True)
    row, secret = triggers.create_trigger(db, p, user.id, body.model_dump())
    return _with_secret(row, secret, request)


@router.patch("/orchestration/triggers/{trigger_id}", summary="Change a trigger")
def patch_trigger(trigger_id: str, body: TriggerPatch, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    t = _trigger_for(db, user, trigger_id)
    return triggers.trigger_json(triggers.update_trigger(db, t, body.model_dump(exclude_unset=True)))


@router.delete("/orchestration/triggers/{trigger_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a trigger")
def delete_trigger(trigger_id: str, user: CurrentUser, db: DbDep) -> None:
    triggers.delete_trigger(db, _trigger_for(db, user, trigger_id))


@router.post("/orchestration/triggers/{trigger_id}/rotate-secret", summary="Issue a new secret for a webhook or git push trigger")
def rotate_trigger_secret(trigger_id: str, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    t = _trigger_for(db, user, trigger_id)
    if t.kind not in triggers.SECRET_KINDS:
        raise ApiError(
            status.HTTP_409_CONFLICT, "pipeline_trigger_no_secret", "this kind of trigger has no secret", kind=t.kind
        )
    return _with_secret(t, triggers.rotate_secret(db, t), request)


@router.post("/orchestration/hooks/{trigger_id}", summary="Inbound webhook of a trigger (authenticated by its secret)")
async def inbound_hook(trigger_id: str, request: Request, db: DbDep) -> dict[str, Any]:
    enforce_limit(request, "pipedag_hook", trigger_id, 60, 60)
    body = await request.body()
    return triggers.handle_hook(db, trigger_id, dict(request.headers), body)
