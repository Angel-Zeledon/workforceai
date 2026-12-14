"""Plan resolution, usage counts and quota enforcement.

With hosted billing off (no Stripe secrets — the self-hosted default) every
workspace is on the unlimited ``self_hosted`` plan and every check here is a
no-op. With billing on, a workspace's ``plan`` column (written only by the
signed Stripe webhook) selects its limits from ``Settings.plan_limits``.

A refused action raises :class:`PlanLimitExceeded`: HTTP 402 with a
structured detail ``{code: "plan_limit", limit, current, max, plan, message}``
so the web app can say "Limit reached" with the license call to action and link
to Usage & limits.

Checks read counts and then act; they are not atomic, so two concurrent
requests at ``max - 1`` can both pass. That overshoot by a request or two is
accepted for quotas rather than serialising every upload and dispatch.
Inline-data runs (``data_inline``) are not counted as datasets or storage.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.config import PlanLimits, get_settings
from pycaret_server.db import (
    BatchPrediction,
    Dataset,
    DataSource,
    Experiment,
    Job,
    Project,
    Run,
    Trial,
    Workspace,
    WorkspaceMember,
)
from pycaret_server.errors import ApiError

SELF_HOSTED = "self_hosted"
EVALUATION = "evaluation"
#: Plans whose storage is pooled per owner (the entry-level hosted accounts).
POOLED_PLANS: tuple[str, ...] = (EVALUATION, "free")
PAID_PLANS: tuple[str, ...] = ("pro", "team")
HOSTED_PLANS: tuple[str, ...] = ("free", *PAID_PLANS)

PLAN_LABELS = {
    SELF_HOSTED: "Self-hosted",
    EVALUATION: "Evaluation",
    "free": "Free",
    "pro": "Pro",
    "team": "Team",
}

LimitKey = Literal[
    "dataset_size",
    "datasets",
    "storage",
    "concurrent_trials",
    "members",
    "gpu",
    "agents",
    "scale_rows",
    "scale_batch_rows",
    "ai_agents",
    "agent_runs_per_day",
    # agents-ship
    "agent_triggers",
    "agent_publications",
    "agent_memory_items",
    "agent_eval_cases",
]

LIMIT_LABELS: dict[str, str] = {
    "dataset_size": "Dataset size",
    "datasets": "Datasets",
    "storage": "Storage",
    "concurrent_trials": "Concurrent trials",
    "members": "Members",
    "gpu": "GPU training",
    "agents": "Compute agents",
    "scale_rows": "Rows of a large dataset",
    "scale_batch_rows": "Rows of a partitioned batch",
    "ai_agents": "AI agents",
    "agent_runs_per_day": "AI agent runs today",
    "agent_triggers": "AI agent triggers",
    "agent_publications": "Published AI agents",
    "agent_memory_items": "AI agent memory items",
    "agent_eval_cases": "Tasks in an agent evaluation set",
}

# Trial / Job states that occupy a concurrency slot.
ACTIVE_TRIAL_STATES = ("queued", "running")
# Job kind recording an in-flight tune / bag / boost action, which has no
# Trial row until it finishes (see ``reserve_action_slot``).
ACTION_JOB_KIND = "trial_action"


class PlanLimitExceeded(ApiError):
    """402 with the structured ``plan_limit`` detail the web app renders."""

    def __init__(
        self, *, limit: LimitKey, current: int | None, max_: int | None, plan: str
    ) -> None:
        self.limit = limit
        message = _message(limit, current, max_, plan)
        super().__init__(
            status.HTTP_402_PAYMENT_REQUIRED,
            "plan_limit",
            message,
            legacy_detail={
                "code": "plan_limit",
                "limit": limit,
                "current": current,
                "max": max_,
                "plan": plan,
                "message": message,
            },
            limit=limit,
            current=current,
            max=max_,
            plan=plan,
        )


def _fmt_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"  # pragma: no cover - loop always returns


def _message(limit: str, current: int | None, max_: int | None, plan: str) -> str:
    plan_label = PLAN_LABELS.get(plan, plan)
    tail = (
        "Evaluation limits are listed on the Usage page; a license for your own server "
        "has none (sales@mlflow.es)."
        if plan == EVALUATION
        else "A license includes every feature with no limits (sales@mlflow.es)."
    )
    if limit == "gpu":
        return f"Limit reached — GPU training is not available on the {plan_label} plan. {tail}"
    if limit in ("dataset_size", "storage"):
        cur = _fmt_bytes(current or 0)
        cap = _fmt_bytes(max_ or 0)
    else:
        cur, cap = str(current), str(max_)
    if limit == "dataset_size":
        return (
            f"Limit reached — this file is {cur}; the {plan_label} plan allows {cap} "
            f"per dataset. {tail}"
        )
    label = LIMIT_LABELS.get(limit, limit)
    return f"Limit reached — {label}: {cur} of {cap} on the {plan_label} plan. {tail}"


# ---------------------------------------------------------------- plan lookup


def effective_plan(ws: Workspace) -> str:
    """The plan whose limits apply: ``self_hosted`` when hosted limits are off,
    ``evaluation`` for every workspace when they are on (stored plans only count
    with ``legacy_plans``)."""
    settings = get_settings()
    if not settings.billing_enabled:
        return SELF_HOSTED
    if not settings.legacy_plans:
        return EVALUATION
    return ws.plan if ws.plan in HOSTED_PLANS else "free"


def limits_for(plan: str) -> PlanLimits | None:
    """Limits of ``plan``; ``None`` means unlimited (``self_hosted``)."""
    if plan == SELF_HOSTED:
        return None
    return get_settings().plan_limits.get(plan)


def _workspace_limits(db: Session, workspace_id: str) -> tuple[str, PlanLimits | None]:
    if not get_settings().billing_enabled:
        return SELF_HOSTED, None
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        return SELF_HOSTED, None
    plan = effective_plan(ws)
    return plan, limits_for(plan)


# ---------------------------------------------------------------- usage


@dataclass(frozen=True)
class Usage:
    datasets: int
    dataset_bytes: int
    artifact_bytes: int
    active_trials: int
    members: int
    batch_bytes: int = 0

    @property
    def storage_bytes(self) -> int:
        return self.dataset_bytes + self.artifact_bytes + self.batch_bytes


def _dataset_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(DataSource)
            .where(DataSource.workspace_id == workspace_id)
        )
        or 0
    )


def _dataset_bytes(db: Session, workspace_id: str) -> int:
    # ``size_bytes`` lives in the JSON config of uploaded sources; summing in
    # Python keeps this portable across SQLite / Postgres / MySQL. Bundled
    # samples are counted as datasets but not as storage.
    total = 0
    current_files: set[str] = set()
    for cfg in db.scalars(
        select(DataSource.config).where(DataSource.workspace_id == workspace_id)
    ).all():
        cfg = cfg or {}
        if cfg.get("source") == "sample":
            continue  # bundled with the server image, not stored per workspace
        size = cfg.get("size_bytes")
        if isinstance(size, int) and size > 0:
            total += size
            if cfg.get("path"):
                current_files.add(str(cfg["path"]))
    # Materialised connector snapshots are stored per workspace as well, so
    # they count too (DC-8); a Dataset row without a snapshot is metadata. The
    # file an upload reads right now is already counted above through its config.
    snapshots = db.execute(
        select(Dataset.snapshot_uri, Dataset.byte_count).where(
            Dataset.workspace_id == workspace_id,
            Dataset.snapshot_uri.is_not(None),
            Dataset.byte_count > 0,
        )
    ).all()
    total += sum(int(size) for uri, size in snapshots if uri not in current_files)
    # Partitioned Parquet copies (data at scale) are stored per workspace too.
    from pycaret_server.db import ScaleDataset

    total += int(
        db.scalar(
            select(func.coalesce(func.sum(ScaleDataset.size_bytes), 0)).where(
                ScaleDataset.workspace_id == workspace_id
            )
        )
        or 0
    )
    return total


def _artifact_bytes(db: Session, workspace_id: str) -> int:
    """Stored model files: server trials, every file a compute agent uploaded, and files
    logged from the user's own code (tracking API).

    An agent trial's own ``size_bytes`` describes the same file as its ``agent_artifacts``
    row, so only the latter is counted (including uploads of jobs still running).
    """
    from pycaret_server.db import AgentArtifact, TrackingRun

    trials = int(
        db.scalar(
            select(func.coalesce(func.sum(Trial.size_bytes), 0)).where(
                Trial.workspace_id == workspace_id, Trial.origin != "agent"
            )
        )
        or 0
    )
    tracked = int(
        db.scalar(
            select(func.coalesce(func.sum(TrackingRun.file_bytes), 0)).where(
                TrackingRun.workspace_id == workspace_id
            )
        )
        or 0
    )
    agents = int(
        db.scalar(
            select(func.coalesce(func.sum(AgentArtifact.size_bytes), 0)).where(
                AgentArtifact.workspace_id == workspace_id
            )
        )
        or 0
    )
    from pycaret_server.db import ModelPackage, TrackingLoggedModel, TrainingCodeBundle

    from sqlalchemy import case

    tracked += int(
        db.scalar(
            select(func.coalesce(func.sum(TrackingLoggedModel.file_bytes), 0)).where(
                TrackingLoggedModel.workspace_id == workspace_id
            )
        )
        or 0
    )
    packages = int(
        db.scalar(
            select(
                func.coalesce(
                    func.sum(
                        ModelPackage.size_bytes
                        + case(
                            (ModelPackage.server_model_id.is_not(None), ModelPackage.server_model_bytes),
                            else_=0,
                        )
                    ),
                    0,
                )
            ).where(ModelPackage.workspace_id == workspace_id)
        )
        or 0
    )
    bundles = int(
        db.scalar(
            select(func.coalesce(func.sum(TrainingCodeBundle.size_bytes), 0)).where(
                TrainingCodeBundle.workspace_id == workspace_id
            )
        )
        or 0
    )
    return trials + tracked + agents + packages + bundles


def _fresh_cutoff() -> datetime:
    return datetime.now(UTC) - timedelta(seconds=get_settings().plan_active_trial_max_age_seconds)


def _active_trials(db: Session, workspace_id: str) -> int:
    """Queued / running trials plus in-flight tune / bag / boost actions.

    Only rows touched within ``plan_active_trial_max_age_seconds`` count, so
    work stranded by a crash cannot hold slots forever.
    """
    cutoff = _fresh_cutoff()
    trials = db.scalar(
        select(func.count())
        .select_from(Trial)
        .where(
            Trial.workspace_id == workspace_id,
            Trial.status.in_(ACTIVE_TRIAL_STATES),
            Trial.updated_at >= cutoff,
        )
    )
    actions = db.scalar(
        select(func.count())
        .select_from(Job)
        .join(Run, Run.id == Job.run_id)
        .join(Experiment, Experiment.id == Run.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .where(
            Project.workspace_id == workspace_id,
            Job.kind == ACTION_JOB_KIND,
            Job.status.in_(ACTIVE_TRIAL_STATES),
            Job.updated_at >= cutoff,
        )
    )
    return int(trials or 0) + int(actions or 0)


def _member_count(db: Session, workspace_id: str) -> int:
    # agents-ship: the service users behind AI agent identities are not seats.
    from pycaret_server.agent_runtime.models import AgentRtIdentity

    return int(
        db.scalar(
            select(func.count())
            .select_from(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id.notin_(
                    select(AgentRtIdentity.user_id).where(AgentRtIdentity.workspace_id == workspace_id)
                ),
            )
        )
        or 0
    )


def storage_pool(db: Session, workspace_id: str) -> list[str]:
    """Workspaces whose stored bytes count together against one storage cap.

    The entry-level storage is per owner, not per workspace: every evaluation
    workspace the same person created shares it. A legacy paid workspace has
    its own.
    """
    ws = db.get(Workspace, workspace_id)
    if ws is None or effective_plan(ws) not in POOLED_PLANS:
        return [workspace_id]
    rows = db.execute(
        select(Workspace.id, Workspace.plan).where(Workspace.created_by == ws.created_by)
    ).all()
    legacy = get_settings().legacy_plans
    pool = [wid for wid, plan in rows if not legacy or plan not in PAID_PLANS]
    return pool or [workspace_id]


def _batch_bytes(db: Session, workspace_id: str) -> int:
    """Batch prediction files: the input, and an output about the same size."""
    return 2 * int(
        db.scalar(
            select(func.coalesce(func.sum(BatchPrediction.input_bytes), 0)).where(
                BatchPrediction.workspace_id == workspace_id
            )
        )
        or 0
    )


def _stored_bytes(db: Session, workspace_id: str) -> int:
    return sum(
        _dataset_bytes(db, wid) + _artifact_bytes(db, wid) + _batch_bytes(db, wid)
        for wid in storage_pool(db, workspace_id)
    )


def check_storage_left(db: Session, workspace_id: str, adding: int = 0) -> None:
    """Refuse an action that stores more bytes while the storage is full."""
    plan, limits = _workspace_limits(db, workspace_id)
    if limits is None or limits.max_storage_bytes is None:
        return
    used = _stored_bytes(db, workspace_id)
    full = used + adding > limits.max_storage_bytes if adding else used >= limits.max_storage_bytes
    if full:
        raise PlanLimitExceeded(
            limit="storage", current=used, max_=limits.max_storage_bytes, plan=plan
        )


def download_byte_cap(db: Session, workspace_id: str) -> int | None:
    """Most bytes one new dataset may take in this workspace right now (``None``: no plan cap).

    The smaller of the plan's per-dataset limit and the storage still free, so a
    download from a URL can stop at the limit instead of fetching a file the
    plan would refuse afterwards.
    """
    _plan, limits = _workspace_limits(db, workspace_id)
    if limits is None:
        return None
    caps: list[int] = []
    if limits.max_dataset_bytes is not None:
        caps.append(limits.max_dataset_bytes)
    if limits.max_storage_bytes is not None:
        caps.append(max(0, limits.max_storage_bytes - _stored_bytes(db, workspace_id)))
    return min(caps) if caps else None


def workspace_usage(db: Session, workspace_id: str) -> Usage:
    """Real counts for the Usage & limits page (no estimates).

    Bytes cover the workspace's whole storage pool (see :func:`storage_pool`).
    """
    pool = storage_pool(db, workspace_id)
    return Usage(
        datasets=_dataset_count(db, workspace_id),
        dataset_bytes=sum(_dataset_bytes(db, wid) for wid in pool),
        artifact_bytes=sum(_artifact_bytes(db, wid) for wid in pool),
        batch_bytes=sum(_batch_bytes(db, wid) for wid in pool),
        active_trials=_active_trials(db, workspace_id),
        members=_member_count(db, workspace_id),
    )


# ---------------------------------------------------------------- enforcement


def check_dataset_count(db: Session, workspace_id: str, adding: int = 1) -> None:
    """Refuse new data sources when the workspace would pass its dataset cap (``adding`` at once)."""
    from pycaret_server import demo

    demo.check_dataset_quota(db, workspace_id, adding=adding)
    plan, limits = _workspace_limits(db, workspace_id)
    if limits is None or limits.max_datasets is None:
        return
    current = _dataset_count(db, workspace_id)
    if current + adding > limits.max_datasets:
        raise PlanLimitExceeded(
            limit="datasets", current=current, max_=limits.max_datasets, plan=plan
        )


def check_dataset_upload(db: Session, workspace_id: str, size_bytes: int) -> None:
    """Refuse an uploaded file over the per-dataset size, count or storage cap.

    Runs after the file is staged locally (its size is only known then) and
    before it reaches the object store, so a refusal leaves nothing behind.
    """
    from pycaret_server import demo

    demo.check_dataset_quota(db, workspace_id, size_bytes)
    plan, limits = _workspace_limits(db, workspace_id)
    if limits is None:
        return
    if limits.max_dataset_bytes is not None and size_bytes > limits.max_dataset_bytes:
        raise PlanLimitExceeded(
            limit="dataset_size", current=size_bytes, max_=limits.max_dataset_bytes, plan=plan
        )
    check_dataset_count(db, workspace_id)
    check_storage_left(db, workspace_id, size_bytes)


def check_batch_upload(db: Session, workspace_id: str, size_bytes: int) -> None:
    """Refuse a batch prediction file over the per-dataset size or storage cap."""
    plan, limits = _workspace_limits(db, workspace_id)
    if limits is None:
        return
    if limits.max_dataset_bytes is not None and size_bytes > limits.max_dataset_bytes:
        raise PlanLimitExceeded(
            limit="dataset_size", current=size_bytes, max_=limits.max_dataset_bytes, plan=plan
        )
    check_storage_left(db, workspace_id, 2 * size_bytes)


def check_trial_dispatch(
    db: Session, workspace_id: str, *, requested: int, use_gpu: bool = False
) -> None:
    """Refuse a dispatch that needs GPU off-plan or exceeds concurrent trials.

    ``requested`` is the number of trials the dispatch would queue; the
    workspace's queued + running trials plus these must fit the cap.
    """
    if requested <= 0:
        return
    plan, limits = _workspace_limits(db, workspace_id)
    if limits is None:
        return
    if use_gpu and not limits.gpu:
        raise PlanLimitExceeded(limit="gpu", current=requested, max_=0, plan=plan)
    cap = limits.max_concurrent_trials
    if cap is not None:
        active = _active_trials(db, workspace_id)
        if active + requested > cap:
            raise PlanLimitExceeded(limit="concurrent_trials", current=active, max_=cap, plan=plan)


def require_team_feature(db: Session, workspace_id: str, feature: str) -> None:
    """Refuse a feature (SSO, audit export) only on a retired lower plan.

    mymlflow has no plans: self-hosted installs and the hosted evaluation account
    have every feature. Only with ``PYCARET_LEGACY_PLANS`` does a stored Free/Pro
    plan still miss what the old Team plan had: 402 ``plan_feature_required``.
    """
    if not get_settings().billing_enabled:
        return
    ws = db.get(Workspace, workspace_id)
    plan = effective_plan(ws) if ws is not None else EVALUATION
    if plan in (SELF_HOSTED, EVALUATION, "team"):
        return
    raise ApiError(
        status.HTTP_402_PAYMENT_REQUIRED,
        "plan_feature_required",
        f"{feature} is not included in this workspace's retired plan. "
        "A license includes every feature (sales@mlflow.es).",
        feature=feature,
        plan=plan,
    )


def check_member_invite(db: Session, workspace_id: str, *, adding: int = 1) -> None:
    """Refuse adding members beyond the plan's seat count.

    Project invites (``adding=0``) only grant roles to existing workspace
    members, so they are refused only while the workspace is already over
    its cap (e.g. after a downgrade).
    """
    plan, limits = _workspace_limits(db, workspace_id)
    if limits is None or limits.max_members is None:
        return
    current = _member_count(db, workspace_id)
    over = current + adding > limits.max_members if adding else current > limits.max_members
    if over:
        raise PlanLimitExceeded(
            limit="members", current=current, max_=limits.max_members, plan=plan
        )


def check_agent_limit(db: Session, workspace_id: str) -> None:
    """Refuse registering one more compute agent beyond the plan's count.

    Revoked agents do not count. Without a plan limit (self-hosted) the
    ``agent_max_per_workspace`` setting caps it.
    """
    from pycaret_server.db import ComputeAgent

    plan, limits = _workspace_limits(db, workspace_id)
    cap = limits.max_compute_agents if limits is not None else None
    if cap is None:
        # Fail closed: no plan limit (self-hosted, or an override that omits it) still
        # means the operator's own per-workspace ceiling, never "unlimited".
        cap = get_settings().agent_max_per_workspace
    current = int(
        db.scalar(
            select(func.count())
            .select_from(ComputeAgent)
            .where(ComputeAgent.workspace_id == workspace_id, ComputeAgent.revoked_at.is_(None))
        )
        or 0
    )
    if current + 1 > cap:
        raise PlanLimitExceeded(limit="agents", current=current, max_=cap, plan=plan)


def reserve_action_slot(db: Session, *, run_id: str, requested_by: str | None = None) -> str:
    """Record an in-flight tune / bag / boost action so it holds a slot.

    Returns the Job id; the orchestrator marks it running and then terminal.
    Called after :func:`check_trial_dispatch` has admitted the action.
    """
    job = Job(
        kind=ACTION_JOB_KIND,
        status="queued",
        run_id=run_id,
        queue="default",
        payload={
            "note": "concurrency slot for an in-process trial action",
            "requested_by": requested_by,
        },
    )
    db.add(job)
    db.commit()
    return job.id
