"""Run-time side of the AutoML modes: budgets, early stopping, stage 2 and the search log.

The run's search settings live on ``Run.snapshot["automl"]`` (see
:func:`pycaret_server.automl.modes.plan_block`) and ride on every trial Job
payload. Decisions are written on each trial as ``params["_automl"]``::

    {"stage": 1 | 2, "sample": 0.32 | None, "rows": [used, total] | None,
     "decision": "advanced" | "eliminated" | "skipped_budget" | "skipped_early_stop" | None}

Stage-2 trials get deterministic ids (``uuid5`` of run + source trial): when two
workers finish the last stage-1 trials at the same moment both try to insert
the same rows and the loser's insert fails, so stage 2 is spawned once.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd

_log = logging.getLogger(__name__)

STAGE_TWO_NAMESPACE = uuid.UUID("6f1d2c1e-8a0b-4d8e-9a57-3c2b7f0e5a11")
#: Kind of the retrained (stage-2) trials.
STAGE_TWO_KIND = "tuned"

DECISIONS = (
    "advanced",
    "eliminated",
    "skipped_budget",
    "skipped_early_stop",
    "skipped_models",
)


def block_of(run: Any) -> dict[str, Any] | None:
    """The run's search settings, when it was started with an AutoML mode."""
    block = (getattr(run, "snapshot", None) or {}).get("automl")
    return block if isinstance(block, dict) else None


def stage_of(trial: Any, block: dict[str, Any] | None) -> int:
    """1 for screening / single-stage trials, 2 for the retrained ones."""
    own = (getattr(trial, "params", None) or {}).get("_automl")
    if isinstance(own, dict) and own.get("stage") in (1, 2):
        return int(own["stage"])
    if block and block.get("stages") == 2 and getattr(trial, "kind", None) == STAGE_TWO_KIND:
        return 2
    return 1


# ----------------------------------------------------------------- sampling


def sample_share(payload: dict[str, Any]) -> float | None:
    """Share of the rows a trial Job trains on (stage 1 of Autopilot), else ``None``."""
    block = payload.get("automl")
    if not isinstance(block, dict) or payload.get("is_baseline"):
        return None
    if int(payload.get("automl_stage") or 1) != 1:
        return None
    share = block.get("sample")
    return float(share) if isinstance(share, (int, float)) and 0 < share < 1 else None


def sample_rows(
    df: pd.DataFrame,
    target: str | None,
    task: str,
    share: float,
    *,
    min_rows: int,
    seed: int = 0,
    full_below: int = 0,
    min_per_class: int = 0,
) -> pd.DataFrame:
    """A reproducible sample of ``df`` (stratified by the target for classification).

    All rows come back when the data has fewer than ``full_below`` rows or the
    sample would not be smaller. Never fewer than ``min_rows`` rows. For
    classification every class keeps its share of the rows, but never fewer than
    ``min_per_class`` of them: a class with that many rows or fewer is kept whole.
    """
    n = len(df)
    if n < int(full_below):
        return df
    want = max(int(min_rows), int(math.ceil(n * share)))
    if want >= n:
        return df
    if task == "classification" and target and target in df.columns:
        sampled = _stratified(df, target, want / n, min_per_class, seed)
        if sampled is not None:
            return sampled
    return df.sample(n=want, random_state=seed).sort_index()


def _stratified(
    df: pd.DataFrame, target: str, frac: float, min_per_class: int, seed: int
) -> pd.DataFrame | None:
    """Per-class sample keeping at least ``min_per_class`` rows of each class."""
    labels = df[target]
    if labels.isna().all():
        return None
    parts = []
    for _, group in df.groupby(labels, sort=False, dropna=False):
        take = min(len(group), max(int(min_per_class), int(math.ceil(len(group) * frac))))
        parts.append(group if take >= len(group) else group.sample(n=take, random_state=seed))
    return pd.concat(parts).sort_index()


