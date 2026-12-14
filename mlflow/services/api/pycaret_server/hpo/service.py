"""Database side of a study: ask, report, tell, results.

The search logic lives in ``pycaret.core.hpo``; this module only maps rows to
:class:`TrialRecord` and back. Everything a sampler or pruner needs is in the
``hpo_trials`` rows, so any worker (this process's threads, a compute agent, a
script over REST) can serve a study, and a restart loses nothing.
"""

from __future__ import annotations

import math
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from pycaret.core.hpo import study as engine
from pycaret.core.hpo.space import HpoSpecError
from pycaret.core.hpo.study import StudySpec, TrialRecord
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db import HpoStudy, HpoTrial
from pycaret_server.errors import ApiError
from pycaret_server.hpo.errors import api_error

#: A running trial nobody has touched for this long is considered lost.
STALE_AFTER = timedelta(minutes=15)
MAX_STEPS_PER_TRIAL = 500
FINISHED_STATES = ("complete", "pruned", "fail")

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(study_id: str) -> threading.Lock:
    with _locks_guard:
        if len(_locks) > 2000:
            _locks.clear()
        return _locks.setdefault(study_id, threading.Lock())


def now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


# --------------------------------------------------------------------- mapping


def spec_of(study: HpoStudy) -> StudySpec:
    return engine.parse_spec(study.spec)


def to_record(row: HpoTrial) -> TrialRecord:
    return TrialRecord(
        number=row.number,
        state=row.state,
        params=dict(row.params or {}),
        values=[float(v) for v in row.values] if row.values else None,
        metrics={k: float(v) for k, v in (row.metrics or {}).items() if isinstance(v, (int, float))},
        intermediate={int(k): float(v) for k, v in (row.intermediate or {}).items()},
        feasible=bool(row.feasible),
    )


def trial_rows(db: Session, study_id: str) -> list[HpoTrial]:
    return list(db.scalars(select(HpoTrial).where(HpoTrial.study_id == study_id).order_by(HpoTrial.number)))


def records(db: Session, study_id: str) -> list[TrialRecord]:
    return [to_record(r) for r in trial_rows(db, study_id)]


def trial_json(row: HpoTrial) -> dict[str, Any]:
    started, finished = _aware(row.started_at), _aware(row.finished_at)
    return {
        "id": row.id,
        "study_id": row.study_id,
        "number": row.number,
        "state": row.state,
        "params": row.params or {},
        "values": row.values,
        "value": row.values[0] if row.values else None,
        "metrics": row.metrics or {},
        "intermediate": row.intermediate or {},
        "feasible": bool(row.feasible),
        "worker": row.worker,
        "error": row.error,
        "started_at": started,
        "finished_at": finished,
        "duration_s": round((finished - started).total_seconds(), 3) if started and finished else None,
    }


# ------------------------------------------------------------------- lifecycle


def sweep_stale(db: Session, study_id: str) -> int:
    """Fail running trials nobody has reported on for ``STALE_AFTER`` (a worker that died)."""
    cutoff = now() - STALE_AFTER
    n = 0
    for row in trial_rows(db, study_id):
        if row.state != "running":
            continue
        seen = _aware(row.last_seen_at or row.started_at)
        if seen is not None and seen < cutoff:
            row.state = "fail"
            row.error = "worker_lost"
            row.finished_at = now()
            n += 1
    if n:
        db.commit()
    return n


def ask(
    db: Session,
    study: HpoStudy,
    *,
    worker: str | None = None,
    enforce_parallelism: bool = False,
) -> tuple[HpoTrial | None, str | None]:
    """Create the next trial: ``(trial, None)`` or ``(None, stop_reason)``.

    Stop reasons: ``cancelled``, ``max_trials``, ``timeout``, ``exhausted`` (a grid with
    nothing left). With ``enforce_parallelism`` a study that already has as many running
    trials as its spec allows raises 409 (external workers).
    """
    with _lock(study.id):
        db.refresh(study)
        if study.status == "cancelled":
            return None, "cancelled"
        spec = spec_of(study)
        sweep_stale(db, study.id)
        rows = trial_rows(db, study.id)
        if len(rows) >= spec.max_trials:
            return None, "max_trials"
        started = _aware(study.started_at)
        if spec.timeout_s and started and (now() - started).total_seconds() >= spec.timeout_s:
            return None, "timeout"
        if enforce_parallelism and sum(r.state == "running" for r in rows) >= spec.parallelism:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "hpo_parallelism_reached",
                f"{spec.parallelism} trials are already running in this study",
                max=spec.parallelism,
            )
        number = (rows[-1].number + 1) if rows else 0
        params = engine.suggest(spec, [to_record(r) for r in rows], number)
        if params is None:
            return None, "exhausted"
        row = HpoTrial(
            study_id=study.id, number=number, state="running", params=params, intermediate={},
            metrics={}, feasible=True, worker=(worker or "")[:64] or None, started_at=now(), last_seen_at=now(),
        )
        db.add(row)
        if study.status in ("created", "completed", "failed"):
            study.status = "running"
        if study.started_at is None:
            study.started_at = now()
        db.commit()
        return row, None


def _open_trial(db: Session, trial_id: str, study_id: str | None = None) -> HpoTrial:
    row = db.get(HpoTrial, trial_id)
    if row is None or (study_id is not None and row.study_id != study_id):
        raise ApiError(status.HTTP_404_NOT_FOUND, "hpo_trial_not_found", "trial not found")
    return row


