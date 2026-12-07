"""Run the candidates of an evaluation against its test set (worker thread, never a request).

Every model call (candidate and judge) goes through ``llm_endpoints.internal.chat_once``:
budgets, concurrency caps, the egress guard and usage rows apply. Candidates run one after
the other; rows of one candidate run ``CONCURRENCY`` at a time. The run stops early when
its own USD cap is reached or the endpoint's monthly budget is used up (status ``partial``).
"""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints import internal
from pycaret_server.llm_endpoints.prices import micro_to_usd
from pycaret_server.llm_eval import judge as judge_mod
from pycaret_server.llm_eval import scoring
from pycaret_server.llm_eval.models import (
    LlmEvalCandidate,
    LlmEvalResult,
    LlmEvalRow,
    LlmEvalRun,
)

_log = logging.getLogger(__name__)
MAX_TRIES = 5
MAX_ANSWER = 8000
_POOL: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-llmeval")
    return _POOL


def submit(app: Any, run_id: str) -> Any:
    return _pool().submit(run_all, app, run_id)


def _session() -> Any:
    from pycaret_server.llm_endpoints.core import session_factory

    return session_factory()()


@dataclass
class Tally:
    results: list[dict[str, Any]] = field(default_factory=list)
    cost_micro: int = 0
    stopped_by_budget: bool = False
    run_cap_hit: bool = False
    cancelled: bool = False


def _pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, round(q * (len(s) - 1))))]


def summarize(results: list[dict[str, Any]], judge_pass: float | None, t: Tally) -> dict[str, Any]:
    ok = [r for r in results if r["status"] == "ok"]
    applied = [r for r in ok if r["passed"] is not None]
    judged = [r for r in ok if r["judge_score"] is not None]
    lat = [float(r["latency_ms"]) for r in ok]
    cost = sum(r["cost_micro"] for r in results)
    return {
        "rows": len(results),
        "answered": len(ok),
        "errors": sum(1 for r in results if r["status"] == "error"),
        "not_run": sum(1 for r in results if r["status"] == "not_run"),
        "checked": len(applied),
        "passed": sum(1 for r in applied if r["passed"]),
        "pass_rate": round(sum(1 for r in applied if r["passed"]) / len(applied), 4) if applied else None,
        "judge": (
            {
                "judged": len(judged),
                "invalid": sum(1 for r in ok if r["judge_error"]),
                "mean_score": round(sum(r["judge_score"] for r in judged) / len(judged), 3),
                "pass_rate": (
                    round(sum(1 for r in judged if r["judge_score"] >= judge_pass) / len(judged), 4)
                    if judge_pass is not None
                    else None
                ),
            }
            if judged
            else None
        ),
        "latency_ms": (
            {"mean": round(sum(lat) / len(lat), 1), "p50": round(_pct(lat, 0.5), 1), "p95": round(_pct(lat, 0.95), 1)}
            if lat
            else None
        ),
        "tokens_in": sum(r["tokens_in"] for r in results),
        "tokens_out": sum(r["tokens_out"] for r in results),
        "cost_usd": micro_to_usd(cost),
        "cost_per_row_usd": round(cost / len(ok) / 1_000_000, 6) if ok else None,
        "stopped_by_budget": t.stopped_by_budget,
        "run_cap_hit": t.run_cap_hit,
    }


async def _chat(app: Any, user_id: str, ws: str, alias: str, msgs: list[dict[str, str]], max_tokens: int) -> Any:
    last: ApiError | None = None
    for attempt in range(MAX_TRIES):
        try:
            return await internal.chat_once(app, user_id, ws, alias, msgs, max_tokens=max_tokens)
        except ApiError as e:
            last = e
            if e.status_code == 429 and attempt < MAX_TRIES - 1:
                wait = float((e.headers or {}).get("Retry-After") or 1)
                await asyncio.sleep(min(max(wait, 0.2), 10.0))
                continue
            raise
    raise last  # type: ignore[misc]


