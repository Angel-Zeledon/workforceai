"""Core of tracking: experiments, runs, params / tags / metrics, files, caps.

Shared by the native API (``api/tracking.py``) and the MLflow-protocol layer
(``api/tracking_compat.py``), so both enforce the same caps. Every failure is
an :class:`~pycaret_server.errors.ApiError` with a stable code.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import Integer, and_, cast, delete, func, insert, or_, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role, require_run_role
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Experiment,
    Project,
    ProjectMember,
    Run,
    TrackingFile,
    TrackingKV,
    TrackingMetric,
    TrackingRun,
    WorkspaceMember,
)
from pycaret_server.errors import ApiError

SOURCE = "code"
TASK = "tracking"
DEFAULT_PROJECT = "Code runs"
#: Run states a client may end a run in.
END_STATUS = {"succeeded": "succeeded", "failed": "failed", "cancelled": "cancelled"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_MAX_TS_MS = 4_102_444_800_000  # 2100-01-01
_MAX_STEP = 2**53


def now_ms() -> int:
    return int(time.time() * 1000)


def _ms_to_dt(ms: int | None) -> datetime | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(max(0, min(ms, _MAX_TS_MS)) / 1000, tz=UTC)


def utc(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


# --------------------------------------------------------------- validation


def clean_key(key: Any, kind: str) -> str:
    """A param / tag / metric name: 1..N characters, no control characters."""
    limit = get_settings().tracking_max_key_length
    if not isinstance(key, str) or not key.strip() or len(key) > limit or _CONTROL.search(key):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_key_invalid",
            f"a {kind} name must have 1 to {limit} characters and no control characters",
            kind=kind,
            max=limit,
        )
    return key


def clean_name(value: Any, kind: str, limit: int = 256) -> str | None:
    """A run name: optional text without control characters, at most ``limit`` characters."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > limit or _CONTROL.search(value):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_key_invalid",
            f"a {kind} name must have 1 to {limit} characters and no control characters",
            kind=kind,
            max=limit,
        )
    return value.strip() or None


def clean_value(key: str, value: Any, kind: str) -> str:
    s = get_settings()
    limit = s.tracking_max_param_value_length if kind == "param" else s.tracking_max_tag_value_length
    text = "" if value is None else (value if isinstance(value, str) else str(value))
    if "\x00" in text:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_text_invalid",
            f"the {kind} {key} cannot contain a NUL character",
            kind=kind,
            key=key,
        )
    if len(text) > limit:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_value_too_long",
            f"the {kind} {key} is too long (limit {limit} characters)",
            kind=kind,
            key=key,
            max=limit,
        )
    return text


def clean_metric(item: dict[str, Any]) -> tuple[str, float, int, int]:
    """``(key, value, step, ts_ms)`` of one metric entry, or a coded 422."""
    key = clean_key(item.get("key"), "metric")
    raw = item.get("value")
    try:
        if isinstance(raw, str) and (len(raw) > 64 or not raw.isascii()):
            raise ValueError
        value = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        value = math.nan
    if isinstance(raw, bool) or not math.isfinite(value):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_metric_invalid",
            f"the metric {key} needs a finite number as its value",
            key=key,
        )
    step = item.get("step", 0)
    ts = item.get("timestamp", None)
    step = 0 if step is None else step
    if (
        isinstance(step, bool)
        or not isinstance(step, int)
        or not -_MAX_STEP <= step <= _MAX_STEP
        or (ts is not None and (isinstance(ts, bool) or not isinstance(ts, int) or ts < 0))
    ):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_metric_invalid",
            f"the metric {key} needs a whole number as its step and timestamp (milliseconds)",
            key=key,
        )
    return key, value, step, min(ts, _MAX_TS_MS) if ts is not None else now_ms()


def clean_path(path: str) -> str:
    """A file path inside a run: relative, ``/`` separated, no ``..``."""
    ok = (
        isinstance(path, str)
        and 0 < len(path) <= 512
        and not path.startswith("/")
        and "\\" not in path
        and not _CONTROL.search(path)
        and all(seg not in ("", ".", "..") for seg in path.split("/"))
    )
    if not ok:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_file_path_invalid",
            "a file path must be relative, use '/' between folders, have no '..' and be at most 512 characters",
        )
    return path