def report(db: Session, row: HpoTrial, step: Any, value: Any) -> bool:
    """Store an intermediate value; ``True`` means the trial should stop (pruned)."""
    if row.state != "running":
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_trial_closed", "this trial already finished")
    if isinstance(step, bool) or not isinstance(step, (int, float)) or step != int(step) or not 0 <= step <= 10**9:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "hpo_step_invalid", "step must be a whole number")
    study = db.get(HpoStudy, row.study_id)
    with _lock(row.study_id):
        inter = dict(row.intermediate or {})
        if len(inter) >= MAX_STEPS_PER_TRIAL and str(int(step)) not in inter:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "hpo_too_many_steps",
                f"a trial may report at most {MAX_STEPS_PER_TRIAL} steps", max=MAX_STEPS_PER_TRIAL,
            )
        row.last_seen_at = now()
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            db.commit()
            return True  # a non-finite value is a diverged trial: stop it
        inter[str(int(step))] = float(value)
        row.intermediate = inter
        db.commit()
        spec = spec_of(study)
        recs = records(db, study.id)
        current = next(r for r in recs if r.number == row.number)
        max_res = spec.pruner.get("max_resource") or spec.folds
        return engine.should_prune(spec, current, recs, max_resource=max_res)


def tell(db: Session, row: HpoTrial, values: Any, metrics: dict[str, Any] | None = None) -> HpoTrial:
    if row.state != "running":
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_trial_closed", "this trial already finished")
    study = db.get(HpoStudy, row.study_id)
    spec = spec_of(study)
    try:
        vals = engine.finite_values(spec, values)
    except HpoSpecError as exc:
        raise api_error(exc) from exc
    clean: dict[str, float] = {}
    for k, v in (metrics or {}).items():
        if isinstance(k, str) and len(k) <= 64 and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            clean[k] = float(v)
        if len(clean) >= 20:
            break
    for o, v in zip(spec.objectives, vals, strict=True):
        clean.setdefault(o.metric, v)
    with _lock(row.study_id):
        row.values = vals
        row.metrics = clean
        row.feasible = engine.check_feasible(spec, clean)
        row.state = "complete"
        row.finished_at = now()
        row.last_seen_at = now()
        db.commit()
    maybe_complete(db, study)
    return row


def tell_pruned(db: Session, row: HpoTrial) -> HpoTrial:
    if row.state != "running":
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_trial_closed", "this trial already finished")
    study = db.get(HpoStudy, row.study_id)
    if spec_of(study).multi:
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_pruner_single_objective", "pruning needs a single objective")
    row.state = "pruned"
    row.finished_at = now()
    db.commit()
    maybe_complete(db, study)
    return row


def tell_failed(db: Session, row: HpoTrial, error: str | None = None) -> HpoTrial:
    if row.state != "running":
        raise ApiError(status.HTTP_409_CONFLICT, "hpo_trial_closed", "this trial already finished")
    row.state = "fail"
    row.error = (error or "failed")[:300]
    row.finished_at = now()
    db.commit()
    maybe_complete(db, _study_of(db, row))
    return row


def _study_of(db: Session, row: HpoTrial) -> HpoStudy:
    return db.get(HpoStudy, row.study_id)


def maybe_complete(db: Session, study: HpoStudy) -> bool:
    """An external study whose budget is spent and has nothing running is completed.

    Model studies are finished by their runner.
    """
    if study.kind != "external" or study.status != "running":
        return False
    spec = spec_of(study)
    rows = trial_rows(db, study.id)
    if len(rows) >= spec.max_trials and not any(r.state == "running" for r in rows):
        study.status = "completed"
        study.stop_reason = "max_trials"
        study.finished_at = now()
        db.commit()
        return True
    return False


def counts(db: Session, study_id: str) -> dict[str, int]:
    out = {"running": 0, "complete": 0, "pruned": 0, "fail": 0}
    for state, n in db.execute(
        select(HpoTrial.state, func.count()).where(HpoTrial.study_id == study_id).group_by(HpoTrial.state)
    ):
        out[state] = int(n)
    out["total"] = sum(out.values())
    return out


# --------------------------------------------------------------------- results


def best_json(db: Session, study: HpoStudy) -> list[dict[str, Any]]:
    spec = spec_of(study)
    rows = trial_rows(db, study.id)
    by_number = {r.number: r for r in rows}
    return [trial_json(by_number[t.number]) for t in engine.best_trials(spec, [to_record(r) for r in rows])]


def analysis(db: Session, study: HpoStudy) -> dict[str, Any]:
    spec = spec_of(study)
    rows = trial_rows(db, study.id)
    recs = [to_record(r) for r in rows]
    return {
        "objectives": [{"metric": o.metric, "direction": o.direction} for o in spec.objectives],
        "history": engine.history(spec, recs),
        "importance": engine.importance(spec, recs),
        "best": [trial_json(next(r for r in rows if r.number == t.number)) for t in engine.best_trials(spec, recs)],
        "parallel": engine.parallel_coordinates(spec, recs),
        "pareto": spec.multi,
        "curves": [
            {"number": r.number, "state": r.state, "steps": r.intermediate or {}}
            for r in rows
            if r.intermediate
        ][:200],
        "counts": counts(db, study.id),
    }


def public_spec(study: HpoStudy) -> dict[str, Any]:
    return dict(study.spec or {})
