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
    TrackingExperiment,
    TrackingFile,
    TrackingInput,
    TrackingKV,
    TrackingLoggedModel,
    TrackingMetric,
    TrackingMetricLatest,
    TrackingModelFile,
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


def jv(v: float | None) -> float | str | None:
    """JSON form of a stored metric value: NULL is NaN; NaN and infinities travel as strings."""
    if v is None:
        return "NaN"
    if isinstance(v, float) and not math.isfinite(v):
        return "NaN" if math.isnan(v) else ("Infinity" if v > 0 else "-Infinity")
    return v


def _db_value(v: float) -> float | None:
    return None if math.isnan(v) else v


def clean_metric(item: dict[str, Any]) -> tuple[str, float, int, int]:
    """``(key, value, step, ts_ms)`` of one metric entry, or a coded 422."""
    key = clean_key(item.get("key"), "metric")
    raw = item.get("value")
    try:
        if isinstance(raw, str) and (len(raw) > 64 or not raw.isascii()):
            raise ValueError
        value = float(raw)  # type: ignore[arg-type]
        bad = isinstance(raw, bool) or (raw is None)
    except (TypeError, ValueError, OverflowError):
        bad = True
        value = math.nan
    # NaN and +-Infinity are real values (a diverged loss): kept as sent, shown as NaN / Infinity.
    if bad:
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
    require_live_experiment(db, exp)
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
        limit_field="max_tracking_runs",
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
    require_live_run(tr)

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
                {"run_id": run_id, "key": k, "value": _db_value(v), "step": st, "ts_ms": ts}
                for k, v, st, ts in rows
            ],
        )
        tr.metric_keys += len(new_keys)
        tr.metric_points += len(rows)
        latest = max(rows, key=lambda r: r[3])
        tr.last_metric_key, tr.last_metric_value = latest[0], _db_value(latest[1])
        _update_latest(db, run_id, rows)
    db.commit()
    if metrics:
        from pycaret_server.tracking import alerts

        alerts.evaluate(run_id, {str(m.get("key")) for m in metrics})
    return {"params": len(params), "tags": len(tags), "metrics": len(metrics)}


def _update_latest(db: Session, run_id: str, rows: list[tuple[str, float, int, int]]) -> None:
    """Keep ``tracking_metric_latest`` on the highest step of each key (a tie: the later point)."""
    best: dict[str, tuple[str, float, int, int]] = {}
    for row in rows:  # rows are in logging order, so a later point wins a tie
        if row[0] not in best or row[2] >= best[row[0]][2]:
            best[row[0]] = row
    have = {
        m.key: m
        for m in db.scalars(
            select(TrackingMetricLatest).where(
                TrackingMetricLatest.run_id == run_id, TrackingMetricLatest.key.in_(list(best))
            )
        )
    }
    for key, (_k, value, step, ts) in best.items():
        cur = have.get(key)
        if cur is None:
            db.add(TrackingMetricLatest(run_id=run_id, key=key, value=_db_value(value), step=step, ts_ms=ts))
        elif step >= cur.step:
            cur.value, cur.step, cur.ts_ms = _db_value(value), step, ts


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
    rows = db.execute(
        select(
            TrackingMetricLatest.key,
            TrackingMetricLatest.value,
            TrackingMetricLatest.step,
            TrackingMetricLatest.ts_ms,
        )
        .where(TrackingMetricLatest.run_id == run_id)
        .order_by(TrackingMetricLatest.key)
    ).all()
    if rows or not db.scalar(
        select(func.count()).select_from(TrackingMetric).where(TrackingMetric.run_id == run_id)
    ):
        return {k: {"value": jv(v), "step": st, "timestamp": ts} for k, v, st, ts in rows}
    return _final_metrics_from_points(db, run_id)


def latest_metrics_of(db: Session, run_ids: list[str]) -> dict[str, dict[str, float]]:
    """``{run_id: {key: last value}}`` for many runs in one query."""
    out: dict[str, dict[str, float]] = {rid: {} for rid in run_ids}
    if not run_ids:
        return out
    for rid, key, value in db.execute(
        select(TrackingMetricLatest.run_id, TrackingMetricLatest.key, TrackingMetricLatest.value)
        .where(TrackingMetricLatest.run_id.in_(run_ids))
    ):
        out[rid][key] = value
    return out


