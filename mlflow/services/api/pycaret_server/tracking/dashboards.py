"""User-defined dashboards: a project's saved board of panels over runs and metrics.

A panel names the runs it shows (a fixed list, or an experiment plus a filter and an order) and what to
draw: lines of metric history, a scatter of two columns, a bar of the final value, a table, parallel
coordinates, free markdown or a media file logged under the same path in each run. Only the layout is
saved; the numbers are read live and only for runs the caller may read.
"""

from __future__ import annotations

import math
import re
from typing import Annotated, Any, Literal

from fastapi import status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator
from sqlalchemy.orm import Session

from pycaret_server.db import Experiment
from pycaret_server.errors import ApiError
from pycaret_server.tracking import reports as rep
from pycaret_server.tracking import search as search_mod
from pycaret_server.tracking import service as svc

MAX_RUNS = 20
MAX_POINTS = 500
MAX_NAME = 120
_COLUMN = re.compile(r"^(params|metrics|tags)\..{1,250}$", re.DOTALL)
RunId = Annotated[str, StringConstraints(min_length=1, max_length=64)]


def _column(v: str) -> str:
    if not _COLUMN.match(v) or any(ord(c) < 32 for c in v):
        raise ValueError("a column is `params.<key>`, `metrics.<key>` or `tags.<key>`")
    return v


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=MAX_NAME)
    w: int = Field(default=1, ge=1, le=3, description="Width in grid columns (1 to 3).")


class RunsSpec(BaseModel):
    """Either fixed ``run_ids`` or ``experiment_id`` with a ``filter`` and ``order_by``."""

    model_config = ConfigDict(extra="forbid")
    run_ids: list[RunId] = Field(default_factory=list, max_length=MAX_RUNS)
    experiment_id: str | None = Field(default=None, max_length=64)
    filter: str | None = Field(default=None, max_length=1000)
    order_by: list[str] = Field(default_factory=list, max_length=3)
    limit: int = Field(default=10, ge=1, le=MAX_RUNS)


class LinePanel(_P):
    type: Literal["line"]
    runs: RunsSpec
    metrics: list[str] = Field(default_factory=list, max_length=6)
    x: Literal["step", "time"] = "step"
    smoothing: float = Field(default=0.0, ge=0.0, le=0.99)
    log_y: bool = False


class ScatterPanel(_P):
    type: Literal["scatter"]
    runs: RunsSpec
    x: str = Field(default="", max_length=260)
    y: str = Field(default="", max_length=260)

    @field_validator("x", "y")
    @classmethod
    def _axis(cls, v: str) -> str:
        return _column(v) if v else v


class BarPanel(_P):
    type: Literal["bar"]
    runs: RunsSpec
    metric: str = Field(default="", max_length=250)


class TablePanel(_P):
    type: Literal["table"]
    runs: RunsSpec
    columns: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("columns")
    @classmethod
    def _cols(cls, v: list[str]) -> list[str]:
        return [_column(c) for c in v]


class ParallelPanel(_P):
    type: Literal["parallel"]
    runs: RunsSpec
    columns: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("columns")
    @classmethod
    def _cols(cls, v: list[str]) -> list[str]:
        return [_column(c) for c in v]


class MarkdownPanel(_P):
    type: Literal["markdown"]
    text: str = Field(default="", max_length=20_000)


class MediaPanel(_P):
    """The same file path of each run (an image, audio, HTML page or a logged table)."""

    type: Literal["media"]
    runs: RunsSpec
    path: str = Field(default="", max_length=512)


Panel = Annotated[
    LinePanel | ScatterPanel | BarPanel | TablePanel | ParallelPanel | MarkdownPanel | MediaPanel,
    Field(discriminator="type"),
]


class PanelList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    panels: list[Panel]


def clean_name(value: Any) -> str:
    name = " ".join(str(value or "").split())
    if not name or len(name) > MAX_NAME:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_dashboard_name_invalid",
            "a dashboard needs a name of 1 to 120 characters",
            max=MAX_NAME,
        )
    return name


def parse_panels(raw: Any, max_panels: int) -> list[dict[str, Any]]:
    """Validated panels with an id each; coded 422 on the first problem."""
    if not isinstance(raw, list):
        raw = []
    if len(raw) > max_panels:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_dashboard_too_many_panels",
            f"a dashboard holds at most {max_panels} panels",
            max=max_panels,
        )
    try:
        parsed = PanelList.model_validate({"panels": raw})
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(p) for p in first.get("loc", ())[:4])
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_dashboard_panel_invalid",
            f"a panel is not valid ({loc}: {first.get('msg', '')})"[:300],
            where=loc,
        ) from None
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, p in enumerate(parsed.panels):
        d = p.model_dump()
        pid = d["id"] if d["id"] and d["id"] not in seen else f"p{i + 1}"
        while pid in seen:
            pid += "x"
        d["id"] = pid
        seen.add(pid)
        out.append(d)
    return out


