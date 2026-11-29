"""Score the LLM candidates of a run on its holdout sample, then the classic trials.

Runs in a worker thread of this process (never in a request). Every LLM call goes
through :func:`pycaret_server.llm_endpoints.internal.chat_once`, i.e. through the
gateway's own path: budgets, concurrency caps, the egress guard and usage rows apply.
Nothing about the rows is stored: the result holds counts, metrics, latency and cost.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints import internal
from pycaret_server.llm_endpoints.prices import micro_to_usd
from pycaret_server.llm_vs import classic
from pycaret_server.llm_vs.data import Holdout, build_holdout, example_pool, examples_for
from pycaret_server.llm_vs.frame import run_frame
from pycaret_server.llm_vs.models import LlmVsCandidate
from pycaret_server.llm_vs.prompt import INVALID, build_messages, max_answer_tokens, parse_answer

_log = logging.getLogger(__name__)

#: Calls in flight per candidate: the gateway's own per-user cap is 2.
CONCURRENCY = 2
#: Tries of one row when the gateway answers "too many calls / rate limited".
MAX_TRIES = 5
_POOL: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-llmvs")
    return _POOL


def submit(app: Any, run_id: str) -> Any:
    """Queue the evaluation of every queued candidate of ``run_id`` (returns the Future)."""
    return _pool().submit(run_all, app, run_id)


@dataclass
class Tally:
    """What came back for each row. ``preds[i]`` is a label, ``INVALID`` (an answer that is
    not a label, or no answer at all) or ``None`` (never attempted)."""

    n: int
    preds: list[str | None] = field(default_factory=list)
    ok: int = 0
    invalid: int = 0
    failed: int = 0
    timeouts: int = 0
    not_run: int = 0
    latencies: list[float] = field(default_factory=list)
    cost_micro: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    stopped_by_budget: bool = False
    cancelled: bool = False
    errors: Counter = field(default_factory=Counter)

    def __post_init__(self) -> None:
        self.preds = [None] * self.n


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    i = min(len(sorted_vals) - 1, max(0, round(q * (len(sorted_vals) - 1))))
    return sorted_vals[i]


async def evaluate_rows(
    app: Any,
    user_id: str,
    workspace_id: str,
    alias: str,
    h: Holdout,
    mode: str,
    k: int,
    on_progress: Callable[[Tally], bool] | None = None,
) -> Tally:
    """Ask the endpoint for every row of the sample; count what comes back.

    ``on_progress`` is called now and then (in a worker thread) and returns True to stop.
    """
    texts = h.sample["__text"].tolist()
    t = Tally(len(texts))
    pool = example_pool(h, k) if mode == "few_shot" else []
    limit = max_answer_tokens(h.labels)
    sem = asyncio.Semaphore(CONCURRENCY)
    stop = asyncio.Event()
    done = 0

    async def one(i: int) -> None:
        nonlocal done
        async with sem:
            if stop.is_set():
                t.not_run += 1
                return
            shots = examples_for(pool, k, texts[i]) if mode == "few_shot" else None
            msgs = build_messages(h.labels, texts[i], shots)
            for attempt in range(MAX_TRIES):
                try:
                    out = await internal.chat_once(
                        app, user_id, workspace_id, alias, msgs, max_tokens=limit
                    )
                except ApiError as e:
                    if e.code == "llm_budget_exceeded":
                        t.stopped_by_budget = True
                        t.not_run += 1
                        stop.set()
                        return
                    if e.status_code == 429 and attempt < MAX_TRIES - 1:
                        wait = float((e.headers or {}).get("Retry-After") or 1)
                        await asyncio.sleep(min(max(wait, 0.2), 10.0))
                        continue
                    if e.status_code == 504:
                        t.timeouts += 1
                    else:
                        t.failed += 1
                    t.errors[e.code] += 1
                    t.preds[i] = INVALID
                    break
                except Exception:  # noqa: BLE001 - one bad row never ends the run
                    _log.exception("llm-vs call failed")
                    t.failed += 1
                    t.errors["llmvs_call_failed"] += 1
                    t.preds[i] = INVALID
                    break
                else:
                    label = parse_answer(out.content, h.labels)
                    t.latencies.append(out.latency_ms)
                    t.cost_micro += out.cost_micro
                    t.tokens_in += out.tokens_in
                    t.tokens_out += out.tokens_out
                    if label is None:
                        t.invalid += 1
                    else:
                        t.ok += 1
                    t.preds[i] = label if label is not None else INVALID
                    break
            done += 1
            if on_progress is not None and done % 10 == 0:
                if await asyncio.to_thread(on_progress, t):
                    t.cancelled = True
                    stop.set()

    await asyncio.gather(*(one(i) for i in range(len(texts))))
    return t


def score(truth: list[str], preds: list[str], labels: list[str]) -> dict[str, float]:
    """Accuracy and F1 (macro, weighted) of ``preds``; a prediction outside ``labels`` is wrong."""
    from sklearn.metrics import accuracy_score, f1_score

    return {
        "accuracy": round(float(accuracy_score(truth, preds)), 4),
        "f1_macro": round(
            float(f1_score(truth, preds, labels=labels, average="macro", zero_division=0)), 4
        ),
        "f1_weighted": round(
            float(f1_score(truth, preds, labels=labels, average="weighted", zero_division=0)), 4
        ),
    }


def summarize(t: Tally, h: Holdout) -> dict[str, Any]:
    """Metrics, counts, latency and cost of one candidate.

    Invalid answers, failures and timeouts are wrong answers in the metrics and are also
    counted on their own. Rows never attempted (budget stop, cancel) are left out of the
    metrics and reported as ``not_run``.
    """
    truth = h.sample["__label"].tolist()
    pairs = [(truth[i], p) for i, p in enumerate(t.preds) if p is not None]
    metrics = score([a for a, _ in pairs], [b for _, b in pairs], h.labels) if pairs else None
    answered = t.ok + t.invalid
    lat = sorted(t.latencies)
    return {
        "metrics": metrics,
        "counts": {
            "rows_planned": t.n,
            "attempted": len(pairs),
            "answered": answered,
            "correct": sum(1 for a, b in pairs if a == b),
            "invalid": t.invalid,
            "failed": t.failed,
            "timeouts": t.timeouts,
            "not_run": t.not_run,
        },
        "latency_ms": (
            {
                "mean": round(sum(lat) / len(lat), 1),
                "p50": round(_percentile(lat, 0.5), 1),
                "p95": round(_percentile(lat, 0.95), 1),
            }
            if lat
            else None
        ),
        "cost": {
            "total_usd": micro_to_usd(t.cost_micro),
            "per_1k_usd": (
                round(t.cost_micro / answered * 1000 / 1_000_000, 6) if answered else None
            ),
            "tokens_in": t.tokens_in,
            "tokens_out": t.tokens_out,
        },
        "sample": {
            "rows": t.n,
            "holdout_rows": h.holdout_rows,
            "train_rows": h.train_rows,
            "seed": h.seed,
            "train_size": h.train_size,
            "text_column": h.text_column,
            "labels": h.labels,
        },
        "stopped_by_budget": t.stopped_by_budget,
        "errors": dict(t.errors),
    }


# ------------------------------------------------------------------ worker


def _session() -> Any:
    from pycaret_server.llm_endpoints.core import session_factory

    return session_factory()()


def _set(cand_id: str, **values: Any) -> None:
    with _session() as db:
        c = db.get(LlmVsCandidate, cand_id)
        if c is not None:
            for key, val in values.items():
                setattr(c, key, val)
            db.commit()


def _status_of(cand_id: str) -> str | None:
    with _session() as db:
        c = db.get(LlmVsCandidate, cand_id)
        return c.status if c is not None else None


def _final(t: Tally, result: dict[str, Any], cancelled: bool) -> tuple[str, str | None]:
    if cancelled or t.cancelled:
        return "cancelled", None
    if result["counts"]["answered"] == 0:
        if t.stopped_by_budget:
            return "failed", "llm_budget_exceeded"
        return "failed", (t.errors.most_common(1)[0][0] if t.errors else "llmvs_no_answers")
    if t.stopped_by_budget:
        return "partial", "llm_budget_exceeded"
    return "succeeded", None


def run_candidate(app: Any, cand_id: str) -> None:
    """Evaluate one candidate end to end; never raises (the row carries the outcome)."""
    try:
        from pycaret_server.db import Run

        with _session() as db:
            c = db.get(LlmVsCandidate, cand_id)
            run = db.get(Run, c.run_id) if c is not None else None
            if c is None or run is None or c.status != "queued":
                return
            snapshot = dict(run.snapshot or {})
            run_id, ws, alias, mode = c.run_id, c.workspace_id, c.alias, c.mode
            k, max_rows, text_col, user_id = c.k_shots, c.max_rows, c.text_column, c.created_by
            c.status = "running"
            c.started_at = datetime.now(UTC)
            db.commit()
        if user_id is None:
            _set(cand_id, status="failed", error_code="llmvs_no_user", finished_at=datetime.now(UTC))
            return
        df, target, setup = run_frame(snapshot, run_id)
        h = build_holdout(df, target, text_col, setup, max_rows)
        _set(cand_id, rows_planned=len(h.sample))

        def progress(t: Tally) -> bool:
            _set(cand_id, rows_done=t.ok + t.invalid + t.failed + t.timeouts)
            return _status_of(cand_id) == "cancelled"

        tally = asyncio.run(evaluate_rows(app, user_id, ws, alias, h, mode, k, progress))
        result = summarize(tally, h)
        final, code = _final(tally, result, _status_of(cand_id) == "cancelled")
        _set(
            cand_id,
            status=final,
            result=result,
            error_code=code,
            rows_done=result["counts"]["attempted"],
            finished_at=datetime.now(UTC),
        )
    except ApiError as e:
        _set(
            cand_id, status="failed", error_code=e.code, error_params=e.params,
            finished_at=datetime.now(UTC),
        )  # fmt: skip
    except Exception:  # noqa: BLE001
        _log.exception("llm-vs candidate %s failed", cand_id)
        _set(cand_id, status="failed", error_code="llmvs_internal", finished_at=datetime.now(UTC))


_scoring: set[str] = set()
_scoring_lock = threading.Lock()


def run_is_finished(run_id: str) -> bool:
    from pycaret_server.db import Run
    from pycaret_server.runs.orchestrator import TERMINAL_RUN_STATUSES

    with _session() as db:
        r = db.get(Run, run_id)
        return r is None or r.status in TERMINAL_RUN_STATUSES


def classic_pending(run_id: str) -> bool:
    """True while the classic trials still lack a score (a run in flight, or scoring now)."""
    with _scoring_lock:
        if run_id in _scoring:
            return True
    return not run_is_finished(run_id)


def ensure_classic(app: Any, run_id: str) -> bool:
    """Score the classic trials in the background once the run is finished.

    Idempotent and cheap to call (readers call it). Returns True when scoring was started.
    """
    del app
    if not run_is_finished(run_id):
        return False
    with _scoring_lock:
        if run_id in _scoring:
            return False
        _scoring.add(run_id)

    def work() -> None:
        try:
            classic.score_run(run_id)
        except Exception:  # noqa: BLE001
            _log.exception("llm-vs classic scoring of run %s failed", run_id)
        finally:
            with _scoring_lock:
                _scoring.discard(run_id)

    _pool().submit(work)
    return True


def run_all(app: Any, run_id: str) -> None:
    """The LLM candidates (they do not need the trials); the classic scores follow when the
    run is finished (here if it already is, otherwise on the next read of the comparison)."""
    with _session() as db:
        ids = list(
            db.scalars(
                select(LlmVsCandidate.id)
                .where(LlmVsCandidate.run_id == run_id, LlmVsCandidate.status == "queued")
                .order_by(LlmVsCandidate.created_at, LlmVsCandidate.id)
            )
        )
    for cid in ids:
        run_candidate(app, cid)
    ensure_classic(app, run_id)
