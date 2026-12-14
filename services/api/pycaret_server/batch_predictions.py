"""File-based batch predictions: execution side.

The HTTP surface lives in ``api/batch_predictions.py``; this module owns
reading the uploaded file, validating its columns against the deployed
model's input schema, predicting, and writing the result file to the
object store. It runs either on the in-process executor or as a
``kind="batch_predict_file"`` Job on a Redis worker.
"""

from __future__ import annotations

import io
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import PurePosixPath

import pandas as pd
from pycaret.core.errors import PredictSchemaError
from sqlalchemy.orm import Session

from pycaret_server.compliance import suppression
from pycaret_server.config import get_settings
from pycaret_server.datasources.csv_text import canonical_csv, csv_error
from pycaret_server.datasources.normalize import NormalizeError
from pycaret_server.db import (
    BatchPrediction,
    Deployment,
    Job,
    Pipeline,
    RegisteredModelVersion,
    get_session,
)
from pycaret_server.errors import coded_params
from pycaret_server.serving import get_registry

_log = logging.getLogger("pycaret.batch")

JOB_KIND = "batch_predict_file"

# extension -> (format, output media type)
FORMATS: dict[str, tuple[str, str]] = {
    ".csv": ("csv", "text/csv"),
    ".xlsx": ("excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".parquet": ("parquet", "application/vnd.apache.parquet"),
}
_OUTPUT_SUFFIX = {"csv": ".csv", "excel": ".xlsx", "parquet": ".parquet"}


class BatchError(Exception):
    """A user-facing failure; ``details`` is stored on the row as JSON."""

    def __init__(
        self,
        message: str,
        details: dict | None = None,
        *,
        code: str | None = None,
        **params: object,
    ) -> None:
        super().__init__(message)
        self.details = details
        if code is not None:
            self.details = {"code": code, "params": params}


# The input key the upload route writes (``api/batch_predictions.py``).
INPUT_KEY_PREFIX = "batch-predictions"
_INPUT_UNREADABLE = "the uploaded file could not be read; upload it again"


def is_batch_input_uri(uri: str | None, batch_id: str) -> bool:
    """Is ``uri`` the input object the upload route wrote for ``batch_id``?

    That is ``batch-predictions/<batch_id>/input.<ext>``, as an ``s3://`` key
    or a file under ``artifact_dir``. A row is stored in the DB, so its
    ``input_uri`` is never followed anywhere else (an upload, another
    batch's input, a server file).
    """
    import re
    from urllib.parse import urlparse

    if not uri or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", str(batch_id)):
        return False
    name = re.compile(r"input\.[A-Za-z0-9]{1,16}")
    if uri.startswith("s3://"):
        parts = urlparse(uri).path.lstrip("/").split("/")
        return (
            len(parts) == 3
            and parts[0] == INPUT_KEY_PREFIX
            and parts[1] == batch_id
            and bool(name.fullmatch(parts[2]))
        )
    if "://" in uri and not uri.startswith("file://"):
        return False
    from pycaret_server.datasources.uploads import _artifact_root, _as_path

    p, root = _as_path(uri), _artifact_root()
    if p is None or root is None:
        return False
    return p.parent == root / INPUT_KEY_PREFIX / batch_id and bool(name.fullmatch(p.name))


def detect_format(filename: str | None) -> tuple[str, str] | None:
    """Return ``(format, media_type)`` for a filename, or ``None`` if unsupported."""
    suffix = PurePosixPath((filename or "").lower()).suffix
    return FORMATS.get(suffix)


def media_type_for(fmt: str) -> str:
    return {v[0]: v[1] for v in FORMATS.values()}[fmt]


def output_suffix(fmt: str) -> str:
    return _OUTPUT_SUFFIX[fmt]


def read_frame(blob: bytes, fmt: str) -> pd.DataFrame:
    """Parse a batch input file within the configured size bounds.

    Compressed formats are checked against ``upload_max_decompressed_bytes``
    before decoding (zip directory for Excel, footer for Parquet); rows and
    columns are capped by ``batch_max_rows`` / ``batch_max_columns`` so a
    small upload cannot exhaust the worker's memory.
    """
    from pycaret_server.datasources.normalize import inspect_excel_bytes
    from pycaret_server.datasources.tabular_limits import (
        DecompressedTooLarge,
        check_decompressed,
        check_table_shape,
        csv_header_columns,
        parquet_info,
        zip_uncompressed_size,
    )

    settings = get_settings()
    max_rows, max_cols = settings.batch_max_rows, settings.batch_max_columns
    try:
        if fmt == "csv":
            blob = canonical_csv(blob)
            _check_shape(None, csv_header_columns(blob), max_rows, max_cols)
            n_cols = len(pd.read_csv(io.BytesIO(blob), nrows=0).columns)
            _check_shape(None, n_cols, max_rows, max_cols)
            df = pd.read_csv(io.BytesIO(blob), nrows=max_rows + 1)
        elif fmt == "excel":
            check_decompressed(zip_uncompressed_size(blob), settings.upload_max_decompressed_bytes)
            for sheet in inspect_excel_bytes(blob)[:1]:  # pandas reads the first sheet
                _check_shape(sheet.rows, sheet.columns, max_rows, max_cols)
                check_table_shape(sheet.rows, sheet.columns, objects=True)
            df = pd.read_excel(io.BytesIO(blob), nrows=max_rows + 1)
        else:
            info = parquet_info(blob)
            check_decompressed(info.uncompressed_bytes, settings.upload_max_decompressed_bytes)
            _check_shape(info.rows, len(info.columns), max_rows, max_cols)
            df = pd.read_parquet(io.BytesIO(blob))
    except BatchError:
        raise
    except DecompressedTooLarge as exc:
        raise BatchError(
            f"the uploaded {fmt} file is too large: {exc}", code="batch_file_too_large"
        ) from exc
    except Exception as exc:  # noqa: BLE001
        if fmt == "csv":
            bad = exc if isinstance(exc, NormalizeError) else csv_error(exc)
            raise BatchError(
                f"could not parse the uploaded csv file: {bad.message}",
                {"code": bad.code, "params": bad.params},
            ) from exc
        raise BatchError(
            f"could not parse the uploaded {fmt} file: {exc}",
            code="batch_file_not_readable",
            format=fmt,
        ) from exc
    _check_shape(len(df), df.shape[1], max_rows, max_cols)
    return df


def _check_shape(rows: int | None, cols: int, max_rows: int, max_cols: int) -> None:
    if cols > max_cols:
        raise BatchError(
            f"the uploaded file has {cols:,} columns, more than the {max_cols:,} allowed "
            "(PYCARET_BATCH_MAX_COLUMNS)",
            code="batch_file_has_too_many_columns",
            columns=cols,
            max_columns=max_cols,
        )
    if rows is not None and rows > max_rows:
        raise BatchError(
            f"the uploaded file has more than {max_rows:,} rows "
            "(PYCARET_BATCH_MAX_ROWS); split it into smaller files",
            code="batch_file_has_too_many_rows",
            max_rows=max_rows,
        )


def write_frame(df: pd.DataFrame, fmt: str) -> bytes:
    buf = io.BytesIO()
    if fmt == "csv":
        df.to_csv(buf, index=False)
    elif fmt == "excel":
        df.to_excel(buf, index=False)
    else:
        df.to_parquet(buf, index=False)
    return buf.getvalue()


def validate_columns(
    df: pd.DataFrame, expected: list[str] | None, *, ignore_extra: bool
) -> pd.DataFrame:
    """Check ``df`` against the model's input columns.

    Raises :class:`BatchError` listing missing and (unless ``ignore_extra``)
    unexpected columns. With ``ignore_extra`` the extras are dropped from the
    frame fed to the model but stay in the output file.
    """
    if expected is None:
        return df
    have = [str(c) for c in df.columns]
    missing = [c for c in expected if c not in have]
    extra = [c for c in have if c not in expected]
    if missing or (extra and not ignore_extra):
        parts = []
        if missing:
            parts.append(f"missing required columns: {', '.join(missing)}")
        if extra and not ignore_extra:
            parts.append(
                f"unexpected columns: {', '.join(extra)} "
                "(remove them or pass ignore_extra_columns=true)"
            )
        raise BatchError(
            "input does not match the model's schema - " + "; ".join(parts),
            {"missing_columns": missing, "extra_columns": extra, "expected_columns": expected},
        )
    return df[expected]


def _artifact_uri(db: Session, d: Deployment) -> str:
    if d.pipeline_id:
        pipe = db.get(Pipeline, d.pipeline_id)
        if pipe is not None and pipe.stored_path:
            return pipe.stored_path
    if d.registered_model_version_id:
        v = db.get(RegisteredModelVersion, d.registered_model_version_id)
        if v is not None and v.stored_path and v.deployable:
            return v.stored_path
    raise BatchError("deployment has no resolvable model artifact", code="batch_model_not_found")


def _fallback_columns(db: Session, d: Deployment) -> list[str] | None:
    """Training-dataset feature columns from the deployment's origin run, if any."""
    from pycaret_server.api.runs import _input_schema_for_run
    from pycaret_server.db import Run

    run_id = d.run_id
    if run_id is None and d.pipeline_id:
        pipe = db.get(Pipeline, d.pipeline_id)
        run_id = pipe.origin_run_id if pipe else None
    run = db.get(Run, run_id) if run_id else None
    schema = _input_schema_for_run(run, db) if run else None
    if schema and schema.get("columns"):
        return [c["name"] for c in schema["columns"]]
    return None


def _expected_columns(db: Session, d: Deployment, uri: str) -> tuple[list[str] | None, list[str]]:
    """Return ``(columns, warnings)``; ``columns is None`` means validation is skipped.

    Every reason validation is skipped is surfaced as a warning on the job
    (and logged), never swallowed silently.
    """
    names = get_registry().input_columns(d.endpoint_slug, uri)
    if names is not None:
        return names, []
    reason = "the model does not record its input columns"
    # Fall back to the training dataset's columns recorded on the origin run.
    try:
        cols = _fallback_columns(db, d)
        if cols:
            return cols, []
        reason += " and no training dataset schema is available"
    except Exception as exc:  # noqa: BLE001
        _log.warning("input schema fallback failed for deployment %s", d.id, exc_info=True)
        reason += (
            f" and the training dataset schema could not be read ({type(exc).__name__}: {exc})"
        )
    msg = f"input columns could not be determined: {reason}; column validation was skipped"
    _log.warning("batch prediction on deployment %s: %s", d.id, msg)
    return None, [msg]


def execute_batch(batch_id: str) -> tuple[str, str | None]:
    """Run one batch prediction end to end.

    Never raises: failures land on the row. Returns ``(status, error)`` so the
    queue ``Job`` row can mirror the outcome.
    """
    from pycaret_server.storage import get_object_store

    session = get_session()
    monitor: dict | None = None
    try:
        b = session.get(BatchPrediction, batch_id)
        if b is None:
            return "failed", "batch prediction row not found"
        b.status = "running"
        b.started_at = datetime.now(UTC)
        session.commit()
        try:
            d = session.get(Deployment, b.deployment_id)
            if d is None:
                raise BatchError("deployment no longer exists", code="deployment_not_found")
            from pycaret_server.texts.deployment import text_features_of

            if text_features_of(session, d) is not None:
                raise BatchError(
                    "this deployment classifies raw text; send texts to its predict route",
                    code="text_batch_unsupported",
                )
            # The row is stored, so it is checked before any byte is read: its
            # deployment must be of its own workspace and its input the object
            # the upload route wrote for it. The error never names the location.
            if d.workspace_id != b.workspace_id or not is_batch_input_uri(b.input_uri, b.id):
                _log.warning("refused batch prediction %s: input or deployment mismatch", b.id)
                raise BatchError(_INPUT_UNREADABLE, code="batch_input_unreadable")
            store = get_object_store()
            df = read_frame(store.get_bytes(b.input_uri), b.input_format)
            if df.empty:
                raise BatchError("the uploaded file has no rows", code="batch_file_has_no_rows")
            # Feature store: fill the deployment's declared features from the online store.
            from pycaret_server.featstore.online import enrich_frame

            df, feature_lookup = enrich_frame(session, d, df)
            if feature_lookup:
                b.options = {**(b.options or {}), "feature_lookup": feature_lookup}
            uri = _artifact_uri(session, d)
            expected, warnings = _expected_columns(session, d, uri)
            b.warnings = warnings or None
            # Lenient unless the job explicitly asked for strict (False), like
            # the online endpoint; rows queued before the option existed too.
            ignore_extra = (b.options or {}).get("ignore_extra_columns") is not False
            model_input = validate_columns(df, expected, ignore_extra=ignore_extra)
            if expected is not None:
                ignored = [str(c) for c in df.columns if str(c) not in expected]
                b.options = {**(b.options or {}), "ignored_columns": ignored}
            try:
                preds, _latency = get_registry().predict_frame(d.endpoint_slug, uri, model_input)
            except PredictSchemaError as exc:
                # Same code / params as the online endpoint's 422, so the web
                # app translates both from one catalogue.
                code, params = coded_params(exc)
                raise BatchError(
                    f"prediction failed: {exc}", {"code": code, "params": params}
                ) from exc
            except Exception as exc:  # noqa: BLE001
                _log.warning("batch prediction %s failed", batch_id, exc_info=True)
                raise BatchError(
                    f"prediction failed: {type(exc).__name__}: {exc}",
                    code="prediction_failed_exc",
                    exc=str(exc)[:300],
                ) from exc
            # The deployment's action rule, as on the online endpoint: ``decision``
            # (yes/no) and ``rank`` next to the probabilities.
            from pycaret_server import action_monitor
            from pycaret_server.api.decision import apply_rule_frame

            rule_cols = apply_rule_frame(d, preds)
            reason_frame = None
            opts = b.options or {}
            id_cols = [opts["id_column"]] if opts.get("id_column") else []
            if id_cols and id_cols[0] not in df.columns:
                b.warnings = [
                    *(b.warnings or []),
                    f"the id column {id_cols[0]!r} is not in the file; "
                    "outcomes cannot be matched to this batch",
                ]
                id_cols = []
            ids = action_monitor.id_series(df, id_cols)
            control = None
            if opts.get("control_pct"):
                eligible = (
                    preds[rule_cols["decision"]] == "yes"
                    if rule_cols
                    else pd.Series(True, index=preds.index)
                )
                control = action_monitor.control_mask(
                    action_monitor.control_scope(session, d),
                    ids,
                    eligible,
                    int(opts["control_pct"]),
                    b.id,
                )
                preds["control"] = control.astype(int)
            out = df.copy()
            for col in preds.columns:
                name = col
                while name in out.columns:
                    name = f"{name}_predicted"
                out[name] = preds[col].to_numpy()
            if rule_cols:
                # Adverse-action reasons (when on): reason_1_code, reason_1_text, ..., reason_codes.
                from pycaret_server.errors import ApiError
                from pycaret_server.reasoncodes import service as reason_service

                try:
                    made = reason_service.frame_columns(
                        session, d, model_input, preds, rule_cols["decision"]
                    )
                except ApiError as exc:
                    raise BatchError(
                        f"reason codes failed: {exc.detail}",
                        {"code": exc.code, "params": exc.params},
                    ) from exc
                if made is not None:
                    reason_service.add_columns(out, made[0])
                    reason_frame = made[0]
            # People who objected to marketing profiling leave the output file and the
            # run's monitoring (log, scored ids, drift); a marker column says which rows stayed.
            pos = "__mymlflow_row__"
            try:
                kept, _n_opt_out = suppression.filter_frame(
                    session, b.workspace_id, out.assign(**{pos: range(len(out))}), source="batch"
                )
            except suppression.NoIdentityColumn as exc:
                raise BatchError(
                    str(exc),
                    code="opt_out_no_identity_column",
                    source="batch",
                    columns=", ".join(c for c in exc.available if c != pos),
                ) from exc
            keep_pos = kept.pop(pos).to_numpy()
            out = kept
            scored = preds.copy()
            for c in id_cols:
                scored[c] = df[c].to_numpy()
            mon_input = model_input
            if len(keep_pos) < len(scored):
                scored = scored.iloc[keep_pos]
                mon_input = model_input.iloc[keep_pos]
                control = control.iloc[keep_pos] if control is not None else None
            if reason_frame is not None and len(keep_pos) < len(reason_frame):
                reason_frame = reason_frame.iloc[keep_pos]
            monitor = {
                "reasons": reason_frame,
                "model_input": mon_input,
                "scored": scored,
                "rule_cols": rule_cols,
                "id_cols": id_cols,
                "control": control,
            }
            fmt = b.input_format
            stem = PurePosixPath(b.input_filename or "input").stem or "input"
            b.output_filename = f"{stem}_predictions{output_suffix(fmt)}"
            b.output_uri = store.put_bytes(
                f"batch-predictions/{b.id}/output{output_suffix(fmt)}", write_frame(out, fmt)
            )
            b.n_rows = int(len(df))
            b.status = "succeeded"
            d.inference_count += int(len(df))
            d.last_inference_at = datetime.now(UTC)
        except BatchError as exc:
            b.status = "failed"
            b.error = str(exc)
            b.error_details = exc.details
        except Exception as exc:  # noqa: BLE001
            _log.exception("batch prediction %s failed", batch_id)
            b.status = "failed"
            b.error = f"{type(exc).__name__}: {exc}"
        b.finished_at = datetime.now(UTC)
        session.commit()
        if b.status == "succeeded" and monitor is not None:
            _monitor_batch(session, b, monitor)
        return b.status, b.error
    finally:
        session.close()


def _monitor_batch(session: Session, b: BatchPrediction, monitor: dict) -> None:
    """Run log, drift check and scored ids of a finished batch (never fails the batch)."""
    from pycaret_server import action_monitor

    d = session.get(Deployment, b.deployment_id)
    if d is None:
        return
    info = action_monitor.record_run(
        session,
        d,
        source="batch",
        source_id=b.id,
        model_input=monitor["model_input"],
        scored=monitor["scored"],
        rule_cols=monitor["rule_cols"],
        id_cols=monitor["id_cols"],
        control=monitor["control"],
        user_id=b.created_by,
    )
    from pycaret_server.pred_sink import hooks as sink_hooks

    sunk = sink_hooks.after_scored(session, d, source="batch", source_id=b.id, monitor=monitor)
    if sunk is not None:
        info = {**info, "prediction_sink": {k: sunk[k] for k in ("added", "skipped", "capped")}}
    try:
        b.options = {**(b.options or {}), "monitoring": info}
        session.commit()
    except Exception:  # noqa: BLE001
        _log.warning("could not store the monitoring summary of batch %s", b.id, exc_info=True)
        session.rollback()


# ------------------------------------------------------------------ dispatch

_executor: ThreadPoolExecutor | None = None


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-batch")
    return _executor


def _run_inprocess(batch_id: str, job_id: str | None) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id) if job_id else None
        if job is not None:
            job.status = "running"
            job.started_at = datetime.now(UTC)
            job.attempts += 1
            session.commit()
        try:
            status, error = execute_batch(batch_id)
        except Exception as exc:  # noqa: BLE001 - execute_batch should not raise
            _log.exception("batch prediction %s crashed", batch_id)
            status, error = "failed", f"{type(exc).__name__}: {exc}"
        if job is not None:
            job.status = "succeeded" if status == "succeeded" else "failed"
            job.error = None if status == "succeeded" else error
            job.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def submit(batch_id: str, job_id: str | None) -> Future | None:
    """Hand the batch to the Redis queue, or the in-process executor as fallback."""
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    return _get_executor().submit(_run_inprocess, batch_id, job_id)


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="batch_predict_file"``."""
    batch_id = (job.payload or {}).get("batch_prediction_id")
    if not batch_id:
        raise ValueError("batch_predict_file payload missing batch_prediction_id")
    # The payload is stored (DB, Redis): it may only run the batch that
    # points back at this Job.
    b = session.get(BatchPrediction, batch_id)
    if b is None or b.job_id != job.id:
        _log.warning("job %s: payload names a batch prediction of another job", job.id)
        raise ValueError("job payload does not match its batch prediction")
    status, error = execute_batch(batch_id)
    if status != "succeeded":
        # max_attempts=1, so the worker marks the Job failed (no retry).
        raise RuntimeError(error or "batch prediction failed")
