"""Data-engineering steps: SQL models, source sync, export, freshness sensor, partitions.

Registered on import (``pipedag/__init__.py`` imports this module), next to the ML steps of
``steps.py``, which stays untouched. Handlers keep the same rules: re-entrant, coded failures,
all platform changes through the existing services.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from pycaret_server.pipedag.catalog import STEP_TYPES
from pycaret_server.pipedag.steps import StepContext, StepError, Waiting, handler


def _p(name: str, type_: str = "string", *, required: bool = False, description: str = "", enum: list[str] | None = None, default: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"name": name, "type": type_, "required": required, "description": description}
    if enum:
        out["enum"] = enum
    if default is not None:
        out["default"] = default
    return out


STEP_TYPES.update(
    {
        "sql_model": {
            "label": "Run SQL models",
            "category": "data",
            "description": "Build SQL models (and, if asked, what they read or what reads them) and keep each result as a dataset version.",
            "cacheable": False,
            "side_effects": True,
            "params": [
                _p("models", "list", description="model names; empty = every enabled model"),
                _p("tags", "list", description="also run models with one of these tags"),
                _p("upstream", "boolean", default=False, description="include the models they read"),
                _p("downstream", "boolean", default=False, description="include the models that read them"),
                _p("full_refresh", "boolean", default=False, description="rebuild incremental models from scratch"),
                _p("tests", "boolean", default=True, description="run the tests of each model before keeping its output"),
                _p("variables", "object", description="values of [[var:...]]; a backfill partition sets start and end"),
                _p("on_fail", enum=["fail", "continue"], default="fail"),
            ],
        },
        "sync_source": {
            "label": "Sync a data source",
            "category": "data",
            "description": "Pull new data of a source. A source with an incremental setting reads only rows past its cursor.",
            "cacheable": False,
            "side_effects": True,
            "params": [
                _p("data_source_id", required=True, description="data source to sync"),
                _p("full", "boolean", default=False, description="ignore the cursor and read everything"),
            ],
        },
        "export": {
            "label": "Write to a table",
            "category": "data",
            "description": "Write a dataset to a table of a connection (append, or merge on keys).",
            "cacheable": False,
            "side_effects": True,
            "params": [
                _p("data_source_id", required=True, description="dataset to write (a model's output is one)"),
                _p("connection_id", required=True, description="connection that holds the table"),
                _p("table", required=True, description="schema.table"),
                _p("mode", enum=["append", "merge"], default="append"),
                _p("keys", "list", description="key columns (merge)"),
            ],
        },
        "wait_for": {
            "label": "Wait for fresh data",
            "category": "flow",
            "description": "Wait until a dataset was brought up to date (within max_age_hours, or after this run started).",
            "cacheable": False,
            "side_effects": False,
            "waits": True,
            "params": [
                _p("data_source_id", required=True),
                _p("max_age_hours", "number", description="fresh when updated within this many hours"),
                _p("since_run_start", "boolean", default=False, description="fresh only when updated after this run started"),
                _p("max_wait_minutes", "number", default=60, description="give up after this long"),
                _p("poll_seconds", "number", default=30),
            ],
        },
        "for_each": {
            "label": "Date partitions",
            "category": "flow",
            "description": "Split a date range into partitions. Give a later step foreach: {{ steps.<id>.output.items }}.",
            "cacheable": True,
            "side_effects": False,
            "params": [
                _p("start", required=True, description="first day, 2025-01-31"),
                _p("end", required=True, description="last day (included)"),
                _p("granularity", enum=["hour", "day", "week", "month"], default="day"),
            ],
        },
    }
)


# --------------------------------------------------------------------- helpers


def _need(ctx: StepContext, key: str) -> Any:
    value = ctx.params.get(key)
    if value in (None, ""):
        raise StepError("pipeline_param_missing", f"{ctx.type} needs {key}", retryable=False, param=key)
    return value


def _source(ctx: StepContext, ds_id: Any) -> Any:
    from pycaret_server.db import DataSource

    ds = ctx.db.get(DataSource, str(ds_id))
    if ds is None or ds.workspace_id != ctx.workspace_id:
        raise StepError("pipeline_resource_not_found", f"data source {ds_id} not found", retryable=False, kind="data source", id=str(ds_id))
    return ds


def _as_step_error(exc: Exception) -> StepError:
    """A step failure carrying the coded error of a transform / contract exception."""
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        err = StepError("pipeline_step_failed", str(exc), retryable=bool(getattr(exc, "retryable", False)))
        err.code = code
        err.params = dict(getattr(exc, "params", None) or {})
        return err
    return StepError("pipeline_step_failed", f"{type(exc).__name__}: {exc}", retryable=True, detail=type(exc).__name__)


# --------------------------------------------------------------------- steps


@handler("sql_model")
def sql_model(ctx: StepContext) -> Any:
    from pycaret_server.transforms import runner, service
    from pycaret_server.transforms.models import TransformRun

    state_id = ctx.state.get("transform_run_id")
    run = ctx.db.get(TransformRun, state_id) if state_id else None
    if run is None:
        sel = {k: ctx.params.get(k) for k in ("models", "tags", "upstream", "downstream", "full_refresh", "tests") if ctx.params.get(k) is not None}
        variables = dict(ctx.params.get("variables") or {})
        rp = ctx.run_params or {}
        for src, dst in (("partition_start", "start"), ("partition_end", "end"), ("partition_key", "key")):
            if dst not in variables and rp.get(src) not in (None, ""):
                variables[dst] = rp[src]
        try:
            run = service.create_run(
                ctx.db, ctx.workspace_id, ctx.user_id, sel, variables=variables, trigger="pipeline",
                trigger_ref=ctx.run_id, pipeline_run_id=ctx.run_id, partition_key=str(rp.get("partition_key") or "") or None,
            )
        except Exception as exc:  # noqa: BLE001
            raise _as_step_error(exc) from exc
        ctx.state["transform_run_id"] = run.id
    ctx.artifact("transform_run", run.id, "SQL models")
    runner.execute_run(run.id)  # this step already runs as a job, off the API process
    ctx.db.expire_all()
    run = ctx.db.get(TransformRun, run.id)
    out = service.run_json(ctx.db, run, with_models=True)
    for m in out["models"]:
        ctx.log(f"{m['model_name']}: {m['status']} ({m.get('rows_out')} rows)")
    result = {
        "run_id": run.id, "status": run.status, "summary": run.summary,
        "models": [{k: m[k] for k in ("model_name", "status", "rows_out", "dataset_id", "dataset_version", "error_code")} for m in out["models"]],
    }
    if run.status not in ("succeeded",) and ctx.params.get("on_fail", "fail") != "continue":
        raise StepError("transform_run_failed", run.error or "a model failed", retryable=False, status=run.status)
    return result


@handler("sync_source")
def sync_source(ctx: StepContext) -> Any:
    from pycaret_server import data_refresh as dr

    ds = _source(ctx, _need(ctx, "data_source_id"))
    ok, reason = dr.refreshable(ds)
    if not ok:
        ctx.log(f"not refreshable ({reason}); using the active version")
        info = dr.active_snapshot(ctx.db, ds)
        return {"data_source_id": ds.id, "status": "not_refreshable", "version": info.version if info else None, "changed": False}
    try:
        res = dr.refresh_data_source(ctx.db, ds, user_id=ctx.user_id, trigger="manual", notify=False, full=bool(ctx.params.get("full")))
    except dr.RefreshFailed as exc:
        raise StepError("pipeline_step_failed", exc.message, retryable=True, detail=exc.code) from exc
    snap = res.dataset
    ctx.artifact("data_source", ds.id, ds.name)
    sync = (ds.config or {}).get("sync_state") or {}
    ctx.log(f"sync: {res.status} ({res.rows} rows, {sync.get('delta_rows', res.rows)} read)")
    return {
        "data_source_id": ds.id, "status": res.status, "rows": res.rows, "delta_rows": sync.get("delta_rows"),
        "version": snap.version if snap is not None else None, "changed": res.status in ("updated", "held"),
    }


@handler("export")
def export(ctx: StepContext) -> Any:
    from pycaret_server.api.data_sources import read_source_frame
    from pycaret_server.db import Connection
    from pycaret_server.transforms import seams

    ds = _source(ctx, _need(ctx, "data_source_id"))
    conn = ctx.db.get(Connection, str(_need(ctx, "connection_id")))
    if conn is None or conn.workspace_id != ctx.workspace_id:
        raise StepError("pipeline_resource_not_found", "connection not found", retryable=False, kind="connection", id=str(ctx.params.get("connection_id")))
    keys = [str(k) for k in (ctx.params.get("keys") or [])] or None
    mode = str(ctx.params.get("mode") or "append")
    try:
        frame = read_source_frame(ctx.db, ds)
        wrote = seams.write_frame(conn, str(_need(ctx, "table")), frame, mode=mode, keys=keys)
    except Exception as exc:  # noqa: BLE001
        raise _as_step_error(exc) from exc
    ctx.log(f"wrote {wrote} rows to {ctx.params.get('table')} ({mode})")
    return {"data_source_id": ds.id, "table": ctx.params.get("table"), "mode": mode, "rows": wrote}


@handler("wait_for")
def wait_for(ctx: StepContext) -> Any:
    from pycaret_server.contracts import service as contracts

    ds = _source(ctx, _need(ctx, "data_source_id"))
    started = ctx.state.setdefault("started_at", time.time())
    asof = contracts.data_as_of(ctx.db, ds)
    now = datetime.now(UTC)
    age = (now - asof).total_seconds() / 3600 if asof else None
    ready = asof is not None
    if ready and ctx.params.get("max_age_hours") is not None:
        ready = age is not None and age <= float(ctx.params["max_age_hours"])
    if ready and ctx.params.get("since_run_start"):
        run_start = ctx.state.setdefault("run_start", now.isoformat())
        ready = asof is not None and asof >= datetime.fromisoformat(run_start)
    if ready:
        return {"data_source_id": ds.id, "fresh": True, "age_hours": None if age is None else round(age, 2), "waited_seconds": int(time.time() - started)}
    limit = float(ctx.params.get("max_wait_minutes") or 60) * 60
    if time.time() - started > limit:
        raise StepError("pipeline_wait_timeout", "the data was not updated in time", retryable=False, data_source=ds.name[:80])
    ctx.state["polls"] = int(ctx.state.get("polls", 0)) + 1
    return Waiting(poll_seconds=max(1.0, float(ctx.params.get("poll_seconds") or 30)), release=True)


@handler("for_each")
def for_each(ctx: StepContext) -> Any:
    from pycaret_server.transforms import backfill
    from pycaret_server.transforms.errors import TransformError

    try:
        parts = backfill.partitions(
            str(_need(ctx, "start")), str(_need(ctx, "end")), str(ctx.params.get("granularity") or "day"), cap=500
        )
    except TransformError as exc:
        err = _as_step_error(exc)
        err.retryable = False
        raise err from exc
    return {"items": parts, "count": len(parts)}
