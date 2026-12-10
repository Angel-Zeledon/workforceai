"""Shared rules of GenAI ops: switch, roles, caps of the evaluation account, retention, purge."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from pycaret_server import demo
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.genai.models import GenaiAppProject, GenaiTrace, GenaiWorkspaceSettings

_log = logging.getLogger(__name__)

#: Path of the OTLP/HTTP trace receiver (an exporter's base endpoint is this without ``/v1/traces``).
OTLP_PATH = "/api/v1/tracking/otlp/v1/traces"


def require_enabled() -> None:
    if not get_settings().genai_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "genai_disabled",
            "prompts and traces are not enabled on this server",
        )


def block_demo(user: Any) -> None:
    if demo.is_demo(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "genai_demo_blocked",
            "demo accounts cannot change prompts or traces",
        )


def reader(user: Any, db: Session, workspace_id: str) -> None:
    from pycaret_server.api.workspaces import _require_access

    require_enabled()
    _require_access(user, db, workspace_id)


def writer(user: Any, db: Session, workspace_id: str) -> None:
    from pycaret_server.api.project_access import require_workspace_writer

    require_enabled()
    require_workspace_writer(user, db, workspace_id)
    block_demo(user)


def _plan_limits(db: Session, workspace_id: str) -> Any:
    from pycaret_server.billing.plans import effective_plan, limits_for
    from pycaret_server.db import Workspace

    if not get_settings().billing_enabled:
        return None
    ws = db.get(Workspace, workspace_id)
    return limits_for(effective_plan(ws)) if ws is not None else None


def ws_settings(db: Session, workspace_id: str) -> GenaiWorkspaceSettings | None:
    return db.scalar(
        select(GenaiWorkspaceSettings).where(GenaiWorkspaceSettings.workspace_id == workspace_id)
    )


def max_retention_days(db: Session, workspace_id: str) -> int:
    """Longest retention this workspace may have: the server limit, lowered by the license."""
    days = get_settings().genai_trace_max_retention_days
    lim = _plan_limits(db, workspace_id)
    cap = getattr(lim, "max_trace_retention_days", None) if lim is not None else None
    return min(days, cap) if cap else days


def retention_days(db: Session, workspace_id: str) -> int:
    """Days a trace is kept: the workspace's own setting or the server default, within the max."""
    row = ws_settings(db, workspace_id)
    chosen = row.retention_days if row is not None and row.retention_days else None
    days = chosen or get_settings().genai_trace_retention_days
    return max(1, min(days, max_retention_days(db, workspace_id)))


# ------------------------------------------------------------ visibility


def project_for_service(db: Session, workspace_id: str, service_name: str | None) -> str | None:
    if not service_name:
        return None
    return db.scalar(
        select(GenaiAppProject.project_id).where(
            GenaiAppProject.workspace_id == workspace_id, GenaiAppProject.service == service_name
        )
    )


