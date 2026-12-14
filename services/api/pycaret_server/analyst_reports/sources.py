"""What a report shows: the ``ReportSource`` interface and its implementations.

A source turns one schedule into a :class:`ReportContent` (a table, plus a single
number when there is one). ``metric`` (an approved governed metric, optionally
grouped and filtered) and ``query_plan`` (a saved Ask-your-data plan) are built in.
A dashboard source plugs in with :func:`register_kind` (see ``SourceKind``) and
needs nothing else here: the runner, alerts and delivery only see ``ReportContent``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import DataChatTurn, DataSource, ReportSchedule
from pycaret_server.errors import ApiError
from pycaret_server.pred_schedules.errors import RunError

MAX_REPORT_ROWS = 200


@dataclass
class ReportContent:
    """The rendered subject of a report, independent of how it is delivered."""

    title: str
    columns: list[str]
    rows: list[list[Any]]
    kinds: dict[str, str] = field(default_factory=dict)
    #: The one number of a scalar report (an alert compares it), else ``None``.
    value: float | None = None
    value_label: str | None = None
    unit: str | None = None
    currency: str | None = None
    #: Metric name and version the numbers came from (governance trail).
    definition: str | None = None
    notes: list[str] = field(default_factory=list)
    truncated_input: bool = False
    rows_read: int | None = None


class ReportSource(Protocol):
    """One subject of a report. ``render`` may raise ``RunError`` (coded)."""

    kind: str

    def render(self) -> ReportContent: ...


@dataclass(frozen=True)
class SourceKind:
    """A registered kind: how to validate a stored ``source`` and how to build its renderer.

    ``normalise(db, user, workspace_id, raw)`` returns ``(canonical source dict,
    data_source_id or None)`` and raises ``ApiError``; ``build(db, schedule)`` returns
    the :class:`ReportSource` of a stored schedule; ``scalar(source)`` says whether the
    stored source yields a single number an alert may watch.
    """

    kind: str
    normalise: Callable[[Session, Any, str, Any], tuple[dict[str, Any], str | None]]
    build: Callable[[Session, ReportSchedule], ReportSource]
    scalar: Callable[[dict[str, Any]], bool] = lambda source: False  # noqa: E731


_KINDS: dict[str, SourceKind] = {}


def register_kind(kind: SourceKind) -> None:
    _KINDS[kind.kind] = kind


def kinds() -> list[str]:
    return sorted(_KINDS)


def get_kind(name: Any) -> SourceKind:
    k = _KINDS.get(name) if isinstance(name, str) else None
    if k is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "report_source_invalid",
            "source.kind must be one of " + ", ".join(kinds()),
            field="kind",
        )
    return k


def normalise_source(db: Session, user: Any, workspace_id: str, raw: Any) -> tuple[dict[str, Any], str | None]:
    if not isinstance(raw, dict):
        raise _bad("report_source_invalid", "the source must be an object", field="source")
    return get_kind(raw.get("kind")).normalise(db, user, workspace_id, raw)


def build_source(db: Session, sched: ReportSchedule) -> ReportSource:
    return get_kind((sched.source or {}).get("kind")).build(db, sched)


# ------------------------------------------------------------------ helpers


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def _data_source(db: Session, user: Any, workspace_id: str, data_source_id: Any) -> DataSource:
    from pycaret_server.api.connections import SQL_SOURCE_KINDS, _require_sql_role

    ds = db.get(DataSource, data_source_id) if isinstance(data_source_id, str) else None
    if ds is None or ds.workspace_id != workspace_id:
        raise _bad("report_data_source_missing", "that data source is not in this workspace")
    if ds.kind in SQL_SOURCE_KINDS:
        _require_sql_role(user, db, workspace_id)
    return ds


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _secure(db: Session, ds: DataSource, user_id: str | None, df: Any) -> Any:
    """Limit the frame to the rows the schedule's owner may see (bi_security row security)."""
    from pycaret_server import bi_security
    from pycaret_server.db import User

    owner = db.get(User, user_id) if user_id else None
    if owner is None:
        raise RunError("the person who created this report is gone", code="report_owner_gone")
    viewer = bi_security.viewer_for(db, owner, ds.workspace_id)
    try:
        return bi_security.secure_frame(db, viewer, "data_source", ds.id, df)
    except ApiError as exc:
        raise RunError("row security refused this data", code="report_rls_denied", reason=exc.code) from exc


