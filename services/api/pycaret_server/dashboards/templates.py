"""Dashboard templates: ready-made dashboards over one table, and a workspace's own saved ones.

A template spec has placeholders where the data goes: the string ``"$data"`` is the data source id and
``"$col:<slot>"`` the column the person picked for that slot. Instantiating checks every picked column
exists with a fitting kind, substitutes the placeholders and hands the document to the normal
validation (so a built-in template can never save something the grammar refuses).
"""

from __future__ import annotations

import copy
import re
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

_PLACEHOLDER = re.compile(r"^\$col:([a-z_]{1,16})$")


def _plan(group: list[dict] | None, aggs: list[dict], sort: list[dict] | None = None, limit: int = 12) -> dict:
    out: dict[str, Any] = {"aggregations": aggs, "limit": limit}
    if group:
        out["group_by"] = group
    if sort:
        out["sort"] = sort
    return out


def _slots_sales() -> list[dict[str, Any]]:
    return [
        {"key": "date", "kinds": ["datetime"], "label": {"en": "Date", "es": "Fecha"}},
        {"key": "category", "kinds": ["categorical"], "label": {"en": "Category", "es": "Categoría"}},
        {"key": "value", "kinds": ["numeric"], "label": {"en": "Amount", "es": "Importe"}},
    ]