async def evaluate_candidate(
    app: Any,
    user_id: str,
    ws: str,
    cand: dict[str, Any],
    rows: list[dict[str, Any]],
    config: dict[str, Any],
    spent_before: int,
    budget: int,
    on_progress: Any = None,
) -> Tally:
    t = Tally()
    judge_cfg = config.get("judge")
    checks = config.get("checks") or []
    max_tokens = int(config.get("max_tokens") or 512)
    sem = asyncio.Semaphore(get_settings().llm_eval_concurrency)
    stop = asyncio.Event()
    slots: list[dict[str, Any] | None] = [None] * len(rows)
    done = 0

    def blank(row: dict[str, Any], status: str, code: str | None = None) -> dict[str, Any]:
        return {
            "row_id": row["id"], "position": row["position"], "status": status, "answer": None,
            "checks": None, "passed": None, "judge_score": None, "judge_reason": None,
            "judge_error": None, "error_code": code, "latency_ms": 0, "tokens_in": 0,
            "tokens_out": 0, "cost_micro": 0,
        }  # fmt: skip

    async def one(i: int, row: dict[str, Any]) -> None:
        nonlocal done
        async with sem:
            if stop.is_set() or spent_before + t.cost_micro >= budget:
                if spent_before + t.cost_micro >= budget:
                    t.run_cap_hit = True
                    stop.set()
                slots[i] = blank(row, "not_run")
                return
            msgs = ([{"role": "system", "content": cand["system_prompt"]}] if cand["system_prompt"] else []) + [
                {"role": "user", "content": row["input"]}
            ]
            res = blank(row, "ok")
            try:
                out = await _chat(app, user_id, ws, cand["alias"], msgs, max_tokens)
            except ApiError as e:
                if e.code == "llm_budget_exceeded":
                    t.stopped_by_budget = True
                    stop.set()
                    slots[i] = blank(row, "not_run")
                    return
                res["status"], res["error_code"] = "error", e.code
                slots[i] = res
                done += 1
                return
            except Exception:  # noqa: BLE001 - one bad row never ends the run
                _log.exception("llm-eval call failed")
                res["status"], res["error_code"] = "error", "llm_eval_call_failed"
                slots[i] = res
                done += 1
                return
            answer = out.content[:MAX_ANSWER]
            det, passed = await asyncio.to_thread(scoring.score_row, checks, answer, row["expected"])
            res.update(
                answer=answer, checks=det, passed=passed, latency_ms=int(out.latency_ms),
                tokens_in=out.tokens_in, tokens_out=out.tokens_out, cost_micro=out.cost_micro,
            )  # fmt: skip
            t.cost_micro += out.cost_micro
            if judge_cfg and answer.strip():
                try:
                    jm = judge_mod.build_messages(judge_cfg["rubric"], row["input"], row["expected"], answer)
                    jo = await _chat(app, user_id, ws, judge_cfg["endpoint"], jm, judge_mod.MAX_JUDGE_TOKENS)
                    res["cost_micro"] += jo.cost_micro
                    res["tokens_in"] += jo.tokens_in
                    res["tokens_out"] += jo.tokens_out
                    t.cost_micro += jo.cost_micro
                    verdict = judge_mod.parse_verdict(jo.content)
                    if verdict is None:
                        res["judge_error"] = "judge_invalid"
                    else:
                        res["judge_score"], res["judge_reason"] = verdict
                except ApiError as e:
                    res["judge_error"] = e.code[:48]
                    if e.code == "llm_budget_exceeded":
                        t.stopped_by_budget = True
                        stop.set()
                except Exception:  # noqa: BLE001
                    res["judge_error"] = "judge_failed"
            slots[i] = res
            done += 1
            if on_progress is not None and done % 5 == 0:
                if await asyncio.to_thread(on_progress, done):
                    t.cancelled = True
                    stop.set()

    await asyncio.gather(*(one(i, r) for i, r in enumerate(rows)))
    t.results = [s if s is not None else blank(rows[i], "not_run") for i, s in enumerate(slots)]
    return t


def _final(cand_status_summary: dict[str, Any], t: Tally) -> tuple[str, str | None]:
    s = cand_status_summary
    if t.cancelled:
        return "cancelled", None
    if s["answered"] == 0:
        return "failed", ("llm_budget_exceeded" if t.stopped_by_budget else "llm_eval_no_answers")
    if t.stopped_by_budget:
        return "partial", "llm_budget_exceeded"
    if t.run_cap_hit:
        return "partial", "llm_eval_budget_reached"
    return "succeeded", None


