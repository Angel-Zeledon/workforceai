"""Scheduler hook: advance running backfills every few seconds (safe on every replica)."""

from __future__ import annotations

import logging

_log = logging.getLogger(__name__)
SWEEP_JOB_ID = "system:transform-backfill-sweep"


def schedule_backfill_sweep() -> None:
    from apscheduler.triggers.interval import IntervalTrigger

    from pycaret_server.scheduler import get_scheduler

    get_scheduler().add_job(
        _sweep_job,
        IntervalTrigger(seconds=10),
        id=SWEEP_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


def _sweep_job() -> None:
    from pycaret_server.transforms import backfill

    try:
        backfill.sweep()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("backfill sweep failed")