BUILTIN: list[dict[str, Any]] = [
    {
        "id": "sales-overview",
        "name": {"en": "Sales overview", "es": "Resumen de ventas"},
        "description": {
            "en": "Totals, trend over time, ranking and share by category, and a category by month heatmap.",
            "es": "Totales, evolución en el tiempo, ranking y reparto por categoría, y un mapa de calor categoría por mes.",
        },
        "slots": _slots_sales(),
        "spec": {
            "title": "Sales overview",
            "theme": {"palette": "default"},
            "filters": [
                {"id": "period", "type": "date_range", "label": "Period", "column": "$col:date", "default": {"last_days": 365}},
                {"id": "category", "type": "categorical", "label": "Category", "column": "$col:category"},
            ],
            "panels": [
                {"id": "total", "kind": "kpi", "title": "Total", "width": 3, "height": 1, "data_source_id": "$data",
                 "plan": _plan(None, [{"fn": "sum", "column": "$col:value", "as": "total"}], limit=1)},
                {"id": "rows", "kind": "kpi", "title": "Rows", "width": 3, "height": 1, "data_source_id": "$data",
                 "plan": _plan(None, [{"fn": "count", "as": "rows"}], limit=1)},
                {"id": "average", "kind": "kpi", "title": "Average", "width": 3, "height": 1, "data_source_id": "$data",
                 "plan": _plan(None, [{"fn": "mean", "column": "$col:value", "as": "average"}], limit=1)},
                {"id": "gauge", "kind": "gauge", "title": "Average vs its maximum", "width": 3, "height": 1,
                 "data_source_id": "$data", "gauge": {"min": 0, "max": 100},
                 "plan": _plan(None, [{"fn": "mean", "column": "$col:value", "as": "average"}], limit=1)},
                {"id": "trend", "kind": "area", "title": "Trend by month", "width": 8, "height": 2, "data_source_id": "$data",
                 "on_click": "cross_filter",
                 "plan": _plan([{"column": "$col:date", "part": "month"}], [{"fn": "sum", "column": "$col:value", "as": "total"}],
                               [{"by": "$col:date (month)", "direction": "asc"}], 60)},
                {"id": "share", "kind": "pie", "title": "Share by category", "width": 4, "height": 2, "data_source_id": "$data",
                 "on_click": "cross_filter", "limit": 6,
                 "plan": _plan([{"column": "$col:category"}], [{"fn": "sum", "column": "$col:value", "as": "total"}],
                               [{"by": "total", "direction": "desc"}], 6)},
                {"id": "ranking", "kind": "bar", "title": "Ranking by category", "width": 6, "height": 2, "data_source_id": "$data",
                 "on_click": "cross_filter",
                 "plan": _plan([{"column": "$col:category"}], [{"fn": "sum", "column": "$col:value", "as": "total"}],
                               [{"by": "total", "direction": "desc"}], 10)},
                {"id": "heat", "kind": "heatmap", "title": "Category by month", "width": 6, "height": 2, "data_source_id": "$data",
                 "limit": 100,
                 "plan": _plan([{"column": "$col:category"}, {"column": "$col:date", "part": "month"}],
                               [{"fn": "sum", "column": "$col:value", "as": "total"}], None, 100)},
                {"id": "detail", "kind": "table", "title": "By category", "width": 12, "height": 2, "data_source_id": "$data",
                 "drill": {"to": "rows"},
                 "plan": _plan([{"column": "$col:category"}],
                               [{"fn": "sum", "column": "$col:value", "as": "total"}, {"fn": "mean", "column": "$col:value", "as": "average"},
                                {"fn": "count", "as": "rows"}], [{"by": "total", "direction": "desc"}], 12)},
            ],
        },
    },
    {
        "id": "activity-retention",
        "name": {"en": "Activity and retention", "es": "Actividad y retención"},
        "description": {
            "en": "Active entities over time and a cohort retention table, from any table of events.",
            "es": "Entidades activas en el tiempo y una tabla de retención por cohortes, desde cualquier tabla de eventos.",
        },
        "slots": [
            {"key": "entity", "kinds": ["categorical", "numeric", "text"], "label": {"en": "Customer or user id", "es": "Id de cliente o usuario"}},
            {"key": "date", "kinds": ["datetime"], "label": {"en": "Event date", "es": "Fecha del evento"}},
        ],
        "spec": {
            "title": "Activity and retention",
            "theme": {"palette": "ocean"},
            "filters": [{"id": "period", "type": "date_range", "label": "Period", "column": "$col:date"}],
            "panels": [
                {"id": "active", "kind": "kpi", "title": "Active entities", "width": 4, "height": 1, "data_source_id": "$data",
                 "plan": _plan(None, [{"fn": "nunique", "column": "$col:entity", "as": "entities"}], limit=1)},
                {"id": "events", "kind": "kpi", "title": "Events", "width": 4, "height": 1, "data_source_id": "$data",
                 "plan": _plan(None, [{"fn": "count", "as": "events"}], limit=1)},
                {"id": "per-month", "kind": "line", "title": "Active entities by month", "width": 12, "height": 2,
                 "data_source_id": "$data",
                 "plan": _plan([{"column": "$col:date", "part": "month"}], [{"fn": "nunique", "column": "$col:entity", "as": "entities"}],
                               [{"by": "$col:date (month)", "direction": "asc"}], 60)},
                {"id": "retention", "kind": "retention", "title": "Retention by cohort", "width": 12, "height": 3,
                 "data_source_id": "$data",
                 "pivot_spec": {"kind": "cohort", "entity": "$col:entity", "date": "$col:date", "period": "month", "periods": 6}},
            ],
        },
    },
    {
        "id": "geo-overview",
        "name": {"en": "Geographic overview", "es": "Vista geográfica"},
        "description": {
            "en": "A world map of a number by country (ISO code or name), a ranking and the totals.",
            "es": "Un mapa mundial de un número por país (código ISO o nombre), un ranking y los totales.",
        },
        "slots": [
            {"key": "region", "kinds": ["categorical"], "label": {"en": "Country", "es": "País"}},
            {"key": "value", "kinds": ["numeric"], "label": {"en": "Amount", "es": "Importe"}},
        ],
        "spec": {
            "title": "Geographic overview",
            "theme": {"palette": "forest"},
            "filters": [{"id": "region", "type": "categorical", "label": "Country", "column": "$col:region"}],
            "panels": [
                {"id": "total", "kind": "kpi", "title": "Total", "width": 4, "height": 1, "data_source_id": "$data",
                 "plan": _plan(None, [{"fn": "sum", "column": "$col:value", "as": "total"}], limit=1)},
                {"id": "countries", "kind": "kpi", "title": "Countries", "width": 4, "height": 1, "data_source_id": "$data",
                 "plan": _plan(None, [{"fn": "nunique", "column": "$col:region", "as": "countries"}], limit=1)},
                {"id": "map", "kind": "map", "title": "By country", "width": 8, "height": 3, "data_source_id": "$data",
                 "map_region": "world", "on_click": "cross_filter", "limit": 100,
                 "plan": _plan([{"column": "$col:region"}], [{"fn": "sum", "column": "$col:value", "as": "total"}],
                               [{"by": "total", "direction": "desc"}], 100)},
                {"id": "top", "kind": "bar", "title": "Top countries", "width": 4, "height": 3, "data_source_id": "$data",
                 "plan": _plan([{"column": "$col:region"}], [{"fn": "sum", "column": "$col:value", "as": "total"}],
                               [{"by": "total", "direction": "desc"}], 10)},
            ],
        },
    },
]