def _run_status(db: Any, run_id: str) -> str | None:
    run = db.get(LlmEvalRun, run_id)
    return run.status if run else None


def run_all(app: Any, run_id: str) -> None:
    """Evaluate every candidate of a run; never raises (the rows carry the outcome)."""
    try:
        _run_all(app, run_id)
    except Exception:  # noqa: BLE001
        _log.exception("llm-eval run failed")
        try:
            with _session() as db:
                run = db.get(LlmEvalRun, run_id)
                if run is not None and run.status in ("queued", "running"):
                    run.status, run.error_code = "failed", "llm_eval_internal"
                    run.finished_at = datetime.now(UTC)
                    db.commit()
        except Exception:  # noqa: BLE001
            _log.exception("llm-eval could not mark run failed")


def _run_all(app: Any, run_id: str) -> None:
    with _session() as db:
        run = db.get(LlmEvalRun, run_id)
        if run is None or run.status != "queued" or run.created_by is None:
            if run is not None and run.status == "queued":
                run.status, run.error_code = "failed", "llm_eval_no_user"
                db.commit()
            return
        run.status, run.started_at = "running", datetime.now(UTC)
        ws, user_id, config, budget = run.workspace_id, run.created_by, dict(run.config), run.budget_micro
        rows = [
            {"id": r.id, "position": r.position, "input": r.input, "expected": r.expected}
            for r in db.scalars(select(LlmEvalRow).where(LlmEvalRow.set_id == run.set_id).order_by(LlmEvalRow.position))
        ]
        cands = [
            {"id": c.id, "alias": c.alias, "system_prompt": c.system_prompt}
            for c in db.scalars(
                select(LlmEvalCandidate).where(LlmEvalCandidate.run_id == run_id).order_by(LlmEvalCandidate.position)
            )
        ]
        db.commit()
    judge_pass = (config.get("judge") or {}).get("pass_score")
    spent = 0
    statuses: list[str] = []
    for cand in cands:
        with _session() as db:
            if _run_status(db, run_id) == "cancelled":
                c = db.get(LlmEvalCandidate, cand["id"])
                c.status = "cancelled"
                db.commit()
                statuses.append("cancelled")
                continue
            c = db.get(LlmEvalCandidate, cand["id"])
            c.status = "running"
            db.commit()

        def progress(n: int, cid: str = cand["id"]) -> bool:
            with _session() as db2:
                c2 = db2.get(LlmEvalCandidate, cid)
                if c2 is not None:
                    c2.rows_done = n
                r2 = db2.get(LlmEvalRun, run_id)
                db2.commit()
                return r2 is not None and r2.status == "cancelled"

        try:
            tally = asyncio.run(
                evaluate_candidate(app, user_id, ws, cand, rows, config, spent, budget, progress)
            )
        except Exception:  # noqa: BLE001
            _log.exception("llm-eval candidate failed")
            with _session() as db:
                c = db.get(LlmEvalCandidate, cand["id"])
                c.status, c.error_code = "failed", "llm_eval_internal"
                db.commit()
            statuses.append("failed")
            continue
        spent += tally.cost_micro
        summary = summarize(tally.results, judge_pass, tally)
        final, code = _final(summary, tally)
        with _session() as db:
            db.add_all(LlmEvalResult(candidate_id=cand["id"], **r) for r in tally.results)
            c = db.get(LlmEvalCandidate, cand["id"])
            c.status, c.error_code, c.summary = final, code, summary
            c.rows_done = summary["answered"] + summary["errors"]
            run = db.get(LlmEvalRun, run_id)
            run.spent_micro = spent
            db.commit()
        statuses.append(final)
    with _session() as db:
        run = db.get(LlmEvalRun, run_id)
        if run is None:
            return
        if run.status == "cancelled" or "cancelled" in statuses:
            run.status = "cancelled"
        elif statuses and all(s == "failed" for s in statuses):
            run.status = "failed"
            run.error_code = "llm_eval_no_answers"
        elif any(s in ("partial", "failed") for s in statuses):
            run.status = "partial"
        else:
            run.status = "succeeded"
        run.spent_micro = spent
        run.finished_at = datetime.now(UTC)
        db.commit()