def kv_of_many(db: Session, run_ids: list[str], kind: str) -> dict[str, dict[str, str]]:
    """``{run_id: {key: value}}`` of params or tags of many runs in one query."""
    out: dict[str, dict[str, str]] = {rid: {} for rid in run_ids}
    if not run_ids:
        return out
    for rid, key, value in db.execute(
        select(TrackingKV.run_id, TrackingKV.key, TrackingKV.value).where(
            TrackingKV.run_id.in_(run_ids), TrackingKV.kind == kind
        )
    ):
        out[rid][key] = jv(value)  # type: ignore[assignment]
    return out


def _final_metrics_from_points(db: Session, run_id: str) -> dict[str, dict[str, Any]]:
    """Fallback for points logged before ``tracking_metric_latest`` existed."""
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
        k: {"value": jv(v[1]), "step": v[2], "timestamp": v[3]} for k, v in sorted(best.items())
    }


def metric_points_page(
    db: Session, run_id: str, key: str, offset: int, limit: int
) -> list[dict[str, Any]]:
    """Exact points of one metric ordered by step then logging order: ``limit`` rows from ``offset``."""
    rows = db.execute(
        select(TrackingMetric.step, TrackingMetric.value, TrackingMetric.ts_ms)
        .where(TrackingMetric.run_id == run_id, TrackingMetric.key == key)
        .order_by(TrackingMetric.step, TrackingMetric.id)
        .offset(max(0, offset))
        .limit(max(1, limit))
    ).all()
    return [{"step": st, "value": jv(v), "timestamp": ts} for st, v, ts in rows]


