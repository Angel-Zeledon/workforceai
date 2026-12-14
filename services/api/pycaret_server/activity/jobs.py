"""Scheduled work of the inbox: expire old events and send the daily digests."""

from __future__ import annotations

import logging

from apscheduler.triggers.interval import IntervalTrigger

_log = logging.getLogger(__name__)

PRUNE_JOB_ID = "system:activity-prune"
DIGEST_JOB_ID = "system:inbox-digest"


def run_prune() -> None:
    from pycaret_server.activity import service
    from pycaret_server.db import get_session

    try:
        with get_session() as db:
            service.prune(db)
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("activity prune failed")


def run_digest() -> None:
    from pycaret_server.activity import digest

    try:
        digest.run_daily()
    except Exception:  # noqa: BLE001
        _log.exception("inbox digest failed")


def schedule() -> None:
    from pycaret_server.scheduler import get_scheduler

    sched = get_scheduler()
    sched.add_job(
        run_prune, IntervalTrigger(hours=6), id=PRUNE_JOB_ID, replace_existing=True, max_instances=1, coalesce=True
    )
    sched.add_job(
        run_digest, IntervalTrigger(hours=1), id=DIGEST_JOB_ID, replace_existing=True, max_instances=1, coalesce=True
    )
