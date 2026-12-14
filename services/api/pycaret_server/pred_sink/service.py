"""The prediction sink: keep scored rows, publish them as data sources, retire old ones.

Rows come from three places: a batch file and a prediction schedule (pushed by ``hooks`` with the
full scored frame) and the sampled online prediction log (pulled by :func:`sync_online`, so the
serving path is untouched). Everything is append-only and idempotent (``row_key``).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, Deployment, Lineage, PredictionLog, RegisteredModelVersion
from pycaret_server.errors import ApiError
from pycaret_server.pred_sink import limits
from pycaret_server.pred_sink.models import PredSink, PredSinkRow

_log = logging.getLogger("pycaret.pred_sink")

SOURCES = ("batch", "schedule", "online")
MAX_EXTRA_COLUMNS = 10
FIXED_COLUMNS = [
    "prediction_id",
    "prediction_date",
    "scored_at",
    "source",
    "source_id",
    "business_id",
    "prediction",
    "score",
    "decision",
    "reason_codes",
    "model_version",
    "trace_id",
]
_NAME = re.compile(r"[A-Za-z0-9_ .\-]{1,120}")


def sink_error(code: str, message: str, http: int = status.HTTP_422_UNPROCESSABLE_CONTENT, **params: Any) -> ApiError:
    return ApiError(http, code, message, **params)


def safe_slug(slug: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", slug.lower()).strip("_")[:100] or "deployment"


def table_name(d: Deployment) -> str:
    return f"predictions_{safe_slug(d.endpoint_slug)}"


def get_sink(db: Session, deployment_id: str) -> PredSink | None:
    return db.scalar(select(PredSink).where(PredSink.deployment_id == deployment_id))


def clean_columns(raw: Any, field: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_EXTRA_COLUMNS:
        raise sink_error("pred_sink_invalid", f"{field}: give up to {MAX_EXTRA_COLUMNS} column names", field=field)
    out: list[str] = []
    for c in raw:
        if not isinstance(c, str) or not _NAME.fullmatch(c.strip()):
            raise sink_error("pred_sink_invalid", f"{field}: a column name is not valid", field=field)
        if c.strip() not in out:
            out.append(c.strip())
    return out


def configure(
    db: Session,
    d: Deployment,
    user_id: str | None,
    *,
    enabled: bool | None,
    sources: Any,
    id_column: Any,
    extra_columns: Any,
    retention_days: Any,
) -> PredSink:
    """Create or update the sink of a deployment (validated, capped)."""
    sink = get_sink(db, d.id)
    if sink is None:
        limits.check_sink_quota(db, d.workspace_id)
        sink = PredSink(
            workspace_id=d.workspace_id,
            deployment_id=d.id,
            table_name=table_name(d),
            sources=["batch", "schedule"],
            extra_columns=[],
            created_by=user_id,
            enabled=True,
        )
        db.add(sink)
    if sources is not None:
        if not isinstance(sources, list) or not sources or any(s not in SOURCES for s in sources):
            raise sink_error("pred_sink_invalid", "sources must be a list of batch, schedule and online", field="sources")
        sink.sources = [s for s in SOURCES if s in sources]
        if "online" in sink.sources and sink.online_cursor_at is None:
            sink.online_cursor_at = datetime.now(UTC)
    if id_column is not None:
        col = id_column.strip() if isinstance(id_column, str) else None
        if col and not _NAME.fullmatch(col):
            raise sink_error("pred_sink_invalid", "id_column is not a valid column name", field="id_column")
        sink.id_column = col or None
    if extra_columns is not None:
        sink.extra_columns = clean_columns(extra_columns, "extra_columns")
    if retention_days is not None:
        if isinstance(retention_days, bool) or not isinstance(retention_days, int) or not 1 <= retention_days <= 3650:
            raise sink_error("pred_sink_invalid", "retention_days must be a whole number from 1 to 3650", field="retention_days")
        sink.retention_days = retention_days
    if enabled is not None:
        sink.enabled = bool(enabled)
    db.commit()
    db.refresh(sink)
    ensure_sources(db, sink, d, user_id)
    return sink


# ------------------------------------------------------------------ data sources


def _unique_name(db: Session, workspace_id: str, base: str) -> str:
    name, i = base, 2
    while db.scalar(select(DataSource.id).where(DataSource.workspace_id == workspace_id, DataSource.name == name)):
        name = f"{base}_{i}"
        i += 1
    return name


def _managed(ds: DataSource | None) -> bool:
    return ds is not None and (ds.config or {}).get("managed_by") == "pred_sink"


def ensure_sources(db: Session, sink: PredSink, d: Deployment, user_id: str | None) -> None:
    """Create the two managed data sources once (an empty CSV with the right columns) and the lineage edge."""
    from pycaret_server.datasources.uploads import upload_key
    from pycaret_server.storage import get_object_store

    changed = False
    for attr, base, kind in (
        ("data_source_id", sink.table_name, "predictions"),
        ("health_data_source_id", f"model_health_{safe_slug(d.endpoint_slug)}", "health"),
    ):
        ds = db.get(DataSource, getattr(sink, attr)) if getattr(sink, attr) else None
        if ds is not None:
            continue
        cols = predictions_columns(sink) if kind == "predictions" else HEALTH_COLUMNS
        blob = (",".join(cols) + "\n").encode()
        uri = get_object_store().put_bytes(upload_key(sink.workspace_id, str(uuid.uuid4()), ".csv"), blob)
        ds = DataSource(
            workspace_id=sink.workspace_id,
            name=_unique_name(db, sink.workspace_id, base),
            kind="csv_upload",
            description=f"Managed by prediction publishing of {d.endpoint_slug}. Rewritten on every sync; do not upload over it.",
            config={
                "path": uri,
                "sha256": hashlib.sha256(blob).hexdigest(),
                "size_bytes": len(blob),
                "rows": 0,
                "columns": cols,
                "managed_by": "pred_sink",
                "pred_sink_id": sink.id,
                "pred_sink_kind": kind,
                "uploaded_at": datetime.now(UTC).isoformat(),
            },
            created_by=user_id or d.created_by,
        )
        db.add(ds)
        db.flush()
        setattr(sink, attr, ds.id)
        changed = True
        link_lineage(db, sink.workspace_id, "deployment", d.id, "data_source", ds.id, "published_to", {"kind": kind})
    if changed:
        db.commit()


def link_lineage(
    db: Session,
    workspace_id: str,
    source_kind: str,
    source_id: str,
    target_kind: str,
    target_id: str,
    relation: str,
    meta: dict | None = None,
) -> None:
    """An edge through ``entities.link`` when the entity graph is present, else a direct ``Lineage`` row."""
    try:
        from pycaret_server.entities import link  # type: ignore[import-not-found]

        link(db, workspace_id=workspace_id, source_kind=source_kind, source_id=source_id,
             target_kind=target_kind, target_id=target_id, relation=relation, metadata=meta)
        return
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - lineage never breaks the action
        _log.warning("entities.link failed; writing the edge directly", exc_info=True)
    exists = db.scalar(
        select(Lineage.id).where(
            Lineage.source_kind == source_kind,
            Lineage.source_id == source_id,
            Lineage.target_kind == target_kind,
            Lineage.target_id == target_id,
            Lineage.relation == relation,
        )
    )
    if exists is None:
        db.add(
            Lineage(
                workspace_id=workspace_id,
                source_kind=source_kind,
                source_id=source_id,
                target_kind=target_kind,
                target_id=target_id,
                relation=relation,
                metadata_json=meta,
            )
        )
        db.flush()


# ------------------------------------------------------------------ ingest


def predictions_columns(sink: PredSink) -> list[str]:
    return [*FIXED_COLUMNS, *(f"attr_{_col(c)}" for c in (sink.extra_columns or []))]


def _col(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", name.strip()).strip("_").lower()
    return s or "col"


def _model_version(db: Session, d: Deployment) -> tuple[str | None, str | None]:
    if not d.registered_model_version_id:
        return None, None
    v = db.get(RegisteredModelVersion, d.registered_model_version_id)
    return (f"v{v.version}" if v is not None else None), d.registered_model_version_id


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _text(v: Any, n: int) -> str | None:
    if v is None or (isinstance(v, float) and v != v):
        return None
    return str(v)[:n]


def _score(rec: dict[str, Any], positive: str | None) -> float | None:
    if positive is not None and f"probability_{positive}" in rec:
        return _num(rec[f"probability_{positive}"])
    probs = [_num(v) for k, v in rec.items() if str(k).startswith("probability_")]
    probs = [p for p in probs if p is not None]
    if probs:
        return max(probs)
    return _num(rec.get("prediction"))


def _reason_text(rec: dict[str, Any]) -> str | None:
    if rec.get("reason_codes"):
        return _text(rec["reason_codes"], 500)
    codes = [str(v) for k, v in rec.items() if re.fullmatch(r"reason_\d+_code", str(k)) and v]
    return ";".join(codes)[:500] if codes else None


def _row_key(source: str, source_id: str | None, i: int) -> str:
    return hashlib.sha1(f"{source}|{source_id}|{i}".encode()).hexdigest()  # noqa: S324 - an id, not a secret


def add_rows(
    db: Session,
    sink: PredSink,
    d: Deployment,
    records: list[dict[str, Any]],
    *,
    source: str,
    source_id: str | None,
    when: datetime | None = None,
    trace_id: str | None = None,
    model_version_id: str | None = None,
) -> dict[str, int]:
    """Append scored ``records`` (one dict per row: input columns + output columns). Idempotent.

    Returns ``{"added", "skipped", "capped"}``: ``capped`` rows were not kept because the day's cap is used.
    """
    if not records:
        return {"added": 0, "skipped": 0, "capped": 0}
    s = get_settings()
    records = records[: s.pred_sink_push_rows_max]
    left = limits.rows_left_today(db, sink.workspace_id)
    capped = 0
    if left is not None and len(records) > left:
        capped = len(records) - left
        records = records[:left]
    if not records:
        return {"added": 0, "skipped": 0, "capped": capped}
    version, version_id = _model_version(db, d)
    version_id = model_version_id or version_id
    positive = (d.decision_rule or {}).get("positive_class")
    positive = None if positive is None else str(positive)
    when = when or datetime.now(UTC)
    sink.flush_no = int(sink.flush_no or 0) + 1
    keys = [_row_key(source, source_id, i) for i in range(len(records))]
    have: set[str] = set()
    for start in range(0, len(keys), 500):
        chunk = keys[start : start + 500]
        have.update(db.scalars(select(PredSinkRow.row_key).where(PredSinkRow.sink_id == sink.id, PredSinkRow.row_key.in_(chunk))).all())
    rows: list[dict[str, Any]] = []
    for i, rec in enumerate(records):
        if keys[i] in have:
            continue
        bid = rec.get(sink.id_column) if sink.id_column else rec.get("business_id")
        rows.append(
            {
                "id": str(uuid.uuid4()),
                "sink_id": sink.id,
                "workspace_id": sink.workspace_id,
                "row_key": keys[i],
                "flush_no": sink.flush_no,
                "seq": i,
                "day": when.date(),
                "scored_at": when,
                "source": source,
                "source_id": _text(source_id, 64),
                "business_id": _text(bid, 200),
                "prediction": _text(rec.get("prediction"), 200),
                "score": _score(rec, positive),
                "decision": _text(rec.get("decision"), 64),
                "reason_codes": _reason_text(rec),
                "model_version": version,
                "model_version_id": version_id,
                "trace_id": _text(trace_id or source_id, 64),
                "attrs": {
                    _col(c): _jsonable(rec.get(c)) for c in (sink.extra_columns or []) if rec.get(c) is not None
                }
                or None,
            }
        )
    for start in range(0, len(rows), 1000):
        db.execute(PredSinkRow.__table__.insert(), rows[start : start + 1000])
    sink.rows_total = int(sink.rows_total or 0) + len(rows)
    sink.last_sync_at = datetime.now(UTC)
    sink.last_error_code = None
    sink.last_error_params = None
    db.commit()
    return {"added": len(rows), "skipped": len(records) - len(rows), "capped": capped}


def _jsonable(v: Any) -> Any:
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
    except Exception:  # noqa: BLE001
        pass
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def frame_records(model_input: Any, scored: Any, reasons: Any | None) -> list[dict[str, Any]]:
    """One dict per row from the monitoring frames of a batch or schedule run."""
    import pandas as pd

    mi = model_input.reset_index(drop=True)
    sc = scored.reset_index(drop=True)
    if len(mi) == len(sc):
        out = mi.copy()
        for c in sc.columns:
            out[c] = sc[c].to_numpy()
    else:
        out = sc.copy()
    if reasons is not None and len(reasons) == len(out):
        rs = reasons.reset_index(drop=True)
        out = pd.concat([out, rs.loc[:, [c for c in rs.columns if c not in out.columns]]], axis=1)
    return [
        {k: (None if pd.isna(v) else v) if not isinstance(v, (list, dict)) else v for k, v in row.items()}
        for row in out.to_dict(orient="records")
    ]


def sync_online(db: Session, sink: PredSink, *, max_logs: int = 2000) -> dict[str, int]:
    """Fold new sampled online prediction logs into the sink (the logs keep their own sample cap)."""
    d = db.get(Deployment, sink.deployment_id)
    if d is None or "online" not in (sink.sources or []):
        return {"added": 0, "skipped": 0, "capped": 0}
    since = sink.online_cursor_at or datetime.now(UTC)
    logs = db.scalars(
        select(PredictionLog)
        .where(
            PredictionLog.deployment_id == d.id,
            PredictionLog.source.is_(None),
            PredictionLog.status == "ok",
            PredictionLog.created_at > since,
        )
        .order_by(PredictionLog.created_at)
        .limit(max_logs)
    ).all()
    total = {"added": 0, "skipped": 0, "capped": 0}
    last = None
    for lg in logs:
        req = lg.request_sample or []
        res = lg.response_sample or []
        recs: list[dict[str, Any]] = []
        for i, outp in enumerate(res):
            rec = dict(req[i]) if i < len(req) and isinstance(req[i], dict) else {}
            if isinstance(outp, dict):
                rec.update(outp)
            else:
                rec["prediction"] = outp
            recs.append(rec)
        got = add_rows(
            db, sink, d, recs, source="online", source_id=lg.id,
            when=lg.created_at if lg.created_at.tzinfo else lg.created_at.replace(tzinfo=UTC),
            trace_id=lg.trace_id, model_version_id=lg.model_version_id,
        )
        for k in total:
            total[k] += got[k]
        last = lg.created_at
    if last is not None:
        sink.online_cursor_at = last if last.tzinfo else last.replace(tzinfo=UTC)
        db.commit()
    return total


# ------------------------------------------------------------------ retention + materialise


def prune(db: Session, sink: PredSink, now: datetime | None = None) -> int:
    days = limits.retention_days(db, sink.workspace_id, sink.retention_days)
    cutoff = (now or datetime.now(UTC)).date() - timedelta(days=days)
    res = db.execute(delete(PredSinkRow).where(PredSinkRow.sink_id == sink.id, PredSinkRow.day < cutoff))
    db.commit()
    return int(res.rowcount or 0)


def rows_frame(db: Session, sink: PredSink, *, limit: int | None = None) -> Any:
    """The newest rows as a DataFrame with the published columns (oldest first)."""
    import pandas as pd

    cap = limit or get_settings().pred_sink_snapshot_rows
    rows = db.scalars(
        select(PredSinkRow).where(PredSinkRow.sink_id == sink.id).order_by(PredSinkRow.scored_at.desc(), PredSinkRow.seq.desc()).limit(cap)
    ).all()
    rows.reverse()
    cols = predictions_columns(sink)
    extra = [(c, f"attr_{_col(c)}") for c in (sink.extra_columns or [])]
    data = []
    for r in rows:
        rec = {
            "prediction_id": r.row_key,
            "prediction_date": r.day.isoformat(),
            "scored_at": r.scored_at.isoformat() if r.scored_at else None,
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
            rec[name] = (r.attrs or {}).get(_col(orig))
        data.append(rec)
    return pd.DataFrame(data, columns=cols)


def _replace_csv(db: Session, ds: DataSource, frame: Any) -> None:
    from pycaret_server.datasources.uploads import delete_upload, upload_key
    from pycaret_server.storage import get_object_store

    buf = io.StringIO()
    frame.to_csv(buf, index=False)
    blob = buf.getvalue().encode()
    old = dict(ds.config or {})
    uri = get_object_store().put_bytes(upload_key(ds.workspace_id, str(uuid.uuid4()), ".csv"), blob)
    cfg = {
        **old,
        "path": uri,
        "sha256": hashlib.sha256(blob).hexdigest(),
        "size_bytes": len(blob),
        "rows": int(len(frame)),
        "columns": [str(c) for c in frame.columns],
        "refreshed_at": datetime.now(UTC).isoformat(),
    }
    ds.config = cfg
    db.commit()
    try:
        delete_upload(old, workspace_id=ds.workspace_id, db=db)
    except Exception:  # noqa: BLE001 - an orphan file is harmless
        _log.info("could not delete the previous snapshot of %s", ds.id, exc_info=True)
    try:
        from pycaret_server.api.data_sources import invalidate_profile_cache

        invalidate_profile_cache(ds.id)
    except Exception:  # noqa: BLE001
        pass


def materialize(db: Session, sink: PredSink) -> dict[str, int]:
    """Rewrite the two managed data sources from the stored rows (bounded; never raises to callers' jobs)."""
    from pycaret_server.pred_sink import health

    d = db.get(Deployment, sink.deployment_id)
    if d is None:
        return {"predictions": 0, "health": 0}
    ensure_sources(db, sink, d, None)
    out = {"predictions": 0, "health": 0}
    ds = db.get(DataSource, sink.data_source_id) if sink.data_source_id else None
    if ds is not None:
        frame = rows_frame(db, sink)
        _replace_csv(db, ds, frame)
        out["predictions"] = int(len(frame))
    hs = db.get(DataSource, sink.health_data_source_id) if sink.health_data_source_id else None
    if hs is not None:
        hf = health.health_frame(db, d)
        _replace_csv(db, hs, hf)
        out["health"] = int(len(hf))
    sink.last_materialized_at = datetime.now(UTC)
    db.commit()
    return out


def sync(db: Session, sink: PredSink) -> dict[str, Any]:
    """Pull online rows, prune, republish both data sources and push to destinations."""
    from pycaret_server.pred_sink import writeback

    got = sync_online(db, sink)
    pruned = prune(db, sink)
    mat = materialize(db, sink)
    pushed = writeback.push_all(db, sink)
    return {**got, "pruned": pruned, "published": mat, "pushed": pushed}


def count_rows(db: Session, sink: PredSink) -> int:
    return int(db.scalar(select(func.count()).select_from(PredSinkRow).where(PredSinkRow.sink_id == sink.id)) or 0)


def today() -> date:
    return datetime.now(UTC).date()


def dump_status(db: Session, sink: PredSink) -> dict[str, Any]:
    return {
        "id": sink.id,
        "deployment_id": sink.deployment_id,
        "enabled": sink.enabled,
        "sources": sink.sources,
        "id_column": sink.id_column,
        "extra_columns": sink.extra_columns,
        "retention_days": sink.retention_days,
        "effective_retention_days": limits.retention_days(db, sink.workspace_id, sink.retention_days),
        "table_name": sink.table_name,
        "data_source_id": sink.data_source_id,
        "health_data_source_id": sink.health_data_source_id,
        "rows_total": count_rows(db, sink),
        "last_sync_at": sink.last_sync_at.isoformat() if sink.last_sync_at else None,
        "last_materialized_at": sink.last_materialized_at.isoformat() if sink.last_materialized_at else None,
        "last_error_code": sink.last_error_code,
        "rows_today": limits.rows_today(db, sink.workspace_id),
        "rows_left_today": limits.rows_left_today(db, sink.workspace_id),
        "columns": predictions_columns(sink),
    }


# Health columns live here so ``ensure_sources`` can create an empty health file before ``health`` imports ``service``.
HEALTH_COLUMNS = [
    "date",
    "day",
    "requests",
    "rows_scored",
    "errors",
    "error_rate",
    "latency_p50_ms",
    "latency_p95_ms",
    "drift_score",
    "drift_status",
    "cost",
    "currency",
    "outcomes",
    "outcome_positive_rate",
]