def metric_history(
    db: Session,
    run_id: str,
    key: str | None = None,
    max_points: int = 1000,
    start_step: int | None = None,
    end_step: int | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Points of one metric (or all) ordered by step, at most about ``max_points`` per metric.

    ``start_step`` / ``end_step`` (inclusive) cut the range before thinning.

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
    if start_step is not None:
        base = base.where(TrackingMetric.step >= start_step)
    if end_step is not None:
        base = base.where(TrackingMetric.step <= end_step)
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
        out.setdefault(k, []).append({"step": step, "value": jv(value), "timestamp": ts})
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
        "parent_run_id": tr.parent_run_id,
        "notes": tr.notes,
        "deleted": tr.deleted_at is not None,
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
        out["children"] = children_count(db, run.id)
        out["inputs"] = inputs_of(db, run.id)
        out["models"] = models_of_run(db, run.id)
    return out


def compare(
    db: Session, runs: list[tuple[Run, TrackingRun]], *, max_points: int = 500
) -> dict[str, Any]:
    """Params diff + final metrics + overlaid series of several runs."""
    views = []
    for run, tr in runs:
        views.append(
            {
                "id": run.id,
                "name": tr.name,
                "status": run.status,
                "started_at": run.started_at,
                "duration_ms": run.duration_ms,
                "parent_run_id": tr.parent_run_id,
                "params": kv_of(db, run.id, "param"),
                "metrics": final_metrics(db, run.id),
                "series": metric_history(db, run.id, max_points=max_points),
                "confusion_matrices": [
                    f.name.removeprefix("confusion_matrices/")
                    for f in files_of(db, run.id)
                    if f.name.startswith("confusion_matrices/") and f.name.endswith(".json")
                ],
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
        "runs": [
            {
                k: v[k]
                for k in (
                    "id",
                    "name",
                    "status",
                    "started_at",
                    "duration_ms",
                    "parent_run_id",
                    "confusion_matrices",
                )
            }
            for v in views
        ],
        "system_metrics": sorted(
            {k for v in views for k in v["metrics"] if k.startswith("system/")}
        ),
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


def workspace_cap(db: Session, workspace_id: str, limit_field: str | None, base_cap: int) -> int:
    """The plan-aware cap: the scaled server cap, and the evaluation limit when one is set."""
    cap = max(1, int(base_cap * plan_scale(db, workspace_id)))
    if limit_field:
        from pycaret_server.billing.plans import _workspace_limits

        _plan, limits = _workspace_limits(db, workspace_id)
        value = getattr(limits, limit_field, None) if limits is not None else None
        if value is not None:
            cap = min(cap, int(value))
    return cap


def workspace_imports_today(db: Session, workspace_id: str) -> int:
    """Imports started in the last 24 hours (the window the per-day cap uses)."""
    from datetime import timedelta

    from pycaret_server.db.models import TrackingImport

    since = datetime.now(UTC) - timedelta(days=1)
    return int(
        db.scalar(
            select(func.count())
            .select_from(TrackingImport)
            .where(TrackingImport.workspace_id == workspace_id, TrackingImport.created_at >= since)
        )
        or 0
    )


def workspace_run_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(TrackingRun)
            .where(TrackingRun.workspace_id == workspace_id)
        )
        or 0
    )


def check_workspace_cap(
    db: Session,
    workspace_id: str,
    what: str,
    base_cap: int,
    count_query: Any,
    adding: int = 1,
    *,
    limit_field: str | None = None,
) -> None:
    """422 ``tracking_workspace_limit`` when ``count_query`` + ``adding`` would pass the plan-aware cap."""
    cap = workspace_cap(db, workspace_id, limit_field, base_cap)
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
    run_bytes = db.scalar(
        select(func.coalesce(func.sum(TrackingRun.file_bytes), 0)).where(
            TrackingRun.workspace_id == workspace_id
        )
    )
    model_bytes = db.scalar(
        select(func.coalesce(func.sum(TrackingLoggedModel.file_bytes), 0)).where(
            TrackingLoggedModel.workspace_id == workspace_id
        )
    )
    return int(run_bytes or 0) + int(model_bytes or 0)


def check_workspace_bytes(db: Session, workspace_id: str, adding: int) -> None:
    """Refuse bytes over the workspace ceiling (a safe default even without a plan)."""
    cap = workspace_cap(
        db, workspace_id, "max_tracking_bytes", get_settings().tracking_max_bytes_per_workspace
    )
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
    mq = select(TrackingModelFile.uri).join(
        TrackingLoggedModel, TrackingLoggedModel.id == TrackingModelFile.model_id
    ).join(Experiment, Experiment.id == TrackingLoggedModel.experiment_id)
    if experiment_ids is not None:
        mq = mq.where(Experiment.id.in_(experiment_ids))
    if project_ids is not None:
        mq = mq.where(Experiment.project_id.in_(project_ids))
    return list(db.scalars(q)) + list(db.scalars(mq))


def delete_rows_of_runs(db: Session, run_ids: list[str]) -> None:
    """Remove tracking rows by hand (SQLite does not cascade foreign keys)."""
    if not run_ids:
        return
    from sqlalchemy import update

    db.execute(
        update(TrackingRun)
        .where(TrackingRun.parent_run_id.in_(run_ids))
        .values(parent_run_id=None)
    )
    db.execute(
        update(TrackingLoggedModel)
        .where(TrackingLoggedModel.run_id.in_(run_ids))
        .values(run_id=None)
    )
    for model in (
        TrackingMetric,
        TrackingMetricLatest,
        TrackingInput,
        TrackingKV,
        TrackingFile,
        TrackingRun,
    ):
        db.execute(delete(model).where(model.run_id.in_(run_ids)))


def delete_rows_of_experiments(db: Session, experiment_ids: list[str]) -> None:
    """Remove logged models and experiment tags by hand (SQLite does not cascade)."""
    if not experiment_ids:
        return
    from sqlalchemy import update

    from pycaret_server.db import RegisteredModelVersion

    model_ids = list(
        db.scalars(
            select(TrackingLoggedModel.id).where(
                TrackingLoggedModel.experiment_id.in_(experiment_ids)
            )
        )
    )
    if model_ids:
        db.execute(
            update(RegisteredModelVersion)
            .where(RegisteredModelVersion.logged_model_id.in_(model_ids))
            .values(logged_model_id=None)
        )
        db.execute(delete(TrackingModelFile).where(TrackingModelFile.model_id.in_(model_ids)))
        db.execute(delete(TrackingLoggedModel).where(TrackingLoggedModel.id.in_(model_ids)))
    db.execute(
        delete(TrackingExperiment).where(TrackingExperiment.experiment_id.in_(experiment_ids))
    )


# ------------------------------------------------------------ experiments (meta)


def experiment_meta(db: Session, exp: Experiment, *, create: bool = False) -> TrackingExperiment | None:
    """Tags / lifecycle row of a tracking experiment (made on first write)."""
    meta = db.get(TrackingExperiment, exp.id)
    if meta is None and create:
        project = db.get(Project, exp.project_id)
        assert project is not None
        meta = TrackingExperiment(experiment_id=exp.id, workspace_id=project.workspace_id, tags={})
        db.add(meta)
        db.flush()
    return meta


def experiment_is_deleted(db: Session, exp: Experiment) -> bool:
    meta = db.get(TrackingExperiment, exp.id)
    return meta is not None and meta.deleted_at is not None


def require_live_experiment(db: Session, exp: Experiment) -> None:
    if experiment_is_deleted(db, exp):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_experiment_deleted",
            "this experiment is deleted; restore it before logging to it",
        )