# ------------------------------------------------------------- experiments


def get_or_create_experiment(
    db: Session, user: Any, project_id: str, name: str
) -> tuple[Experiment, bool]:
    """The tracking experiment ``name`` of a project (created when missing). Needs ``editor``."""
    require_project_role(db, user, project_id, "editor")
    name = (name or "").strip()
    if not name or len(name) > 128 or _CONTROL.search(name):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_key_invalid",
            "an experiment name must have 1 to 128 characters and no control characters",
            kind="experiment",
            max=128,
        )
    exp = db.scalar(
        select(Experiment).where(Experiment.project_id == project_id, Experiment.name == name)
    )
    if exp is not None:
        if exp.task != TASK:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "tracking_experiment_name_taken",
                f"an experiment named {name} already exists in this project and is not a code experiment",
                name=name,
            )
        return exp, False
    project = db.get(Project, project_id)
    assert project is not None
    check_workspace_cap(
        db,
        project.workspace_id,
        "experiments",
        get_settings().tracking_max_experiments_per_workspace,
        select(func.count())
        .select_from(Experiment)
        .join(Project, Project.id == Experiment.project_id)
        .where(Project.workspace_id == project.workspace_id, Experiment.task == TASK),
    )
    exp = Experiment(
        project_id=project_id, name=name, task=TASK, setup_params={}, created_by=user.id
    )
    db.add(exp)
    db.commit()
    db.refresh(exp)
    return exp, True


def experiment_for_write(db: Session, user: Any, experiment_id: str) -> Experiment:
    missing = ApiError(
        status.HTTP_404_NOT_FOUND, "tracking_experiment_not_found", "experiment not found"
    )
    exp = db.get(Experiment, experiment_id)
    if exp is None or exp.task != TASK:
        raise missing
    try:
        require_project_role(db, user, exp.project_id, "editor", not_found="experiment not found")
    except ApiError as err:
        if err.status_code == status.HTTP_404_NOT_FOUND:
            raise missing from err
        raise
    return exp


def workspace_for_user(db: Session, user: Any) -> str:
    """The one workspace a user (or a workspace-bound key) works in, else a coded 400."""
    ids = list(
        db.scalars(select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == user.id))
    )
    if len(ids) == 1:
        return ids[0]
    raise ApiError(
        status.HTTP_400_BAD_REQUEST,
        "tracking_workspace_ambiguous",
        "this account belongs to more than one workspace; use an API key limited to one workspace",
    )


def project_by_name(db: Session, user: Any, workspace_id: str, name: str, *, create: bool) -> Project:
    from pycaret_server.api.project_access import effective_role

    p = db.scalar(select(Project).where(Project.workspace_id == workspace_id, Project.name == name))
    if p is not None and effective_role(db, user, p) is not None:
        return p
    if p is not None:
        # A project the caller cannot see answers exactly like one that does not exist.
        create = False
    if not create:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "tracking_project_not_found",
            f"project {name} not found in this workspace",
            name=name,
        )
    from pycaret_server.api.project_access import require_workspace_writer
    from pycaret_server.billing.account_limits import check_project_create

    require_workspace_writer(user, db, workspace_id)
    check_project_create(db, workspace_id)
    p = Project(
        workspace_id=workspace_id,
        name=name,
        description="Runs logged from code.",
        created_by=user.id,
    )
    db.add(p)
    db.flush()
    db.add(ProjectMember(project_id=p.id, user_id=user.id, role="owner"))
    db.commit()
    db.refresh(p)
    return p


# -------------------------------------------------------------------- runs


