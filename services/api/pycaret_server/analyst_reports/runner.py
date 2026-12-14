"""One run of a report schedule: render, check the alert, deliver, write the history row."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.analyst_reports import alerts, delivery, limits, render, sources
from pycaret_server.analyst_reports.sources import ReportContent
from pycaret_server.db import ReportRun, ReportSchedule, User, WorkspaceMember
from pycaret_server.errors import ApiError
from pycaret_server.pred_schedules.errors import RunError

_log = logging.getLogger("pycaret.reports")

#: A schedule that failed this many runs in a row is paused.
AUTO_PAUSE_AFTER = 5
#: Failures that cannot fix themselves: pause at once.
PAUSE_NOW_CODES = {"report_owner_gone", "report_source_gone", "report_metric_unavailable", "report_plan_invalid"}


def _check_owner(db: Session, sched: ReportSchedule) -> None:
    from pycaret_server.api.connections import SQL_RUN_ROLES, SQL_SOURCE_KINDS
    from pycaret_server.api.project_access import READ_ONLY_WORKSPACE_ROLES
    from pycaret_server.db import DataSource

    user = db.get(User, sched.created_by) if sched.created_by else None
    if user is None or not user.is_active:
        raise RunError("the person who created this report is gone", code="report_owner_gone")
    if user.is_superuser:
        return
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == sched.workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    if m is None or m.role in READ_ONLY_WORKSPACE_ROLES:
        raise RunError("the person who created this report can no longer edit this workspace", code="report_owner_gone")
    ds = db.get(DataSource, sched.data_source_id) if sched.data_source_id else None
    if ds is not None and ds.kind in SQL_SOURCE_KINDS and m.role not in SQL_RUN_ROLES:
        raise RunError(
            "the person who created this report can no longer run queries on this source", code="report_owner_gone"
        )


def _evaluate_alert(
    sched: ReportSchedule, content: ReportContent, trigger: str
) -> tuple[bool, str | None, dict[str, Any], str | None, float | None]:
    """``(fire, alert_text, new_state, why, previous)``."""
    state = dict(sched.state or {})
    previous = state.get("last_value")
    previous = float(previous) if isinstance(previous, (int, float)) else None
    if not sched.alert:
        return False, None, state, None, previous
    if trigger != "schedule":
        # "Send now" never moves the breach state; it shows the banner when the condition holds.
        hit = alerts.breached(sched.alert, content.value, previous)
        text = render_alert(sched, content, previous) if hit else None
        return False, text, state, "manual", previous
    fire, new_state, why = alerts.decide(sched.alert, state, content.value, previous)
    text = render_alert(sched, content, previous) if fire else None
    return fire, text, new_state, why, previous


def render_alert(sched: ReportSchedule, content: ReportContent, previous: float | None) -> str:
    return render.alert_line(sched.alert or {}, content, previous, sched.language)


def _fail(db: Session, sched: ReportSchedule, run: ReportRun, code: str, params: dict, message: str) -> None:
    run.status, run.error, run.error_code, run.error_params = "failed", message[:500], code, params
    sched.consecutive_failures = (sched.consecutive_failures or 0) + 1
    sched.last_status = "failed"
    if run.trigger == "schedule" and (code in PAUSE_NOW_CODES or sched.consecutive_failures >= AUTO_PAUSE_AFTER):
        sched.enabled = False
        try:
            from pycaret_server.analyst_reports import jobs

            jobs.unschedule(sched.id)
        except Exception:  # noqa: BLE001
            _log.exception("could not unschedule %s", sched.id)
    details = dict(run.details or {})
    try:
        details["failure_email"] = delivery.notify_failure(db, sched, run) if run.trigger == "schedule" else False
        details["webhook"] = delivery.send_webhook(sched, run, None, delivery.EVENT_FAILED)
    except Exception:  # noqa: BLE001
        _log.exception("failure notice of report %s failed", sched.id)
    run.details = details


def _inbox_failure(sched: ReportSchedule, run: ReportRun) -> None:
    """Inbox (inbox-activity): the owner sees a failed run next to other work items.

    Called after the run is committed: ``activity.emit`` writes through its own session, which
    would wait on the runner's open write transaction (SQLite) if called inside it.
    """
    try:
        from pycaret_server.activity import emit

        emit(
            "report.failed",
            workspace_id=sched.workspace_id,
            entity_kind="report",
            entity_id=sched.id,
            entity_name=sched.name,
            summary=f"{sched.name}: {run.error or run.error_code}"[:300],
            severity="error",
            payload={"run_id": run.id, "error_code": run.error_code, "paused": not sched.enabled},
            owners=[sched.created_by] if sched.created_by else [],
            link=f"/workspaces/{sched.workspace_id}/subscriptions?schedule={sched.id}",
        )
    except Exception:  # noqa: BLE001
        _log.debug("report failure not sent to the inbox", exc_info=True)


def run_schedule(db: Session, sched: ReportSchedule, trigger: str) -> ReportRun:
    """One run with its bookkeeping. Never raises; returns the committed history row."""
    run = ReportRun(
        schedule_id=sched.id,
        workspace_id=sched.workspace_id,
        status="running",
        trigger=trigger,
        started_at=datetime.now(UTC),
    )
    db.add(run)
    db.commit()
    t0 = time.perf_counter()
    try:
        _check_owner(db, sched)
        content = sources.build_source(db, sched).render()
        fire, alert_text, new_state, why, previous = _evaluate_alert(sched, content, trigger)
        run.rows, run.value, run.previous_value, run.alert_fired = len(content.rows), content.value, previous, fire
        run.status = "succeeded"  # the webhook payload reads it
        details: dict[str, Any] = {"alert": {"why": why} if why else None, "notes": content.notes}
        if content.definition:
            details["definition"] = content.definition
        # Report mode always delivers; alert mode only on a breach (or a manual "send now").
        send = trigger == "manual" or sched.mode == "report" or fire
        if send:
            event = delivery.EVENT_ALERT if fire else delivery.EVENT_DELIVERED
            out = delivery.deliver_success(db, sched, run, content, alert_text=alert_text, event=event)
            details["email"], details["webhook"] = out["email"], out["webhook"]
            run.delivered_to = {"email": list(out["email"].get("to") or []), "webhook": out["webhook"].get("fired", 0)}
        else:
            run.delivered_to = {"email": [], "webhook": 0}
        run.details = details
        sched.consecutive_failures, sched.failure_notified_at, sched.last_status = 0, None, "succeeded"
        if trigger == "schedule":
            if content.value is not None:
                new_state["last_value"] = content.value
            sched.state = new_state
    except (RunError, ApiError) as exc:
        code = exc.code
        params = dict(exc.params)
        message = str(exc) if isinstance(exc, RunError) else str(exc.detail)
        _fail(db, sched, run, code, params, message)
    except Exception as exc:  # noqa: BLE001 - a run must never take the scheduler down
        _log.exception("report %s crashed", sched.id)
        crash = RunError(type(exc).__name__, code="report_run_failed")
        _fail(db, sched, run, crash.code, {}, str(crash))
    now = datetime.now(UTC)
    run.finished_at = now
    run.duration_ms = int((time.perf_counter() - t0) * 1000)
    sched.last_run_at = now
    db.commit()
    db.refresh(run)
    if run.status == "failed":
        _inbox_failure(sched, run)
    return run