def set_experiment_tags(db: Session, exp: Experiment, tags: dict[str, Any]) -> dict[str, str]:
    """Merge tags into an experiment (a ``None`` value removes the tag)."""
    meta = experiment_meta(db, exp, create=True)
    assert meta is not None
    current = dict(meta.tags or {})
    for k, v in tags.items():
        key = clean_key(k, "tag")
        if v is None:
            current.pop(key, None)
        else:
            current[key] = clean_value(key, v, "tag")
    cap = get_settings().tracking_max_experiment_tags
    if len(current) > cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_too_many_tags",
            f"a run holds at most {cap} tags",
            max=cap,
        )
    meta.tags = current
    db.commit()
    return current


def rename_experiment(db: Session, exp: Experiment, name: str) -> None:
    name = (name or "").strip()
    if not name or len(name) > 128 or _CONTROL.search(name):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_key_invalid",
            "an experiment name must have 1 to 128 characters and no control characters",
            kind="experiment",
            max=128,
        )
    clash = db.scalar(
        select(Experiment.id).where(
            Experiment.project_id == exp.project_id, Experiment.name == name, Experiment.id != exp.id
        )
    )
    if clash is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_experiment_name_taken",
            f"an experiment named {name} already exists in this project and is not a code experiment",
            name=name,
        )
    exp.name = name
    db.commit()


def set_experiment_deleted(db: Session, exp: Experiment, deleted: bool) -> None:
    meta = experiment_meta(db, exp, create=True)
    assert meta is not None
    meta.deleted_at = datetime.now(UTC) if deleted else None
    db.commit()


def experiment_view(db: Session, exp: Experiment, runs: int | None = None) -> dict[str, Any]:
    meta = db.get(TrackingExperiment, exp.id)
    out: dict[str, Any] = {
        "id": exp.id,
        "project_id": exp.project_id,
        "name": exp.name,
        "description": exp.description,
        "tags": dict((meta.tags if meta else None) or {}),
        "deleted": bool(meta and meta.deleted_at),
        "created_at": exp.created_at,
        "updated_at": exp.updated_at,
    }
    if runs is not None:
        out["runs"] = runs
    return out


def experiment_for_read(db: Session, user: Any, experiment_id: str) -> Experiment:
    missing = ApiError(
        status.HTTP_404_NOT_FOUND, "tracking_experiment_not_found", "experiment not found"
    )
    exp = db.get(Experiment, experiment_id)
    if exp is None or exp.task != TASK:
        raise missing
    try:
        require_project_role(db, user, exp.project_id, "viewer", not_found="experiment not found")
    except ApiError as err:
        if err.status_code == status.HTTP_404_NOT_FOUND:
            raise missing from err
        raise
    return exp


def readable_experiment_ids(
    db: Session, user: Any, workspace_id: str, project_id: str | None = None
) -> list[str]:
    """Tracking experiments of a workspace (or one project) the caller may read."""
    from pycaret_server.api.project_access import visible_project_ids

    q = (
        select(Experiment.id)
        .join(Project, Project.id == Experiment.project_id)
        .where(Project.workspace_id == workspace_id, Experiment.task == TASK)
    )
    if project_id is not None:
        q = q.where(Experiment.project_id == project_id)
    visible = visible_project_ids(db, user, workspace_id)
    if visible is not None:
        q = q.where(Experiment.project_id.in_(list(visible)))
    return list(db.scalars(q))


# --------------------------------------------------------------- runs (parity)


def require_live_run(tr: TrackingRun) -> None:
    if tr.deleted_at is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_run_deleted",
            "this run is deleted; restore it before changing it",
        )