def create_run(
    db: Session,
    user: Any,
    exp: Experiment,
    *,
    name: str | None = None,
    start_ms: int | None = None,
) -> tuple[Run, TrackingRun]:
    project = db.get(Project, exp.project_id)
    assert project is not None
    check_workspace_cap(
        db,
        project.workspace_id,
        "runs",
        get_settings().tracking_max_runs_per_workspace,
        select(func.count())
        .select_from(TrackingRun)
        .where(TrackingRun.workspace_id == project.workspace_id),
    )
    started = _ms_to_dt(start_ms) or datetime.now(UTC)
    run = Run(
        experiment_id=exp.id,
        status="running",
        started_at=started,
        created_by=user.id,
        source=SOURCE,
        snapshot={"source": SOURCE},
    )
    db.add(run)
    db.flush()
    tr = TrackingRun(
        run_id=run.id,
        workspace_id=project.workspace_id,
        name=clean_name(name, "run"),
    )
    db.add(tr)
    db.commit()
    db.refresh(run)
    return run, tr


def code_run(db: Session, user: Any, run_id: str, min_role: str) -> tuple[Run, TrackingRun, str]:
    """A run logged from code plus its tracking row and workspace id (404 for any other run)."""
    missing = ApiError(status.HTTP_404_NOT_FOUND, "run_not_found", "run not found")
    try:
        run, _exp, proj = require_run_role(db, user, run_id, min_role)  # type: ignore[arg-type]
    except ApiError as err:
        if err.status_code == status.HTTP_404_NOT_FOUND:
            raise missing from err  # same answer for "no such run" and "not yours"
        raise
    tr = db.get(TrackingRun, run.id) if run.source == SOURCE else None
    if tr is None:
        raise missing
    return run, tr, proj.workspace_id


def lock_tracking_run(db: Session, run_id: str) -> TrackingRun:
    """Re-read the counters row with a row lock, so concurrent batches cannot both pass a cap."""
    tr = db.scalar(select(TrackingRun)
        .where(TrackingRun.run_id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert tr is not None
    return tr


def finish_run(db: Session, run: Run, status_name: str, end_ms: int | None = None) -> Run:
    mapped = END_STATUS.get(status_name)
    if mapped is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_status_invalid",
            f"status must be one of {sorted(END_STATUS)}",
            value=sorted(END_STATUS),
        )
    ended = _ms_to_dt(end_ms) or datetime.now(UTC)
    run.status = mapped
    run.finished_at = ended
    started = utc(run.started_at)
    if started is not None:
        run.duration_ms = max(0.0, (ended - started).total_seconds() * 1000)
    run.metrics_summary = {k: v["value"] for k, v in final_metrics(db, run.id).items()}
    db.commit()
    return run


def reopen_run(db: Session, run: Run) -> None:
    run.status = "running"
    run.finished_at = None
    run.duration_ms = None
    db.commit()


# --------------------------------------------------------------- logging


def log_batch(
    db: Session,
    run_id: str,
    *,
    params: Iterable[tuple[str, Any]] = (),
    tags: Iterable[tuple[str, Any]] = (),
    metrics: Iterable[dict[str, Any]] = (),
) -> dict[str, int]:
    """Log params, tags and metric points of a run in one transaction (all or nothing)."""
    s = get_settings()
    params = list(params)
    tags = list(tags)
    metrics = list(metrics)
    for what, items, cap in (
        ("params", params, s.tracking_max_batch_params),
        ("tags", tags, s.tracking_max_batch_tags),
        ("metrics", metrics, s.tracking_max_batch_metrics),
    ):
        if len(items) > cap:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_batch_too_large",
                f"one request may log at most {cap} {what}",
                what=what,
                max=cap,
            )
    tr = lock_tracking_run(db, run_id)

    if params:
        wanted: dict[str, str] = {}
        for k, v in params:
            key = clean_key(k, "param")
            val = clean_value(key, v, "param")
            if wanted.get(key, val) != val:
                raise _param_conflict(key)
            wanted[key] = val
        existing = dict(
            db.execute(
                select(TrackingKV.key, TrackingKV.value).where(
                    TrackingKV.run_id == run_id,
                    TrackingKV.kind == "param",
                    TrackingKV.key.in_(list(wanted)),
                )
            ).all()
        )
        for key, val in existing.items():
            if wanted[key] != val:
                raise _param_conflict(key)
        fresh = {k: v for k, v in wanted.items() if k not in existing}
        if tr.param_count + len(fresh) > s.tracking_max_params_per_run:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_too_many_params",
                f"a run holds at most {s.tracking_max_params_per_run} params",
                max=s.tracking_max_params_per_run,
            )
        for k, v in fresh.items():
            db.add(TrackingKV(run_id=run_id, kind="param", key=k, value=v))
        tr.param_count += len(fresh)

    if tags:
        wanted_tags = {
            clean_key(k, "tag"): clean_value(str(k), v, "tag") for k, v in tags
        }
        have = {
            row.key: row
            for row in db.scalars(
                select(TrackingKV).where(
                    TrackingKV.run_id == run_id,
                    TrackingKV.kind == "tag",
                    TrackingKV.key.in_(list(wanted_tags)),
                )
            )
        }
        fresh_tags = [k for k in wanted_tags if k not in have]
        if tr.tag_count + len(fresh_tags) > s.tracking_max_tags_per_run:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_too_many_tags",
                f"a run holds at most {s.tracking_max_tags_per_run} tags",
                max=s.tracking_max_tags_per_run,
            )
        for k, v in wanted_tags.items():
            if k in have:
                have[k].value = v
            else:
                db.add(TrackingKV(run_id=run_id, kind="tag", key=k, value=v))
        tr.tag_count += len(fresh_tags)

    if metrics:
        rows = [clean_metric(m) for m in metrics]
        keys = {r[0] for r in rows}
        known = set(
            db.scalars(
                select(TrackingMetric.key)
                .where(TrackingMetric.run_id == run_id, TrackingMetric.key.in_(list(keys)))
                .distinct()
            )
        )
        new_keys = keys - known
        if tr.metric_keys + len(new_keys) > s.tracking_max_metric_keys_per_run:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_too_many_metric_keys",
                f"a run holds at most {s.tracking_max_metric_keys_per_run} different metrics",
                max=s.tracking_max_metric_keys_per_run,
            )
        if tr.metric_points + len(rows) > s.tracking_max_metric_points_per_run:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_too_many_metric_points",
                f"a run holds at most {s.tracking_max_metric_points_per_run} metric points",
                max=s.tracking_max_metric_points_per_run,
            )
        check_workspace_cap(
            db,
            tr.workspace_id,
            "metric_points",
            get_settings().tracking_max_metric_points_per_workspace,
            select(func.coalesce(func.sum(TrackingRun.metric_points), 0)).where(
                TrackingRun.workspace_id == tr.workspace_id
            ),
            adding=len(rows),
        )
        db.execute(
            insert(TrackingMetric),
            [
                {"run_id": run_id, "key": k, "value": v, "step": st, "ts_ms": ts}
                for k, v, st, ts in rows
            ],
        )
        tr.metric_keys += len(new_keys)
        tr.metric_points += len(rows)
        latest = max(rows, key=lambda r: r[3])
        tr.last_metric_key, tr.last_metric_value = latest[0], latest[1]
    db.commit()
    return {"params": len(params), "tags": len(tags), "metrics": len(metrics)}