def run_plan(
    db: Session, ds: DataSource, user_id: str | None, raw_plan: dict, catalog: dict[str, Any]
) -> tuple[dict, Any, int, bool]:
    """Read the data fresh, validate and run ``raw_plan``. Returns ``(plan, result, rows_read, cut)``."""
    from pycaret_server.api.ask_data import _slot
    from pycaret_server.ask_data import dsl, executor
    from pycaret_server.pred_schedules import runner as pred_runner

    s = get_settings()
    df = pred_runner.read_fresh_source(db, ds, user_id)
    df = _secure(db, ds, user_id, df)
    cut = len(df) > s.ask_max_rows
    if cut:
        df = df.head(s.ask_max_rows).copy()
    rows_read = len(df)
    limits = executor.Limits(
        max_rows=s.ask_max_rows,
        max_memory_mb=s.ask_max_memory_mb,
        time_limit_s=s.report_time_limit_seconds,
        max_result_rows=MAX_REPORT_ROWS,
    )
    try:
        with _slot():
            prepared = executor.prepare(df, truncated=cut)
            executor.check_memory(prepared.df, limits)
            try:
                plan = dsl.validate_plan(raw_plan, prepared.columns, {k: v.name for k, v in catalog.items()})
            except dsl.PlanError as exc:
                if exc.kind == "unknown_metric":
                    raise RunError(
                        "the metric is not approved any more",
                        code="report_metric_unavailable",
                        slug=str(exc.params.get("metric", ""))[:48],
                    ) from exc
                raise RunError(
                    f"the saved query no longer fits the data: {exc}"[:300],
                    code="report_plan_invalid",
                    path=str(exc.params.get("path", ""))[:80],
                ) from exc
            result = executor.execute(prepared, plan, limits, catalog)
    except executor.ExecutionError as exc:
        if exc.kind == "time":
            raise RunError(
                "the report took too long", code="report_time_exceeded", seconds=int(limits.time_limit_s)
            ) from exc
        if exc.kind == "too_large":
            raise RunError(
                "the data is too large to report on", code="report_data_too_large", max_mb=limits.max_memory_mb
            ) from exc
        raise RunError("the query could not run on this data", code="report_query_failed") from exc
    except MemoryError as exc:
        raise RunError(
            "the data is too large to report on", code="report_data_too_large", max_mb=limits.max_memory_mb
        ) from exc
    except ApiError as exc:
        if exc.code in ("ask_busy", "ask_data_too_large"):
            raise RunError("the server is busy, the next run will retry", code="report_busy") from exc
        raise
    return plan, result, rows_read, cut


def _content(title: str, plan: dict, result: Any, rows_read: int, cut: bool) -> ReportContent:
    cols = list(result.columns)
    rows = [list(r) for r in result.rows]
    value, label = None, None
    aggs = plan.get("aggregations") or []
    if aggs and not plan.get("group_by") and len(rows) == 1:
        label = aggs[0]["as"]
        if label in cols:
            value = _num(rows[0][cols.index(label)])
    content = ReportContent(
        title=title,
        columns=cols,
        rows=rows,
        kinds=dict(result.kinds),
        value=value,
        value_label=label,
        truncated_input=bool(cut or result.truncated_input),
        rows_read=rows_read,
    )
    if content.truncated_input:
        content.notes.append("truncated_input")
    return content


# ------------------------------------------------------------------- metric


def _metric_plan(src: dict[str, Any]) -> dict[str, Any]:
    plan: dict[str, Any] = {
        "aggregations": [{"fn": "metric", "metric": src["metric"]}],
        "filters": list(src.get("filters") or []),
        "limit": int(src.get("limit") or 50),
    }
    if src.get("group_by"):
        plan["group_by"] = list(src["group_by"])
    return plan


