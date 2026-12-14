"""Write the sink's rows back to a customer database (``write_frame``), opt-in per connection."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Connection
from pycaret_server.errors import ApiError
from pycaret_server.pred_sink import service
from pycaret_server.pred_sink.models import PredSink, PredSinkDestination, PredSinkRow, PredWriteOptIn

_log = logging.getLogger("pycaret.pred_sink")

#: Connection kinds a destination may use (the drivers that implement ``write_frame``).
KINDS = ("postgres", "redshift", "mysql", "sqlserver", "snowflake", "bigquery")
DEFAULT_KEYS = ["prediction_id"]


def opt_in_for(db: Session, connection_id: str) -> PredWriteOptIn | None:
    return db.scalar(select(PredWriteOptIn).where(PredWriteOptIn.connection_id == connection_id))


def is_opted_in(db: Session, connection_id: str) -> bool:
    row = opt_in_for(db, connection_id)
    return bool(row and row.enabled)


def check_destination(db: Session, workspace_id: str, connection_id: str, target_table: str, mode: str, keys: list[str]) -> Connection:
    from pycaret_server.datasources.write_frame import WriteFrameError, split_table

    c = db.get(Connection, connection_id)
    if c is None or c.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "connection_not_found", "connection not found")
    if c.kind not in KINDS:
        raise service.sink_error("pred_sink_destination_kind", "predictions can be written to Postgres, Redshift, MySQL, SQL Server, Snowflake and BigQuery", kind=c.kind)
    if mode not in ("append", "merge"):
        raise service.sink_error("pred_sink_invalid", "mode must be append or merge", field="mode")
    if mode == "merge" and not keys:
        raise service.sink_error("write_keys_required", "a merge needs the key columns")
    try:
        parts = split_table(target_table)
    except WriteFrameError as exc:
        raise service.sink_error(exc.code, str(exc), **exc.params) from exc
    opt = opt_in_for(db, c.id)
    if opt is None or not opt.enabled:
        raise service.sink_error(
            "pred_sink_write_not_enabled",
            "writing to this connection is not enabled: an administrator must allow it first",
            http=status.HTTP_403_FORBIDDEN,
            connection_id=c.id,
        )
    if opt.allowed_schema and (len(parts) < 2 or parts[-2].lower() != opt.allowed_schema.lower()):
        raise service.sink_error(
            "pred_sink_write_schema_not_allowed",
            f"this connection may only be written in the {opt.allowed_schema} schema",
            http=status.HTTP_403_FORBIDDEN,
            schema=opt.allowed_schema,
        )
    return c


def pending_frame(db: Session, sink: PredSink, dest: PredSinkDestination) -> tuple[Any, int]:
    """Rows not yet pushed, whole flushes up to the push cap (at least one); ``(frame, last_flush)``."""
    import pandas as pd

    cap = get_settings().pred_sink_push_rows_max
    counts = db.execute(
        select(PredSinkRow.flush_no, func.count())
        .where(PredSinkRow.sink_id == sink.id, PredSinkRow.flush_no > dest.pushed_flush)
        .group_by(PredSinkRow.flush_no)
        .order_by(PredSinkRow.flush_no)
    ).all()
    take: list[int] = []
    total = 0
    for flush, n in counts:
        if take and total + n > cap:
            break
        take.append(int(flush))
        total += int(n)
    if not take:
        return pd.DataFrame(columns=service.predictions_columns(sink)), dest.pushed_flush
    rows = db.scalars(
        select(PredSinkRow).where(PredSinkRow.sink_id == sink.id, PredSinkRow.flush_no.in_(take)).order_by(PredSinkRow.flush_no, PredSinkRow.scored_at, PredSinkRow.seq)
    ).all()
    frame = service_rows_to_frame(sink, rows)
    return frame, max(take)


def service_rows_to_frame(sink: PredSink, rows: list[PredSinkRow]) -> Any:
    import pandas as pd

    cols = service.predictions_columns(sink)
    extra = [(c, f"attr_{service._col(c)}") for c in (sink.extra_columns or [])]  # noqa: SLF001
    data = []
    for r in rows:
        rec = {
            "prediction_id": r.row_key,
            "prediction_date": r.day,
            "scored_at": r.scored_at,
            "source": r.source,
            "source_id": r.source_id,
            "business_id": r.business_id,
            "prediction": r.prediction,
            "score": r.score,
            "decision": r.decision,
            "reason_codes": r.reason_codes,
            "model_version": r.model_version,
            "trace_id": r.trace_id,
        }
        for orig, name in extra:
            rec[name] = (r.attrs or {}).get(service._col(orig))  # noqa: SLF001
        data.append(rec)
    df = pd.DataFrame(data, columns=cols)
    df["scored_at"] = pd.to_datetime(df["scored_at"], utc=True).dt.tz_localize(None)
    df["prediction_date"] = pd.to_datetime(df["prediction_date"])
    return df


def push(db: Session, sink: PredSink, dest: PredSinkDestination) -> dict[str, Any]:
    """Write the pending rows of one destination. Records the outcome on the destination; never raises."""
    from pycaret_server.api.connections import decrypt_workspace_secret, safe_driver_error
    from pycaret_server.datasources.write_frame import WriteFrameError, open_write_conn, write_frame

    now = datetime.now(UTC)
    try:
        c = check_destination(db, sink.workspace_id, dest.connection_id, dest.target_table, dest.mode, list(dest.keys or []))
        frame, last_flush = pending_frame(db, sink, dest)
        if len(frame) == 0:
            dest.last_status, dest.last_rows, dest.last_at = "ok", 0, now
            dest.last_error_code = dest.last_error_params = None
            db.commit()
            return {"rows": 0}
        secret = decrypt_workspace_secret(db, c.secret_id, c.workspace_id)
        with open_write_conn(c.kind, dict(c.config or {}), secret) as wc:
            res = write_frame(wc, dest.target_table, frame, dest.mode, list(dest.keys or []) or None, create=dest.create_table)
        dest.pushed_flush = last_flush
        dest.last_status, dest.last_rows, dest.last_at = "ok", int(res.rows), now
        dest.last_error_code = dest.last_error_params = None
        db.commit()
        return {"rows": int(res.rows), "created": res.created}
    except (WriteFrameError, ApiError) as exc:
        code = exc.code
        params = dict(exc.params)
    except Exception as exc:  # noqa: BLE001
        _log.warning("write-back of sink %s failed", sink.id, exc_info=True)
        code, params = "pred_sink_write_failed", {"detail": safe_driver_error(exc, "write the predictions")}
    db.rollback()
    d = db.get(PredSinkDestination, dest.id)
    if d is not None:
        d.last_status, d.last_at, d.last_error_code, d.last_error_params = "error", now, code, params
        db.commit()
    return {"rows": 0, "error": code}


def push_all(db: Session, sink: PredSink) -> list[dict[str, Any]]:
    out = []
    for dest in db.scalars(select(PredSinkDestination).where(PredSinkDestination.sink_id == sink.id, PredSinkDestination.enabled.is_(True))).all():
        out.append({"destination_id": dest.id, **push(db, sink, dest)})
    return out