def trace_scope(db: Session, user: Any, workspace_id: str) -> ColumnElement[bool] | None:
    """Condition on :class:`GenaiTrace` limiting a member to the traces they may see.

    Traces of an app mapped to a project are visible to workspace admins and to that
    project's members (people added to the project); other traces to every member.
    ``None`` = no restriction (admins).
    """
    from pycaret_server.api.project_access import cap_for_workspace_role, is_workspace_admin
    from pycaret_server.db import ProjectMember, WorkspaceMember

    if is_workspace_admin(db, user, workspace_id):
        return None
    ws_role = db.scalar(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    mapped = select(GenaiAppProject.project_id).where(GenaiAppProject.workspace_id == workspace_id)
    readable = [
        pid
        for pid, role in db.execute(
            select(ProjectMember.project_id, ProjectMember.role).where(
                ProjectMember.user_id == user.id, ProjectMember.project_id.in_(mapped)
            )
        ).all()
        if ws_role is not None and cap_for_workspace_role(role, ws_role) is not None
    ]
    if readable:
        return or_(GenaiTrace.project_id.is_(None), GenaiTrace.project_id.in_(readable))
    return GenaiTrace.project_id.is_(None)


def scoped(stmt: Select[Any], db: Session, user: Any, workspace_id: str) -> Select[Any]:
    cond = trace_scope(db, user, workspace_id)
    return stmt if cond is None else stmt.where(cond)


def can_see(db: Session, user: Any, trace: GenaiTrace) -> bool:
    if trace.project_id is None:
        return True
    cond = trace_scope(db, user, trace.workspace_id)
    if cond is None:
        return True
    return db.scalar(select(GenaiTrace.id).where(GenaiTrace.id == trace.id, cond)) is not None


def require_visible(db: Session, user: Any, trace: GenaiTrace) -> None:
    """A trace restricted to a project you are not in answers 404, like a missing one."""
    if not can_see(db, user, trace):
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_trace_not_found", "trace not found")


def daily_cap(db: Session, workspace_id: str) -> int | None:
    lim = _plan_limits(db, workspace_id)
    return getattr(lim, "max_traces_per_day", None) if lim is not None else None


def day_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def traces_today(db: Session, workspace_id: str) -> int:
    """Traces this workspace started storing since 00:00 UTC (what the daily cap counts)."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(GenaiTrace)
            .where(GenaiTrace.workspace_id == workspace_id, GenaiTrace.created_at >= day_start())
        )
        or 0
    )


def config(db: Session, workspace_id: str) -> dict[str, Any]:
    s = get_settings()
    return {
        "enabled": s.genai_enabled,
        "otlp_path": OTLP_PATH,
        "retention_days": retention_days(db, workspace_id),
        "max_retention_days": max_retention_days(db, workspace_id),
        "traces_today": traces_today(db, workspace_id),
        "max_traces_per_day": daily_cap(db, workspace_id),
        "platform_tracing": s.genai_trace_platform,
        "max_spans_per_trace": s.genai_max_spans_per_trace,
        "max_payload_chars": s.genai_max_payload_chars,
        "max_prompts": s.genai_max_prompts,
        "max_versions": s.genai_max_versions,
        "max_template_chars": s.genai_max_template_chars,
        "judge_max_traces": s.genai_judge_max_traces,
        "judge_default_budget_usd": s.genai_judge_default_budget_usd,
        "judge_max_budget_usd": s.genai_judge_max_budget_usd,
        "llm_endpoints_enabled": s.llm_endpoints_enabled,
    }


def purge_expired(batch: int = 2000, max_batches: int = 100) -> int:
    """Delete traces older than their workspace's retention (spans and feedback go with them).

    Retention is read now, not when the trace was stored: lowering a workspace's setting (or
    its license limit) removes older traces at the next run, raising it keeps them longer.
    """
    from pycaret_server.genai.models import GenaiFeedback, GenaiSpan
    from pycaret_server.llm_endpoints.core import session_factory

    now = datetime.now(UTC)
    total = 0
    with session_factory()() as db:
        workspaces = list(db.scalars(select(GenaiTrace.workspace_id).distinct()))
    for ws in workspaces:
        with session_factory()() as db:
            cutoff = now - timedelta(days=retention_days(db, ws))
        for _ in range(max_batches):
            with session_factory()() as db:
                ids = db.scalars(
                    select(GenaiTrace.id)
                    .where(GenaiTrace.workspace_id == ws, GenaiTrace.created_at < cutoff)
                    .limit(batch)
                ).all()
                if not ids:
                    break
                # Explicit child deletes: SQLite does not enforce ON DELETE CASCADE by default.
                db.execute(delete(GenaiSpan).where(GenaiSpan.trace_pk.in_(ids)))
                db.execute(delete(GenaiFeedback).where(GenaiFeedback.trace_pk.in_(ids)))
                db.execute(delete(GenaiTrace).where(GenaiTrace.id.in_(ids)))
                db.commit()
                total += len(ids)
            if len(ids) < batch:
                break
    return total


def reap_stale_jobs(minutes: float = 60.0) -> int:
    """Fail judge jobs nothing is working on any more (the server restarted mid-job)."""
    from sqlalchemy import update

    from pycaret_server.genai.models import GenaiJudgeJob
    from pycaret_server.llm_endpoints.core import session_factory

    now = datetime.now(UTC)
    with session_factory()() as db:
        res = db.execute(
            update(GenaiJudgeJob)
            .where(
                GenaiJudgeJob.status.in_(("queued", "running")),
                GenaiJudgeJob.updated_at < now - timedelta(minutes=minutes),
            )
            .values(status="failed", error_code="genai_judge_interrupted", finished_at=now)
        )
        db.commit()
        return int(res.rowcount or 0)


def purge_ragops() -> int:
    """Guardrail events past their retention and runs a crashed process left behind."""
    from sqlalchemy import delete

    from pycaret_server.llm_endpoints.core import session_factory
    from pycaret_server.ragops import runs
    from pycaret_server.ragops.models import GuardrailEvent

    cutoff = datetime.now(UTC) - timedelta(days=get_settings().ragops_guardrail_event_days)
    with session_factory()() as db:
        res = db.execute(delete(GuardrailEvent).where(GuardrailEvent.created_at < cutoff))
        db.commit()
        n = int(res.rowcount or 0)
    return n + runs.reap_stale()


def run_maintenance() -> None:
    for fn in (purge_expired, reap_stale_jobs, purge_ragops):
        try:
            fn()
        except Exception:  # noqa: BLE001 - the next tick retries
            _log.exception("genai maintenance step failed: %s", fn.__name__)
