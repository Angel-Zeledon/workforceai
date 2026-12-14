"""Per-user and per-run limits of the hosted plans (abuse protection).

``billing.plans`` limits a *workspace*; these limits hold across the
workspaces one person owns or works in, so opening another workspace never
multiplies a free account:

- owned workspaces per user, projects per workspace;
- runs active at once and runs started per UTC day, per user and plan;
- storage, pooled over a free owner's workspaces (``billing.plans``);
- rows and columns of a dataset, whatever the format it came in;
- training time of one trial and of one run (:class:`TrainingBudget`).

All of it comes from ``Settings.plan_limits`` and is off while billing is
off (self-hosted). Superusers are never limited per user. Refusals are
coded 402 (delete something or buy a license) or 429 (wait), see
``apps/web/src/i18n/locales/*/errors.json``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import and_, distinct, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import PlanLimits, get_settings
from pycaret_server.db import (
    Client,
    Deployment,
    Experiment,
    Job,
    PredictionLog,
    Project,
    Run,
    Trial,
    User,
    UserDailyUsage,
    Workspace,
)
from pycaret_server.errors import ApiError

#: Seconds suggested to a client whose account is at its concurrent-run cap.
RUN_RETRY_AFTER = 60


# ------------------------------------------------------------ workspaces


def user_plan(db: Session, user_id: str) -> str:
    """The best plan among the workspaces ``user_id`` owns (``evaluation`` unless legacy)."""
    if not get_settings().legacy_plans:
        return plans.EVALUATION
    owned = set(db.scalars(select(Workspace.plan).where(Workspace.created_by == user_id)).all())
    for plan in reversed(plans.PAID_PLANS):
        if plan in owned:
            return plan
    return "free"


def check_workspace_create(db: Session, user: Any) -> None:
    """402 when ``user`` already owns as many workspaces as their plan allows.

    Only workspaces they created count: being invited to others is free.
    """
    if not get_settings().billing_enabled or user.is_superuser:
        return
    plan = user_plan(db, user.id)
    limits = plans.limits_for(plan)
    cap = limits.max_owned_workspaces if limits else None
    if cap is None:
        return
    owned = int(
        db.scalar(
            select(func.count()).select_from(Workspace).where(Workspace.created_by == user.id)
        )
        or 0
    )
    if owned >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "workspace_limit_reached",
            f"You already own {owned} of the {cap} workspaces your plan allows. "
            "Delete one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            owned=owned,
            cap=cap,
        )


def check_project_create(db: Session, workspace_id: str) -> None:
    """402 when the workspace holds as many projects as its plan allows."""
    plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is None or limits.max_projects is None:
        return
    used = int(
        db.scalar(
            select(func.count()).select_from(Project).where(Project.workspace_id == workspace_id)
        )
        or 0
    )
    cap = limits.max_projects
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "project_limit_reached",
            f"This workspace already has {used} of the {cap} projects its plan allows. "
            "Delete one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )


# ------------------------------------------------- evaluation volume limits


def _month_start() -> datetime:
    now = datetime.now(UTC)
    return datetime(now.year, now.month, 1, tzinfo=UTC)


def _until_next_month() -> dict[str, str]:
    """``Retry-After`` until the monthly counters start again (day 1, 00:00 UTC)."""
    now = datetime.now(UTC)
    start = _month_start()
    nxt = datetime(start.year + (start.month == 12), start.month % 12 + 1, 1, tzinfo=UTC)
    return {"Retry-After": str(max(1, int((nxt - now).total_seconds())))}


def project_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(Project).where(Project.workspace_id == workspace_id)
        )
        or 0
    )


def client_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(Client).where(Client.workspace_id == workspace_id)
        )
        or 0
    )


def deployment_count(db: Session, workspace_id: str) -> int:
    """Deployments of the workspace that still serve or can be resumed (not archived)."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(Deployment)
            .where(
                Deployment.workspace_id == workspace_id,
                Deployment.status.notin_(("archived", "external")),
            )
        )
        or 0
    )


def check_deployment_create(db: Session, workspace_id: str) -> None:
    """402 when the workspace already holds as many deployments as its limits allow."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is None or limits.max_deployments is None:
        return
    used = deployment_count(db, workspace_id)
    if used >= limits.max_deployments:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "deployment_limit_reached",
            f"This workspace already has {used} of the {limits.max_deployments} deployments "
            "the evaluation allows. Delete one you no longer use, or ask sales@mlflow.es "
            "for a license (no limits).",
            used=used,
            cap=limits.max_deployments,
        )


def endpoint_predictions_this_month(db: Session, workspace_id: str) -> int:
    """Rows scored by the workspace's served predictions since the start of the UTC month."""
    return int(
        db.scalar(
            select(func.coalesce(func.sum(PredictionLog.n_rows), 0)).where(
                PredictionLog.workspace_id == workspace_id,
                PredictionLog.created_at >= _month_start(),
            )
        )
        or 0
    )


