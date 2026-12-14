"""Embedding and text drift of one deployment, as a time series for the dashboard.

The numbers are the ones monitoring v2 already computes per window (``monitor2.embed``):
text length PSI, token Jensen-Shannon distance and out-of-vocabulary rate for text columns;
centroid distance and MMD for embedding columns. This module only reads closed windows (it
measures nothing) and attaches the guidance thresholds the UI paints, so image and sentence
embeddings share one view.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, ModelMonitor, MonitorWindow

METRICS = (
    "text_length_psi",
    "text_token_js",
    "text_oov_rate",
    "embedding_centroid_distance",
    "embedding_mmd",
)
#: ``(watch, alarm)``: rules of thumb, not alert thresholds (rules live in monitor settings).
GUIDE = {
    "text_length_psi": (0.1, 0.25),
    "text_token_js": (0.1, 0.3),
    "text_oov_rate": (0.05, 0.2),
    "embedding_centroid_distance": (0.05, 0.15),
    "embedding_mmd": (0.02, 0.1),
}
MAX_WINDOWS = 120


def level(metric: str, value: float | None) -> str:
    if value is None:
        return "no_data"
    watch, alarm = GUIDE[metric]
    return "alarm" if value >= alarm else "watch" if value >= watch else "stable"


def view(db: Session, dep: Deployment, *, days: int = 30) -> dict[str, Any]:
    mon = db.scalar(select(ModelMonitor).where(ModelMonitor.deployment_id == dep.id))
    cfg = (mon.config or {}) if mon is not None else {}
    text_cols = list(cfg.get("text_columns") or [])
    emb_cols = list(cfg.get("embedding_columns") or [])
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    windows = db.scalars(
        select(MonitorWindow)
        .where(
            MonitorWindow.deployment_id == dep.id,
            MonitorWindow.granularity == cfg.get("granularity", "day"),
            MonitorWindow.status == "closed",
            MonitorWindow.window_start >= since,
        )
        .order_by(MonitorWindow.window_start.desc())
        .limit(MAX_WINDOWS)
    ).all()
    windows = list(reversed(windows))
    series = []
    for w in windows:
        m = w.metrics or {}
        point: dict[str, Any] = {"window_start": w.window_start.isoformat(), "rows": w.n_rows}
        for name in METRICS:
            v = m.get(name)
            point[name] = (
                float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
            )
        series.append(point)
    latest = next(
        (
            w
            for w in reversed(windows)
            if any((w.metrics or {}).get(n) is not None for n in METRICS)
        ),
        None,
    )
    latest_levels = {
        n: level(n, (latest.metrics or {}).get(n) if latest is not None else None) for n in METRICS
    }
    rules = [
        {
            "id": r.get("id"),
            "name": r.get("name"),
            "metric": r.get("metric"),
            "threshold": r.get("threshold"),
            "enabled": r.get("enabled", True),
        }
        for r in (cfg.get("rules") or [])
        if str(r.get("metric", "")).startswith(("text_", "embedding_"))
    ]
    return {
        "deployment_id": dep.id,
        "configured": bool(text_cols or emb_cols),
        "text_columns": text_cols,
        "embedding_columns": emb_cols,
        "granularity": cfg.get("granularity", "day"),
        "guide": {k: {"watch": v[0], "alarm": v[1]} for k, v in GUIDE.items()},
        "series": series,
        "latest": None
        if latest is None
        else {
            "window_start": latest.window_start.isoformat(),
            "levels": latest_levels,
            "details": latest.details or {},
        },
        "rules": rules,
    }
