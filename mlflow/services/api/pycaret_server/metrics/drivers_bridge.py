"""Run the key-driver analysis on an approved metric definition.

The drivers engine adds up one numeric column (or divides two). A definition is
turned into hidden columns (``__m_value`` and ``__m_den``) that are zero where
the definition's filters leave a row out, so the same engine, the same period
comparison and the same wording apply and no row is dropped.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from pycaret_server.metrics import compute, service
from pycaret_server.metrics.spec import MetricError

HIDDEN_PREFIX = "__m_"


def apply(
    db: Any, workspace_id: str, data_source_id: str, df: pd.DataFrame, cfg: dict[str, Any]
) -> tuple[pd.DataFrame, dict[str, Any], dict[str, Any] | None]:
    """``(frame, config, info)``; unchanged when the config names no definition."""
    slug = cfg.get("metric_definition")
    if not slug:
        return df, cfg, None
    from pycaret_server.ask_data import executor

    catalog = service.load_catalog(db, workspace_id, data_source_id)
    m = catalog.get(slug)
    if m is None:
        raise MetricError("unavailable", "not an approved metric of this data source", slug=str(slug)[:48])
    if not compute.drivers_compatible(m):
        raise MetricError("unsupported", "this kind of metric cannot be broken down here", slug=slug)
    prep = executor.prepare(df.copy(deep=False))
    kinds = {c.name: c.kind for c in prep.columns}
    missing = [c for c in compute.columns_used(m) if c not in kinds]
    if missing:
        raise MetricError("unavailable", "the data no longer has a column of this metric", slug=slug)
    cols = compute.drivers_columns(prep.df, m, kinds)
    if cols is None:
        raise MetricError("unsupported", "this kind of metric cannot be broken down here", slug=slug)
    out = df.copy(deep=False)
    out["__m_value"] = cols["num"].to_numpy()
    metric: dict[str, Any] = {"agg": cols["agg"], "column": "__m_value", "denominator": None, "label": m.name}
    if cols["den"] is not None:
        out["__m_den"] = cols["den"].to_numpy()
        metric["denominator"] = "__m_den"
    cfg2 = {**cfg, "metric": metric}
    return out, cfg2, {
        "slug": m.slug,
        "name": m.name,
        "version": m.version,
        "approved_by": m.approved_by,
        "unit": m.spec.get("unit"),
        "currency": m.spec.get("currency"),
    }
