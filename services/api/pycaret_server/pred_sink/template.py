"""The "Model in production" dashboard: health panels over the deployment's data sources."""

from __future__ import annotations

from typing import Any

from pycaret_server.pred_sink.models import PredSink


def _agg(fn: str, column: str, label: str) -> dict[str, Any]:
    return {"aggregations": [{"fn": fn, "column": column, "as": label}]}


def _by_day(fn: str, column: str, label: str) -> dict[str, Any]:
    return {
        "group_by": [{"column": "day"}],
        "aggregations": [{"fn": fn, "column": column, "as": label}],
        "sort": [{"by": "day", "direction": "asc"}],
        "limit": 100,
    }


def model_in_production(sink: PredSink, slug: str, *, with_predictions: bool, language: str = "en") -> dict[str, Any]:
    es = language == "es"
    t = (lambda en, sp: sp if es else en)
    hs = sink.health_data_source_id
    ps = sink.data_source_id
    panels: list[dict[str, Any]] = [
        {"id": "rows", "kind": "kpi", "title": t("Rows scored", "Filas puntuadas"), "width": 3, "height": 1,
         "data_source_id": hs, "plan": _agg("sum", "rows_scored", t("Rows scored", "Filas puntuadas"))},
        {"id": "errors", "kind": "kpi", "title": t("Error rate", "Tasa de error"), "width": 3, "height": 1,
         "data_source_id": hs, "plan": _agg("mean", "error_rate", t("Error rate", "Tasa de error"))},
        {"id": "latency", "kind": "kpi", "title": t("Latency p95 (ms)", "Latencia p95 (ms)"), "width": 3, "height": 1,
         "data_source_id": hs, "plan": _agg("max", "latency_p95_ms", t("Latency p95", "Latencia p95"))},
        {"id": "drift", "kind": "kpi", "title": t("Drift score (worst)", "Deriva (peor)"), "width": 3, "height": 1,
         "data_source_id": hs, "plan": _agg("max", "drift_score", t("Drift score", "Deriva"))},
        {"id": "volume-day", "kind": "line", "title": t("Rows scored per day", "Filas puntuadas por dia"), "width": 6, "height": 2,
         "data_source_id": hs, "plan": _by_day("sum", "rows_scored", t("Rows", "Filas"))},
        {"id": "latency-day", "kind": "line", "title": t("Latency p95 per day (ms)", "Latencia p95 por dia (ms)"), "width": 6, "height": 2,
         "data_source_id": hs, "plan": _by_day("max", "latency_p95_ms", t("Latency p95", "Latencia p95"))},
        {"id": "drift-day", "kind": "line", "title": t("Drift per day", "Deriva por dia"), "width": 6, "height": 2,
         "data_source_id": hs, "plan": _by_day("max", "drift_score", t("Drift", "Deriva"))},
        {"id": "cost-day", "kind": "bar", "title": t("Serving cost per day", "Coste de servicio por dia"), "width": 6, "height": 2,
         "data_source_id": hs, "plan": _by_day("sum", "cost", t("Cost", "Coste"))},
    ]
    if with_predictions and ps:
        label = t("Predictions", "Predicciones")
        panels += [
            {"id": "by-decision", "kind": "bar", "title": t("Predictions by decision", "Predicciones por decision"), "width": 6, "height": 2,
             "data_source_id": ps,
             "plan": {"group_by": [{"column": "decision"}], "aggregations": [{"fn": "count", "as": label}], "limit": 12}},
            {"id": "by-version", "kind": "bar", "title": t("Predictions by model version", "Predicciones por version del modelo"), "width": 6, "height": 2,
             "data_source_id": ps,
             "plan": {"group_by": [{"column": "model_version"}], "aggregations": [{"fn": "count", "as": label}], "limit": 12}},
        ]
    return {
        "title": t(f"Model in production: {slug}", f"Modelo en produccion: {slug}"),
        "description": t(
            "Volume, latency, errors, drift, cost and decisions of one deployment.",
            "Volumen, latencia, errores, deriva, coste y decisiones de un despliegue.",
        ),
        "filters": [{"id": "period", "type": "date_range", "label": t("Period", "Periodo"), "column": "date",
                     "default": {"last_days": 30}}],
        "panels": panels,
    }