class MetricSource:
    kind = "metric"

    def __init__(self, db: Session, sched: ReportSchedule) -> None:
        self.db, self.sched = db, sched

    def render(self) -> ReportContent:
        from pycaret_server.metrics import service as metric_service

        src = self.sched.source
        ds = self.db.get(DataSource, src.get("data_source_id"))
        if ds is None or ds.workspace_id != self.sched.workspace_id:
            raise RunError("the data source was deleted", code="report_source_gone")
        catalog = metric_service.load_catalog(self.db, ds.workspace_id, ds.id)
        m = catalog.get(src["metric"])
        if m is None:
            raise RunError(
                "the metric is not approved any more", code="report_metric_unavailable", slug=str(src["metric"])[:48]
            )
        plan, result, rows_read, cut = run_plan(self.db, ds, self.sched.created_by, _metric_plan(src), catalog)
        content = _content(m.name, plan, result, rows_read, cut)
        content.unit, content.currency = m.spec.get("unit"), m.spec.get("currency")
        content.definition = f"{m.name} v{m.version}"
        return content


def _normalise_metric(db: Session, user: Any, workspace_id: str, raw: dict) -> tuple[dict[str, Any], str | None]:
    from pycaret_server.metrics import service as metric_service

    allowed = {"kind", "data_source_id", "metric", "group_by", "filters", "limit"}
    extra = sorted(set(raw) - allowed)
    if extra:
        raise _bad("report_source_invalid", f"unknown source field {extra[0]!r}", field=extra[0][:40])
    ds = _data_source(db, user, workspace_id, raw.get("data_source_id"))
    slug = raw.get("metric")
    catalog = metric_service.load_catalog(db, workspace_id, ds.id)
    if not isinstance(slug, str) or slug not in catalog:
        raise _bad(
            "report_metric_unavailable", "only an approved metric of this data source can be reported",
            slug=str(slug)[:48],
        )
    limit = raw.get("limit", 50)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_REPORT_ROWS:
        raise _bad("report_source_invalid", f"limit must be from 1 to {MAX_REPORT_ROWS}", field="limit")
    src: dict[str, Any] = {
        "kind": "metric",
        "data_source_id": ds.id,
        "metric": slug,
        "group_by": raw.get("group_by") or [],
        "filters": raw.get("filters") or [],
        "limit": limit,
    }
    if not isinstance(src["group_by"], list) or not isinstance(src["filters"], list):
        raise _bad("report_source_invalid", "group_by and filters must be lists", field="group_by")
    if src["group_by"] or src["filters"]:
        # Column names and types are known only from the data: check them now.
        plan = _validate_plan_now(db, user, ds, _metric_plan(src), catalog)
        src["group_by"], src["filters"] = plan.get("group_by", []), plan["filters"]
    return src, ds.id


def _validate_plan_now(db: Session, user: Any, ds: DataSource, raw_plan: dict, catalog: dict[str, Any]) -> dict:
    """Validate a plan on the stored frame (create / edit time). Raises a 422 ``ApiError``."""
    from pycaret_server.api import ask_data as ask_api
    from pycaret_server.ask_data import dsl

    with ask_api._slot():
        prepared = ask_api._prepare(ds, user, db, ask_api._viewer(db, user, ds))
        try:
            return dsl.validate_plan(raw_plan, prepared.columns, {k: v.name for k, v in catalog.items()})
        except dsl.PlanError as exc:
            raise ask_api._plan_api_error(exc) from exc


# --------------------------------------------------------------- query plan


class QueryPlanSource:
    kind = "query_plan"

    def __init__(self, db: Session, sched: ReportSchedule) -> None:
        self.db, self.sched = db, sched

    def render(self) -> ReportContent:
        from pycaret_server.metrics import service as metric_service

        src = self.sched.source
        ds = self.db.get(DataSource, src.get("data_source_id"))
        if ds is None or ds.workspace_id != self.sched.workspace_id:
            raise RunError("the data source was deleted", code="report_source_gone")
        catalog = metric_service.load_catalog(self.db, ds.workspace_id, ds.id)
        plan, result, rows_read, cut = run_plan(self.db, ds, self.sched.created_by, src["plan"], catalog)
        content = _content(self.sched.name, plan, result, rows_read, cut)
        used = [a["metric"] for a in plan.get("aggregations") or [] if a["fn"] == "metric"]
        if used and content.value_label:
            m = catalog.get(used[0])
            if m is not None:
                content.unit, content.currency = m.spec.get("unit"), m.spec.get("currency")
                content.definition = f"{m.name} v{m.version}"
        return content


