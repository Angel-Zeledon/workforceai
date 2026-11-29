"""Score the classic trials of a run on the same holdout sample as the LLM candidates.

Metrics come from the saved pipeline predicting the sample rows; latency is measured
here, per prediction (one row at a time, median of up to 25 rows after a warm-up
call), so it can sit next to an LLM call's latency.
"""

from __future__ import annotations

import logging
import statistics
import time
from typing import Any

from sqlalchemy import select

from pycaret_server.llm_vs.data import Holdout, build_holdout
from pycaret_server.llm_vs.frame import run_frame
from pycaret_server.llm_vs.models import LlmVsCandidate, LlmVsClassic

_log = logging.getLogger(__name__)

LATENCY_ROWS = 25


def _session() -> Any:
    from pycaret_server.llm_endpoints.core import session_factory

    return session_factory()()


def score_pipeline(pipe: Any, h: Holdout) -> dict[str, Any]:
    """Metrics and measured latency of one fitted pipeline on ``h.sample``."""
    import numpy as np
    import pandas as pd

    from pycaret_server.api.runs import _same_label_space
    from pycaret_server.llm_vs.runner import score

    x = h.sample[h.feature_columns]
    truth = h.sample["__label"]
    preds = np.asarray(pipe.predict(x))
    _, pred_text = _same_label_space(pd.Series(h.labels), truth, preds)
    metrics = score(truth.tolist(), [str(p) for p in pred_text], h.labels)
    n = min(len(x), LATENCY_ROWS + 1)
    times: list[float] = []
    for i in range(n):
        t0 = time.perf_counter()
        pipe.predict(x.iloc[[i]])
        times.append((time.perf_counter() - t0) * 1000)
    times = times[1:] or times  # the first call pays one-off costs
    return {
        "metrics": metrics,
        "latency_ms": {
            "mean": round(statistics.fmean(times), 2),
            "p50": round(statistics.median(times), 2),
            "p95": round(sorted(times)[min(len(times) - 1, int(0.95 * len(times)))], 2),
        },
        "rows": len(x),
    }


def score_run(run_id: str) -> int:
    """Score every finished trial of the run that has no score yet. Returns trials scored."""
    from pycaret_server.api.runs import _trial_stored_path, _uri_to_local_path
    from pycaret_server.db import Run, Trial

    with _session() as db:
        run = db.get(Run, run_id)
        cand = db.scalar(
            select(LlmVsCandidate)
            .where(LlmVsCandidate.run_id == run_id)
            .order_by(LlmVsCandidate.created_at)
            .limit(1)
        )
        if run is None or cand is None:
            return 0
        snapshot = dict(run.snapshot or {})
        text_col, max_rows = cand.text_column, cand.max_rows
        done = set(db.scalars(select(LlmVsClassic.trial_id).where(LlmVsClassic.run_id == run_id)))
        trials = [
            (t.id, _trial_stored_path(t))
            for t in db.scalars(
                select(Trial).where(Trial.run_id == run_id, Trial.status == "succeeded")
            )
            if t.id not in done
        ]
    trials = [(tid, path) for tid, path in trials if path]
    if not trials:
        return 0
    try:
        df, target, setup = run_frame(snapshot, run_id)
        h = build_holdout(df, target, text_col, setup, max_rows)
    except Exception:  # noqa: BLE001 - say so on every row instead of scoring "forever"
        _log.warning("llm-vs: could not rebuild the holdout of run %s", run_id, exc_info=True)
        with _session() as db:
            for tid, _path in trials:
                db.add(
                    LlmVsClassic(
                        run_id=run_id, trial_id=tid, status="failed",
                        error_code="llmvs_classic_failed",
                    )
                )
            db.commit()
        return len(trials)
    import joblib

    count = 0
    for tid, path in trials:
        try:
            result = score_pipeline(joblib.load(_uri_to_local_path(path)), h)
            row = LlmVsClassic(run_id=run_id, trial_id=tid, status="ok", result=result)
        except Exception:  # noqa: BLE001 - one broken artifact never hides the others
            _log.warning("llm-vs: could not score trial %s", tid, exc_info=True)
            row = LlmVsClassic(
                run_id=run_id, trial_id=tid, status="failed", error_code="llmvs_classic_failed"
            )
        with _session() as db:
            db.add(row)
            db.commit()
        count += 1
    return count
