"""Score the stored answers of traces with an LLM judge (worker thread, never a request).

Same judge as LLM evaluation (``llm_eval.judge``: rubric, data in tags, strict JSON verdict)
and the same call path (``llm_endpoints.internal.chat_once``: endpoint budgets, caps, egress
guard and usage rows apply). The question is the trace's input, the answer its output and,
when a person corrected the answer in their feedback, that correction is the expected
answer. Each verdict is a ``genai_feedback`` row with ``source="judge"``; a verdict is
advisory and never changes the trace.
"""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select

from pycaret_server.errors import ApiError
from pycaret_server.genai.models import GenaiFeedback, GenaiJudgeJob, GenaiSpan, GenaiTrace
from pycaret_server.llm_eval import judge as judge_mod

_log = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
_POOL: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pyc-genai-judge")
    return _POOL


def submit(app: Any, job_id: str) -> Any:
    return _pool().submit(run, app, job_id)


def _session() -> Any:
    from pycaret_server.llm_endpoints.core import session_factory

    return session_factory()()


def trace_io(db: Any, trace: GenaiTrace) -> tuple[str | None, str | None]:
    """Full input and output of a trace: its root span's, else the first / last span's that has one."""
    spans = list(
        db.scalars(
            select(GenaiSpan).where(GenaiSpan.trace_pk == trace.id).order_by(GenaiSpan.start_ns)
        )
    )
    ids = {s.span_id for s in spans}
    roots = [s for s in spans if not s.parent_span_id or s.parent_span_id not in ids]
    root = roots[0] if roots else None
    inp = (root.input if root else None) or next((s.input for s in spans if s.input), None)
    out = (root.output if root else None) or next(
        (s.output for s in reversed(spans) if s.output), None
    )
    return inp, out


def corrected_answer(db: Any, trace_pk: str) -> str | None:
    return db.scalar(
        select(GenaiFeedback.expected)
        .where(
            GenaiFeedback.trace_pk == trace_pk,
            GenaiFeedback.source == "human",
            GenaiFeedback.expected.is_not(None),
        )
        .order_by(GenaiFeedback.created_at.desc())
        .limit(1)
    )


def refresh_judge_score(db: Any, trace: GenaiTrace) -> None:
    """Mean of the latest verdict of each judge name on this trace."""
    rows = db.execute(
        select(GenaiFeedback.judge_name, GenaiFeedback.score, GenaiFeedback.created_at)
        .where(
            GenaiFeedback.trace_pk == trace.id,
            GenaiFeedback.source == "judge",
            GenaiFeedback.score.is_not(None),
        )
        .order_by(GenaiFeedback.created_at.desc())
    ).all()
    latest: dict[str, float] = {}
    for name, score, _ in rows:
        latest.setdefault(name or "", float(score))
    trace.judge_score = round(sum(latest.values()) / len(latest), 3) if latest else None


def _status(db: Any, job_id: str) -> str | None:
    db.expire_all()
    j = db.get(GenaiJudgeJob, job_id)
    return j.status if j is not None else None


def run(app: Any, job_id: str) -> None:
    try:
        _run(app, job_id)
    except Exception:  # noqa: BLE001 - a crash must still end the job
        _log.exception("judge job %s failed", job_id)
        with _session() as db:
            j = db.get(GenaiJudgeJob, job_id)
            if j is not None and j.status in ACTIVE:
                j.status, j.error_code, j.finished_at = (
                    "failed",
                    "genai_judge_crashed",
                    datetime.now(UTC),
                )
                db.commit()


def _run(app: Any, job_id: str) -> None:
    from pycaret_server.llm_endpoints import internal

    with _session() as db:
        job = db.get(GenaiJudgeJob, job_id)
        if job is None or job.status != "queued":
            return
        job.status, job.started_at = "running", datetime.now(UTC)
        db.commit()
        cfg = dict(job.config)
        ws, user_id, budget = job.workspace_id, job.created_by, job.budget_micro
        trace_ids = list(job.trace_ids)
    name = str(cfg.get("name") or "judge")[:60]
    spent = done = failed = 0
    stopped: str | None = None
    for pk in trace_ids:
        with _session() as db:
            if _status(db, job_id) == "cancelled":
                stopped = "cancelled"
                break
            if spent >= budget:
                stopped = "genai_judge_budget_reached"
                break
            trace = db.get(GenaiTrace, pk)
            if trace is None or trace.workspace_id != ws:
                failed += 1
                continue
            inp, out = trace_io(db, trace)
            expected = corrected_answer(db, trace.id)
        if not out:
            failed += 1
            _record(job_id, pk, ws, name, None, None, "no_answer")
            _progress(job_id, done, failed, spent)
            continue
        msgs = judge_mod.build_messages(cfg["rubric"], inp or "", expected, out)
        if user_id is None:
            stopped = "genai_judge_crashed"
            break
        try:
            outcome = asyncio.run(
                internal.chat_once(
                    app, user_id, ws, cfg["endpoint"], msgs, max_tokens=judge_mod.MAX_JUDGE_TOKENS
                )
            )
        except ApiError as e:
            if e.code == "llm_budget_exceeded":
                stopped = "llm_budget_exceeded"
                break
            failed += 1
            _record(job_id, pk, ws, name, None, None, e.code[:48])
            _progress(job_id, done, failed, spent)
            continue
        spent += outcome.cost_micro
        verdict = judge_mod.parse_verdict(outcome.content)
        if verdict is None:
            failed += 1
            _record(job_id, pk, ws, name, None, None, "judge_invalid")
        else:
            done += 1
            _record(job_id, pk, ws, name, verdict[0], verdict[1], None)
        _progress(job_id, done, failed, spent)
    with _session() as db:
        job = db.get(GenaiJudgeJob, job_id)
        if job is None:
            return
        job.done, job.failed, job.spent_micro = done, failed, spent
        job.finished_at = datetime.now(UTC)
        if stopped == "cancelled" or job.status == "cancelled":
            job.status = "cancelled"
        elif stopped in ("genai_judge_budget_reached", "llm_budget_exceeded"):
            job.status, job.error_code = ("partial" if done else "failed"), stopped
        elif stopped:
            job.status, job.error_code = "failed", stopped
        elif not done:
            job.status, job.error_code = "failed", "genai_judge_no_verdicts"
        else:
            job.status = "partial" if failed else "succeeded"
        db.commit()


def _record(
    job_id: str,
    trace_pk: str,
    ws: str,
    name: str,
    score: float | None,
    reason: str | None,
    error: str | None,
) -> None:
    with _session() as db:
        trace = db.get(GenaiTrace, trace_pk)
        if trace is None:
            return
        db.add(
            GenaiFeedback(
                trace_pk=trace_pk,
                workspace_id=ws,
                source="judge",
                score=score,
                reason=(reason or "")[:400] or None,
                label=error,
                judge_name=name,
                judge_job_id=job_id,
                created_at=datetime.now(UTC),
            )
        )
        db.flush()
        refresh_judge_score(db, trace)
        db.commit()


def _progress(job_id: str, done: int, failed: int, spent: int) -> None:
    with _session() as db:
        job = db.get(GenaiJudgeJob, job_id)
        if job is not None:
            job.done, job.failed, job.spent_micro = done, failed, spent
            job.updated_at = datetime.now(UTC)
            db.commit()


def active_jobs(db: Any, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(GenaiJudgeJob)
            .where(GenaiJudgeJob.workspace_id == workspace_id, GenaiJudgeJob.status.in_(ACTIVE))
        )
        or 0
    )
