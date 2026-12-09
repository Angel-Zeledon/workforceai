"""Shared rules of GenAI ops: switch, roles, caps of the evaluation account, retention, purge."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.genai.models import GenaiTrace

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


def retention_days(db: Session, workspace_id: str) -> int:
    days = get_settings().genai_trace_retention_days
    lim = _plan_limits(db, workspace_id)
    cap = getattr(lim, "max_trace_retention_days", None) if lim is not None else None
    return min(days, cap) if cap else days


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
    """Delete traces past their ``expires_at`` (spans and feedback go with them)."""
    from pycaret_server.llm_endpoints.core import session_factory

    now = datetime.now(UTC)
    total = 0
    for _ in range(max_batches):
        with session_factory()() as db:
            ids = db.scalars(
                select(GenaiTrace.id).where(GenaiTrace.expires_at < now).limit(batch)
            ).all()
            if not ids:
                break
            from pycaret_server.genai.models import GenaiFeedback, GenaiSpan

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


def run_maintenance() -> None:
    for fn in (purge_expired, reap_stale_jobs):
        try:
            fn()
        except Exception:  # noqa: BLE001 - the next tick retries
            _log.exception("genai maintenance step failed: %s", fn.__name__)
