"""Execute models: one model (:func:`run_model`) and a planned run (:func:`execute_run`)."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import data_refresh as dr
from pycaret_server.config import get_settings
from pycaret_server.datasources.sql_guard import QueryRejectedError, RowCapExceededError
from pycaret_server.db import DataSource, get_session
from pycaret_server.transforms import compiler, localsql, materialize, model_tests, refs, seams
from pycaret_server.transforms.errors import TransformError
from pycaret_server.transforms.models import TransformModel, TransformModelRun, TransformRun

_log = logging.getLogger(__name__)
PREVIEW_ROWS = 1000
MAX_ATTEMPTS = 2
ACTIVE = ("queued", "running")


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ------------------------------------------------------------------ one model


def _run_source(ctx: compiler.Context, comp: compiler.Compiled, sql: str) -> pd.DataFrame:
    from pycaret_server.api.connections import resolve_datasource_read, safe_driver_error
    from pycaret_server.datasources import get_driver
    from pycaret_server.datasources.base import DatasourceDriverError

    conn = comp.connection
    assert conn is not None  # noqa: S101
    probe = DataSource(workspace_id=ctx.workspace_id, name="_transform", kind=conn.kind, config={"connection_id": conn.id, "query": sql})
    config, secret = resolve_datasource_read(ctx.db, probe)
    try:
        return get_driver(conn.kind).read_full(config=config, secret_value=secret)
    except QueryRejectedError as exc:
        raise TransformError("transform_sql_rejected", "the SQL is not an allowed read-only SELECT", reason=str(exc)[:200]) from exc
    except RowCapExceededError as exc:
        raise TransformError("transform_output_too_large", "the model returned more rows than allowed", limit=get_settings().sql_query_max_rows) from exc
    except DatasourceDriverError as exc:
        raise TransformError(
            "transform_source_failed", "the connection could not run the query", retryable=True,
            reason=safe_driver_error(exc, "run the model")[:200],
        ) from exc


def run_model(
    db: Session,
    ctx: compiler.Context,
    model: TransformModel,
    *,
    full_refresh: bool = False,
    run_tests: bool = True,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Build one model. Returns ``{status, rows_in, rows_out, rows_added, dataset, tests, ...}``.

    Raises :class:`TransformError` for a failure of the model itself (bad SQL, missing input,
    failed tests); the dataset is written only when every ``fail`` test passed.
    """
    s = get_settings()
    refs.check_syntax(model.sql)
    kind = compiler.pick_engine(ctx, model)
    comp = compiler.compile_local(ctx, model) if kind == "local" else compiler.compile_source(ctx, model)
    dialect = "postgres" if kind == "local" else str(comp.dialect)
    from pycaret_server.datasources import sql_guard

    try:
        sql_guard.validate_readonly_query(comp.sql, dialect=dialect)
    except QueryRejectedError as exc:
        raise TransformError("transform_sql_rejected", "the SQL is not an allowed read-only SELECT", reason=str(exc)[:200]) from exc

    stored = model.materialize != "view"
    prior = materialize.active_frame(db, model) if model.materialize == "incremental" and not full_refresh else None
    sql = comp.sql
    if prior is not None and model.incremental_column:
        col = model.incremental_column
        if col in prior.columns:
            top = prior[col].dropna()
            if len(top):
                sql = compiler.incremental_filter(sql, col, top.max(), dialect if kind == "source" else "postgres")
    rows_in = int(sum(len(f) for f in comp.frames.values()))
    if not stored:
        sql = (
            f"SELECT * FROM ({sql}) AS _preview LIMIT {PREVIEW_ROWS}"
            if kind == "local"
            else sql_guard.limited_select(dialect, sql, PREVIEW_ROWS)
        )

    if kind == "local":
        frame, engine_name = localsql.run(
            sql, comp.frames, timeout_seconds=s.transform_timeout_seconds, max_rows=s.transform_max_output_rows
        )
    else:
        frame, engine_name = _run_source(ctx, comp, sql), "source"
        if len(frame) > s.transform_max_output_rows:
            raise TransformError("transform_output_too_large", "the model returned more rows than allowed", limit=s.transform_max_output_rows)
    rows_added = int(len(frame))

    result: dict[str, Any] = {
        "engine": engine_name,
        "rows_in": rows_in,
        "compiled_sql": comp.sql[:20_000],
        "inputs": comp.inputs,
        "tests": [],
        "tests_status": "none",
    }
    combined = frame
    if model.materialize == "incremental":
        combined = materialize.merge_incremental(prior, frame, list(model.unique_key or []))
        if len(combined) > s.transform_max_output_rows:
            raise TransformError("transform_output_too_large", "the model returned more rows than allowed", limit=s.transform_max_output_rows)

    if run_tests and model.tests:
        status, results = model_tests.run(
            combined, list(model.tests), load_other=lambda t: _load_other(ctx, t), produced_at=_now()
        )
        result["tests"], result["tests_status"] = results, status
        if status == "fail":
            failed = [r for r in results if r.get("status") == "fail"]
            err = TransformError(
                "transform_tests_failed", "a test of the model failed, so the new output was not kept", count=len(failed)
            )
            err.results = results  # type: ignore[attr-defined]
            raise err

    if not stored:
        result.update(status="succeeded", rows_out=int(len(combined)), rows_added=rows_added)
        return result

    pub = materialize.publish(db, model, combined, user_id=user_id, inputs=list(comp.inputs))
    snap = pub["dataset"]
    result.update(
        rows_out=int(len(combined)),
        rows_added=rows_added,
        dataset_id=snap.id if snap is not None else None,
        dataset_version=snap.version if snap is not None else None,
        data_source=pub["data_source"],
    )
    if pub["status"] == "held":
        err = TransformError("transform_output_held", "a validation suite held the new version back")
        err.results = result["tests"]  # type: ignore[attr-defined]
        raise err
    result["status"] = "unchanged" if pub["status"] == "unchanged" else "succeeded"
    if model.write_to and pub["status"] != "unchanged":
        _write_back(db, ctx, model, frame if model.materialize == "incremental" else combined)
    return result


