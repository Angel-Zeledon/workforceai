"""Cost views: totals and breakdowns over a period, a daily series, a CSV export."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import String, cast, func, literal, select
from sqlalchemy.orm import Session

from pycaret_server.db import CostUsage, Experiment, Project, User

GROUPS = ("kind", "project", "experiment", "user", "target", "day", "month")
MAX_RANGE_DAYS = 800
_CSV_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def parse_range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    """Default: the current month so far. Naive datetimes are UTC."""
    now = datetime.now(UTC)
    end = (end if end is None or end.tzinfo else end.replace(tzinfo=UTC)) or now + timedelta(seconds=1)
    start = start if start is None or start.tzinfo else start.replace(tzinfo=UTC)
    if start is None:
        start = datetime(now.year, now.month, 1, tzinfo=UTC)
    return start, end


def _filters(
    workspace_id: str, start: datetime, end: datetime, *, project_id: str | None = None,
    experiment_id: str | None = None, user_id: str | None = None, kind: str | None = None,
) -> list[Any]:
    conds: list[Any] = [
        CostUsage.workspace_id == workspace_id, CostUsage.ended_at >= start, CostUsage.ended_at < end
    ]
    if project_id:
        conds.append(CostUsage.project_id == project_id)
    if experiment_id:
        conds.append(CostUsage.experiment_id == experiment_id)
    if user_id:
        conds.append(CostUsage.user_id == user_id)
    if kind:
        conds.append(CostUsage.subject_kind == kind)
    return conds


def _group_expr(group: str):
    if group == "day":
        # ISO date text works on SQLite and Postgres without dialect functions.
        return func.substr(cast(CostUsage.ended_at, String), 1, 10)
    if group == "month":
        return func.substr(cast(CostUsage.ended_at, String), 1, 7)
    return {
        "kind": CostUsage.subject_kind,
        "project": CostUsage.project_id,
        "experiment": CostUsage.experiment_id,
        "user": CostUsage.user_id,
        "target": CostUsage.target,
    }[group]


def _names(db: Session, group: str, keys: list[str]) -> dict[str, str]:
    if not keys:
        return {}
    if group == "project":
        return {r.id: r.name for r in db.scalars(select(Project).where(Project.id.in_(keys)))}
    if group == "experiment":
        return {r.id: r.name for r in db.scalars(select(Experiment).where(Experiment.id.in_(keys)))}
    if group == "user":
        return {r.id: (r.display_name or r.email) for r in db.scalars(select(User).where(User.id.in_(keys)))}
    return {}


def llm_by(db: Session, workspace_id: str, start: datetime, end: datetime, group: str,
           user_id: str | None = None) -> list[dict[str, Any]]:
    """Gateway spend grouped like the compute breakdown (kind collapses to one ``llm`` row)."""
    from pycaret_server.llm_endpoints.models import LlmUsage

    col = {
        "user": LlmUsage.user_id,
        "day": func.substr(cast(LlmUsage.created_at, String), 1, 10),
        "month": func.substr(cast(LlmUsage.created_at, String), 1, 7),
    }.get(group)
    q = select(
        col if col is not None else literal("llm"),
        func.coalesce(func.sum(LlmUsage.cost_micro), 0),
        func.coalesce(func.sum(LlmUsage.input_tokens), 0),
        func.coalesce(func.sum(LlmUsage.output_tokens), 0),
        func.count(),
    ).where(LlmUsage.workspace_id == workspace_id, LlmUsage.created_at >= start, LlmUsage.created_at < end)
    if user_id:
        q = q.where(LlmUsage.user_id == user_id)
    if col is not None:
        q = q.group_by(col)
    return [
        {"key": r[0] or "", "llm_cost": int(r[1]) / 1e6, "input_tokens": int(r[2]),
         "output_tokens": int(r[3]), "calls": int(r[4])}
        for r in db.execute(q)
    ]


def summary(
    db: Session, workspace_id: str, *, start: datetime, end: datetime, group_by: str = "kind",
    project_id: str | None = None, experiment_id: str | None = None, user_id: str | None = None,
    kind: str | None = None, currency: str = "USD",
) -> dict[str, Any]:
    """Totals and one row per ``group_by`` key. LLM gateway cost is a separate column."""
    conds = _filters(workspace_id, start, end, project_id=project_id, experiment_id=experiment_id,
                     user_id=user_id, kind=kind)
    gexpr = _group_expr(group_by)
    rows = db.execute(
        select(
            gexpr,
            func.coalesce(func.sum(CostUsage.cost_micro), 0),
            func.coalesce(func.sum(CostUsage.cpu_hours), 0.0),
            func.coalesce(func.sum(CostUsage.gpu_hours), 0.0),
            func.coalesce(func.sum(CostUsage.mem_gb_hours), 0.0),
            func.coalesce(func.sum(CostUsage.seconds), 0.0),
            func.count(),
        ).where(*conds).group_by(gexpr)
    ).all()
    data: dict[str, dict[str, Any]] = {}
    for key, c, cpu, gpu, mem, sec, n in rows:
        k = key or ""
        data[k] = {"key": k, "cost": int(c) / 1e6, "cpu_hours": float(cpu), "gpu_hours": float(gpu),
                   "mem_gb_hours": float(mem), "seconds": float(sec), "records": int(n),
                   "llm_cost": 0.0, "input_tokens": 0, "output_tokens": 0, "llm_calls": 0}
    include_llm = (kind in (None, "llm")) and not (project_id or experiment_id)
    if include_llm and group_by in ("kind", "user", "day", "month"):
        for r in llm_by(db, workspace_id, start, end, group_by, user_id):
            if r["calls"] == 0 and not r["llm_cost"]:
                continue
            d = data.setdefault(
                r["key"], {"key": r["key"], "cost": 0.0, "cpu_hours": 0.0, "gpu_hours": 0.0,
                           "mem_gb_hours": 0.0, "seconds": 0.0, "records": 0, "llm_cost": 0.0,
                           "input_tokens": 0, "output_tokens": 0, "llm_calls": 0},
            )
            d["llm_cost"] += r["llm_cost"]
            d["input_tokens"] += r["input_tokens"]
            d["output_tokens"] += r["output_tokens"]
            d["llm_calls"] += r["calls"]
    names = _names(db, group_by, [k for k in data if k])
    items = []
    for d in data.values():
        d["name"] = names.get(d["key"]) or d["key"] or None
        d["total"] = round(d["cost"] + d["llm_cost"], 6)
        items.append(d)
    items.sort(key=lambda r: (-r["total"], r["key"]) if group_by not in ("day", "month") else (r["key"], 0))
    return {
        "start": start,
        "end": end,
        "group_by": group_by,
        "currency": currency,
        "llm_currency": "USD",
        "total": round(sum(i["total"] for i in items), 6),
        "compute_total": round(sum(i["cost"] for i in items), 6),
        "llm_total": round(sum(i["llm_cost"] for i in items), 6),
        "cpu_hours": sum(i["cpu_hours"] for i in items),
        "gpu_hours": sum(i["gpu_hours"] for i in items),
        "mem_gb_hours": sum(i["mem_gb_hours"] for i in items),
        "items": items,
    }


def csv_safe(value: Any) -> Any:
    """Neutralise spreadsheet formulas in text cells (CSV injection)."""
    if isinstance(value, str) and value.startswith(_CSV_DANGEROUS):
        return "'" + value
    return value


def export_csv(db: Session, workspace_id: str, *, start: datetime, end: datetime,
               project_id: str | None = None, experiment_id: str | None = None,
               user_id: str | None = None, kind: str | None = None) -> str:
    """One row per usage slice, then one row per day and user of LLM gateway spend."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["date", "kind", "subject_id", "project", "experiment", "user", "target", "run_id",
                "seconds", "cpu_hours", "gpu_hours", "mem_gb_hours", "cost", "currency", "source"])
    rows = db.scalars(
        select(CostUsage).where(*_filters(workspace_id, start, end, project_id=project_id,
                                          experiment_id=experiment_id, user_id=user_id, kind=kind))
        .order_by(CostUsage.ended_at, CostUsage.id)
    ).all()
    pn = _names(db, "project", sorted({r.project_id for r in rows if r.project_id}))
    en = _names(db, "experiment", sorted({r.experiment_id for r in rows if r.experiment_id}))
    un = _names(db, "user", sorted({r.user_id for r in rows if r.user_id}))
    for r in rows:
        ended = r.ended_at if r.ended_at.tzinfo else r.ended_at.replace(tzinfo=UTC)
        w.writerow([
            ended.strftime("%Y-%m-%d"), r.subject_kind, r.subject_id,
            csv_safe(pn.get(r.project_id or "", r.project_id or "")),
            csv_safe(en.get(r.experiment_id or "", r.experiment_id or "")),
            csv_safe(un.get(r.user_id or "", r.user_id or "")), csv_safe(r.target), r.run_id or "",
            round(r.seconds, 3), round(r.cpu_hours, 6), round(r.gpu_hours, 6),
            round(r.mem_gb_hours, 6), round(r.cost_micro / 1e6, 6), r.currency, r.source,
        ])
    if kind in (None, "llm") and not (project_id or experiment_id):
        from pycaret_server.llm_endpoints.models import LlmUsage

        day = func.substr(cast(LlmUsage.created_at, String), 1, 10)
        q = select(day, LlmUsage.user_id, func.coalesce(func.sum(LlmUsage.cost_micro), 0),
                   func.coalesce(func.sum(LlmUsage.input_tokens + LlmUsage.output_tokens), 0)).where(
            LlmUsage.workspace_id == workspace_id, LlmUsage.created_at >= start, LlmUsage.created_at < end
        )
        if user_id:
            q = q.where(LlmUsage.user_id == user_id)
        llm_rows = db.execute(q.group_by(day, LlmUsage.user_id).order_by(day)).all()
        llm_users = _names(db, "user", sorted({r[1] for r in llm_rows if r[1]}))
        for d, uid, cost, toks in llm_rows:
            w.writerow([d, "llm", "", "", "", csv_safe(llm_users.get(uid or "", uid or "")),
                        "gateway", "", "", "", "", toks, round(int(cost) / 1e6, 6), "USD", "gateway"])
    return out.getvalue()