def set_parent(db: Session, user: Any, tr: TrackingRun, parent_run_id: str | None) -> None:
    """Make ``tr`` a child of another run of the same workspace (no cycles, bounded depth)."""
    if not parent_run_id:
        tr.parent_run_id = None
        return
    if parent_run_id == tr.run_id:
        raise _bad_parent("self", "a run cannot be its own parent")
    try:
        _prun, ptr, pws = code_run(db, user, parent_run_id, "viewer")
    except ApiError as err:
        raise _bad_parent("not_found", "the parent run was not found") from err
    if pws != tr.workspace_id:
        raise _bad_parent("not_found", "the parent run was not found")
    depth, cur = 1, ptr
    limit = get_settings().tracking_max_nesting_depth
    while cur.parent_run_id is not None:
        if cur.parent_run_id == tr.run_id:
            raise _bad_parent("loop", "this parent would make a loop")
        depth += 1
        if depth >= limit:
            raise _bad_parent("depth", f"runs nest at most {limit} levels deep")
        nxt = db.get(TrackingRun, cur.parent_run_id)
        if nxt is None:
            break
        cur = nxt
    tr.parent_run_id = parent_run_id


def _bad_parent(reason: str, detail: str) -> ApiError:
    """``reason`` is a stable word (self | not_found | loop | depth) for clients."""
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "tracking_parent_invalid",
        f"the parent run cannot be used: {detail}",
        reason=reason,
        max=get_settings().tracking_max_nesting_depth,
    )


def set_notes(tr: TrackingRun, text: Any) -> None:
    cap = get_settings().tracking_max_notes_length
    value = "" if text is None else (text if isinstance(text, str) else str(text))
    if "\x00" in value:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_text_invalid",
            "the notes cannot contain a NUL character",
            kind="notes",
            key="notes",
        )
    if len(value) > cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_notes_too_long",
            f"the notes are too long (limit {cap} characters)",
            max=cap,
        )
    tr.notes = value or None


def set_run_deleted(db: Session, tr: TrackingRun, deleted: bool) -> None:
    tr.deleted_at = datetime.now(UTC) if deleted else None
    db.commit()


def delete_tag(db: Session, tr: TrackingRun, key: str) -> None:
    row = db.get(TrackingKV, (tr.run_id, "tag", key))
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_tag_not_found", "tag not found", key=key)
    db.delete(row)
    tr = lock_tracking_run(db, tr.run_id)
    tr.tag_count = max(0, tr.tag_count - 1)
    db.commit()


def children_count(db: Session, run_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(TrackingRun)
            .where(TrackingRun.parent_run_id == run_id, TrackingRun.deleted_at.is_(None))
        )
        or 0
    )


# ----------------------------------------------------------------- inputs


def _json_size(value: Any) -> int:
    import json

    try:
        return len(json.dumps(value, default=str).encode("utf-8"))
    except (TypeError, ValueError):
        return 1 << 40


def _check_json(value: Any, what: str) -> Any:
    cap = get_settings().tracking_max_input_json_bytes
    if value is not None and _json_size(value) > cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_json_too_large",
            f"the {what} is larger than {cap // 1024} KB",
            what=what,
            max_kb=cap // 1024,
        )
    return value


def _short(value: Any, limit: int) -> str:
    text = "" if value is None else str(value)
    if len(text) > limit or _CONTROL.search(text):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_key_invalid",
            f"a dataset field must have at most {limit} characters and no control characters",
            kind="dataset",
            max=limit,
        )
    return text