def _param_conflict(key: str) -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "tracking_param_conflict",
        f"the param {key} was already logged with a different value; params cannot change",
        key=key,
    )


# ---------------------------------------------------------------- reading


def kv_of(db: Session, run_id: str, kind: str) -> dict[str, str]:
    return dict(
        db.execute(
            select(TrackingKV.key, TrackingKV.value)
            .where(TrackingKV.run_id == run_id, TrackingKV.kind == kind)
            .order_by(TrackingKV.key)
        ).all()
    )


def final_metrics(db: Session, run_id: str) -> dict[str, dict[str, Any]]:
    """Last value of every metric (highest step, then latest logged)."""
    mx = (
        select(TrackingMetric.key.label("k"), func.max(TrackingMetric.step).label("s"))
        .where(TrackingMetric.run_id == run_id)
        .group_by(TrackingMetric.key)
        .subquery()
    )
    rows = db.execute(
        select(
            TrackingMetric.id,
            TrackingMetric.key,
            TrackingMetric.value,
            TrackingMetric.step,
            TrackingMetric.ts_ms,
        )
        .join(mx, and_(TrackingMetric.key == mx.c.k, TrackingMetric.step == mx.c.s))
        .where(TrackingMetric.run_id == run_id)
    ).all()
    best: dict[str, Any] = {}
    for rid, key, value, step, ts in rows:
        if key not in best or rid > best[key][0]:
            best[key] = (rid, value, step, ts)
    return {
        k: {"value": v[1], "step": v[2], "timestamp": v[3]} for k, v in sorted(best.items())
    }