# ------------------------------------------------------------------ data


def resolve_runs(db: Session, user: Any, spec: dict[str, Any]) -> list[str]:
    """Run ids of a panel: the fixed list, or the search result; only readable ones survive later."""
    if spec.get("run_ids"):
        return list(dict.fromkeys(spec["run_ids"]))[:MAX_RUNS]
    eid = spec.get("experiment_id")
    if not eid:
        return []
    exp = svc.experiment_for_read(db, user, eid)
    res = search_mod.search_runs(
        db,
        experiment_ids=[exp.id],
        filter_string=spec.get("filter") or None,
        order_by=spec.get("order_by") or None,
        max_results=int(spec.get("limit") or 10),
        page_token=None,
    )
    return res.run_ids


def _cell(data: rep.Data, db: Session, rid: str, col: str, tags: dict[str, dict[str, str]]) -> Any:
    kind, _, key = col.partition(".")
    if kind == "tags":
        return tags.get(rid, {}).get(key)
    v = data.value(rid, col)
    return v


def _num(v: Any) -> float | None:
    return rep._num(v)  # noqa: SLF001 - same number rules as the reports


def panel_data(db: Session, user: Any, panel: dict[str, Any]) -> dict[str, Any]:
    """The live numbers one panel draws. Never raises for a missing run (it is just left out)."""
    kind = panel["type"]
    if kind == "markdown":
        return {}
    try:
        ids = resolve_runs(db, user, panel["runs"])
    except ApiError as err:
        return {"error": err.code if hasattr(err, "code") else "unavailable"}
    data = rep.Data(db, user, [{"run_ids": ids}])
    ok = data.readable(ids)
    base: dict[str, Any] = {"runs": [{"id": r, "name": data.names[r]} for r in ok], "hidden": data.missing(ids)}
    if kind == "line":
        lines: list[dict[str, Any]] = []
        skipped = 0  # NaN / infinite points are not drawn; the panel says how many
        for metric in panel["metrics"]:
            for r in ok:
                skipped += sum(1 for p in data.history(r, metric) if _num(p["value"]) is None)
        for metric in panel["metrics"]:
            for name, pts in rep.series(data, {**panel, "run_ids": ok, "metric": metric}):
                step = max(1, math.ceil(len(pts) / MAX_POINTS))
                lines.append({"metric": metric, "run": name, "points": [[x, y] for x, y in pts[::step]]})
        return {**base, "series": lines, "skipped_points": skipped}
    if kind == "scatter":
        pts_out = []
        for r in ok:
            x, y = _num(data.value(r, panel["x"])), _num(data.value(r, panel["y"]))
            if x is not None and y is not None:
                pts_out.append({"id": r, "name": data.names[r], "x": x, "y": y})
        return {**base, "points": pts_out}
    if kind == "bar":
        bars = []
        for r in ok:
            v = _num(data.latest.get(r, {}).get(panel["metric"]))
            if v is not None:
                bars.append({"id": r, "name": data.names[r], "value": v})
        return {**base, "bars": bars}
    if kind in ("table", "parallel"):
        tags = svc.kv_of_many(db, ok, "tag") if any(c.startswith("tags.") for c in panel["columns"]) else {}
        rows = []
        for r in ok:
            vals = [_cell(data, db, r, c, tags) for c in panel["columns"]]
            if kind == "parallel":
                vals = [_num(v) for v in vals]
            rows.append({"id": r, "name": data.names[r], "values": vals})
        return {**base, "columns": panel["columns"], "rows": rows}
    if kind == "media":
        from sqlalchemy import select

        from pycaret_server.db import TrackingFile

        path = svc.clean_path(panel["path"]) if panel["path"] else ""
        files = {}
        if path and ok:
            for f in db.scalars(select(TrackingFile).where(TrackingFile.run_id.in_(ok), TrackingFile.name == path)):
                files[f.run_id] = f
        items = [
            {"id": r, "name": data.names[r], "path": path, "size": files[r].size_bytes if r in files else None}
            for r in ok
        ]
        return {**base, "items": items}
    return base


def experiment_in_project(db: Session, experiment_id: str, project_id: str) -> bool:
    exp = db.get(Experiment, experiment_id)
    return exp is not None and exp.project_id == project_id
