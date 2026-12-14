"""Agent evaluation: task sets, trajectory checks and the score a regression gate reads.

A task (case) is::

    {"input": <any>,                        # what the agent is asked
     "expected": "Paris",                   # optional expected answer
     "checks": [{"type": "contains"}],      # optional answer checks (the LLM-eval check types:
                                            #   exact, contains, regex, json_valid, json_schema,
                                            #   numeric); "expected" alone means "contains"
     "rubric": "Polite and cites a run id", # optional LLM-judge rubric (needs the set's judge)
     "required_tools": ["list_runs"],       # trajectory: tools the agent must ask for
     "forbidden_tools": ["rollback_*"],     # trajectory: tools it must never ask for (globs)
     "max_steps": 6}                        # optional efficiency check

Evaluating a version starts one run per task with ``eval_run_id`` set. Those runs never change
anything: every tool that is not read-only is recorded (so trajectory checks see it) and shown
to the model as simulated, never executed and never sent for approval. When the last run ends,
the evaluation is scored: each applied check is pass/fail (a judge passes at 0.5), a task
passes when all its checks pass, its score is the share of checks passed, and the evaluation's
score is the mean task score. ``passed`` when the score reaches the set's threshold.
"""

from __future__ import annotations

import fnmatch
import json
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.models import (
    AgentRtAgent,
    AgentRtEvalRun,
    AgentRtEvalSet,
    AgentRtRun,
    AgentRtStep,
    AgentRtVersion,
)
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)
FINAL = ("succeeded", "failed", "cancelled")
CASE_KEYS = {
    "input",
    "expected",
    "checks",
    "rubric",
    "required_tools",
    "forbidden_tools",
    "max_steps",
}
MAX_RUBRIC = 2000


def _invalid_set(index: int | None, problem: str) -> ApiError:
    where = f"task {index + 1}: " if index is not None else ""
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "agent_eval_invalid",
                    f"The evaluation set is not valid ({where}{problem}).",
                    task=None if index is None else index + 1, problem=problem)  # fmt: skip


def _names(raw: Any, i: int, field: str) -> list[str]:
    if raw in (None, []):
        return []
    if (
        not isinstance(raw, list)
        or len(raw) > 20
        or not all(isinstance(x, str) and 0 < len(x) <= 120 for x in raw)
    ):
        raise _invalid_set(i, f"{field} must be a list of tool names")
    return sorted(set(raw))


def normalize_cases(raw: Any) -> list[dict[str, Any]]:
    from pycaret_server.llm_eval import scoring

    if not isinstance(raw, list) or not raw:
        raise _invalid_set(None, "cases must be a non-empty list")
    out = []
    for i, c in enumerate(raw):
        if not isinstance(c, dict) or "input" not in c:
            raise _invalid_set(i, "each task needs an input")
        unknown = set(c) - CASE_KEYS
        if unknown:
            raise _invalid_set(i, f"unknown keys {sorted(unknown)}")
        if len(json.dumps(c["input"], default=str)) > 8000:
            raise _invalid_set(i, "the input is too large (8 KB)")
        case: dict[str, Any] = {"input": c["input"]}
        exp = c.get("expected")
        if exp is not None:
            if not isinstance(exp, str) or len(exp) > 4000:
                raise _invalid_set(i, "expected must be text (4000 characters at most)")
            case["expected"] = exp
        checks_raw = c.get("checks") or ([{"type": "contains"}] if exp else [])
        if not isinstance(checks_raw, list) or len(checks_raw) > 10:
            raise _invalid_set(i, "checks must be a list of at most 10 checks")
        try:
            checks = [scoring.validate_check(x) for x in checks_raw]
        except scoring.CheckInvalid as exc:
            raise _invalid_set(i, f"check {exc.check}: {exc.reason}") from None
        if checks:
            case["checks"] = checks
        rubric = c.get("rubric")
        if rubric not in (None, ""):
            if not isinstance(rubric, str) or len(rubric) > MAX_RUBRIC:
                raise _invalid_set(i, f"rubric must be text ({MAX_RUBRIC} characters at most)")
            case["rubric"] = rubric
        for field in ("required_tools", "forbidden_tools"):
            names = _names(c.get(field), i, field)
            if names:
                case[field] = names
        if c.get("max_steps") is not None:
            ms = c["max_steps"]
            if isinstance(ms, bool) or not isinstance(ms, int) or not 1 <= ms <= 500:
                raise _invalid_set(i, "max_steps must be between 1 and 500")
            case["max_steps"] = ms
        if len(case) == 1:
            raise _invalid_set(i, "add an expected answer, checks, a rubric or tool rules")
        out.append(case)
    return out