def check_endpoint_predictions(db: Session, workspace_id: str, adding: int) -> None:
    """429 when scoring ``adding`` more rows would pass the month's prediction limit."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    cap = None if limits is None else limits.max_endpoint_predictions_per_month
    if cap is None:
        return
    used = endpoint_predictions_this_month(db, workspace_id)
    if used + adding > cap:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "monthly_prediction_limit_reached",
            f"This workspace scored {used} of the {cap} rows the evaluation allows per month. "
            "The counter starts again on the 1st (UTC), or ask sales@mlflow.es for a license.",
            headers=_until_next_month(),
            used=used,
            cap=cap,
        )


def training_minutes_this_month(db: Session, workspace_id: str) -> float:
    """Minutes of training time used by trials that started this UTC month."""
    ms = db.scalar(
        select(func.coalesce(func.sum(Trial.duration_ms), 0.0)).where(
            Trial.workspace_id == workspace_id, Trial.started_at >= _month_start()
        )
    )
    return float(ms or 0.0) / 60000.0


def check_training_minutes(db: Session, workspace_id: str, limits: PlanLimits) -> None:
    """429 when the month's training minutes (shared 4-CPU server) are used up."""
    cap = limits.max_training_cpu_minutes_per_month
    if cap is None:
        return
    used = training_minutes_this_month(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "training_minutes_limit_reached",
            f"This workspace used {round(used)} of the {cap} training minutes the evaluation "
            "allows per month. The counter starts again on the 1st (UTC), or ask "
            "sales@mlflow.es for a license.",
            headers=_until_next_month(),
            used=round(used),
            cap=cap,
        )


# ---------------------------------------------------------- feature store


def feature_view_count(db: Session, workspace_id: str) -> int:
    """Feature views of the workspace (latest version of each name, not archived)."""
    from pycaret_server.db import FeatureView

    return int(
        db.scalar(
            select(func.count())
            .select_from(FeatureView)
            .where(
                FeatureView.workspace_id == workspace_id,
                FeatureView.is_latest.is_(True),
                FeatureView.status != "archived",
            )
        )
        or 0
    )


def online_feature_row_count(db: Session, workspace_id: str, *, excluding_view: str | None = None) -> int:
    """Rows held in the workspace's online feature store (optionally without one view).

    Database-backed views count their stored rows; Redis-backed views count what their
    last refresh (or stream) wrote.
    """
    from pycaret_server.db import FeatureOnlineRow, FeatureView

    q = select(func.count()).select_from(FeatureOnlineRow).where(
        FeatureOnlineRow.workspace_id == workspace_id
    )
    if excluding_view is not None:
        q = q.where(FeatureOnlineRow.feature_view_id != excluding_view)
    n = int(db.scalar(q) or 0)
    rq = select(func.coalesce(func.sum(FeatureView.online_row_count), 0)).where(
        FeatureView.workspace_id == workspace_id, FeatureView.online_store == "redis"
    )
    if excluding_view is not None:
        rq = rq.where(FeatureView.id != excluding_view)
    return n + int(db.scalar(rq) or 0)


def feature_stream_count(db: Session, workspace_id: str) -> int:
    from pycaret_server.featstore.models import FeatureStreamIngest

    return int(
        db.scalar(
            select(func.count())
            .select_from(FeatureStreamIngest)
            .where(FeatureStreamIngest.workspace_id == workspace_id)
        )
        or 0
    )


def feature_transform_count(db: Session, workspace_id: str) -> int:
    from pycaret_server.featstore.models import FeatureTransform

    return int(
        db.scalar(
            select(func.count())
            .select_from(FeatureTransform)
            .where(FeatureTransform.workspace_id == workspace_id)
        )
        or 0
    )


def quarantined_row_count(db: Session, workspace_id: str) -> int:
    from pycaret_server.dataval import quarantine

    return quarantine.open_count(db, workspace_id)


