"""Shared time-series metric helper for anything that records predictions."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, MetricPoint


def record_predict_metrics(
    db: Session,
    *,
    deployment: Deployment,
    latency_ms: float | None,
    n_rows: int,
    p50: float | None,
    p95: float | None,
    is_error: bool,
) -> None:
    """Phase 10: stamp per-request metric points on the time-series.

    Bucket to the minute so multiple predictions in the same 60s slot
    aggregate cleanly. The Monitoring chart polls the
    ``GET /deployments/{id}/metrics`` endpoint and renders this stream.

    Metrics emitted:
      * ``latency_ms`` — per-request latency on the success path.
      * ``p50_latency_ms`` / ``p95_latency_ms`` — sliding-window
        percentiles maintained by the serving registry.
      * ``requests`` — running count of predict calls.
      * ``error_rate`` — 0 or 1 (averaged in the chart UI's bucket).
    """
    now = datetime.now(UTC).replace(microsecond=0, second=0)
    points: list[tuple[str, float]] = []
    if latency_ms is not None:
        points.append(("latency_ms", float(latency_ms)))
    if p50 is not None:
        points.append(("p50_latency_ms", float(p50)))
    if p95 is not None:
        points.append(("p95_latency_ms", float(p95)))
    points.append(("requests", float(n_rows)))
    points.append(("error_rate", 1.0 if is_error else 0.0))

    for metric, value in points:
        db.add(
            MetricPoint(
                workspace_id=deployment.workspace_id,
                deployment_id=deployment.id,
                metric=metric,
                ts_bucket=now,
                value=value,
                count=1,
            )
        )