def run_cost(db: Session, run_id: str) -> dict[str, Any]:
    """What a run cost: its trials' usage summed, with a line per trial."""
    rows = db.scalars(select(CostUsage).where(CostUsage.run_id == run_id, CostUsage.subject_kind == "trial")).all()
    return {
        "run_id": run_id,
        "cost": round(sum(r.cost_micro for r in rows) / 1e6, 6),
        "currency": rows[0].currency if rows else "USD",
        "cpu_hours": sum(r.cpu_hours for r in rows),
        "gpu_hours": sum(r.gpu_hours for r in rows),
        "mem_gb_hours": sum(r.mem_gb_hours for r in rows),
        "seconds": sum(r.seconds for r in rows),
        "trials": [
            {"trial_id": r.subject_id, "cost": round(r.cost_micro / 1e6, 6), "seconds": r.seconds,
             "cpu_hours": r.cpu_hours, "gpu_hours": r.gpu_hours, "target": r.target, "source": r.source}
            for r in rows
        ],
        "priced": any(r.cost_micro for r in rows),
    }


def deployment_cost(db: Session, deployment_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Serving cost of one deployment: total, this month, last 30 days and per-day series."""
    now = now or datetime.now(UTC)
    rows = db.scalars(
        select(CostUsage).where(CostUsage.subject_kind == "deployment", CostUsage.subject_id == deployment_id)
        .order_by(CostUsage.bucket)
    ).all()
    month = now.strftime("%Y-%m")
    since = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    return {
        "deployment_id": deployment_id,
        "total": round(sum(r.cost_micro for r in rows) / 1e6, 6),
        "this_month": round(sum(r.cost_micro for r in rows if r.bucket.startswith(month)) / 1e6, 6),
        "last_30_days": round(sum(r.cost_micro for r in rows if r.bucket >= since) / 1e6, 6),
        "hours": round(sum(r.seconds for r in rows) / 3600.0, 3),
        "currency": rows[0].currency if rows else "USD",
        "days": [{"date": r.bucket, "cost": round(r.cost_micro / 1e6, 6), "seconds": r.seconds} for r in rows[-62:]],
        "priced": any(r.cost_micro for r in rows),
    }