def check_feature_stream_create(db: Session, workspace_id: str) -> None:
    """402 when the workspace already runs as many feature streams as its limits allow."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    cap = None if limits is None else limits.max_feature_stream_ingests
    if cap is None:
        return
    used = feature_stream_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "feature_stream_limit_reached",
            f"This workspace already has {used} of the {cap} feature streams the evaluation "
            "allows. Delete one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )


def check_feature_transform_create(db: Session, workspace_id: str) -> None:
    """402 when the workspace already holds as many transform sets as its limits allow."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    cap = None if limits is None else limits.max_feature_transforms
    if cap is None:
        return
    used = feature_transform_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "feature_transform_limit_reached",
            f"This workspace already has {used} of the {cap} transform sets the evaluation "
            "allows. Delete one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )


def check_feature_view_create(db: Session, workspace_id: str) -> None:
    """402 when the workspace already holds as many feature views as its limits allow."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    cap = None if limits is None else limits.max_feature_views
    if cap is None:
        return
    used = feature_view_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "feature_view_limit_reached",
            f"This workspace already has {used} of the {cap} feature views the evaluation "
            "allows. Archive one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )


def check_online_feature_rows(
    db: Session, workspace_id: str, *, view_id: str, rows: int
) -> None:
    """402 when writing ``rows`` entities for ``view_id`` would pass the online-row limit.

    The view's own current rows do not count: a refresh replaces them.
    """
    _plan, limits = plans._workspace_limits(db, workspace_id)
    cap = None if limits is None else limits.max_online_feature_rows
    if cap is None:
        return
    used = online_feature_row_count(db, workspace_id, excluding_view=view_id)
    if used + rows > cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "online_feature_rows_limit_reached",
            f"Publishing {rows} rows would hold {used + rows} rows in the online feature store; "
            f"the evaluation allows {cap}. Turn off online serving for a view you do not use, "
            "or ask sales@mlflow.es for a license (no limits).",
            rows=rows,
            used=used,
            cap=cap,
        )


def finetune_jobs_this_month(db: Session, workspace_id: str) -> int:
    """Fine-tuning jobs created this UTC month (deleted ones still count)."""
    from pycaret_server.finetune.models import FinetuneJob

    return int(
        db.scalar(
            select(func.count())
            .select_from(FinetuneJob)
            .where(FinetuneJob.workspace_id == workspace_id, FinetuneJob.created_at >= _month_start())
        )
        or 0
    )


def check_finetune_job(db: Session, workspace_id: str) -> None:
    """429 when the workspace already started as many fine-tuning jobs as the month allows."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    cap = None if limits is None else limits.max_finetune_jobs_per_month
    if cap is None:
        return
    used = finetune_jobs_this_month(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "finetune_monthly_limit_reached",
            f"This workspace started {used} of the {cap} fine-tuning jobs the evaluation allows per "
            "month. The counter starts again on the 1st (UTC), or ask sales@mlflow.es for a license.",
            headers=_until_next_month(),
            used=used,
            cap=cap,
        )


# --------------------------------------------------------------- datasets


def check_dataset_shape(db: Session, workspace_id: str, *, rows: int, columns: int) -> None:
    """402 when a dataset has more rows or columns than the plan allows."""
    plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is None:
        return
    if limits.max_dataset_rows is not None and rows > limits.max_dataset_rows:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "dataset_rows_limit",
            f"This dataset has {rows} rows; your plan allows {limits.max_dataset_rows}. "
            "Upload a smaller sample, or ask sales@mlflow.es for a license (no limits).",
            rows=rows,
            cap=limits.max_dataset_rows,
        )
    if limits.max_dataset_columns is not None and columns > limits.max_dataset_columns:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "dataset_columns_limit",
            f"This dataset has {columns} columns; your plan allows "
            f"{limits.max_dataset_columns}. Remove columns, or ask sales@mlflow.es for a license (no limits).",
            columns=columns,
            cap=limits.max_dataset_columns,
        )


def check_inline_data(db: Session, workspace_id: str, rows: list[dict] | None) -> None:
    """Refuse rows sent inside a run request past the hosted bounds.

    Every trial of the run stores a copy of them, so they are bounded far
    below an uploaded dataset. The cell count is checked against the union
    of the keys: rows with different keys make a much wider table.
    """
    if not rows:
        return
    _plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is None:
        return
    cap = get_settings().inline_data_max_cells
    keys: set[str] = set()
    for row in rows:
        if isinstance(row, dict):
            keys.update(row)
    cells = len(rows) * len(keys)
    if cells > cap:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "inline_data_too_large",
            f"data_inline holds {cells} cells, more than the {cap} allowed; "
            "upload it as a dataset instead.",
            cells=cells,
            cap=cap,
        )


