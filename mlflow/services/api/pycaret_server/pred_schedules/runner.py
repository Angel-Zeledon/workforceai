"""One run of a scheduled prediction: read, score, shape, store, deliver.

:func:`score_and_shape` is shared with the wizard preview (a draft, not saved,
on a capped sample); :func:`execute_run` is the real thing and never raises:
failures land on the run row with a stable code.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.compliance import suppression
from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    Deployment,
    PredictionRun,
    PredictionSchedule,
    WorkspaceMember,
    get_session,
)
from pycaret_server.pred_schedules import limits, output
from pycaret_server.pred_schedules.errors import RunError

_log = logging.getLogger("pycaret.predsched")

#: Rows the wizard preview scores at most.
PREVIEW_SAMPLE_ROWS = 2000


@dataclass
class Shaped:
    table: pd.DataFrame  # what gets delivered
    columns_all: list[str]  # every column of the scored table (for the pickers)
    rows_in: int
    rows_matched: int
    sampled: bool
    warnings: list[str]
    suppressed: int = 0  # rows left out because the person objected to marketing profiling
    suppressed_ids: list[Any] | None = None  # their values of ``keep_suppressed_column``
    # For monitoring (``action_monitor.record_run``); not delivered.
    monitor: dict[str, Any] | None = None


def check_actor(db: Session, workspace_id: str, user_id: str | None, ds: DataSource) -> None:
    """The schedule owner must still be a writer of the workspace (and may run SQL)."""
    from pycaret_server.api.connections import SQL_RUN_ROLES, SQL_SOURCE_KINDS
    from pycaret_server.api.project_access import READ_ONLY_WORKSPACE_ROLES
    from pycaret_server.db import User

    user = db.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise RunError("the person who created this schedule is gone", code="pred_owner_gone")
    if user.is_superuser:
        return
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    if m is None or m.role in READ_ONLY_WORKSPACE_ROLES:
        raise RunError(
            "the person who created this schedule can no longer edit this workspace",
            code="pred_owner_gone",
        )
    if ds.kind in SQL_SOURCE_KINDS and m.role not in SQL_RUN_ROLES:
        raise RunError(
            "the person who created this schedule can no longer run queries on this source",
            code="pred_owner_gone",
        )


def read_source(db: Session, ds: DataSource) -> pd.DataFrame:
    """Re-read the data source now (a database query or a URL returns new rows)."""
    from pycaret_server.api.connections import resolve_datasource_read, safe_driver_error
    from pycaret_server.datasources import get_driver

    try:
        driver = get_driver(ds.kind)
        config, secret = resolve_datasource_read(db, ds)
        df = driver.read_full(config=config, secret_value=secret)
    except Exception as exc:  # noqa: BLE001
        _log.warning("scheduled prediction: reading source %s failed", ds.id, exc_info=True)
        raise RunError(
            safe_driver_error(exc, "read the data source"), code="pred_data_unreadable"
        ) from exc
    if df is None or len(df) == 0:
        raise RunError("the data source returned no rows", code="pred_no_rows")
    return df


def read_fresh_source(db: Session, ds: DataSource, user_id: str | None) -> pd.DataFrame:
    """Pull new data through the data-refresh service when the source supports it, then read it.

    A link-backed upload or a database source is refreshed first (``refresh_data_source``:
    snapshot history, schema-change hold, failure bookkeeping); a database source is then
    read from the snapshot just taken, so the scored rows are the ones that were recorded.
    Plain uploads and sample data have nothing to pull and are read as stored.
    """
    from pycaret_server import data_refresh
    from pycaret_server.datasources.uploads import local_file

    ok, _reason = data_refresh.refreshable(ds)
    if not ok:
        return read_source(db, ds)
    try:
        result = data_refresh.refresh_data_source(db, ds, user_id=user_id, trigger="schedule")
    except data_refresh.RefreshFailed as exc:
        raise RunError(str(exc), code="pred_data_unreadable") from exc
    if ds.kind in data_refresh._UPLOAD_KINDS:
        return read_source(db, ds)
    snap = data_refresh.active_snapshot(db, ds) or result.dataset
    path = local_file(snap.snapshot_uri) if snap is not None and snap.snapshot_uri else None
    if path is None:
        return read_source(db, ds)
    df = pd.read_csv(path)
    if len(df) == 0:
        raise RunError("the data source returned no rows", code="pred_no_rows")
    return df


def _predict(
    db: Session, d: Deployment, df: pd.DataFrame
) -> tuple[pd.DataFrame, list[str], dict[str, Any]]:
    from pycaret.core.errors import PredictSchemaError

    from pycaret_server.batch_predictions import (
        BatchError,
        _artifact_uri,
        _expected_columns,
        validate_columns,
    )
    from pycaret_server.errors import coded_params
    from pycaret_server.serving import get_registry

    from pycaret_server.texts.deployment import text_features_of

    if text_features_of(db, d) is not None:
        raise RunError(
            "this deployment classifies raw text; scheduled predictions are not supported",
            code="text_batch_unsupported",
        )
    from pycaret_server.featstore.online import enrich_frame

    # Feature store: the deployment's declared features come from the online store.
    df, _lookup = enrich_frame(db, d, df)
    try:
        uri = _artifact_uri(db, d)
        expected, warnings = _expected_columns(db, d, uri)
        model_input = validate_columns(df, expected, ignore_extra=True)
    except BatchError as exc:
        det = exc.details or {}
        if det.get("missing_columns"):
            raise RunError(
                str(exc),
                code="pred_columns_mismatch",
                missing=", ".join(map(str, det["missing_columns"][:10])),
            ) from exc
        raise RunError(str(exc), code="pred_model_unavailable") from exc
    try:
        preds, _lat = get_registry().predict_frame(d.endpoint_slug, uri, model_input)
    except PredictSchemaError as exc:
        code, params = coded_params(exc)
        raise RunError(
            f"prediction failed: {exc}",
            code="pred_columns_mismatch",
            missing=str(params.get("missing") or params.get("columns") or "")[:200],
        ) from exc
    except Exception as exc:  # noqa: BLE001
        _log.warning("scheduled prediction on %s failed", d.id, exc_info=True)
        raise RunError(
            f"prediction failed: {type(exc).__name__}: {exc}",
            code="pred_prediction_failed",
            exc=str(exc)[:300],
        ) from exc
    from pycaret_server.api.decision import apply_rule_frame

    # The deployment's action rule, as on the online endpoint (``decision``, ``rank``).
    rule_cols = apply_rule_frame(d, preds)
    out = df.copy()
    renamed: dict[str, str] = {}
    for col in preds.columns:
        name = col
        while name in out.columns:
            name = f"{name}_predicted"
        out[name] = preds[col].to_numpy()
        renamed[str(col)] = str(name)
    if rule_cols:
        rule_cols = {k: renamed.get(v, v) for k, v in rule_cols.items()}
        # Adverse-action reasons (when on): reason_1_code, reason_1_text, ..., reason_codes.
        from pycaret_server.errors import ApiError
        from pycaret_server.reasoncodes import service as reason_service

        try:
            made = reason_service.frame_columns(db, d, model_input, out, rule_cols["decision"])
        except ApiError as exc:
            err = RunError(f"reason codes failed: {exc.detail}", code="reasoncodes_failed")
            err.code, err.params = exc.code, dict(exc.params)
            raise err from exc
        if made is not None:
            reason_service.add_columns(out, made[0])
    return out, warnings, {"model_input": model_input, "rule_cols": rule_cols}


def score_and_shape(
    db: Session,
    *,
    deployment: Deployment,
    ds: DataSource,
    user_id: str | None,
    out_spec: dict[str, Any],
    preview: bool = False,
    sample: bool = True,
    want_monitor: bool = False,
    audit_source: str = "scheduled",
    audit: bool | None = None,
    extra_identity: tuple[str, ...] = (),
    keep_suppressed_column: str | None = None,
) -> Shaped:
    """Read the source, score it with the deployment and apply the output spec.

    ``preview`` changes nothing (no audit row, no inference count) and reads the source as it is;
    ``sample=False`` keeps every row (the CRM push preview counts the whole list) and
    ``want_monitor`` still returns the data ``record_run`` needs. ``audit_source`` names the output in
    the opt-out audit (``audit`` overrides whether a row is written); ``extra_identity`` are columns that hold an email by declaration.
    """
    if deployment.status != "active":
        raise RunError(
            f"the deployment is {deployment.status!r}, not active", code="pred_deployment_inactive"
        )
    if ds.workspace_id != deployment.workspace_id:
        raise RunError("the data source is not in this workspace", code="pred_data_source_missing")
    check_actor(db, deployment.workspace_id, user_id, ds)
    df = read_source(db, ds) if preview else read_fresh_source(db, ds, user_id)
    sampled = False
    if preview and sample and len(df) > PREVIEW_SAMPLE_ROWS:
        df, sampled = df.head(PREVIEW_SAMPLE_ROWS), True
    cap = limits.rows_limit(db, deployment.workspace_id)
    if len(df) > cap:
        raise RunError(
            f"the data source has {len(df):,} rows, more than the {cap:,} a run may score",
            code="pred_too_many_rows",
            rows=len(df),
            max=cap,
        )
    if not preview:
        from pycaret_server.dataval import service as dataval
        from pycaret_server.errors import ApiError

        try:
            dataval.enforce(db, ds, stage="batch_score", df=df)
        except ApiError as exc:
            p = exc.params
            raise RunError(
                str(exc.detail),
                code="data_validation_blocked",
                name=p.get("name"),
                suite=p.get("suite"),
                failed=p.get("failed"),
                stage=p.get("stage"),
                run_id=p.get("run_id"),
            ) from exc
    scored, warnings, extra = _predict(db, deployment, df)
    if not preview:
        deployment.inference_count += int(len(df))
        deployment.last_inference_at = datetime.now(UTC)
    # Opted-out people (GDPR Art. 21) leave the table before any filter, top-N or control
    # group, and the run's monitoring; a marker column says which rows stayed.
    pos = "__mymlflow_row__"
    marked = scored.assign(**{pos: range(len(scored))})
    id_check: list[str] | None = None
    if extra_identity:
        id_check = suppression.resolve_columns(
            marked.columns, suppression.configured_columns(db, deployment.workspace_id)
        )
        id_check += [c for c in extra_identity if c in marked.columns and c not in id_check]
    try:
        kept, suppressed = suppression.filter_frame(
            db,
            deployment.workspace_id,
            marked,
            source=audit_source,
            columns=id_check,
            audit=(not preview) if audit is None else audit,
        )
    except suppression.NoIdentityColumn as exc:
        raise RunError(
            str(exc),
            code="opt_out_no_identity_column",
            source=audit_source,
            columns=", ".join(c for c in exc.available if c != pos),
        ) from exc
    model_input = extra["model_input"]
    suppressed_ids: list[Any] | None = None
    if suppressed:
        keep_pos = kept.pop(pos).to_numpy()
        if keep_suppressed_column and keep_suppressed_column in marked.columns:
            gone = ~marked[pos].isin(keep_pos)
            suppressed_ids = marked.loc[gone, keep_suppressed_column].tolist()
        scored = kept
        model_input = model_input.iloc[keep_pos].reset_index(drop=True)
    rule_cols = extra["rule_cols"]
    listed, matched = output.select_rows(scored, out_spec)
    in_list = pd.Series(scored.index.isin(listed.index), index=scored.index)
    from pycaret_server import action_monitor

    id_cols = list(out_spec.get("id_columns") or [])
    ids = action_monitor.id_series(scored, id_cols)
    control = None
    keep: list[str] = []
    if out_spec.get("control_pct"):
        eligible = in_list & (scored[rule_cols["decision"]] == "yes" if rule_cols else True)
        control = action_monitor.control_mask(
            action_monitor.control_scope(db, deployment),
            ids,
            eligible,
            int(out_spec["control_pct"]),
            str(time.time_ns()),
        )
        name = "control" if "control" not in scored.columns else "control_group"
        listed = listed.assign(**{name: control.loc[listed.index].astype(int)})
        keep.append(name)
    table = output.finish(listed, out_spec, keep)
    monitor = None
    if not preview or want_monitor:
        filtered = bool(out_spec.get("filters") or out_spec.get("top_n"))
        monitor = {
            "model_input": model_input,
            "scored": scored,
            "rule_cols": rule_cols,
            "id_cols": id_cols if ids is not None else [],
            "listed": in_list if filtered else None,
            "control": control,
        }
    return Shaped(
        table=table,
        columns_all=[str(c) for c in scored.columns],
        rows_in=int(len(scored)),
        rows_matched=matched,
        sampled=sampled,
        warnings=warnings,
        suppressed=suppressed,
        suppressed_ids=suppressed_ids,
        monitor=monitor,
    )


def _keys(df: pd.DataFrame, id_cols: list[str]) -> set[tuple[str, ...]] | None:
    if not id_cols or any(c not in df.columns for c in id_cols):
        return None
    return set(map(tuple, df[id_cols].astype(str).to_numpy().tolist()))


def _compare_previous(
    db: Session, sched: PredictionSchedule, run: PredictionRun, table: pd.DataFrame, matched: int
) -> dict[str, Any]:
    prev = db.scalar(
        select(PredictionRun)
        .where(
            PredictionRun.schedule_id == sched.id,
            PredictionRun.status == "succeeded",
            PredictionRun.id != run.id,
        )
        .order_by(PredictionRun.created_at.desc())
        .limit(1)
    )
    info: dict[str, Any] = {"previous_matched": None, "change": None, "new_in_list": None}
    if prev is None:
        return info
    if prev.rows_matched is not None:
        info["previous_matched"] = int(prev.rows_matched)
        info["change"] = int(matched) - int(prev.rows_matched)
    id_cols = list((sched.output or {}).get("id_columns") or [])
    if id_cols and prev.output_uri:
        try:
            import io

            from pycaret_server.storage import get_object_store

            blob = get_object_store().get_bytes(prev.output_uri)
            old = pd.read_csv(io.BytesIO(blob), dtype=str, usecols=lambda c: c in id_cols)
            now_keys, old_keys = _keys(table, id_cols), None
            # The stored file was written formula-safe: undo the leading quote.
            old = old.apply(lambda s: s.map(lambda v: v[1:] if isinstance(v, str) and v.startswith("'") else v))
            old_keys = _keys(old, id_cols)
            if now_keys is not None and old_keys is not None:
                info["new_in_list"] = len(now_keys - old_keys)
        except Exception:  # noqa: BLE001 - the comparison is a nicety
            _log.info("could not compare with the previous result", exc_info=True)
    return info


def _fail(run: PredictionRun, exc: BaseException) -> None:
    run.status = "failed"
    if not isinstance(exc, RunError):
        exc = RunError(
            f"{type(exc).__name__}: {exc}"[:2000],
            code="pred_run_failed",
            error_type=type(exc).__name__,
        )
    run.error, run.error_code, run.error_params = str(exc), exc.code, dict(exc.params)


def _monitor_run(
    session: Session, sched: PredictionSchedule, run: PredictionRun, monitor: dict[str, Any]
) -> None:
    """Run log, drift check and scored ids of a finished run (never fails the run)."""
    from pycaret_server import action_monitor

    d = session.get(Deployment, sched.deployment_id)
    if d is None:
        return
    info = action_monitor.record_run(
        session,
        d,
        source="schedule",
        source_id=run.id,
        model_input=monitor["model_input"],
        scored=monitor["scored"],
        rule_cols=monitor["rule_cols"],
        id_cols=monitor["id_cols"],
        listed=monitor["listed"],
        control=monitor["control"],
        user_id=sched.created_by,
    )
    from pycaret_server.pred_sink import hooks as sink_hooks

    sunk = sink_hooks.after_scored(session, d, source="schedule", source_id=run.id, monitor=monitor)
    if sunk is not None:
        info = {**info, "prediction_sink": {k: sunk[k] for k in ("added", "skipped", "capped")}}
    try:
        run.details = {**(run.details or {}), "monitoring": info}
        session.commit()
    except Exception:  # noqa: BLE001
        _log.warning("could not store the monitoring summary of run %s", run.id, exc_info=True)
        session.rollback()


def execute_run(run_id: str) -> tuple[str, str | None]:
    """Run one prediction end to end. Never raises; returns ``(status, error)``."""
    from pycaret_server.pred_schedules import delivery
    from pycaret_server.storage import get_object_store

    session = get_session()
    t0 = time.perf_counter()
    try:
        run = session.get(PredictionRun, run_id)
        if run is None:
            return "failed", "run not found"
        sched = session.get(PredictionSchedule, run.schedule_id)
        run.status = "running"
        run.started_at = datetime.now(UTC)
        session.commit()
        csv_bytes: bytes | None = None
        shaped: Shaped | None = None
        try:
            if sched is None:
                raise RunError("the schedule no longer exists", code="pred_schedule_gone")
            d = session.get(Deployment, sched.deployment_id)
            if d is None or d.workspace_id != sched.workspace_id:
                raise RunError("the deployment no longer exists", code="pred_deployment_inactive")
            ds = session.get(DataSource, sched.data_source_id) if sched.data_source_id else None
            if ds is None:
                raise RunError("the data source was deleted", code="pred_data_source_missing")
            shaped = score_and_shape(
                session, deployment=d, ds=ds, user_id=sched.created_by, out_spec=sched.output or {}
            )
            csv_bytes = output.safe_csv(shaped.table)
            cap = get_settings().pred_output_max_bytes
            if len(csv_bytes) > cap:
                raise RunError(
                    "the result file is too large; filter it or keep fewer columns",
                    code="pred_output_too_large",
                    max_mb=cap // (1024 * 1024),
                )
            uri = get_object_store().put_bytes(
                f"prediction-schedules/{sched.id}/{run.id}.csv", csv_bytes
            )
            cmp = _compare_previous(session, sched, run, shaped.table, shaped.rows_matched)
            run.output_uri = uri
            run.output_bytes = len(csv_bytes)
            run.output_expires_at = datetime.now(UTC) + timedelta(
                days=get_settings().pred_result_retention_days
            )
            run.rows_in, run.rows_matched, run.rows_out = (
                shaped.rows_in,
                shaped.rows_matched,
                int(len(shaped.table)),
            )
            run.details = {
                "summary": {
                    "rows_in": shaped.rows_in,
                    "rows_matched": shaped.rows_matched,
                    "rows_out": int(len(shaped.table)),
                    "filtered": bool((sched.output or {}).get("filters")),
                    **cmp,
                },
                "warnings": shaped.warnings,
            }
            run.status = "succeeded"
            if id_cols := list((sched.output or {}).get("id_columns") or []):
                if shaped.monitor is not None and not shaped.monitor["id_cols"]:
                    run.details["warnings"] = [
                        *shaped.warnings,
                        f"the id columns {', '.join(id_cols)} are not all in the data; "
                        "outcomes cannot be matched to this run",
                    ]
        except Exception as exc:  # noqa: BLE001
            if not isinstance(exc, RunError):
                _log.exception("prediction run %s failed", run_id)
            _fail(run, exc)
        run.finished_at = datetime.now(UTC)
        run.duration_ms = int((time.perf_counter() - t0) * 1000)
        if sched is not None:
            sched.last_run_at = run.finished_at
            sched.last_status = run.status
            # Delivery and the bookkeeping that depends on it (failure mail sent,
            # schedule paused) commit together with the final status, so nobody
            # who sees "failed" can start the next run before they are recorded.
            delivery.after_run(session, sched, run, csv_bytes)
        session.commit()
        # Action rules (Slack, Telegram, Zapier, ...) look at the finished result; after the
        # commit, with their own session, and never able to change the run.
        try:
            from pycaret_server.actions import dispatch

            dispatch.dispatch_prediction(run.id, shaped.table if shaped is not None else None)
        except Exception:  # noqa: BLE001
            _log.exception("action rules of run %s failed", run_id)
        if run.status == "succeeded" and shaped is not None and shaped.monitor is not None:
            _monitor_run(session, sched, run, shaped.monitor)
        return run.status, run.error
    finally:
        session.close()