def metric_history(
    db: Session, run_id: str, key: str | None = None, max_points: int = 1000
) -> dict[str, list[dict[str, Any]]]:
    """Points of one metric (or all) ordered by step, at most about ``max_points`` per metric.

    The thinning happens in SQL (a stride over the row number, the last point always kept),
    so a metric with 100 000 points is never loaded whole.
    """
    base = select(
        TrackingMetric.key.label("k"),
        TrackingMetric.step.label("step"),
        TrackingMetric.value.label("value"),
        TrackingMetric.ts_ms.label("ts"),
        func.row_number()
        .over(
            partition_by=TrackingMetric.key,
            order_by=(TrackingMetric.step, TrackingMetric.id),
        )
        .label("rn"),
        func.count().over(partition_by=TrackingMetric.key).label("cnt"),
    ).where(TrackingMetric.run_id == run_id)
    if key is not None:
        base = base.where(TrackingMetric.key == key)
    sub = base.subquery()
    m = max(2, max_points)
    stride = cast((sub.c.cnt - 1 + (m - 2)) // (m - 1), Integer)  # ceil((cnt - 1) / (m - 1))
    q = (
        select(sub.c.k, sub.c.step, sub.c.value, sub.c.ts)
        .where(
            or_(
                sub.c.cnt <= m,
                sub.c.rn == sub.c.cnt,
                ((sub.c.rn - 1) % stride) == 0,
            )
        )
        .order_by(sub.c.k, sub.c.rn)
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for k, step, value, ts in db.execute(q):
        out.setdefault(k, []).append({"step": step, "value": value, "timestamp": ts})
    return out


def thin(points: list[Any], limit: int) -> list[Any]:
    """Evenly pick at most ``limit`` points, always keeping the first and the last."""
    n = len(points)
    if limit < 2 or n <= limit:
        return points
    idx = {round(i * (n - 1) / (limit - 1)) for i in range(limit)}
    return [points[i] for i in sorted(idx)]


def files_of(db: Session, run_id: str) -> list[TrackingFile]:
    return list(
        db.scalars(
            select(TrackingFile).where(TrackingFile.run_id == run_id).order_by(TrackingFile.name)
        )
    )


def file_view(f: TrackingFile) -> dict[str, Any]:
    return {
        "name": f.name,
        "size_bytes": f.size_bytes,
        "sha256": f.sha256,
        "content_type": f.content_type,
        "created_at": f.created_at,
    }


def run_view(db: Session, run: Run, tr: TrackingRun, *, detail: bool = True) -> dict[str, Any]:
    exp = db.get(Experiment, run.experiment_id)
    out: dict[str, Any] = {
        "id": run.id,
        "experiment_id": run.experiment_id,
        "experiment_name": exp.name if exp else None,
        "project_id": exp.project_id if exp else None,
        "workspace_id": tr.workspace_id,
        "name": tr.name,
        "status": run.status,
        "source": SOURCE,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration_ms": run.duration_ms,
        "created_by": run.created_by,
        "created_at": run.created_at,
        "counts": {
            "params": tr.param_count,
            "tags": tr.tag_count,
            "metrics": tr.metric_keys,
            "metric_points": tr.metric_points,
            "files": tr.file_count,
            "file_bytes": tr.file_bytes,
        },
    }
    if detail:
        out["params"] = kv_of(db, run.id, "param")
        out["tags"] = kv_of(db, run.id, "tag")
        out["metrics"] = final_metrics(db, run.id)
        out["files"] = [file_view(f) for f in files_of(db, run.id)]
    return out


def compare(db: Session, runs: list[tuple[Run, TrackingRun]]) -> dict[str, Any]:
    """Params diff + final metrics + overlaid series of several runs."""
    views = []
    for run, tr in runs:
        views.append(
            {
                "id": run.id,
                "name": tr.name,
                "status": run.status,
                "params": kv_of(db, run.id, "param"),
                "metrics": final_metrics(db, run.id),
                "series": metric_history(db, run.id, max_points=500),
            }
        )
    keys = sorted({k for v in views for k in v["params"]})
    params = []
    for k in keys:
        values = [v["params"].get(k) for v in views]
        params.append({"key": k, "values": values, "differs": len(set(values)) > 1})
    metric_keys = sorted({k for v in views for k in v["metrics"]})
    metrics = [
        {
            "key": k,
            "values": [
                v["metrics"][k]["value"] if k in v["metrics"] else None for v in views
            ],
        }
        for k in metric_keys
    ]
    return {
        "runs": [{"id": v["id"], "name": v["name"], "status": v["status"]} for v in views],
        "params": params,
        "metrics": metrics,
        "series": {
            k: [v["series"].get(k, []) for v in views]
            for k in sorted({k for v in views for k in v["series"]})
        },
    }


# ----------------------------------------------------------------- workspace caps


def plan_scale(db: Session, workspace_id: str) -> float:
    """Share of the tracking caps a workspace gets: a tenth on the hosted free plan."""
    from pycaret_server.billing.plans import effective_plan
    from pycaret_server.db import Workspace

    ws = db.get(Workspace, workspace_id)
    if ws is not None and get_settings().billing_enabled and effective_plan(ws) in ("evaluation", "free"):
        return 0.1
    return 1.0


def check_workspace_cap(
    db: Session, workspace_id: str, what: str, base_cap: int, count_query: Any, adding: int = 1
) -> None:
    """422 ``tracking_workspace_limit`` when ``count_query`` + ``adding`` would pass the plan-aware cap."""
    cap = max(1, int(base_cap * plan_scale(db, workspace_id)))
    used = int(db.scalar(count_query) or 0)
    if used + adding > cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_workspace_limit",
            f"this workspace reached its limit of {cap} {what} for runs logged from code",
            what=what,
            max=cap,
        )


def workspace_tracking_bytes(db: Session, workspace_id: str) -> int:
    """Files and model blobs of a workspace (always counted, billing on or off)."""
    return int(
        db.scalar(
            select(func.coalesce(func.sum(TrackingRun.file_bytes), 0)).where(
                TrackingRun.workspace_id == workspace_id
            )
        )
        or 0
    )


def check_workspace_bytes(db: Session, workspace_id: str, adding: int) -> None:
    """Refuse bytes over the workspace ceiling (a safe default even without a plan)."""
    cap = int(get_settings().tracking_max_bytes_per_workspace * plan_scale(db, workspace_id))
    if workspace_tracking_bytes(db, workspace_id) + adding > cap:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "tracking_workspace_bytes_limit",
            "this workspace reached the storage limit for files logged from code",
            max_mb=cap // (1024 * 1024),
        )