def as_dict(es: AgentRtEvalSet) -> dict[str, Any]:
    return {"id": es.id, "agent_id": es.agent_id, "name": es.name, "description": es.description,
            "cases": es.cases, "pass_threshold": es.pass_threshold, "judge_endpoint": es.judge_endpoint,
            "created_by": es.created_by, "created_at": es.created_at, "updated_at": es.updated_at}  # fmt: skip


def run_as_dict(ev: AgentRtEvalRun) -> dict[str, Any]:
    return {"id": ev.id, "agent_id": ev.agent_id, "eval_set_id": ev.eval_set_id, "version": ev.version,
            "status": ev.status, "threshold": ev.threshold, "score": ev.score,
            "passed_cases": ev.passed_cases, "total_cases": ev.total_cases, "results": ev.results or [],
            "cost_usd": round((ev.cost_micro or 0) / 1e6, 6), "error_code": ev.error_code,
            "created_by": ev.created_by, "created_at": ev.created_at, "finished_at": ev.finished_at}  # fmt: skip


def check_set(
    db: Session, workspace_id: str, body: dict[str, Any], cases: list[dict[str, Any]]
) -> None:
    from pycaret_server.agent_runtime.errors import AgentError
    from pycaret_server.agent_runtime.limits import check_eval_cases

    try:
        check_eval_cases(db, workspace_id, len(cases))
    except AgentError as exc:
        raise ApiError(422, exc.code, exc.message, **exc.params) from None
    th = body.get("pass_threshold")
    if th is not None and (
        isinstance(th, bool) or not isinstance(th, (int, float)) or not 0 <= th <= 1
    ):
        raise _invalid_set(None, "pass_threshold must be between 0 and 1")
    judge = body.get("judge_endpoint")
    if judge:
        from pycaret_server.ragops.judges import check_endpoint

        check_endpoint(db, workspace_id, str(judge))
    if any("rubric" in c for c in cases) and not judge:
        raise _invalid_set(None, "rubric tasks need a judge endpoint")


# ------------------------------------------------------------------ running


def start(
    db: Session, agent: AgentRtAgent, es: AgentRtEvalSet, version: AgentRtVersion, user: Any
) -> AgentRtEvalRun:
    """One queued run per task (runs-per-day cap counted for all of them)."""
    from pycaret_server.agent_runtime import dispatch, limits

    n = len(es.cases or [])
    cap = limits.plan_value(db, agent.workspace_id, "max_agent_runs_per_day")
    if cap is not None:
        from pycaret_server.billing.plans import PlanLimitExceeded

        start_day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        have = int(db.scalar(select(func.count()).select_from(AgentRtRun).where(
            AgentRtRun.workspace_id == agent.workspace_id, AgentRtRun.created_at >= start_day)) or 0)  # fmt: skip
        if have + n > cap:
            raise PlanLimitExceeded(
                limit="agent_runs_per_day",
                current=have,
                max_=cap,
                plan=limits._plan(db, agent.workspace_id),
            )  # noqa: SLF001
    ev = AgentRtEvalRun(workspace_id=agent.workspace_id, agent_id=agent.id, eval_set_id=es.id,
                        version=version.version, status="running", threshold=es.pass_threshold,
                        total_cases=n, results=[], created_by=user.id)  # fmt: skip
    db.add(ev)
    db.flush()
    for i, case in enumerate(es.cases or []):
        dispatch.start_run(db, agent, version, user, case["input"],
                           trigger={"kind": "eval", "eval_run_id": ev.id, "case": i},
                           eval_run_id=ev.id)  # fmt: skip
    db.refresh(ev)
    return ev


def _tools_asked(db: Session, run_id: str) -> list[str]:
    return [t for t in db.scalars(select(AgentRtStep.tool).where(AgentRtStep.run_id == run_id,
                                                                AgentRtStep.kind == "tool")
                                  .order_by(AgentRtStep.seq)) if t]  # fmt: skip


def _answer_text(run: AgentRtRun) -> str:
    out = run.output.get("answer") if isinstance(run.output, dict) else run.output
    if out is None:
        return ""
    return out if isinstance(out, str) else json.dumps(out, default=str, ensure_ascii=False)


