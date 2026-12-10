"""One way to record a prediction that did not come through the REST predict route.

Async requests, stream messages and direct calls to a serving runtime are logged
exactly like an online call: a ``PredictionLog`` row (samples follow the deployment's
record-keeping choices and the workspace's daily log budget), the deployment counters
and the per-minute metric points. ``source`` tells them apart (``async`` / ``stream`` /
``runtime``), and the monthly prediction count includes them.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.billing.account_limits import claim_log_bytes
from pycaret_server.compliance import records as record_keeping
from pycaret_server.db import Deployment, PredictionLog
from pycaret_server.monitoring.predict_metrics import record_predict_metrics

#: Rows of input / output kept per logged request (same bound as the REST route).
MAX_LOG_ROWS = 50


def input_sample(db: Session, d: Deployment, rows: list) -> list | None:
    kept = record_keeping.stored_inputs(db, d.id, rows[:MAX_LOG_ROWS])
    if kept is None:
        return None
    size = len(json.dumps(kept, default=str))
    return kept if claim_log_bytes(db, d.workspace_id, size) else None


def output_sample(db: Session, d: Deployment, preds: list) -> list | None:
    kept = record_keeping.stored_outputs(db, d.id, preds)
    return None if kept is None else kept[:MAX_LOG_ROWS]


def log_prediction(
    db: Session,
    d: Deployment,
    *,
    request_id: str,
    rows: list,
    preds: list | None,
    latency_ms: float | None,
    error: str | None = None,
    source: str | None,
    user_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> PredictionLog:
    """Add the log row, counters and metric points (the caller commits)."""
    ok = error is None
    log = PredictionLog(
        deployment_id=d.id,
        workspace_id=d.workspace_id,
        request_id=request_id,
        n_rows=len(rows),
        latency_ms=latency_ms if ok else None,
        status="ok" if ok else "error",
        error=None if ok else error[:2000],
        request_sample=input_sample(db, d, rows),
        response_sample=output_sample(db, d, preds) if ok and preds else None,
        meta=meta,
        user_id=user_id,
        source=source,
    )
    db.add(log)
    if ok:
        d.inference_count = (d.inference_count or 0) + len(rows)
        d.last_inference_at = datetime.now(UTC)
    else:
        d.error_count = (d.error_count or 0) + 1
    record_predict_metrics(
        db,
        deployment=d,
        latency_ms=latency_ms if ok else None,
        n_rows=len(rows),
        p50=None,
        p95=None,
        is_error=not ok,
    )
    return log