# ---------------------------------------------------------- skip decisions


def _deadline(run: Any, block: dict[str, Any]) -> datetime | None:
    minutes = block.get("max_minutes")
    start = getattr(run, "started_at", None) or getattr(run, "created_at", None)
    if not isinstance(minutes, int) or start is None:
        return None
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    return start + timedelta(minutes=minutes)


def over_budget(run: Any, block: dict[str, Any] | None, now: datetime | None = None) -> bool:
    if not block:
        return False
    deadline = _deadline(run, block)
    return deadline is not None and (now or datetime.now(UTC)) >= deadline


def _score_rows(trials: list[Any], task: str | None, plan_params: Any) -> tuple[str | None, bool]:
    from pycaret_server.runs.ranking import choose_metric, configured_metric, metric_direction

    rows = [dict(t.metrics or {}) for t in trials]
    metric = choose_metric(task, configured_metric(plan_params), rows)
    if metric is None:
        return None, True
    return metric, metric_direction(metric, task)


def stalled(
    finished: list[Any],
    *,
    patience: int,
    min_delta: float,
    task: str | None,
    plan_params: Any = None,
) -> bool:
    """Whether the last ``patience`` finished trials did not beat the earlier best.

    ``finished`` are succeeded trials of one stage, in the order they finished.
    """
    from pycaret_server.runs.ranking import finite

    if len(finished) <= patience:
        return False
    metric, hib = _score_rows(finished, task, plan_params)
    if metric is None:
        return False
    scores = [finite((t.metrics or {}).get(metric)) for t in finished]
    before = [s for s in scores[:-patience] if s is not None]
    recent = [s for s in scores[-patience:] if s is not None]
    if not before or not recent:
        return False
    if hib:
        return max(recent) <= max(before) + min_delta
    return min(recent) >= min(before) - min_delta


def skip_reason(session: Any, run: Any, trial: Any, payload: dict[str, Any]) -> str | None:
    """Why a queued trial should not start (``None``: train it).

    The baseline reference is never skipped. Early stopping only looks at
    stage 1 (stage 2 is the short list that was chosen on purpose).
    """
    from sqlalchemy import select

    from pycaret_server.db import Trial

    block = block_of(run)
    if not block or getattr(trial, "is_baseline", False):
        return None
    if over_budget(run, block):
        return "skipped_budget"
    stop = block.get("early_stopping")
    if not isinstance(stop, dict) or not stop.get("patience"):
        return None
    if int(payload.get("automl_stage") or 1) != 1:
        return None
    rows = session.scalars(
        select(Trial).where(
            Trial.run_id == run.id,
            Trial.status == "succeeded",
            Trial.is_baseline.is_(False),
        )
    ).all()
    finished = sorted(
        (t for t in rows if stage_of(t, block) == 1 and t.metrics and t.finished_at),
        key=lambda t: (_ts(t.finished_at), t.id),
    )
    task = block.get("task") or (run.snapshot or {}).get("task")
    if stalled(
        finished,
        patience=int(stop["patience"]),
        min_delta=float(stop.get("min_delta") or 0.0),
        task=task,
        plan_params=(run.snapshot or {}).get("plan_params"),
    ):
        return "skipped_early_stop"
    return None


def record(payload: dict[str, Any], *, decision: str | None = None) -> dict[str, Any]:
    """The ``_automl`` record of a trial run from ``payload``."""
    block = payload.get("automl") if isinstance(payload.get("automl"), dict) else {}
    stage = int(payload.get("automl_stage") or 1)
    rows = payload.get("_automl_rows")
    share = sample_share(payload)
    if isinstance(rows, (list, tuple)) and len(rows) == 2 and rows[0] == rows[1]:
        share = None  # small data: every row was used, nothing was sampled
    out: dict[str, Any] = {
        "stage": stage,
        "sample": share,
        "rows": rows,
        "decision": decision,
    }
    if stage == 2 and payload.get("automl_parent"):
        out["parent"] = payload["automl_parent"]
    if not block:
        out["mode"] = None
    else:
        out["mode"] = block.get("mode")
    return out