# -------------------------------------------------------------- schedules


def _shortest_gap(schedule: dict[str, Any]) -> float | None:
    """Seconds between the closest two of the next ticks of ``schedule``."""
    if "interval_seconds" in schedule:
        return float(schedule["interval_seconds"])
    from apscheduler.triggers.cron import CronTrigger

    trigger = CronTrigger.from_crontab(str(schedule.get("cron")), timezone="UTC")
    previous = trigger.get_next_fire_time(None, datetime.now(UTC))
    gaps: list[float] = []
    for _ in range(60):  # enough to see every minute of an hourly pattern
        if previous is None:
            break
        following = trigger.get_next_fire_time(previous, previous + timedelta(seconds=1))
        if following is None:
            break
        gaps.append((following - previous).total_seconds())
        previous = following
    return min(gaps) if gaps else None


def check_schedule(db: Session, workspace_id: str, schedule: dict[str, Any]) -> None:
    """402 when a (valid) schedule ticks more often than the plan allows."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    cap = limits.min_schedule_seconds if limits else None
    if cap is None:
        return
    gap = _shortest_gap(schedule)
    if gap is not None and gap < cap:
        minutes = max(1, round(cap / 60))
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "schedule_too_frequent",
            f"Your plan runs schedules at most every {minutes} min. "
            "Choose a longer interval, or ask sales@mlflow.es for a license.",
            minutes=minutes,
        )


# ------------------------------------------------------------------- runs


def _plan_filter(plan: str) -> Any:
    if plan == plans.EVALUATION:
        return Workspace.id.is_not(None)
    if plan == "free":
        return or_(Workspace.plan.is_(None), Workspace.plan.notin_(plans.PAID_PLANS))
    return Workspace.plan == plan


def active_runs(db: Session, user_id: str, plan: str) -> int:
    """Runs of ``user_id`` with queued / running work in workspaces on ``plan``.

    A finished run whose late trial (ensemble) still trains counts, and so
    does each tune / bag action the user has in flight.
    """
    cutoff = plans._fresh_cutoff()
    runs = db.scalar(
        select(func.count(distinct(Run.id)))
        .select_from(Run)
        .join(Experiment, Experiment.id == Run.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .join(Workspace, Workspace.id == Project.workspace_id)
        .outerjoin(Trial, Trial.run_id == Run.id)
        .where(
            Run.created_by == user_id,
            _plan_filter(plan),
            or_(
                and_(Run.status.in_(plans.ACTIVE_TRIAL_STATES), Run.updated_at >= cutoff),
                and_(Trial.status.in_(plans.ACTIVE_TRIAL_STATES), Trial.updated_at >= cutoff),
            ),
        )
    )
    # The requester is inside the JSON payload, so it is filtered here; only a
    # handful of actions are ever in flight.
    payloads = db.scalars(
        select(Job.payload).where(
            Job.kind == plans.ACTION_JOB_KIND,
            Job.status.in_(plans.ACTIVE_TRIAL_STATES),
            Job.updated_at >= cutoff,
        )
    ).all()
    actions = sum(1 for p in payloads if (p or {}).get("requested_by") == user_id)
    return int(runs or 0) + actions


def _claim_daily(db: Session, user_id: str, bucket: str, amount: int, cap: int) -> bool:
    """Spend ``amount`` of today's (UTC) ``bucket`` unless it would pass ``cap``.

    A conditional UPDATE on a ledger row, so concurrent requests cannot
    overspend and deleting what was made never gives budget back. The
    caller's commit persists the claim.
    """
    if amount > cap:
        return False
    day = datetime.now(UTC).date().isoformat()
    key = (
        UserDailyUsage.user_id == user_id,
        UserDailyUsage.day == day,
        UserDailyUsage.bucket == bucket,
    )
    for _ in range(2):
        claimed = db.execute(
            update(UserDailyUsage)
            .where(*key, UserDailyUsage.used + amount <= cap)
            .values(used=UserDailyUsage.used + amount)
            .execution_options(synchronize_session=False)
        ).rowcount
        if claimed == 1:
            return True
        if db.scalar(select(UserDailyUsage.used).where(*key)) is not None:
            return False
        try:
            with db.begin_nested():
                db.add(UserDailyUsage(user_id=user_id, day=day, bucket=bucket, used=amount))
                db.flush()
            return True
        except IntegrityError:
            continue  # a concurrent first claim of the day won: update its row
    return False


def _until_midnight() -> dict[str, str]:
    """``Retry-After`` until the daily counters start again (00:00 UTC)."""
    now = datetime.now(UTC)
    midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), UTC)
    return {"Retry-After": str(max(1, int((midnight - now).total_seconds())))}


def claim_log_bytes(db: Session, workspace_id: str, size: int) -> bool:
    """Whether ``size`` more bytes of prediction logs may be stored today.

    Counted per workspace owner, so a free account cannot fill the database
    through its monitoring endpoints.
    """
    plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is None or limits.max_log_bytes_per_day is None:
        return True
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        return True
    return _claim_daily(db, ws.created_by, f"logs:{plan}", size, limits.max_log_bytes_per_day)


def require_log_bytes(db: Session, workspace_id: str, size: int) -> None:
    """429 when today's prediction-log bytes are used up (ingestion)."""
    if not claim_log_bytes(db, workspace_id, size):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "daily_log_limit_reached",
            "This workspace stored all the prediction records its plan allows per day. "
            "The counter starts again at 00:00 UTC.",
            headers=_until_midnight(),
        )