def _load_other(ctx: compiler.Context, t: dict[str, Any]) -> pd.DataFrame | None:
    try:
        if t.get("to_model"):
            up = ctx.models.get(t["to_model"])
            return materialize.active_frame(ctx.db, up) if up is not None else None
        from pycaret_server.api.data_sources import read_source_frame

        return read_source_frame(ctx.db, ctx.data(str(t.get("to_data"))))
    except Exception:  # noqa: BLE001 - the test reports "target missing"
        return None


def _write_back(db: Session, ctx: compiler.Context, model: TransformModel, frame: pd.DataFrame) -> None:
    wt = model.write_to or {}
    conn = ctx.connection(str(wt.get("connection_id") or ""))
    keys = list(wt.get("keys") or model.unique_key or []) or None
    mode = wt.get("mode") or ("merge" if keys else "append")
    seams.write_frame(conn, str(wt.get("table")), frame, mode=mode, keys=keys)


# ------------------------------------------------------------------ a planned run


def _error_fields(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, (TransformError, refs.RefError)):
        return {"error_code": exc.code, "error": str(exc)[:1000], "error_params": getattr(exc, "params", None) or None}
    code = getattr(exc, "code", None)
    return {
        "error_code": code if isinstance(code, str) else "transform_failed",
        "error": f"{type(exc).__name__}: {str(exc)[:300]}",
        "error_params": getattr(exc, "params", None) or None,
    }


def models_by_name(db: Session, workspace_id: str) -> dict[str, TransformModel]:
    return {m.name: m for m in db.scalars(select(TransformModel).where(TransformModel.workspace_id == workspace_id))}


def execute_run(run_id: str) -> None:
    """Run the pending models of a run in plan order. Never raises; the run row holds the outcome."""
    with get_session() as db:
        run = db.get(TransformRun, run_id)
        if run is None or run.status not in ACTIVE:
            return
        run.status, run.started_at = "running", _now()
        db.commit()
        try:
            _execute(db, run)
        except Exception as exc:  # noqa: BLE001
            _log.exception("transform run %s crashed", run_id)
            db.rollback()
            run = db.get(TransformRun, run_id)
            if run is not None:
                f = _error_fields(exc)
                run.status, run.finished_at = "failed", _now()
                run.error_code, run.error = f["error_code"], f["error"]
                db.commit()


def _execute(db: Session, run: TransformRun) -> None:
    s = get_settings()
    models = models_by_name(db, run.workspace_id)
    sel = run.selection or {}
    ctx = compiler.Context(db, run.workspace_id, models, dict(run.vars or {}), max_input_rows=s.transform_max_input_rows)
    rows = {r.model_name: r for r in db.scalars(select(TransformModelRun).where(TransformModelRun.run_id == run.id))}
    done_ok: set[str] = set()
    bad: set[str] = set()
    cancelled = False
    for name in list(run.plan or []):
        mr = rows.get(name)
        model = models.get(name)
        if mr is None or mr.status != "pending":
            if mr is not None and mr.status in ("succeeded", "unchanged"):
                done_ok.add(name)
            continue
        db.refresh(run)
        if run.cancel_requested:
            mr.status, mr.finished_at = "cancelled", _now()
            cancelled = True
            db.commit()
            continue
        deps = (model.deps or {}).get("models", []) if model is not None else []
        if model is None:
            mr.status, mr.error_code, mr.error = "failed", "transform_model_not_found", "the model was deleted"
            bad.add(name)
        elif any(d in bad for d in deps):
            mr.status, mr.error_code, mr.error = "skipped", "transform_upstream_failed", "a model this one reads failed"
            mr.finished_at = _now()
            bad.add(name)
        else:
            _run_with_retries(db, ctx, run, model, mr, sel, ok=done_ok, bad=bad)
        db.commit()
    statuses = [r.status for r in rows.values()]
    if cancelled:
        final = "cancelled"
    elif all(x in ("succeeded", "unchanged") for x in statuses):
        final = "succeeded"
    elif any(x in ("succeeded", "unchanged") for x in statuses):
        final = "partial"
    else:
        final = "failed"
    run.status, run.finished_at = final, _now()
    run.summary = {
        "models": len(statuses),
        "succeeded": sum(x == "succeeded" for x in statuses),
        "unchanged": sum(x == "unchanged" for x in statuses),
        "failed": sum(x == "failed" for x in statuses),
        "skipped": sum(x == "skipped" for x in statuses),
        "rows_added": sum(int(r.rows_added or 0) for r in rows.values()),
    }
    first = next((r for r in rows.values() if r.status == "failed"), None)
    if first is not None:
        run.error_code, run.error = first.error_code, f"{first.model_name}: {(first.error or '')[:300]}"
    db.commit()
    _announce(db, run)


