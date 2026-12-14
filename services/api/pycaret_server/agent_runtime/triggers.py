"""What starts an agent by itself: a schedule, an inbound webhook or a platform event.

(The fourth trigger, a pipeline step, is the ``agent`` step type of DAG pipelines:
``pipedag/steps.py``.) Every trigger funnels through :func:`fire`, which applies the same rules
as a person starting a run: the agent is active, the trigger is on, a de-bounce window, the
workspace's daily run cap and the agent's monthly budget. Runs are filed under the person who
created the trigger (tools run as them, or as the agent's identity when the version says so),
and the run records ``trigger = {kind, trigger_id, ref}``.

* **schedule**: a ``ScheduledJob`` of kind ``agent_trigger`` on the existing scheduler (leader
  lock included). Config ``{"cron": "0 7 * * 1"}`` or ``{"interval_seconds": 3600}``.
* **webhook**: ``POST /api/v1/agent-hooks/{trigger_id}`` with the trigger's secret in
  ``X-Agent-Token`` (or ``Authorization: Bearer``); the JSON body becomes ``payload`` of the
  run input. Every failure answers the same 401.
* **event**: platform events (the webhook event stream: ``run.succeeded``,
  ``deployment.drift_alert``, ``agent.run_finished`` ...) matching ``config.events``. Until the
  activity bus exists this rides on ``webhooks.fire_event``; an agent never triggers itself.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtTrigger, AgentRtVersion
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

KINDS = ("schedule", "webhook", "event")
JOB_KIND = "agent_trigger"
MAX_EVENTS = 20
MAX_INPUT_BYTES = 8_000
MAX_HOOK_BODY = 256_000


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _invalid(detail: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "agent_trigger_invalid",
                    f"The trigger is not valid: {detail}", detail=detail)  # fmt: skip


def event_names() -> list[str]:
    """Events a trigger may listen to (the platform's webhook events)."""
    try:
        from pycaret_server.api.webhooks import VALID_EVENT_TYPES

        names = set(VALID_EVENT_TYPES)
    except Exception:  # noqa: BLE001
        names = set()
    names |= {"agent.run_finished", "agent.approval_requested"}
    return sorted(names)


def normalize_config(db: Session, workspace_id: str, kind: str, config: Any) -> dict[str, Any]:
    if kind not in KINDS:
        raise _invalid(f"unknown kind {kind!r}")
    if config is not None and not isinstance(config, dict):
        raise _invalid("config must be an object")
    cfg = dict(config or {})
    if kind == "schedule":
        from apscheduler.triggers.cron import CronTrigger

        from pycaret_server.billing.account_limits import check_schedule

        if cfg.get("interval_seconds") is not None:
            iv = cfg["interval_seconds"]
            if isinstance(iv, bool) or not isinstance(iv, int) or not 60 <= iv <= 366 * 86400:
                raise _invalid("interval_seconds must be a whole number of seconds (at least 60)")
            out: dict[str, Any] = {"interval_seconds": iv}
        elif cfg.get("cron"):
            try:
                CronTrigger.from_crontab(str(cfg["cron"]), timezone="UTC")
            except (ValueError, TypeError):
                raise _invalid("cron is not a valid 5-field expression") from None
            out = {"cron": str(cfg["cron"]).strip()}
        else:
            raise _invalid("a schedule needs cron or interval_seconds")
        check_schedule(db, workspace_id, out)
        return out
    if kind == "webhook":
        return {}
    events = cfg.get("events")
    if not isinstance(events, list) or not events or len(events) > MAX_EVENTS:
        raise _invalid(f"events must be a list of 1 to {MAX_EVENTS} event names")
    known = set(event_names())
    bad = [e for e in events if e not in known]
    if bad:
        raise _invalid(f"unknown events {bad[:5]}")
    out = {"events": sorted(set(events))}
    if cfg.get("agent_id"):
        out["agent_id"] = str(cfg["agent_id"])[:36]  # only events about this agent
    return out


def _store_secret(row: AgentRtTrigger, token: str) -> None:
    row.secret_hash = hashlib.sha256(token.encode()).hexdigest()
    row.secret_prefix = token[:10]


def _check_input(value: Any) -> Any:
    if value is not None and len(json.dumps(value, default=str)) > MAX_INPUT_BYTES:
        raise _invalid("input must be small (8 KB)")
    return value


def create(
    db: Session, agent: AgentRtAgent, user_id: str, body: dict[str, Any]
) -> tuple[AgentRtTrigger, str | None]:
    """A new trigger; a webhook's secret is returned once and only its hash is kept."""
    from pycaret_server.agent_runtime.limits import check_new_trigger
    from pycaret_server.db import ScheduledJob

    kind = str(body.get("kind") or "")
    check_new_trigger(db, agent.workspace_id)
    cfg = normalize_config(db, agent.workspace_id, kind, body.get("config"))
    interval = body.get("min_interval_seconds", 60)
    if isinstance(interval, bool) or not isinstance(interval, int) or not 0 <= interval <= 86400:
        raise _invalid("min_interval_seconds must be between 0 and 86400")
    version = body.get("version")
    if version is not None:
        _version(db, agent, version)
    row = AgentRtTrigger(
        workspace_id=agent.workspace_id,
        agent_id=agent.id,
        kind=kind,
        config=cfg,
        input=_check_input(body.get("input")),
        version=version,
        enabled=bool(body.get("enabled", True)),
        min_interval_seconds=interval,
        created_by=user_id,
    )
    token = None
    if kind == "webhook":
        token = "agt_" + secrets.token_urlsafe(32)
        _store_secret(row, token)
    db.add(row)
    db.flush()
    if kind == "schedule":
        job = ScheduledJob(workspace_id=agent.workspace_id, kind=JOB_KIND, target_id=agent.id,
                           schedule=cfg, spec={"trigger_id": row.id}, enabled=row.enabled,
                           created_by=user_id)  # fmt: skip
        db.add(job)
        db.flush()
        row.scheduled_job_id = job.id
    db.commit()
    db.refresh(row)
    _sync_job(db, row)
    return row, token


def _version(db: Session, agent: AgentRtAgent, number: Any) -> AgentRtVersion:
    if isinstance(number, bool) or not isinstance(number, int):
        raise _invalid("version must be a number")
    v = db.scalar(select(AgentRtVersion).where(AgentRtVersion.agent_id == agent.id,
                                               AgentRtVersion.version == number))  # fmt: skip
    if v is None:
        raise _invalid(f"version {number} does not exist")
    return v


def _sync_job(db: Session, row: AgentRtTrigger) -> None:
    if not row.scheduled_job_id:
        return
    from pycaret_server.db import ScheduledJob
    from pycaret_server.scheduler import schedule_job, unschedule_job

    job = db.get(ScheduledJob, row.scheduled_job_id)
    if job is None:
        return
    job.enabled = bool(row.enabled)
    job.schedule = dict(row.config)
    db.commit()
    try:
        if job.enabled:
            schedule_job(job)
        else:
            unschedule_job(job.id)
    except Exception:  # noqa: BLE001 - hydrated at the next start
        _log.warning("could not (un)schedule agent trigger %s", row.id, exc_info=True)


def update(db: Session, row: AgentRtTrigger, body: dict[str, Any]) -> AgentRtTrigger:
    agent = db.get(AgentRtAgent, row.agent_id)
    if "config" in body:
        row.config = normalize_config(db, row.workspace_id, row.kind, body["config"])
    if "enabled" in body:
        row.enabled = bool(body["enabled"])
    if "input" in body:
        row.input = _check_input(body["input"])
    if "version" in body:
        if body["version"] is not None and agent is not None:
            _version(db, agent, body["version"])
        row.version = body["version"]
    if "min_interval_seconds" in body:
        iv = body["min_interval_seconds"]
        if isinstance(iv, bool) or not isinstance(iv, int) or not 0 <= iv <= 86400:
            raise _invalid("min_interval_seconds must be between 0 and 86400")
        row.min_interval_seconds = iv
    db.commit()
    _sync_job(db, row)
    db.refresh(row)
    return row


def delete(db: Session, row: AgentRtTrigger) -> None:
    from pycaret_server.db import ScheduledJob

    job_id = row.scheduled_job_id
    db.delete(row)
    if job_id:
        job = db.get(ScheduledJob, job_id)
        if job is not None:
            db.delete(job)
    db.commit()
    if job_id:
        from pycaret_server.scheduler import unschedule_job

        try:
            unschedule_job(job_id)
        except Exception:  # noqa: BLE001
            _log.debug("unschedule failed", exc_info=True)


def rotate_secret(db: Session, row: AgentRtTrigger) -> str:
    if row.kind != "webhook":
        raise ApiError(status.HTTP_409_CONFLICT, "agent_trigger_no_secret",
                       "Only webhook triggers have a secret.")  # fmt: skip
    token = "agt_" + secrets.token_urlsafe(32)
    _store_secret(row, token)
    db.commit()
    return token


def as_dict(row: AgentRtTrigger) -> dict[str, Any]:
    return {
        "id": row.id,
        "agent_id": row.agent_id,
        "kind": row.kind,
        "config": row.config,
        "input": row.input,
        "version": row.version,
        "enabled": row.enabled,
        "min_interval_seconds": row.min_interval_seconds,
        "secret_prefix": row.secret_prefix,
        "hook_path": f"/api/v1/agent-hooks/{row.id}" if row.kind == "webhook" else None,
        "last_fired_at": row.last_fired_at,
        "last_status": row.last_status,
        "last_error": row.last_error,
        "last_run_id": row.last_run_id,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


# ------------------------------------------------------------------- firing


def fire(
    db: Session, row: AgentRtTrigger, *, ref: str | None = None, payload: Any = None
) -> dict[str, Any]:
    """Start a run unless a rule says no; the outcome is stored on the trigger.

    Returns ``{"status": "started"|"disabled"|"debounced"|"limited"|"failed", "run_id"?}``.
    """
    from pycaret_server.agent_runtime import dispatch, limits, ship
    from pycaret_server.db import User

    t = _now()

    def done(state: str, error: str | None = None, run_id: str | None = None) -> dict[str, Any]:
        row.last_status = state
        row.last_error = error[:300] if error else None
        if state in ("started", "failed"):
            row.last_fired_at = t
        if run_id:
            row.last_run_id = run_id
        db.commit()
        return {"status": state, **({"run_id": run_id} if run_id else {})}

    agent = db.get(AgentRtAgent, row.agent_id)
    if agent is None or agent.status != "active" or not row.enabled:
        return done("disabled")
    last = _aware(row.last_fired_at)
    if last is not None and (t - last) < timedelta(seconds=row.min_interval_seconds):
        return done("debounced")
    user = db.get(User, row.created_by) if row.created_by else None
    if user is None or not user.is_active:
        return done("failed", "the person who created this trigger has no active account")
    try:
        limits.check_new_run(db, agent.workspace_id)
        ship.check_budget(db, agent)
    except ApiError as exc:
        db.rollback()
        return done("limited", str(exc.detail))
    try:
        v = _version(db, agent, row.version or agent.latest_version)
    except ApiError as exc:
        return done("failed", str(exc.detail))
    run_input: Any = row.input
    if payload is not None:
        run_input = {"input": row.input, "payload": payload}
    run = dispatch.start_run(db, agent, v, user, run_input,
                             trigger={"kind": row.kind, "trigger_id": row.id, "ref": ref})  # fmt: skip
    return done("started", run_id=run.id)


def run_schedule_tick(job_id: str) -> None:
    """Handler of the ``agent_trigger`` scheduled job."""
    from pycaret_server.db import ScheduledJob, get_session

    with get_session() as db:
        job = db.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        row = db.get(AgentRtTrigger, (job.spec or {}).get("trigger_id") or "")
        if row is None:
            job.last_status, job.last_error, job.last_run_at = "error", "trigger not found", _now()
            db.commit()
            return
        res = fire(db, row, ref=f"schedule:{job_id}")
        job.last_run_at = _now()
        job.last_status = "ok" if res["status"] == "started" else (
            "error" if res["status"] == "failed" else "skipped")  # fmt: skip
        job.last_error = row.last_error if job.last_status != "ok" else None
        db.commit()


def _unauthorized() -> ApiError:
    return ApiError(status.HTTP_401_UNAUTHORIZED, "agent_hook_unauthorized",
                    "The trigger does not exist or the token is wrong.")  # fmt: skip


def handle_hook(
    db: Session, trigger_id: str, headers: dict[str, str], body: bytes
) -> dict[str, Any]:
    """Inbound webhook: the trigger's own secret authenticates it (never a user session)."""
    row = db.get(AgentRtTrigger, trigger_id)
    h = {k.lower(): v for k, v in headers.items()}
    token = h.get("x-agent-token") or ""
    if not token and h.get("authorization", "").lower().startswith("bearer "):
        token = h["authorization"][7:].strip()
    if row is None or row.kind != "webhook" or not row.secret_hash or not token:
        raise _unauthorized()
    if not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), row.secret_hash):
        raise _unauthorized()
    if len(body) > MAX_HOOK_BODY:
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "agent_hook_too_large",
                       "The request body is too large.", max_bytes=MAX_HOOK_BODY)  # fmt: skip
    payload: Any = None
    if body:
        try:
            payload = json.loads(body)
        except ValueError:
            payload = body.decode("utf-8", "replace")[:MAX_INPUT_BYTES]
    return fire(db, row, ref="webhook", payload=payload)


def on_platform_event(event_type: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Start the agents whose event triggers listen to ``event_type`` (never raises)."""
    ws = (payload or {}).get("workspace_id")
    if not ws:
        return []
    from pycaret_server.db import get_session

    out: list[dict[str, Any]] = []
    try:
        with get_session() as db:
            rows = db.scalars(select(AgentRtTrigger).where(
                AgentRtTrigger.workspace_id == ws, AgentRtTrigger.kind == "event",
                AgentRtTrigger.enabled.is_(True))).all()  # fmt: skip
            for row in rows:
                cfg = row.config or {}
                if event_type not in (cfg.get("events") or []):
                    continue
                if payload.get("agent_id") == row.agent_id:
                    continue  # an agent never triggers itself
                if cfg.get("agent_id") and payload.get("agent_id") != cfg["agent_id"]:
                    continue
                small = {
                    k: v
                    for k, v in payload.items()
                    if isinstance(v, (str, int, float, bool)) or v is None
                }
                out.append(
                    fire(db, row, ref=f"event:{event_type}", payload={"event": event_type, **small})
                )
    except Exception:  # noqa: BLE001 - an agent trigger never breaks the event
        _log.exception("agent event triggers for %s failed", event_type)
    return out