# ----------------------------------------------------------------- files


def file_cap(db: Session, workspace_id: str) -> int:
    """Largest file this workspace may upload now: server cap, plan dataset cap, storage left."""
    from pycaret_server.billing.plans import download_byte_cap

    cap = get_settings().tracking_max_file_bytes
    plan_cap = download_byte_cap(db, workspace_id)
    return cap if plan_cap is None else min(cap, plan_cap)


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def purge_run_files(db: Session, *, experiment_ids: list[str] | None = None,
                    project_ids: list[str] | None = None) -> list[str]:
    """Object-store URIs of the files of the given experiments / projects (call before deleting)."""
    q = (
        select(TrackingFile.uri)
        .join(Run, Run.id == TrackingFile.run_id)
        .join(Experiment, Experiment.id == Run.experiment_id)
    )
    if experiment_ids is not None:
        q = q.where(Experiment.id.in_(experiment_ids))
    if project_ids is not None:
        q = q.where(Experiment.project_id.in_(project_ids))
    return list(db.scalars(q))


def delete_rows_of_runs(db: Session, run_ids: list[str]) -> None:
    """Remove tracking rows by hand (SQLite does not cascade foreign keys)."""
    if not run_ids:
        return
    for model in (TrackingMetric, TrackingKV, TrackingFile, TrackingRun):
        db.execute(delete(model).where(model.run_id.in_(run_ids)))