def claim_explained_rows(db: Session, workspace_id: str, n: int) -> bool:
    """Whether ``n`` more rows may be explained today (on demand + sampled production rows).

    Counted per workspace owner like the prediction-log bytes; the caller commits.
    """
    if n <= 0:
        return True
    plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is None or limits.max_explained_rows_per_day is None:
        return True
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        return True
    return _claim_daily(db, ws.created_by, f"explain:{plan}", n, limits.max_explained_rows_per_day)


def require_explained_rows(db: Session, workspace_id: str, n: int) -> None:
    """429 when today's explained rows are used up."""
    if not claim_explained_rows(db, workspace_id, n):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "explain_daily_limit",
            "This workspace explained all the rows it can today. The counter starts again at 00:00 UTC.",
            headers=_until_midnight(),
        )


def admit_run(db: Session, workspace_id: str, user_id: str | None) -> None:
    """Admit one training (run, tune, bag or blend) started by ``user_id``.

    Refuses when the plan's storage is already full, when the user has too
    many runs active, or when they used up today's runs. Called once per
    training, after the workspace's own trial checks; the caller commits.
    """
    plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is None:
        return
    plans.check_storage_left(db, workspace_id)
    check_training_minutes(db, workspace_id, limits)
    user = db.get(User, user_id) if user_id else None
    if user is None or user.is_superuser:
        return
    cap = limits.max_concurrent_runs_per_user
    if cap is not None:
        active = active_runs(db, user.id, plan)
        if active >= cap:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "concurrent_run_limit_reached",
                f"You already have {active} of the {cap} runs your plan trains at the same "
                "time. Wait for one to finish, or cancel it.",
                headers={"Retry-After": str(RUN_RETRY_AFTER)},
                active=active,
                cap=cap,
            )
    daily = limits.max_runs_per_day
    if daily is not None and not _claim_daily(db, user.id, f"runs:{plan}", 1, daily):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "daily_run_limit_reached",
            f"You have used the {daily} runs your plan allows per day. "
            "The counter starts again at 00:00 UTC.",
            headers=_until_midnight(),
            cap=daily,
        )


# ---------------------------------------------------------- training time


class TrainingTimeExceeded(TimeoutError):
    """A trial or its run used up the plan's training time.

    The stored text is what ``runs/failure_codes.py`` recognises
    (``failure_trial_time_limit`` / ``failure_run_time_limit``).
    """

    def __init__(self, scope: str, seconds: int) -> None:
        self.scope = scope
        minutes = max(1, round(seconds / 60))
        if scope == "trial":
            text = (
                f"stopped after {minutes} min, the time limit for one model on this plan. "
                "Use fewer rows or columns, a faster algorithm or fewer tuning iterations, "
                "or ask sales@mlflow.es for a license."
            )
        else:
            text = (
                f"not trained: the run used its {minutes} min of training time on this plan. "
                "Pick fewer algorithms, use fewer rows, or ask sales@mlflow.es for a license."
            )
        super().__init__(text)


@dataclass(frozen=True)
class TrainingBudget:
    """Seconds a trial may train, and why it stops there."""

    seconds: float | None
    scope: str = "trial"
    limit: int = 0

    def error(self) -> TrainingTimeExceeded:
        return TrainingTimeExceeded(self.scope, self.limit)