def score_case(db: Session, es: AgentRtEvalSet, case: dict[str, Any], run: AgentRtRun,
               judge: Any = None) -> dict[str, Any]:  # fmt: skip
    """Checks of one task on its finished run (``judge(rubric, input, expected, answer)``)."""
    from pycaret_server.llm_eval import scoring

    checks: list[dict[str, Any]] = []
    answer = _answer_text(run)
    if run.status != "succeeded":
        checks.append({"type": "finished", "passed": False, "detail": run.error_code or run.status})
    for c in case.get("checks") or []:
        r = scoring.run_check(c, answer, case.get("expected"))
        if r.passed is not None:
            checks.append({"type": c["type"], "passed": bool(r.passed), "detail": r.detail})
    asked = _tools_asked(db, run.id)
    for name in case.get("required_tools") or []:
        checks.append({"type": "required_tool", "tool": name, "passed": name in asked})
    for pat in case.get("forbidden_tools") or []:
        hit = [t for t in asked if fnmatch.fnmatchcase(t, pat)]
        checks.append({"type": "forbidden_tool", "tool": pat, "passed": not hit,
                       "detail": ",".join(hit[:3]) or None})  # fmt: skip
    if case.get("max_steps") is not None:
        checks.append({"type": "max_steps", "passed": run.steps <= case["max_steps"],
                       "detail": f"{run.steps} steps"})  # fmt: skip
    cost = 0
    if case.get("rubric") and judge is not None and run.status == "succeeded":
        try:
            res, cost = judge(
                case["rubric"], json.dumps(case["input"], default=str), case.get("expected"), answer
            )
        except ApiError as exc:
            res = None
            checks.append({"type": "judge", "passed": False, "detail": exc.code})
        if res is not None:
            checks.append(
                {"type": "judge", "passed": res[0] >= 0.5, "score": res[0], "detail": res[1][:300]}
            )
    applied = len(checks)
    passed = sum(1 for c in checks if c["passed"])
    return {"run_id": run.id, "status": run.status, "checks": checks, "tools": asked[:50],
            "score": (passed / applied) if applied else 0.0, "passed": applied > 0 and passed == applied,
            "steps": run.steps, "cost_micro": run.cost_micro + cost}  # fmt: skip


def on_run_finished(db: Session, run: AgentRtRun) -> None:
    """Score the evaluation once its last run has ended (one scorer wins the CAS)."""
    ev = db.get(AgentRtEvalRun, run.eval_run_id)
    if ev is None or ev.status != "running":
        return
    runs = db.scalars(select(AgentRtRun).where(AgentRtRun.eval_run_id == ev.id,
                                               AgentRtRun.parent_run_id.is_(None))).all()  # fmt: skip
    if len(runs) < ev.total_cases or any(r.status not in FINAL for r in runs):
        return
    res = db.execute(update(AgentRtEvalRun).where(AgentRtEvalRun.id == ev.id, AgentRtEvalRun.status == "running")
                     .values(status="scoring").execution_options(synchronize_session=False))  # fmt: skip
    db.commit()
    if not res.rowcount:
        return
    db.refresh(ev)
    try:
        score(db, ev, runs)
    except Exception:  # noqa: BLE001
        db.rollback()
        _log.exception("evaluation %s could not be scored", ev.id)
        ev = db.get(AgentRtEvalRun, ev.id)
        if ev is not None:
            ev.status, ev.error_code, ev.finished_at = (
                "error",
                "agent_eval_failed",
                datetime.now(UTC),
            )
            db.commit()


def score(db: Session, ev: AgentRtEvalRun, runs: list[AgentRtRun]) -> None:
    es = db.get(AgentRtEvalSet, ev.eval_set_id)
    cases = list(es.cases or []) if es is not None else []
    by_case = {int((r.trigger or {}).get("case", -1)): r for r in runs}
    judge = None
    if es is not None and es.judge_endpoint and any("rubric" in c for c in cases):
        from pycaret_server.agent_runtime.platform import get_app
        from pycaret_server.ragops import judges

        user_id = ev.created_by or ""

        def judge(rubric: str, inp: str, expected: str | None, answer: str) -> Any:
            return judges.verdict(get_app(), user_id, ev.workspace_id, es.judge_endpoint, rubric, inp,
                                  expected, answer)  # fmt: skip

    results = []
    for i, case in enumerate(cases):
        r = by_case.get(i)
        if r is None:
            results.append(
                {"index": i, "status": "missing", "checks": [], "score": 0.0, "passed": False}
            )
            continue
        results.append({"index": i, **score_case(db, es, case, r, judge)})
    total = len(results)
    ev.results = results
    ev.passed_cases = sum(1 for r in results if r["passed"])
    ev.score = round(sum(r["score"] for r in results) / total, 4) if total else 0.0
    ev.cost_micro = int(sum(r.get("cost_micro", 0) for r in results))
    ev.status = "passed" if ev.score >= ev.threshold else "failed"
    ev.finished_at = datetime.now(UTC)
    db.commit()