def log_inputs(
    db: Session, tr: TrackingRun, items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Record the datasets a run used (idempotent on name + digest + context)."""
    from pycaret_server.db import Dataset

    s = get_settings()
    added: list[TrackingInput] = []
    seen: set[tuple[str, str, str]] = set()  # autoflush is off: rows added above are not queryable yet
    have = int(
        db.scalar(
            select(func.count()).select_from(TrackingInput).where(TrackingInput.run_id == tr.run_id)
        )
        or 0
    )
    for item in items:
        if not isinstance(item, dict):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_key_invalid",
                "a dataset field must have at most 256 characters and no control characters",
                kind="dataset",
                max=256,
            )
        dataset_id = item.get("dataset_id") or None
        name = _short(item.get("name"), 256)
        digest = _short(item.get("digest"), 64)
        if dataset_id is not None:
            ds = db.get(Dataset, str(dataset_id))
            if ds is None or ds.workspace_id != tr.workspace_id:
                raise ApiError(
                    status.HTTP_404_NOT_FOUND, "tracking_dataset_not_found", "dataset not found"
                )
            name = name or (ds.name or f"dataset v{ds.version}")
            digest = digest or (ds.content_hash or "")[:64] or f"v{ds.version}"
        if not name:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_key_invalid",
                "a dataset field must have at most 256 characters and no control characters",
                kind="dataset",
                max=256,
            )
        context = _short(item.get("context"), 64)
        if (name, digest, context) in seen:
            continue
        seen.add((name, digest, context))
        existing = db.scalar(
            select(TrackingInput).where(
                TrackingInput.run_id == tr.run_id,
                TrackingInput.name == name,
                TrackingInput.digest == digest,
                TrackingInput.context == context,
            )
        )
        if existing is not None:
            continue
        if have + len(added) >= s.tracking_max_inputs_per_run:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_too_many_inputs",
                f"a run records at most {s.tracking_max_inputs_per_run} datasets",
                max=s.tracking_max_inputs_per_run,
            )
        row = TrackingInput(
            run_id=tr.run_id,
            dataset_id=str(dataset_id) if dataset_id else None,
            name=name,
            digest=digest,
            source_type=_short(item.get("source_type"), 32) or None,
            source=_short(item.get("source"), 2000) or None,
            schema_json=_check_json(item.get("schema"), "dataset schema"),
            profile=_check_json(item.get("profile"), "dataset profile"),
            context=context,
        )
        db.add(row)
        added.append(row)
    db.commit()
    for row in added:
        if row.dataset_id:
            _lineage_used_by(db, tr, row.dataset_id)
    return [input_view(r) for r in added]


def _lineage_used_by(db: Session, tr: TrackingRun, dataset_id: str) -> None:
    try:
        from pycaret_server.api.connections import record_lineage

        record_lineage(
            db,
            workspace_id=tr.workspace_id,
            source_kind="dataset",
            source_id=dataset_id,
            target_kind="run",
            target_id=tr.run_id,
            relation="used_by",
            metadata={"source": SOURCE},
        )
    except Exception:  # noqa: BLE001 - lineage is best effort, like the other writers
        pass


def input_view(r: TrackingInput) -> dict[str, Any]:
    return {
        "dataset_id": r.dataset_id,
        "name": r.name,
        "digest": r.digest,
        "source_type": r.source_type,
        "source": r.source,
        "schema": r.schema_json,
        "profile": r.profile,
        "context": r.context,
    }


def inputs_of(db: Session, run_id: str) -> list[dict[str, Any]]:
    return [
        input_view(r)
        for r in db.scalars(
            select(TrackingInput).where(TrackingInput.run_id == run_id).order_by(TrackingInput.id)
        )
    ]


# --------------------------------------------------------------- artifacts


def list_dir(names: Iterable[tuple[str, int]], path: str | None) -> list[dict[str, Any]]:
    """One level of a file tree: ``[{path, is_dir, size_bytes}]`` under ``path`` (dirs first)."""
    prefix = (path or "").strip("/")
    if prefix:
        prefix += "/"
    dirs: dict[str, int] = {}
    files: list[dict[str, Any]] = []
    for name, size in names:
        if not name.startswith(prefix):
            continue
        rest = name[len(prefix):]
        if "/" in rest:
            head = rest.split("/", 1)[0]
            dirs[head] = dirs.get(head, 0) + int(size or 0)
        elif rest:
            files.append({"path": prefix + rest, "is_dir": False, "size_bytes": int(size or 0)})
    out = [
        {"path": prefix + d, "is_dir": True, "size_bytes": n} for d, n in sorted(dirs.items())
    ]
    return out + sorted(files, key=lambda f: f["path"])


def run_file(db: Session, run_id: str, path: str) -> TrackingFile:
    row = db.scalar(
        select(TrackingFile).where(TrackingFile.run_id == run_id, TrackingFile.name == path)
    )
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
    return row


def delete_run_file(db: Session, tr: TrackingRun, path: str) -> str:
    """Remove a file row (returns its URI: delete the object after the commit)."""
    row = run_file(db, tr.run_id, path)
    tr = lock_tracking_run(db, tr.run_id)
    tr.file_count = max(0, tr.file_count - 1)
    tr.file_bytes = max(0, tr.file_bytes - row.size_bytes)
    uri = row.uri
    db.delete(row)
    db.commit()
    return uri


def delete_model_file(db: Session, m: TrackingLoggedModel, path: str) -> str:
    """Remove a file row of a logged model (returns its URI: delete the object after the commit)."""
    row = db.scalar(
        select(TrackingModelFile).where(TrackingModelFile.model_id == m.id, TrackingModelFile.name == path)
    )
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
    uri = row.uri
    m.file_count = max(0, m.file_count - 1)
    m.file_bytes = max(0, m.file_bytes - row.size_bytes)
    db.delete(row)
    db.commit()
    return uri


# ------------------------------------------------------------ logged models


MODEL_STATUSES = ("pending", "ready", "failed")


def create_logged_model(
    db: Session,
    user: Any,
    exp: Experiment,
    *,
    run: TrackingRun | None,
    name: str,
    flavor: Any = None,
    model_type: Any = None,
    signature: Any = None,
    input_example: Any = None,
    params: dict[str, Any] | None = None,
    tags: dict[str, Any] | None = None,
) -> TrackingLoggedModel:
    s = get_settings()
    require_live_experiment(db, exp)
    project = db.get(Project, exp.project_id)
    assert project is not None
    clean = clean_name(name, "model") or "model"
    if run is not None:
        require_live_run(run)
        n = int(
            db.scalar(
                select(func.count())
                .select_from(TrackingLoggedModel)
                .where(TrackingLoggedModel.run_id == run.run_id)
            )
            or 0
        )
        if n >= s.tracking_max_logged_models_per_run:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_too_many_models",
                f"a run logs at most {s.tracking_max_logged_models_per_run} models",
                max=s.tracking_max_logged_models_per_run,
            )
    m = TrackingLoggedModel(
        workspace_id=project.workspace_id,
        experiment_id=exp.id,
        run_id=run.run_id if run is not None else None,
        name=clean,
        flavor=_short(flavor, 64) or None,
        model_type=_short(model_type, 64) or None,
        status="pending",
        signature=_check_json(signature, "model signature"),
        input_example=_check_json(input_example, "input example"),
        params={clean_key(k, "param"): clean_value(str(k), v, "param") for k, v in (params or {}).items()},
        tags={clean_key(k, "tag"): clean_value(str(k), v, "tag") for k, v in (tags or {}).items()},
        created_by=user.id,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def logged_model(db: Session, user: Any, model_id: str, min_role: str) -> TrackingLoggedModel:
    """A logged model the caller may see (404 alike for missing and not visible)."""
    missing = ApiError(status.HTTP_404_NOT_FOUND, "tracking_model_not_found", "model not found")
    m = db.get(TrackingLoggedModel, model_id)
    if m is None:
        raise missing
    exp = db.get(Experiment, m.experiment_id)
    if exp is None:
        raise missing
    try:
        require_project_role(db, user, exp.project_id, min_role, not_found="model not found")  # type: ignore[arg-type]
    except ApiError as err:
        if err.status_code == status.HTTP_404_NOT_FOUND:
            raise missing from err
        raise
    return m


def finalize_model(db: Session, m: TrackingLoggedModel, status_name: str) -> None:
    if status_name not in ("ready", "failed"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_status_invalid",
            f"status must be one of {['failed', 'ready']}",
            value=["failed", "ready"],
        )
    m.status = status_name
    db.commit()


def update_model_tags(db: Session, m: TrackingLoggedModel, tags: dict[str, Any]) -> None:
    current = dict(m.tags or {})
    for k, v in tags.items():
        key = clean_key(k, "tag")
        if v is None:
            current.pop(key, None)
        else:
            current[key] = clean_value(key, v, "tag")
    if len(current) > get_settings().tracking_max_tags_per_run:
        cap = get_settings().tracking_max_tags_per_run
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_too_many_tags",
            f"a run holds at most {cap} tags",
            max=cap,
        )
    m.tags = current
    db.commit()


def update_model_params(db: Session, m: TrackingLoggedModel, params: dict[str, Any]) -> None:
    current = dict(m.params or {})
    for k, v in params.items():
        key = clean_key(k, "param")
        val = clean_value(key, v, "param")
        if key in current and current[key] != val:
            raise _param_conflict(key)
        current[key] = val
    if len(current) > get_settings().tracking_max_params_per_run:
        cap = get_settings().tracking_max_params_per_run
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_too_many_params",
            f"a run holds at most {cap} params",
            max=cap,
        )
    m.params = current
    db.commit()


def model_files(db: Session, model_id: str) -> list[TrackingModelFile]:
    return list(
        db.scalars(
            select(TrackingModelFile)
            .where(TrackingModelFile.model_id == model_id)
            .order_by(TrackingModelFile.name)
        )
    )


def model_view(db: Session, m: TrackingLoggedModel, *, files: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": m.id,
        "workspace_id": m.workspace_id,
        "experiment_id": m.experiment_id,
        "run_id": m.run_id,
        "name": m.name,
        "flavor": m.flavor,
        "model_type": m.model_type,
        "status": m.status,
        "signature": m.signature,
        "input_example": m.input_example,
        "params": dict(m.params or {}),
        "tags": dict(m.tags or {}),
        "metrics": list(m.metrics or []),
        "file_count": m.file_count,
        "file_bytes": m.file_bytes,
        "deployable": False,
        "deleted": m.deleted_at is not None,
        "created_by": m.created_by,
        "created_at": m.created_at,
        "updated_at": m.updated_at,
    }
    if files:
        out["files"] = [file_view(f) for f in model_files(db, m.id)]  # type: ignore[arg-type]
    return out


def models_of_run(db: Session, run_id: str) -> list[dict[str, Any]]:
    return [
        model_view(db, m, files=False)
        for m in db.scalars(
            select(TrackingLoggedModel)
            .where(TrackingLoggedModel.run_id == run_id, TrackingLoggedModel.deleted_at.is_(None))
            .order_by(TrackingLoggedModel.created_at)
        )
    ]


def register_logged_model(
    db: Session,
    user: Any,
    m: TrackingLoggedModel,
    registered_name: str,
    *,
    description: str | None = None,
    tags: dict[str, Any] | None = None,
    source: str | None = None,
    run_id: str | None = None,
) -> Any:
    """A new registry version pointing at a logged model (never deployable: bytes not loaded).

    Creates the registered model when the name is new. The version keeps the run's final
    metrics and params for the registry pages.
    """
    from pycaret_server.api.project_access import require_workspace_writer
    from pycaret_server.db import RegisteredModel, RegisteredModelVersion, Workspace
    from pycaret_server.model_names import clean_model_name

    require_workspace_writer(user, db, m.workspace_id)
    if m.status != "ready":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_model_not_ready",
            "the model's files are not complete yet (finalize it first)",
        )
    name = clean_model_name(registered_name)
    db.execute(select(Workspace.id).where(Workspace.id == m.workspace_id).with_for_update())
    rm = db.scalar(
        select(RegisteredModel).where(
            RegisteredModel.workspace_id == m.workspace_id, RegisteredModel.name == name
        )
    )
    exp = db.get(Experiment, m.experiment_id)
    if rm is None:
        rm = RegisteredModel(
            workspace_id=m.workspace_id,
            project_id=exp.project_id if exp else None,
            name=name,
            description=description,
            tags=["from-code"],
            kv_tags={},
            owner_user_id=user.id,
            created_by=user.id,
        )
        db.add(rm)
        db.flush()
    n = int(
        db.scalar(
            select(func.count())
            .select_from(RegisteredModelVersion)
            .where(RegisteredModelVersion.registered_model_id == rm.id)
        )
        or 0
    )
    if n >= get_settings().tracking_max_model_versions:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_workspace_limit",
            f"this model already has {n} versions, the limit for models logged from code",
            what="model versions",
            max=get_settings().tracking_max_model_versions,
        )
    top = db.scalar(
        select(func.max(RegisteredModelVersion.version)).where(
            RegisteredModelVersion.registered_model_id == rm.id
        )
    )
    src_run = run_id or m.run_id
    metrics = {k: v["value"] for k, v in final_metrics(db, src_run).items()} if src_run else {}
    params = kv_of(db, src_run, "param") if src_run else dict(m.params or {})
    v = RegisteredModelVersion(
        registered_model_id=rm.id,
        version=int(top or 0) + 1,
        run_id=src_run,
        stored_path=f"tracking-model:{m.id}",
        sha256=None,
        size_bytes=m.file_bytes,
        params=params,
        metrics=metrics,
        status="staging",
        notes=description,
        deployable=False,
        source=(source or f"models:/{m.id}")[:1024],
        logged_model_id=m.id,
        kv_tags={clean_key(k, "tag"): clean_value(str(k), val, "tag") for k, val in (tags or {}).items()},
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v