def _limits_of_run(db: Session, run_id: str) -> PlanLimits | None:
    if not get_settings().billing_enabled:
        return None
    ws_id = db.scalar(
        select(Project.workspace_id)
        .join(Experiment, Experiment.project_id == Project.id)
        .join(Run, Run.experiment_id == Experiment.id)
        .where(Run.id == run_id)
    )
    return plans._workspace_limits(db, ws_id)[1] if ws_id else None


def training_budget(db: Session, run_id: str | None, *, whole_run: bool = True) -> TrainingBudget:
    """How long the next trial of ``run_id`` may train on its workspace's plan.

    The run's share already used is the training time of its finished
    trials, so waiting in the queue behind other people costs nothing.
    ``whole_run=False`` (tune / bag / blend on a finished run) applies the
    per-trial limit only. Raises :class:`TrainingTimeExceeded` when the run
    has no time left.
    """
    limits = _limits_of_run(db, run_id) if run_id else None
    if limits is None:
        return TrainingBudget(None)
    per_trial, per_run = limits.max_trial_seconds, limits.max_run_seconds
    if per_run is None or not whole_run:
        return TrainingBudget(per_trial, "trial", per_trial or 0)
    used_ms = db.scalar(
        select(func.coalesce(func.sum(Trial.duration_ms), 0.0)).where(
            Trial.run_id == run_id, Trial.status.in_(("succeeded", "failed", "cancelled"))
        )
    )
    left = per_run - float(used_ms or 0.0) / 1000.0
    if left <= 0:
        raise TrainingTimeExceeded("run", per_run)
    if per_trial is not None and per_trial <= left:
        return TrainingBudget(per_trial, "trial", per_trial)
    return TrainingBudget(left, "run", per_run)


# ------------------------------------------------------------ AutoML daily


def _automl_keys(ws: Workspace) -> tuple[str, str, str]:
    """``(ledger user, runs bucket, minutes bucket)`` of a workspace's daily AutoML budget.

    The ledger is keyed by user, so the workspace's owner holds the rows and the
    bucket names carry the workspace: every member shares one budget, and
    inviting people never multiplies it.
    """
    tag = ws.id.replace("-", "")[:24]
    return ws.created_by, f"ar:{tag}", f"am:{tag}"


def claim_automl_day(
    db: Session, workspace_id: str, user_id: str | None, minutes: int | None
) -> None:
    """Spend one AutoML run and its ``minutes`` of the workspace's budget for today (UTC), or 429.

    ``minutes`` is the run's wall-clock budget (already cut to the per-run cap).
    Superusers and uncapped accounts pass. The caller commits the claim together
    with the run row.
    """
    _plan, limits = plans._workspace_limits(db, workspace_id)
    user = db.get(User, user_id) if user_id else None
    ws = db.get(Workspace, workspace_id)
    if limits is None or ws is None or user is None or user.is_superuser:
        return
    owner, runs_bucket, minutes_bucket = _automl_keys(ws)
    runs_cap, minutes_cap = limits.max_automl_runs_per_day, limits.max_automl_minutes_per_day
    if minutes_cap is not None and minutes:
        if not _claim_daily(db, owner, minutes_bucket, minutes, minutes_cap):
            used = automl_used_today(db, workspace_id)[1]
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "automl_daily_minutes_reached",
                f"This run needs {minutes} AutoML minutes and only {max(0, minutes_cap - used)} "
                f"of the workspace's {minutes_cap} for today are left. "
                "The counter starts again at 00:00 UTC.",
                headers=_until_midnight(),
                needed=minutes,
                cap=minutes_cap,
            )
    if runs_cap is not None and not _claim_daily(db, owner, runs_bucket, 1, runs_cap):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "automl_daily_runs_reached",
            f"This workspace has started the {runs_cap} AutoML runs allowed per day. "
            "The counter starts again at 00:00 UTC.",
            headers=_until_midnight(),
            cap=runs_cap,
        )


def automl_used_today(db: Session, workspace_id: str) -> tuple[int, int]:
    """``(runs, minutes)`` of AutoML this workspace has claimed today (UTC)."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        return 0, 0
    owner, *buckets = _automl_keys(ws)
    day = datetime.now(UTC).date().isoformat()

    def used(bucket: str) -> int:
        return int(
            db.scalar(
                select(UserDailyUsage.used).where(
                    UserDailyUsage.user_id == owner,
                    UserDailyUsage.day == day,
                    UserDailyUsage.bucket == bucket,
                )
            )
            or 0
        )

    return used(buckets[0]), used(buckets[1])
