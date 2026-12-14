"""Scheduler glue: fold online logs into the sinks, retire old rows, republish."""

from __future__ import annotations

import logging

from sqlalchemy import select

from pycaret_server.config import get_settings
from pycaret_server.db import get_session
from pycaret_server.pred_sink import service
from pycaret_server.pred_sink.models import PredSink

_log = logging.getLogger("pycaret.pred_sink")
SYNC_JOB_ID = "system:pred-sink-sync"


def run_sync() -> None:
    try:
        with get_session() as db:
            ids = db.scalars(select(PredSink.id).where(PredSink.enabled.is_(True))).all()
        for sid in ids:
            try:
                with get_session() as db:
                    sink = db.get(PredSink, sid)
                    if sink is None:
                        continue
                    if "online" in (sink.sources or []):
                        service.sync(db, sink)
                    else:
                        service.prune(db, sink)
            except Exception:  # noqa: BLE001 - one sink never stops the others
                _log.exception("prediction sink %s sync failed", sid)
    except Exception:  # noqa: BLE001
        _log.exception("prediction sink sync failed")


def schedule_sync() -> None:
    from apscheduler.triggers.interval import IntervalTrigger

    from pycaret_server.scheduler import get_scheduler

    get_scheduler().add_job(
        run_sync,
        IntervalTrigger(minutes=get_settings().pred_sink_sync_minutes),
        id=SYNC_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
