"""The serving tick: one scheduler job for everything time-based in model serving.

Every ``serving_tick_seconds`` (API scheduler):

1. rollouts: next canary step, verification, automatic rollback;
2. SLOs: evaluate, alert on a change of state;
3. async predictions: forget expired answers, re-queue requests whose job was lost;
4. serving runtimes: refresh the shown status (readiness probe), after the fleet autoscaler
   (``ops_fleet.autoscale``, operator opt-in) moved the replicas of pool-hosted runtimes;
5. stream consumers: a consumer whose lease ran out is shown as stopped;
6. deploy targets: status sync of the models deployed to customer platforms.

Each part is isolated: one failing never stops the others.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

_log = logging.getLogger("pycaret.serving_ops.tick")


def _now() -> datetime:
    return datetime.now(UTC)


def run_tick(session_factory: Callable[[], Session], *, probe_runtimes: bool = True) -> dict[str, Any]:
    from pycaret_server.serving_ops import async_predict, rollouts, slo
    from pycaret_server.serving_ops.models import ServingRuntime, StreamConsumer

    out: dict[str, Any] = {}

    def step(name: str, fn: Callable[[Session], Any]) -> None:
        db = session_factory()
        try:
            out[name] = fn(db)
        except Exception:  # noqa: BLE001
            _log.warning("serving tick: %s failed", name, exc_info=True)
            db.rollback()
            out[name] = "failed"
        finally:
            db.close()

    step("rollouts", rollouts.advance_all)
    step("slo", lambda db: len(slo.check_all(db)))
    def autoscale(db: Session) -> Any:
        from pycaret_server.ops_fleet import autoscale as fleet_autoscale

        return fleet_autoscale.run_tick(db)

    step("autoscale", autoscale)
    step("async_expired", async_predict.expire)
    step("async_requeued", async_predict.requeue_stale)

    def runtimes(db: Session) -> int:
        from pycaret_server.serving_ops import gateway

        rows = db.scalars(select(ServingRuntime)).all()
        for rt in rows:
            info = gateway.probe(rt)
            rt.status = info["status"]
            rt.status_detail = info.get("detail")
            rt.checked_at = _now()
        db.commit()
        return len(rows)

    if probe_runtimes:
        step("runtimes", runtimes)

    def streams(db: Session) -> int:
        n = db.execute(
            update(StreamConsumer)
            .where(
                StreamConsumer.state == "running",
                StreamConsumer.lease_until.is_not(None),
                StreamConsumer.lease_until < _now(),
            )
            .values(state="stopped", lease_owner=None, lease_until=None)
        ).rowcount
        db.commit()
        return int(n or 0)

    step("streams", streams)

    def targets(_db: Session) -> Any:
        from pycaret_server.deploytargets import service as target_service

        return target_service.sync_all(session_factory)

    step("deploy_targets", targets)
    return out


def schedule(scheduler: Any, session_factory: Callable[[], Session], seconds: int) -> None:
    """Register the tick on the API scheduler (idempotent)."""
    from apscheduler.triggers.interval import IntervalTrigger

    scheduler.add_job(
        run_tick,
        IntervalTrigger(seconds=max(5, int(seconds))),
        args=[session_factory],
        id="serving_tick",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
