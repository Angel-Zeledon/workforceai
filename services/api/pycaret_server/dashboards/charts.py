"""Turn the result table of a panel into what its kind draws (and the tone of values for conditional formats).

Everything here is pure: the same functions feed the web app, the public page and the PNG / PDF export.
"""

from __future__ import annotations

from typing import Any

from fastapi import status

from pycaret_server.dashboards import geo
from pycaret_server.errors import ApiError

MAX_POINTS = 500
MAX_HEAT = 40
SERIES_KINDS = ("bar", "line", "pie", "area", "stacked_bar", "stacked_area", "combo")


def not_chartable() -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "dashboard_panel_not_chartable",
        "this panel has no numeric result to draw",
    )


def _numeric(columns: list[str], kinds: dict[str, str], start: int = 0) -> list[str]:
    return [c for c in columns[start:] if kinds.get(c) == "numeric"]


def shape(panel: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """The panel body: ``columns / kinds / rows`` plus the keys of its kind."""
    columns, kinds, rows = result["columns"], result["kinds"], result["rows"]
    out: dict[str, Any] = {"columns": columns, "kinds": kinds, "rows": rows}
    kind = panel["kind"]
    if kind in ("kpi", "gauge"):
        out["value"] = rows[0][-1] if rows and columns else None
        out["label"] = columns[-1] if columns else None
        if kind == "gauge":
            g = panel.get("gauge") or {"min": 0, "max": 100}
            out["min"], out["max"] = g["min"], g["max"]
    elif kind in SERIES_KINDS:
        series = _numeric(columns, kinds, 1)
        if not series or len(columns) < 2:
            raise not_chartable()
        if kind == "pie":
            series = series[:1]
        out["x"] = columns[0]
        out["series"] = series
        if kind == "combo":
            wanted = [s for s in panel.get("line_series") or [] if s in series]
            out["line_series"] = wanted or series[-1:]
    elif kind == "funnel":
        series = _numeric(columns, kinds, 1)
        if not series:
            raise not_chartable()
        out["x"], out["series"] = columns[0], series[:1]
        vi = columns.index(series[0])
        steps, first, prev = [], None, None
        for r in rows:
            v = r[vi]
            if not isinstance(v, int | float):
                continue
            first = v if first is None else first
            steps.append(
                {
                    "label": str(r[0]),
                    "value": v,
                    "pct_first": (v / first) if first else None,
                    "pct_prev": (v / prev) if prev else None,
                }
            )
            prev = v
        out["steps"] = steps
    elif kind == "scatter":
        nums = _numeric(columns, kinds)
        if len(nums) < 2:
            raise not_chartable()
        xi, yi = columns.index(nums[0]), columns.index(nums[1])
        li = next((i for i, c in enumerate(columns) if kinds.get(c) != "numeric"), None)
        pts = [
            {"x": r[xi], "y": r[yi], "label": (str(r[li]) if li is not None and r[li] is not None else None)}
            for r in rows
            if isinstance(r[xi], int | float) and isinstance(r[yi], int | float)
        ]
        out["x"], out["series"] = nums[0], [nums[1]]
        out["points"] = pts[:MAX_POINTS]
        out["truncated_points"] = len(pts) > MAX_POINTS
    elif kind == "map":
        nums = _numeric(columns, kinds, 1)
        if not nums or len(columns) < 2:
            raise not_chartable()
        region = panel.get("map_region", "world")
        vi = columns.index(nums[0])
        regs, unmatched = geo.regions_of(region, [r[0] for r in rows], [r[vi] for r in rows])
        out["x"], out["series"] = columns[0], nums[:1]
        out["map_region"] = region
        out["regions"] = regs
        out["unmatched"] = unmatched
    elif kind == "heatmap":
        out.update(heat_from_rows(columns, kinds, rows))
    elif kind == "retention":
        if "heat" in result:
            out["heat"] = result["heat"]
        else:
            raise not_chartable()
    return out


def heat_from_rows(columns: list[str], kinds: dict[str, str], rows: list[list[Any]]) -> dict[str, Any]:
    """Two label columns and a number: a matrix (first two columns are the axes, then the first number column)."""
    nums = _numeric(columns, kinds, 2)
    if len(columns) < 3 or not nums:
        raise not_chartable()
    vi = columns.index(nums[0])
    ys: list[str] = []
    xs: list[str] = []
    cell: dict[tuple[str, str], Any] = {}
    for r in rows:
        y, x = str(r[0]), str(r[1])
        if y not in ys:
            ys.append(y)
        if x not in xs:
            xs.append(x)
        cell[(y, x)] = r[vi]
    truncated = len(ys) > MAX_HEAT or len(xs) > MAX_HEAT
    ys, xs = ys[:MAX_HEAT], xs[:MAX_HEAT]
    return {
        "heat": {
            "x_label": columns[1],
            "y_label": columns[0],
            "value_label": nums[0],
            "xs": xs,
            "ys": ys,
            "values": [[cell.get((y, x)) for x in xs] for y in ys],
            "truncated": truncated,
        }
    }


# ----------------------------------------------------------------- conditional formatting


def _hit(op: str, rule: Any, v: float) -> bool:
    if op == "between":
        return rule[0] <= v <= rule[1]
    return {"gt": v > rule, "gte": v >= rule, "lt": v < rule, "lte": v <= rule, "eq": v == rule, "ne": v != rule}[op]


def tone_of(value: Any, rules: list[dict[str, Any]], column: str | None = None) -> str | None:
    """The tone of the first rule (for this column, or without a column) that the value meets."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    for r in rules:
        if r.get("column") not in (None, column):
            continue
        if _hit(r["op"], r["value"], float(value)):
            return r["tone"]
    return None


def add_tones(panel: dict[str, Any], out: dict[str, Any]) -> None:
    """Fill ``tone`` (kpi, gauge), ``cell_tones`` (table) or ``point_tones`` (series charts, funnel, map)."""
    rules = panel.get("format")
    if not rules:
        return
    kind = panel["kind"]
    if kind in ("kpi", "gauge"):
        out["tone"] = tone_of(out.get("value"), rules, out.get("label"))
    elif kind == "table":
        cols, kinds = out.get("columns", []), out.get("kinds", {})
        out["cell_tones"] = [
            [tone_of(v, rules, cols[i]) if kinds.get(cols[i]) == "numeric" else None for i, v in enumerate(r)]
            for r in out.get("rows", [])
        ]
    elif out.get("series"):
        cols = out.get("columns", [])
        si = cols.index(out["series"][0]) if out["series"][0] in cols else None
        if si is not None:
            out["point_tones"] = [tone_of(r[si], rules, out["series"][0]) for r in out.get("rows", [])]
