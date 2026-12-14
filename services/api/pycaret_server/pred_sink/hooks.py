"""Called by the batch and schedule runners once a run is scored. Never raises, never fails the run."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.db import Deployment
from pycaret_server.pred_sink import service, writeback

_log = logging.getLogger("pycaret.pred_sink")


def after_scored(
    session: Session,
    d: Deployment,
    *,
    source: str,
    source_id: str,
    monitor: dict[str, Any],
    reasons: Any | None = None,
) -> dict[str, Any] | None:
    """Keep the run's rows in the deployment's sink (when it has one for ``source``) and publish them."""
    try:
        sink = service.get_sink(session, d.id)
        if sink is None or not sink.enabled or source not in (sink.sources or []):
            return None
        recs = service.frame_records(monitor["model_input"], monitor["scored"], reasons if reasons is not None else monitor.get("reasons"))
        got = service.add_rows(session, sink, d, recs, source=source, source_id=source_id)
        mat = service.materialize(session, sink)
        pushed = writeback.push_all(session, sink)
        return {**got, "published": mat, "pushed": pushed}
    except Exception as exc:  # noqa: BLE001
        _log.warning("prediction sink of %s failed for %s %s", d.id, source, source_id, exc_info=True)
        session.rollback()
        try:
            sink = service.get_sink(session, d.id)
            if sink is not None:
                sink.last_error_code = "pred_sink_ingest_failed"
                sink.last_error_params = {"detail": type(exc).__name__}
                session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
        return None