# ------------------------------------------------------------------- stage 2


def stage_two_id(run_id: str, source_trial_id: str) -> str:
    return str(uuid.uuid5(STAGE_TWO_NAMESPACE, f"{run_id}:{source_trial_id}"))


def _with_decision(trial: Any, decision: str) -> None:
    params = dict(trial.params or {})
    own = dict(params.get("_automl") or {})
    own["decision"] = decision
    params["_automl"] = own
    trial.params = params


def advance(session: Any, run: Any, trials: list[Any]) -> bool:
    """Spawn stage 2 when stage 1 is over; True when the run must keep running.

    Called by ``reconcile_run_status`` once every trial is terminal. Returns
    False (finalise the run) when the run has no second stage, it already
    ran, the time budget is spent, or no stage-1 trial succeeded.
    """
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from pycaret_server.db import Job, Trial
    from pycaret_server.runs.ranking import rank_metrics

    block = block_of(run)
    if not block or block.get("stages") != 2:
        return False
    if any(stage_of(t, block) == 2 for t in trials):
        return False
    if over_budget(run, block):
        return False
    screened = [
        t
        for t in trials
        if t.status == "succeeded" and t.metrics and not t.is_baseline and stage_of(t, block) == 1
    ]
    if not screened:
        return False
    task = block.get("task") or (run.snapshot or {}).get("task")
    order, _metric = rank_metrics(
        task, [dict(t.metrics or {}) for t in screened], ((run.snapshot or {}).get("plan_params"),)
    )
    size = int(block.get("stage_two_size") or 0)
    top = [screened[i] for i in order[:size]]
    if not top:
        return False

    action_id = str(uuid.uuid4())
    new_trials: list[Any] = []
    payloads: list[tuple[Any, dict[str, Any], Any]] = []
    for src in top:
        job = session.scalar(
            select(Job)
            .where(Job.kind == "trial", Job.correlation_id == src.id)
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        if job is None or not isinstance(job.payload, dict):
            continue
        t = Trial(
            id=stage_two_id(run.id, src.id),
            run_id=run.id,
            experiment_id=src.experiment_id,
            workspace_id=src.workspace_id,
            name=src.name,
            model_id=src.model_id,
            kind=STAGE_TWO_KIND,
            status="queued",
            is_best=False,
            parent_trial_ids=[src.id],
            created_by_action_id=action_id,
            origin=src.origin,
            agent_id=src.agent_id,
        )
        session.add(t)
        new_trials.append(t)
        payloads.append((t, dict(job.payload), job))
    if not new_trials:
        return False
    chosen = {t.id for t in top}
    for t in screened:
        _with_decision(t, "advanced" if t.id in chosen else "eliminated")
    try:
        session.commit()
    except IntegrityError:
        # Another worker spawned stage 2 first: the run keeps running.
        session.rollback()
        return True

    tuning = block.get("stage_two_tuning")
    jobs: list[Any] = []
    for t, payload, src_job in payloads:
        payload.update(
            {
                "trial_id": t.id,
                "trial_kind": STAGE_TWO_KIND,
                "automl_stage": 2,
                "automl_parent": t.parent_trial_ids[0],
                "is_baseline": False,
            }
        )
        payload.pop("_automl_rows", None)
        if isinstance(tuning, dict) and not _resampled(payload):
            payload["tuning"] = dict(tuning)
            payload.setdefault("fixed_params", [])
        job = Job(
            kind="trial",
            status="queued",
            run_id=run.id,
            payload=payload,
            queue=src_job.queue,
            correlation_id=t.id,
            requested_resources=src_job.requested_resources,
            agent_id=src_job.agent_id,
        )
        session.add(job)
        jobs.append(job)
    session.commit()
    for j in jobs:
        session.refresh(j)
    from pycaret_server.config import get_settings
    from pycaret_server.runs.dispatch import _enqueue_or_submit

    _enqueue_or_submit(jobs, get_settings())
    return True


def _resampled(payload: dict[str, Any]) -> bool:
    imb = payload.get("imbalance")
    return isinstance(imb, dict) and imb.get("method") in ("oversample", "smote", "undersample")


def screening_last(rows: list[dict[str, Any]], row_trials: dict[int, Any], run: Any) -> list[dict]:
    """Ranked rows with the screening (sampled) trials after the full-data ones.

    Only once stage 2 produced a result: the best model is then always one
    trained on every row.
    """
    block = block_of(run)
    if not block or block.get("stages") != 2:
        return rows
    full = [r for r in rows if stage_of(row_trials[id(r)], block) == 2]
    if not full:
        return rows
    rest = [r for r in rows if stage_of(row_trials[id(r)], block) != 2]
    return full + rest


# ------------------------------------------------------------------ the log


def _num(v: Any) -> float | None:
    from pycaret_server.runs.ranking import finite

    return finite(v)


def search_log(run: Any, trials: list[Any]) -> dict[str, Any]:
    """What the search tried, in order, and why each candidate stopped where it did."""
    from pycaret_server.runs.ranking import rank_metrics

    block = block_of(run)
    task = (block or {}).get("task") or (run.snapshot or {}).get("task")
    succeeded = [t for t in trials if t.status == "succeeded" and t.metrics]
    _order, metric = rank_metrics(
        task, [dict(t.metrics or {}) for t in succeeded], ((run.snapshot or {}).get("plan_params"),)
    )
    entries: list[dict[str, Any]] = []
    for t in sorted(
        trials,
        key=lambda x: (stage_of(x, block), _ts(x.started_at or x.created_at), x.id),
    ):
        own = (t.params or {}).get("_automl") if isinstance(t.params, dict) else None
        own = own if isinstance(own, dict) else {}
        decision = own.get("decision")
        if decision is None and t.status == "succeeded" and stage_of(t, block) == 2:
            decision = "retrained"
        entries.append(
            {
                "trial_id": t.id,
                "name": t.name or t.model_id,
                "model_id": t.model_id,
                "stage": stage_of(t, block),
                "status": t.status,
                "is_baseline": bool(t.is_baseline),
                "sample": own.get("sample"),
                "rows": own.get("rows"),
                "score": _num((t.metrics or {}).get(metric)) if metric else None,
                "duration_ms": t.duration_ms,
                "decision": decision,
                "parent": (t.parent_trial_ids or [None])[0] if stage_of(t, block) == 2 else None,
                "rank": t.rank,
            }
        )
    for mid in (block or {}).get("cut_by_max_models") or []:
        entries.append(
            {
                "trial_id": None,
                "name": mid,
                "model_id": mid,
                "stage": 1,
                "status": "not_started",
                "is_baseline": False,
                "sample": None,
                "rows": None,
                "score": None,
                "duration_ms": None,
                "decision": "skipped_models",
                "parent": None,
                "rank": None,
            }
        )
    counts: dict[str, int] = {}
    for e in entries:
        if e["decision"]:
            counts[e["decision"]] = counts.get(e["decision"], 0) + 1
    return {
        "run_id": run.id,
        "status": run.status,
        "settings": block,
        "metric": metric,
        "entries": entries,
        "counts": counts,
        "budget_used_minutes": _minutes(run),
    }


def _ts(value: Any) -> float:
    """Sortable seconds of a possibly naive (SQLite) or missing datetime."""
    if value is None:
        return float("inf")
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.timestamp()


def _minutes(run: Any) -> float | None:
    start = getattr(run, "started_at", None)
    if start is None:
        return None
    end = getattr(run, "finished_at", None) or datetime.now(UTC)
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    return round((end - start).total_seconds() / 60.0, 2)
