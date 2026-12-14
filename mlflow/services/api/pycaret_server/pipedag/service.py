"""Pipeline CRUD, versions, run creation, rerun and the JSON the API returns."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.pipedag import spec as sp
from pycaret_server.pipedag.models import (
    PipedagPipeline,
    PipedagRun,
    PipedagStepRun,
    PipedagTrigger,
    PipedagVersion,
)

SOURCES = ("ui", "yaml", "sdk", "git")


def _now() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ------------------------------------------------------------------- limits


def _limits(db: Session, workspace_id: str) -> Any:
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return limits


def step_cap(db: Session, workspace_id: str) -> int | None:
    lim = _limits(db, workspace_id)
    return getattr(lim, "max_pipeline_steps", None) if lim is not None else None


def check_pipeline_quota(db: Session, workspace_id: str) -> None:
    lim = _limits(db, workspace_id)
    cap = getattr(lim, "max_pipelines", None) if lim is not None else None
    if cap is None:
        return
    used = int(
        db.scalar(
            select(func.count()).select_from(PipedagPipeline).where(PipedagPipeline.workspace_id == workspace_id)
        )
        or 0
    )
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "pipeline_limit_reached",
            f"This workspace already has {used} of the {cap} pipelines the evaluation allows. "
            "Delete one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            limit=cap,
        )


def check_trigger_quota(db: Session, workspace_id: str) -> None:
    lim = _limits(db, workspace_id)
    cap = getattr(lim, "max_pipeline_triggers", None) if lim is not None else None
    if cap is None:
        return
    used = int(
        db.scalar(
            select(func.count()).select_from(PipedagTrigger).where(PipedagTrigger.workspace_id == workspace_id)
        )
        or 0
    )
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "pipeline_trigger_limit_reached",
            f"This workspace already has {used} of the {cap} pipeline triggers the evaluation allows.",
            used=used,
            limit=cap,
        )


def runs_today(db: Session, workspace_id: str) -> int:
    now = _now()
    start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return int(
        db.scalar(
            select(func.count())
            .select_from(PipedagRun)
            .where(PipedagRun.workspace_id == workspace_id, PipedagRun.created_at >= start)
        )
        or 0
    )


def run_cap(db: Session, workspace_id: str) -> int | None:
    lim = _limits(db, workspace_id)
    return getattr(lim, "max_pipeline_runs_per_day", None) if lim is not None else None


def check_run_quota(db: Session, workspace_id: str) -> None:
    cap = run_cap(db, workspace_id)
    if cap is None:
        return
    used = runs_today(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "pipeline_runs_per_day_reached",
            f"This workspace started {used} of the {cap} pipeline runs the evaluation allows per day.",
            used=used,
            limit=cap,
        )


def limits_view(db: Session, workspace_id: str) -> dict[str, Any]:
    lim = _limits(db, workspace_id)

    def cap(name: str) -> int | None:
        return getattr(lim, name, None) if lim is not None else None

    pipelines = int(
        db.scalar(select(func.count()).select_from(PipedagPipeline).where(PipedagPipeline.workspace_id == workspace_id))
        or 0
    )
    triggers = int(
        db.scalar(select(func.count()).select_from(PipedagTrigger).where(PipedagTrigger.workspace_id == workspace_id))
        or 0
    )
    return {
        "pipelines": {"used": pipelines, "limit": cap("max_pipelines")},
        "triggers": {"used": triggers, "limit": cap("max_pipeline_triggers")},
        "runs_today": {"used": runs_today(db, workspace_id), "limit": cap("max_pipeline_runs_per_day")},
        "steps_per_pipeline": {"limit": cap("max_pipeline_steps")},
        "parallel_steps": {"limit": cap("max_pipeline_parallel")},
    }


# --------------------------------------------------------------- definitions


def raise_invalid(errors: list[dict[str, Any]]) -> None:
    first = errors[0]
    raise ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "pipeline_invalid_spec",
        "the pipeline definition is not valid",
        detail=first["message"],
        errors=errors,
    )


def read_definition(
    body: dict[str, Any], db: Session | None = None, workspace_id: str | None = None
) -> tuple[dict[str, Any], str]:
    """``(normalized_spec, source)`` from a request body carrying ``spec`` or ``yaml``."""
    source = body.get("source") if body.get("source") in SOURCES else None
    raw: Any
    if body.get("yaml") is not None:
        if not isinstance(body["yaml"], str):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "pipeline_yaml_invalid",
                "the YAML could not be read",
                detail="yaml must be text",
            )
        try:
            raw = sp.load_yaml(body["yaml"])
        except ValueError as exc:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "pipeline_yaml_invalid",
                f"the YAML could not be read: {exc}",
                detail=str(exc),
            ) from exc
        source = source or "yaml"
    else:
        raw = body.get("spec")
        source = source or "ui"
    cap = step_cap(db, workspace_id) if db is not None and workspace_id else None
    result = sp.validate_spec(raw, max_steps=cap)
    if not result.valid:
        raise_invalid(result.errors)
    assert result.spec is not None  # noqa: S101
    return result.spec, source


def get_pipeline(db: Session, pipeline_id: str) -> PipedagPipeline:
    p = db.get(PipedagPipeline, pipeline_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    return p


def get_version(db: Session, pipeline: PipedagPipeline, number: int | None = None) -> PipedagVersion:
    q = select(PipedagVersion).where(PipedagVersion.pipeline_id == pipeline.id)
    q = q.where(PipedagVersion.version == (number or pipeline.latest_version))
    v = db.scalars(q).first()
    if v is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    return v


def create_pipeline(
    db: Session,
    workspace_id: str,
    user_id: str | None,
    spec: dict[str, Any],
    *,
    source: str = "ui",
    description: str | None = None,
    note: str | None = None,
    name: str | None = None,
) -> PipedagPipeline:
    check_pipeline_quota(db, workspace_id)
    final_name = (name or spec["name"]).strip()[:128]
    if db.scalars(
        select(PipedagPipeline).where(PipedagPipeline.workspace_id == workspace_id, PipedagPipeline.name == final_name)
    ).first():
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "pipeline_name_taken",
            f"a pipeline named {final_name!r} already exists",
            name=final_name,
        )
    spec = {**spec, "name": final_name}
    desc = description if description is not None else spec.get("description")
    p = PipedagPipeline(
        workspace_id=workspace_id,
        name=final_name,
        description=(str(desc)[:1000] if desc else None),
        latest_version=1,
        created_by=user_id,
    )
    db.add(p)
    db.flush()
    db.add(
        PipedagVersion(
            pipeline_id=p.id,
            version=1,
            spec=spec,
            spec_hash=sp.spec_hash(spec),
            source=source,
            note=(note or None) and str(note)[:300],
            created_by=user_id,
        )
    )
    db.commit()
    db.refresh(p)
    return p


def add_version(
    db: Session,
    pipeline: PipedagPipeline,
    user_id: str | None,
    spec: dict[str, Any],
    *,
    source: str = "ui",
    note: str | None = None,
) -> tuple[PipedagVersion, bool]:
    """``(version, created)``: a definition identical to the latest is not a new version."""
    spec = {**spec, "name": pipeline.name}
    h = sp.spec_hash(spec)
    latest = get_version(db, pipeline)
    if latest.spec_hash == h:
        return latest, False
    v = PipedagVersion(
        pipeline_id=pipeline.id,
        version=pipeline.latest_version + 1,
        spec=spec,
        spec_hash=h,
        source=source,
        note=(str(note)[:300] if note else None),
        created_by=user_id,
    )
    db.add(v)
    pipeline.latest_version = v.version
    if spec.get("description") is not None:
        pipeline.description = spec["description"][:1000] or None
    db.commit()
    db.refresh(v)
    return v, True


# --------------------------------------------------------------------- runs


def create_run(
    db: Session,
    pipeline: PipedagPipeline,
    version: PipedagVersion,
    params: dict[str, Any] | None,
    *,
    user_id: str | None,
    trigger_kind: str = "manual",
    trigger_ref: str | None = None,
    trigger_id: str | None = None,
    rerun_of: str | None = None,
    enforce_quota: bool = True,
) -> PipedagRun:
    if not pipeline.enabled:
        raise ApiError(
            status.HTTP_409_CONFLICT, "pipeline_disabled", "this pipeline is switched off", name=pipeline.name
        )
    if enforce_quota:
        check_run_quota(db, pipeline.workspace_id)
    resolved, errors = sp.resolve_run_params(version.spec, params)
    if errors:
        first = errors[0]
        if first["code"] == "pipeline_param_missing":
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "pipeline_param_missing",
                first["message"],
                param=first["params"].get("param"),
            )
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pipeline_bad_param",
            first["message"],
            param=first["params"].get("param"),
        )
    run = PipedagRun(
        workspace_id=pipeline.workspace_id,
        pipeline_id=pipeline.id,
        version=version.version,
        spec=version.spec,
        params=resolved,
        status="queued",
        trigger_kind=trigger_kind,
        trigger_ref=(trigger_ref or None) and str(trigger_ref)[:160],
        trigger_id=trigger_id,
        rerun_of=rerun_of,
        created_by=user_id,
    )
    db.add(run)
    db.flush()
    for step in version.spec["steps"]:
        db.add(PipedagStepRun(run_id=run.id, step_id=step["id"], key=step["id"], type=step["type"], status="pending"))
    db.commit()
    db.refresh(run)
    return run


def create_partition_run(
    db: Session,
    pipeline: PipedagPipeline,
    params: dict[str, Any],
    *,
    user_id: str | None,
    backfill_id: str,
    version: int | None = None,
) -> PipedagRun:
    """One run of a backfill: the partition values ride along as run parameters.

    A backfill has its own cap (partitions per backfill), so the pipelines-per-day quota is not
    applied again to each partition.
    """
    v = get_version(db, pipeline, version)
    return create_run(
        db, pipeline, v, params, user_id=user_id, trigger_kind="backfill", trigger_ref=backfill_id, enforce_quota=False
    )


def rerun_run(
    db: Session,
    old: PipedagRun,
    user_id: str | None,
    *,
    from_step: str | None = None,
    params: dict[str, Any] | None = None,
) -> PipedagRun:
    """A new run that reuses the finished steps of ``old`` and redoes the rest."""
    spec = old.spec
    ids = {s["id"] for s in spec["steps"]}
    rows = list(db.scalars(select(PipedagStepRun).where(PipedagStepRun.run_id == old.id)))
    if from_step is not None:
        if from_step not in ids:
            raise ApiError(
                status.HTTP_404_NOT_FOUND,
                "pipeline_step_not_found",
                f"step {from_step!r} is not part of this run",
                step_id=from_step,
            )
        reset = {from_step}
    else:
        reset = {
            r.step_id
            for r in rows
            if r.foreach_index is None
            and (
                r.status in ("failed", "cancelled")
                and not (r.state or {}).get("continued")
                or (r.status == "skipped" and r.error_code == "pipeline_upstream_failed")
                or r.status in ("pending", "running", "waiting")
            )
        }
        if not reset:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "pipeline_rerun_nothing",
                "this run has no failed step to run again: choose a step to start from",
            )
    reset |= sp.descendants(spec, reset)
    merged = {**(old.params or {}), **(params or {})}
    check_run_quota(db, old.workspace_id)
    new = PipedagRun(
        workspace_id=old.workspace_id,
        pipeline_id=old.pipeline_id,
        version=old.version,
        spec=spec,
        params=merged,
        status="queued",
        trigger_kind="rerun",
        trigger_ref=old.id,
        rerun_of=old.id,
        created_by=user_id,
    )
    db.add(new)
    db.flush()
    by_step: dict[str, list[PipedagStepRun]] = {}
    for r in rows:
        by_step.setdefault(r.step_id, []).append(r)
    for step in spec["steps"]:
        sid = step["id"]
        group = by_step.get(sid, [])
        base = next((r for r in group if r.foreach_index is None), None)
        reusable = (
            sid not in reset
            and base is not None
            and (
                base.status in ("succeeded", "cached", "reused")
                or (base.status == "skipped" and base.error_code != "pipeline_upstream_failed")
                or (base.status == "failed" and (base.state or {}).get("continued"))
            )
        )
        if not reusable:
            db.add(PipedagStepRun(run_id=new.id, step_id=sid, key=sid, type=step["type"], status="pending"))
            continue
        for r in sorted(group, key=lambda x: (x.foreach_index is not None, x.foreach_index or 0)):
            db.add(
                PipedagStepRun(
                    run_id=new.id,
                    step_id=r.step_id,
                    key=r.key,
                    foreach_index=r.foreach_index,
                    type=r.type,
                    status="reused" if r.status in ("succeeded", "cached", "reused") else r.status,
                    attempt=r.attempt,
                    started_at=r.started_at,
                    finished_at=r.finished_at,
                    resolved_params=r.resolved_params,
                    output=r.output,
                    error=r.error,
                    error_code=r.error_code,
                    error_params=r.error_params,
                    logs=r.logs,
                    artifacts=r.artifacts,
                    cache_hit=False,
                    state={k: v for k, v in (r.state or {}).items() if k in ("continued", "item", "count")},
                    reused_from=r.id,
                )
            )
    db.commit()
    db.refresh(new)
    return new


# ------------------------------------------------------------- serializers


def step_count(spec: dict[str, Any] | None) -> int:
    return len((spec or {}).get("steps", []))


def pipeline_json(db: Session, p: PipedagPipeline, *, with_spec: bool = False) -> dict[str, Any]:
    v = get_version(db, p)
    out = {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "name": p.name,
        "description": p.description,
        "enabled": p.enabled,
        "current_version": p.latest_version,
        "step_count": step_count(v.spec),
        "last_run_at": iso(p.last_run_at),
        "last_run_status": p.last_run_status,
        "created_at": iso(p.created_at),
        "updated_at": iso(p.updated_at),
        "created_by": p.created_by,
        "spec_hash": v.spec_hash,
        "source": v.source,
    }
    if with_spec:
        out["spec"] = v.spec
        out["yaml"] = sp.dump_yaml(v.spec)
    return out


def version_json(v: PipedagVersion, *, with_spec: bool = False) -> dict[str, Any]:
    out = {
        "id": v.id,
        "pipeline_id": v.pipeline_id,
        "version": v.version,
        "spec_hash": v.spec_hash,
        "source": v.source,
        "note": v.note,
        "step_count": step_count(v.spec),
        "created_at": iso(v.created_at),
        "created_by": v.created_by,
    }
    if with_spec:
        out["spec"] = v.spec
        out["yaml"] = sp.dump_yaml(v.spec)
    return out


def _duration_ms(start: datetime | None, end: datetime | None) -> float | None:
    a, b = _aware(start), _aware(end)
    if a is None or b is None:
        return None
    return round((b - a).total_seconds() * 1000, 1)


def step_json(r: PipedagStepRun, spec_steps: dict[str, dict[str, Any]], *, with_logs: bool = False) -> dict[str, Any]:
    st = spec_steps.get(r.step_id) or {}
    out = {
        "key": r.key,
        "step_id": r.step_id,
        "base_id": r.step_id,
        "index": r.foreach_index,
        "name": st.get("name") or r.step_id,
        "type": r.type,
        "status": r.status,
        "attempt": r.attempt,
        "depends_on": list(st.get("needs") or []),
        "started_at": iso(r.started_at),
        "finished_at": iso(r.finished_at),
        "duration_ms": _duration_ms(r.started_at, r.finished_at),
        "cache_hit": bool(r.cache_hit),
        "output": r.output,
        "error": r.error,
        "error_code": r.error_code,
        "error_params": {"step_id": r.step_id, **(r.error_params or {})} if r.error_code else {},
        "artifacts": r.artifacts or [],
        "reused_from": r.reused_from,
        "params": r.resolved_params,
    }
    if with_logs:
        out["logs"] = r.logs or ""
    return out


def run_json(db: Session, run: PipedagRun, *, with_steps: bool = False, pipeline_name: str | None = None) -> dict[str, Any]:
    if pipeline_name is None:
        p = db.get(PipedagPipeline, run.pipeline_id)
        pipeline_name = p.name if p is not None else None
    out = {
        "id": run.id,
        "workspace_id": run.workspace_id,
        "pipeline_id": run.pipeline_id,
        "pipeline_name": pipeline_name,
        "version": run.version,
        "status": run.status,
        "params": run.params or {},
        "trigger_kind": run.trigger_kind,
        "trigger_ref": run.trigger_ref,
        "trigger_id": run.trigger_id,
        "rerun_of": run.rerun_of,
        "error": run.error,
        "error_code": run.error_code,
        "error_params": run.error_params or {},
        "cancel_requested": bool(run.cancel_requested),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "duration_ms": _duration_ms(run.started_at, run.finished_at),
        "created_at": iso(run.created_at),
        "created_by": run.created_by,
    }
    if with_steps:
        spec_steps = {s["id"]: s for s in run.spec["steps"]}
        rows = list(db.scalars(select(PipedagStepRun).where(PipedagStepRun.run_id == run.id)))
        order = {s["id"]: i for i, s in enumerate(run.spec["steps"])}
        rows.sort(key=lambda r: (order.get(r.step_id, 0), r.foreach_index is not None, r.foreach_index or 0))
        out["steps"] = [step_json(r, spec_steps) for r in rows]
        out["spec"] = run.spec
    return out