def _normalise_query_plan(db: Session, user: Any, workspace_id: str, raw: dict) -> tuple[dict[str, Any], str | None]:
    from pycaret_server.metrics import service as metric_service

    extra = sorted(set(raw) - {"kind", "data_source_id", "plan", "turn_id"})
    if extra:
        raise _bad("report_source_invalid", f"unknown source field {extra[0]!r}", field=extra[0][:40])
    plan, ds_id = raw.get("plan"), raw.get("data_source_id")
    turn_id = raw.get("turn_id")
    if turn_id is not None:
        turn = db.get(DataChatTurn, turn_id) if isinstance(turn_id, str) else None
        if turn is None or turn.workspace_id != workspace_id or turn.user_id != user.id or not turn.plan:
            raise _bad("report_turn_missing", "that question is not in your history of this workspace")
        plan, ds_id = turn.plan, turn.data_source_id
    if not isinstance(plan, dict):
        raise _bad("report_source_invalid", "plan must be an object", field="plan")
    ds = _data_source(db, user, workspace_id, ds_id)
    catalog = metric_service.load_catalog(db, workspace_id, ds.id)
    clean = _validate_plan_now(db, user, ds, plan, catalog)
    clean.pop("chart", None)
    return {"kind": "query_plan", "data_source_id": ds.id, "plan": clean}, ds.id


register_kind(
    SourceKind("metric", _normalise_metric, MetricSource, scalar=lambda s: not s.get("group_by"))
)
register_kind(
    SourceKind(
        "query_plan",
        _normalise_query_plan,
        QueryPlanSource,
        scalar=lambda s: bool((s.get("plan") or {}).get("aggregations"))
        and not (s.get("plan") or {}).get("group_by"),
    )
)


# ------------------------------------------------------ deployment KPIs (pred-to-data)


class DeploymentKpiSource:
    """Volume, latency, errors, drift, cost or outcomes of a deployment over the last ``days`` days."""

    kind = "deployment_kpi"

    def __init__(self, db: Session, sched: ReportSchedule) -> None:
        self.db, self.sched = db, sched

    def render(self) -> ReportContent:
        from pycaret_server.db import Deployment
        from pycaret_server.pred_sink import health

        src = self.sched.source
        d = self.db.get(Deployment, src.get("deployment_id"))
        if d is None or d.workspace_id != self.sched.workspace_id:
            raise RunError("the deployment was deleted", code="report_source_gone")
        k = health.kpi(self.db, d, src["measure"], int(src.get("days", 30)))
        numeric = src["measure"] != "drift_status"
        value = _num(k["value"]) if numeric else None
        rows = [[r["date"], r["value"]] for r in k["series"]]
        return ReportContent(
            title=self.sched.name,
            columns=["date", src["measure"]],
            rows=rows,
            kinds={"date": "text", src["measure"]: "numeric" if numeric else "text"},
            value=value,
            value_label=src["measure"],
            definition=f"{d.endpoint_slug}: {src['measure']}, last {k['days']} days",
            rows_read=len(rows),
        )


def _normalise_deployment_kpi(db: Session, user: Any, workspace_id: str, raw: dict) -> tuple[dict[str, Any], str | None]:
    from pycaret_server.dashboards.query_seam import KPI_MEASURES
    from pycaret_server.pred_sink.kpis import deployment_for

    extra = sorted(set(raw) - {"kind", "deployment_id", "measure", "days"})
    if extra:
        raise _bad("report_source_invalid", f"unknown source field {extra[0]!r}", field=extra[0][:40])
    d = deployment_for(db, user, workspace_id, raw.get("deployment_id"))
    measure, days = raw.get("measure"), raw.get("days", 30)
    if measure not in KPI_MEASURES:
        raise _bad("report_source_invalid", "measure must be one of " + ", ".join(KPI_MEASURES), field="measure")
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
        raise _bad("report_source_invalid", "days must be from 1 to 365", field="days")
    return {"kind": "deployment_kpi", "deployment_id": d.id, "measure": measure, "days": days}, None


register_kind(
    SourceKind(
        "deployment_kpi",
        _normalise_deployment_kpi,
        DeploymentKpiSource,
        scalar=lambda s: s.get("measure") != "drift_status",
    )
)