def builtin(template_id: str) -> dict[str, Any] | None:
    return next((t for t in BUILTIN if t["id"] == template_id), None)


def catalog_item(t: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": t["id"],
        "builtin": True,
        "name": t["name"],
        "description": t["description"],
        "slots": t["slots"],
        "panels": len(t["spec"]["panels"]),
    }


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, code, message, **params)


def check_mapping(slots: list[dict[str, Any]], mapping: dict[str, str], columns: list[dict[str, Any]]) -> None:
    """Every slot has a column of the data with a fitting kind."""
    kinds = {c["name"]: c["kind"] for c in columns}
    for s in slots:
        col = mapping.get(s["key"])
        if not col or col not in kinds:
            raise _bad(
                "dashboard_template_mapping_invalid",
                f"choose a column of the data for {s['key']!r}",
                slot=s["key"],
            )
        if s["kinds"] and kinds[col] not in s["kinds"] and not (kinds[col] == "text" and "categorical" in s["kinds"]):
            raise _bad(
                "dashboard_template_mapping_invalid",
                f"the column {col!r} does not fit {s['key']!r}",
                slot=s["key"],
            )


def _sub(node: Any, data_source_id: str, mapping: dict[str, str]) -> Any:
    if isinstance(node, dict):
        return {k: _sub(v, data_source_id, mapping) for k, v in node.items()}
    if isinstance(node, list):
        return [_sub(v, data_source_id, mapping) for v in node]
    if isinstance(node, str):
        if node == "$data":
            return data_source_id
        m = _PLACEHOLDER.match(node)
        if m:
            return mapping.get(m.group(1), node)
        if node.startswith("$col:") and " (" in node:  # "$col:date (month)": a group label in a sort
            head, _, tail = node.partition(" (")
            m2 = _PLACEHOLDER.match(head)
            if m2:
                return f"{mapping.get(m2.group(1), head)} ({tail}"
    return node


def instantiate(spec: dict[str, Any], data_source_id: str, mapping: dict[str, str], title: str | None) -> dict[str, Any]:
    out = _sub(copy.deepcopy(spec), data_source_id, mapping)
    if title:
        out["title"] = title
    return out


def templatise(spec: dict[str, Any], data_source_ids: set[str]) -> dict[str, Any]:
    """A dashboard spec with its single data source replaced by ``"$data"`` (``ApiError`` when it uses several)."""
    if len(data_source_ids) > 1:
        raise _bad(
            "dashboard_template_one_source",
            "a template can only be made from a dashboard that reads one data source",
        )

    def walk(n: Any) -> Any:
        if isinstance(n, dict):
            return {k: ("$data" if k == "data_source_id" and v in data_source_ids else walk(v)) for k, v in n.items()}
        if isinstance(n, list):
            return [walk(v) for v in n]
        return n

    return walk(copy.deepcopy(spec))