def _run_with_retries(
    db: Session,
    ctx: compiler.Context,
    run: TransformRun,
    model: TransformModel,
    mr: TransformModelRun,
    sel: dict[str, Any],
    *,
    ok: set[str],
    bad: set[str],
) -> None:
    mr.status, mr.started_at, mr.model_version, mr.materialize = "running", _now(), model.latest_version, model.materialize
    db.commit()
    t0 = time.monotonic()
    last: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        mr.attempts = attempt
        try:
            res = run_model(
                db, ctx, model, full_refresh=bool(sel.get("full_refresh")), run_tests=sel.get("tests", True) is not False,
                user_id=run.created_by,
            )
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            last = exc
            if isinstance(exc, TransformError) and exc.retryable and attempt < MAX_ATTEMPTS:
                time.sleep(min(2.0 * attempt, 5.0))
                continue
            break
        mr.status = res["status"]
        mr.engine = res["engine"]
        mr.rows_in, mr.rows_out, mr.rows_added = res["rows_in"], res.get("rows_out"), res.get("rows_added")
        mr.dataset_id, mr.dataset_version = res.get("dataset_id"), res.get("dataset_version")
        mr.compiled_sql, mr.tests, mr.tests_status = res["compiled_sql"], res["tests"] or None, res["tests_status"]
        mr.duration_ms = round((time.monotonic() - t0) * 1000, 1)
        mr.finished_at = _now()
        model.last_run_at, model.last_status = mr.finished_at, mr.status
        model.last_rows, model.last_dataset_version = res.get("rows_out"), res.get("dataset_version")
        model.last_success_at = mr.finished_at
        ok.add(model.name)
        ds = res.get("data_source")
        db.commit()
        if ds is not None:
            _after_publish(db, ds, model)
        return
    assert last is not None  # noqa: S101
    f = _error_fields(last)
    mr.status, mr.finished_at = "failed", _now()
    mr.error_code, mr.error, mr.error_params = f["error_code"], f["error"], f["error_params"]
    mr.duration_ms = round((time.monotonic() - t0) * 1000, 1)
    results = getattr(last, "results", None)
    if results:
        mr.tests, mr.tests_status = results, "fail" if any(r.get("status") == "fail" for r in results) else "warn"
    model.last_run_at, model.last_status = mr.finished_at, "failed"
    bad.add(model.name)


def _after_publish(db: Session, ds: DataSource, model: TransformModel) -> None:
    """Check the dataset's contract and tell dependents it changed (best effort)."""
    try:
        from pycaret_server.contracts import service as contracts

        contracts.check_after_change(db, ds, trigger="transform")
    except Exception:  # noqa: BLE001
        _log.warning("contract check after model %s failed", model.name, exc_info=True)


def _announce(db: Session, run: TransformRun) -> None:
    if run.status not in ("failed", "partial"):
        return
    try:
        from pycaret_server import notifications

        payload = {
            "workspace_id": run.workspace_id,
            "run_id": run.id,
            "status": run.status,
            "error_code": run.error_code,
            "trigger": run.trigger,
            "partition": run.partition_key,
        }
        notifications._fire_webhook("transform.run_failed", payload)  # noqa: SLF001
    except Exception:  # noqa: BLE001
        _log.warning("transform webhook failed", exc_info=True)
    seams.emit_activity(db, run.workspace_id, "transform.run_failed", run_id=run.id, error_code=run.error_code)


def freshness(model: TransformModel) -> dict[str, Any]:
    """``{status, age_hours, sla_hours}``: fresh / stale / never for a stored model."""
    sla = model.freshness_sla_hours
    ok = _aware(model.last_success_at)
    if ok is None:
        return {"status": "never" if model.materialize != "view" else "n/a", "age_hours": None, "sla_hours": sla}
    age = round((_now() - ok).total_seconds() / 3600, 2)
    status = "stale" if sla is not None and age > sla else "fresh"
    return {"status": status, "age_hours": age, "sla_hours": sla}


__all__ = ["dr", "execute_run", "freshness", "models_by_name", "run_model"]
