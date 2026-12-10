"""Canary and blue/green rollouts with an automatic rollback guard.

Built on the challengers of a deployment (nothing parallel):

- ``canary``: an existing challenger answers ``steps[0]`` % of the traffic (split mode),
  then each following step after ``step_seconds``; after the last step it is promoted
  (``challengers.promote_now``) and the rollout *verifies* the new champion for one more
  ``step_seconds``.
- ``blue_green``: the challenger is loaded (warm check), promoted at once, then verified.

Guard: while a step (or the verification) runs, the requests answered by the new model
are checked against ``max_error_rate`` and ``max_p95_ms`` once they reach
``min_requests``. A breach rolls back automatically: the challenger goes back to paused
at 0 %, or (after the switch) the former champion is promoted again. Few requests never
block progress: the bake time is time-based, a guard needs data to fire.

The serving tick (``serving_ops.tick``) calls :func:`advance_all`.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import challengers
from pycaret_server.db import ChallengerLog, Deployment, DeploymentChallenger, Pipeline, PredictionLog
from pycaret_server.errors import ApiError
from pycaret_server.serving_ops.models import DeploymentRollout
from pycaret_server.serving_ops.slo import percentile

_log = logging.getLogger("pycaret.serving_ops.rollouts")

STRATEGIES = ("canary", "blue_green")
ACTIVE_STATES = ("running", "paused", "verifying")
DEFAULT_STEPS = [10, 25, 50]
DEFAULT_STEP_SECONDS = 600
MIN_STEP_SECONDS = 60
MAX_STEP_SECONDS = 86_400
DEFAULT_MIN_REQUESTS = 50
#: Rows read per check (newest first).
MAX_CHECK_ROWS = 20_000


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _iso(dt: datetime | None) -> str | None:
    dt = _aware(dt)
    return dt.isoformat() if dt is not None else None


def active_rollout(db: Session, deployment_id: str) -> DeploymentRollout | None:
    return db.scalar(
        select(DeploymentRollout)
        .where(
            DeploymentRollout.deployment_id == deployment_id,
            DeploymentRollout.state.in_(ACTIVE_STATES),
        )
        .order_by(DeploymentRollout.created_at.desc())
        .limit(1)
    )


def latest_rollout(db: Session, deployment_id: str) -> DeploymentRollout | None:
    return active_rollout(db, deployment_id) or db.scalar(
        select(DeploymentRollout)
        .where(DeploymentRollout.deployment_id == deployment_id)
        .order_by(DeploymentRollout.created_at.desc())
        .limit(1)
    )


def current_percent(r: DeploymentRollout) -> int:
    if r.state in ("completed",) or (r.state == "verifying") or (
        r.state == "paused" and r.paused_from == "verifying"
    ):
        return 100
    if r.state in ("rolled_back", "cancelled"):
        return 0
    if r.strategy == "blue_green":
        return 100
    steps = list(r.steps or [])
    if not steps:
        return 0
    return int(steps[min(r.step_index, len(steps) - 1)])


def serialise(r: DeploymentRollout) -> dict[str, Any]:
    return {
        "id": r.id,
        "deployment_id": r.deployment_id,
        "challenger_id": r.challenger_id,
        "challenger_pipeline_id": r.challenger_pipeline_id,
        "champion_pipeline_id": r.champion_pipeline_id,
        "strategy": r.strategy,
        "steps": list(r.steps or []),
        "step_index": r.step_index,
        "current_percent": current_percent(r),
        "step_seconds": r.step_seconds,
        "step_started_at": _iso(r.step_started_at),
        "state": r.state,
        "guard": dict(r.guard or {}),
        "last_check": r.last_check,
        "reason": r.reason,
        "history": list(r.history or []),
        "created_by": r.created_by,
        "created_at": _iso(r.created_at),
        "finished_at": _iso(r.finished_at),
    }


def _event(r: DeploymentRollout, event: str, **extra: Any) -> None:
    item = {"at": _now().isoformat(), "event": event, **{k: v for k, v in extra.items() if v is not None}}
    r.history = [*(r.history or []), item][-100:]


# ---------------------------------------------------------------- validation


def clean_steps(raw: Any, max_split: int) -> list[int]:
    if raw is None:
        steps = [s for s in DEFAULT_STEPS if s <= max_split] or [max(1, min(max_split, 10))]
        return steps
    if not isinstance(raw, list) or not raw or len(raw) > 10:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "rollout_steps_invalid",
            "steps must be 1 to 10 whole percentages, each larger than the one before, below 100",
        )
    out: list[int] = []
    for v in raw:
        if isinstance(v, bool) or not isinstance(v, int | float) or v != int(v):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "rollout_steps_invalid",
                "steps must be 1 to 10 whole percentages, each larger than the one before, below 100",
            )
        p = int(v)
        if p < 1 or p > 99 or (out and p <= out[-1]):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "rollout_steps_invalid",
                "steps must be 1 to 10 whole percentages, each larger than the one before, below 100",
            )
        out.append(p)
    if out[-1] > max_split:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "challenger_split_limit",
            f"Challengers may answer at most {max_split}% of the traffic on this account "
            f"(this would be {out[-1]}%). Lower the shares, or see the Usage page for "
            "your evaluation limits.",
            max=max_split,
            requested=out[-1],
        )
    return out


def clean_guard(raw: Any, slo_p95: float | None, slo_err: float | None) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}

    def num(name: str, lo: float, hi: float) -> float | None:
        v = raw.get(name)
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= float(v) <= hi:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "rollout_guard_invalid",
                "guard values: max_error_rate 0..1, max_p95_ms 1..600000, min_requests 1..100000",
            )
        return float(v)

    err = num("max_error_rate", 0.0, 1.0)
    p95 = num("max_p95_ms", 1.0, 600_000.0)
    mn = num("min_requests", 1, 100_000)
    return {
        "max_error_rate": err if err is not None else (slo_err if slo_err is not None else 0.05),
        "max_p95_ms": p95 if p95 is not None else slo_p95,
        "min_requests": int(mn) if mn is not None else DEFAULT_MIN_REQUESTS,
    }


def clean_step_seconds(raw: Any) -> int:
    if raw is None:
        return DEFAULT_STEP_SECONDS
    if isinstance(raw, bool) or not isinstance(raw, int | float) or not (
        MIN_STEP_SECONDS <= raw <= MAX_STEP_SECONDS
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "rollout_step_seconds_invalid",
            f"step_seconds must be between {MIN_STEP_SECONDS} and {MAX_STEP_SECONDS}",
            min=MIN_STEP_SECONDS,
            max=MAX_STEP_SECONDS,
        )
    return int(raw)


# ---------------------------------------------------------------- start


def start(
    db: Session,
    d: Deployment,
    c: DeploymentChallenger,
    *,
    actor_id: str,
    strategy: str,
    steps: list[int],
    step_seconds: int,
    guard: dict[str, Any],
) -> DeploymentRollout:
    """Create the rollout and apply its first step (canary) or the switch (blue/green)."""
    if active_rollout(db, d.id) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "rollout_already_running",
            "this deployment already has a rollout in progress; finish or roll it back first",
        )
    if strategy == "canary":
        challengers.check_split(db, d, steps[0], excluding=c.id)
    else:
        # Blue/green: the new model must load before any traffic moves.
        _warm(db, d, c)
    r = DeploymentRollout(
        deployment_id=d.id,
        workspace_id=d.workspace_id,
        challenger_id=c.id,
        challenger_pipeline_id=c.pipeline_id,
        champion_pipeline_id=d.pipeline_id,
        strategy=strategy,
        steps=steps if strategy == "canary" else [],
        step_index=0,
        step_seconds=step_seconds,
        step_started_at=_now(),
        state="running",
        guard=guard,
        history=[],
        created_by=actor_id,
    )
    _event(r, "started", percent=steps[0] if strategy == "canary" else None, detail=strategy)
    db.add(r)
    if strategy == "canary":
        c.mode = "split"
        c.split_percent = steps[0]
        db.commit()
        db.refresh(r)
        return r
    db.flush()
    _promote(db, d, r, c)
    return r


def _warm(db: Session, d: Deployment, c: DeploymentChallenger) -> None:
    from pycaret_server.serving_ops import gateway

    pipe = db.get(Pipeline, c.pipeline_id)
    try:
        if pipe is None:
            raise FileNotFoundError(c.pipeline_id)
        gateway.resolve(db, d).input_columns(challengers.challenger_key(d.endpoint_slug, c.id), pipe.stored_path)
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "challenger_model_unreadable",
            "the model file of this challenger could not be read",
        ) from exc


def _promote(db: Session, d: Deployment, r: DeploymentRollout, c: DeploymentChallenger) -> None:
    challengers.promote_now(db, d, c, r.created_by or d.created_by)
    # promote_now commits; ``r`` is persistent.
    r.state = "verifying"
    r.step_started_at = _now()
    r.challenger_id = None
    _event(r, "promoted", percent=100)
    db.commit()
    db.refresh(r)


# ---------------------------------------------------------------- checks


def _stats(latencies: list[float], statuses: list[str]) -> dict[str, Any]:
    n = len(statuses)
    errors = sum(1 for s in statuses if s != "ok")
    return {
        "requests": n,
        "error_rate": (errors / n) if n else None,
        "p95_ms": percentile(latencies, 0.95),
        "at": _now().isoformat(),
    }


def canary_stats(db: Session, r: DeploymentRollout) -> dict[str, Any]:
    since = _aware(r.step_started_at) or _now()
    rows = db.execute(
        select(ChallengerLog.status, ChallengerLog.latency_ms)
        .where(
            ChallengerLog.challenger_id == r.challenger_id,
            ChallengerLog.served.is_(True),
            ChallengerLog.created_at >= since,
        )
        .limit(MAX_CHECK_ROWS)
    ).all()
    return _stats([float(ms) for st, ms in rows if st == "ok" and ms is not None], [st for st, _ in rows])


def verify_stats(db: Session, r: DeploymentRollout) -> dict[str, Any]:
    since = _aware(r.step_started_at) or _now()
    rows = db.execute(
        select(PredictionLog.status, PredictionLog.latency_ms, PredictionLog.meta)
        .where(
            PredictionLog.deployment_id == r.deployment_id,
            PredictionLog.created_at >= since,
            PredictionLog.source.is_(None),
        )
        .limit(MAX_CHECK_ROWS)
    ).all()
    mine = [(st, ms) for st, ms, meta in rows if not (meta or {}).get("challenger_id")]
    return _stats([float(ms) for st, ms in mine if st == "ok" and ms is not None], [st for st, _ in mine])


def breach_reason(stats: dict[str, Any], guard: dict[str, Any]) -> str | None:
    if (stats.get("requests") or 0) < int(guard.get("min_requests") or DEFAULT_MIN_REQUESTS):
        return None
    err, max_err = stats.get("error_rate"), guard.get("max_error_rate")
    if err is not None and max_err is not None and err > float(max_err):
        return "error_rate_above_guard"
    p95, max_p95 = stats.get("p95_ms"), guard.get("max_p95_ms")
    if p95 is not None and max_p95 is not None and p95 > float(max_p95):
        return "latency_above_guard"
    return None


def advance(db: Session, r: DeploymentRollout, *, force: bool = False) -> DeploymentRollout:
    """One check of a running / verifying rollout (``force`` skips the bake time)."""
    if r.state not in ("running", "verifying"):
        return r
    d = db.get(Deployment, r.deployment_id)
    if d is None:
        return r
    elapsed = (_now() - (_aware(r.step_started_at) or _now())).total_seconds()
    if r.state == "running":
        c = db.get(DeploymentChallenger, r.challenger_id) if r.challenger_id else None
        if c is None:
            r.state = "cancelled"
            r.reason = "challenger_removed"
            r.finished_at = _now()
            _event(r, "rolled_back", detail="challenger_removed")
            db.commit()
            return r
        stats = canary_stats(db, r)
        r.last_check = stats
        reason = breach_reason(stats, r.guard or {})
        if reason is not None:
            return rollback(db, r, reason=reason)
        if not force and elapsed < r.step_seconds:
            db.commit()
            return r
        steps = list(r.steps or [])
        if r.strategy == "canary" and r.step_index + 1 < len(steps):
            nxt = int(steps[r.step_index + 1])
            try:
                challengers.check_split(db, d, nxt, excluding=c.id)
            except ApiError:
                # The cap changed under us: hold at the current step.
                db.commit()
                return r
            r.step_index += 1
            c.mode = "split"
            c.split_percent = nxt
            r.step_started_at = _now()
            _event(r, "step", percent=nxt)
            db.commit()
            return r
        try:
            _promote(db, d, r, c)
        except Exception:  # noqa: BLE001 - keep the champion; tell the owner why
            _log.warning("rollout %s: promotion failed", r.id, exc_info=True)
            db.rollback()
            r = db.get(DeploymentRollout, r.id) or r
            return rollback(db, r, reason="promotion_failed")
        return r
    # verifying
    stats = verify_stats(db, r)
    r.last_check = stats
    reason = breach_reason(stats, r.guard or {})
    if reason is not None:
        return rollback(db, r, reason=reason)
    if force or elapsed >= r.step_seconds:
        r.state = "completed"
        r.finished_at = _now()
        _event(r, "completed", percent=100)
        db.commit()
        _fire("deployment.rollout_completed", d, r)
        return r
    db.commit()
    return r


def rollback(db: Session, r: DeploymentRollout, *, reason: str) -> DeploymentRollout:
    """Send all traffic back to the model that served before the rollout."""
    d = db.get(Deployment, r.deployment_id)
    phase = r.paused_from if r.state == "paused" else r.state
    if d is not None and phase == "running" and r.challenger_id:
        c = db.get(DeploymentChallenger, r.challenger_id)
        if c is not None:
            c.mode = "paused"
            c.split_percent = 0
    elif d is not None and phase == "verifying" and r.champion_pipeline_id:
        former = db.scalar(
            select(DeploymentChallenger).where(
                DeploymentChallenger.deployment_id == d.id,
                DeploymentChallenger.pipeline_id == r.champion_pipeline_id,
            )
        )
        if former is not None and d.pipeline_id != r.champion_pipeline_id:
            challengers.promote_now(db, d, former, r.created_by or d.created_by)
    r.state = "rolled_back"
    r.reason = reason
    r.finished_at = _now()
    r.paused_from = None
    _event(r, "rolled_back", detail=reason)
    db.commit()
    db.refresh(r)
    if d is not None:
        _fire("deployment.rollout_rolled_back", d, r)
    return r


def pause(db: Session, r: DeploymentRollout) -> DeploymentRollout:
    if r.state not in ("running", "verifying"):
        raise _not_active()
    r.paused_from = r.state
    r.state = "paused"
    _event(r, "paused")
    db.commit()
    db.refresh(r)
    return r


def resume(db: Session, r: DeploymentRollout) -> DeploymentRollout:
    if r.state != "paused":
        raise ApiError(status.HTTP_409_CONFLICT, "rollout_not_paused", "this rollout is not paused")
    r.state = r.paused_from or "running"
    r.paused_from = None
    # The bake time of the current step starts again.
    r.step_started_at = _now()
    _event(r, "resumed")
    db.commit()
    db.refresh(r)
    return r


def _not_active() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT, "rollout_not_active", "this rollout has already finished"
    )


def advance_all(db: Session) -> int:
    """Check every running / verifying rollout once (serving tick). Returns how many."""
    ids = db.scalars(
        select(DeploymentRollout.id).where(DeploymentRollout.state.in_(("running", "verifying")))
    ).all()
    n = 0
    for rid in ids:
        try:
            r = db.get(DeploymentRollout, rid, with_for_update=True)
            if r is None:
                continue
            advance(db, r)
            n += 1
        except Exception:  # noqa: BLE001 - one broken rollout never blocks the others
            _log.warning("rollout %s check failed", rid, exc_info=True)
            db.rollback()
    return n


def _fire(event: str, d: Deployment, r: DeploymentRollout) -> None:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(
            event,
            {
                "workspace_id": d.workspace_id,
                "deployment_id": d.id,
                "endpoint_slug": d.endpoint_slug,
                "rollout": serialise(r),
            },
        )
    except Exception:  # noqa: BLE001 - notifications are best effort
        _log.warning("webhook %s failed", event, exc_info=True)
