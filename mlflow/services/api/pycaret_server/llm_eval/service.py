"""Rules of evaluation test sets and runs: caps, validation, starting a run.

Raises coded :class:`ApiError` (see ``errors.json``); no HTTP types here beyond the status
codes. The routes in ``api/llm_eval.py`` call these after the role check.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.billing.plans import effective_plan
from pycaret_server.config import get_settings
from pycaret_server.db import Workspace
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints.models import LlmEndpoint
from pycaret_server.llm_endpoints.prices import usd_to_micro
from pycaret_server.llm_eval import scoring
from pycaret_server.llm_eval.models import (
    LlmEvalCandidate,
    LlmEvalRow,
    LlmEvalRun,
    LlmEvalSet,
)

ACTIVE = ("queued", "running")
MAX_LABEL = 80
MAX_SYSTEM_PROMPT = 4000
MAX_RUBRIC = 2000


def require_enabled() -> None:
    s = get_settings()
    if not (s.llm_endpoints_enabled and s.llm_eval_enabled):
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "llm_eval_disabled",
            "LLM evaluation is not enabled on this server",
        )


def block_demo(user: Any) -> None:
    if demo.is_demo(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "llm_eval_demo_blocked",
            "demo accounts cannot run LLM evaluations",
        )


def is_free(db: Session, workspace_id: str) -> bool:
    """Whether the hosted evaluation caps apply (also a retired Free plan)."""
    ws = db.get(Workspace, workspace_id)
    return ws is not None and effective_plan(ws) in ("evaluation", "free")


def limits(db: Session, workspace_id: str) -> dict[str, Any]:
    """The caps that apply to this workspace (the hosted evaluation account has lower ones)."""
    s = get_settings()
    free = is_free(db, workspace_id)
    return {
        "max_sets": s.llm_eval_max_sets,
        "max_rows": s.llm_eval_free_max_rows if free else s.llm_eval_max_rows,
        "max_input_chars": s.llm_eval_max_input_chars,
        "max_expected_chars": s.llm_eval_max_expected_chars,
        "max_candidates": s.llm_eval_max_candidates,
        "max_runs_per_day": s.llm_eval_free_max_runs_per_day if free else s.llm_eval_max_runs_per_day,
        "max_active_runs": s.llm_eval_max_active_runs,
        "default_budget_usd": min(
            s.llm_eval_default_budget_usd,
            s.llm_eval_free_max_budget_usd if free else s.llm_eval_max_budget_usd,
        ),
        "max_budget_usd": s.llm_eval_free_max_budget_usd if free else s.llm_eval_max_budget_usd,
        "max_tokens": s.llm_eval_max_tokens,
        "check_types": list(scoring.CHECK_TYPES),
    }


# --------------------------------------------------------------------- rows


def _row_error(position: int, reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "llm_eval_row_invalid",
        f"row {position} is not valid: {reason}",
        position=position,
        reason=reason,
    )


def parse_csv(text: str, max_rows: int) -> list[dict[str, Any]]:
    """Rows from CSV text with a header: ``input`` (or ``prompt``) and optional ``expected``."""
    if len(text) > 4_000_000:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_csv_invalid",
            "the CSV is not valid: too_large",
            reason="too_large",
        )
    try:
        reader = csv.DictReader(io.StringIO(text))
        names = {(n or "").strip().lower(): n for n in (reader.fieldnames or [])}
        in_col = names.get("input") or names.get("prompt")
        if in_col is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "llm_eval_csv_invalid",
                "the CSV is not valid: needs_input_column",
                reason="needs_input_column",
            )
        exp_col = names.get("expected") or names.get("expected_answer") or names.get("answer")
        out: list[dict[str, Any]] = []
        for rec in reader:
            out.append({"input": rec.get(in_col) or "", "expected": (rec.get(exp_col) if exp_col else None)})
            if len(out) > max_rows + 1:
                break  # the count check reports the overflow
        return out
    except csv.Error as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_csv_invalid",
            "the CSV is not valid: unreadable",
            reason="unreadable",
        ) from exc


def normalize_rows(raw: list[dict[str, Any]], caps: dict[str, Any]) -> list[dict[str, Any]]:
    if len(raw) > caps["max_rows"]:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_too_many_rows",
            f"a test set holds at most {caps['max_rows']} rows",
            max=caps["max_rows"],
        )
    rows: list[dict[str, Any]] = []
    for i, r in enumerate(raw, 1):
        text = (r.get("input") or "").strip() if isinstance(r.get("input"), str) else ""
        if not text:
            raise _row_error(i, "input_empty")
        if len(text) > caps["max_input_chars"]:
            raise _row_error(i, "input_too_long")
        exp = r.get("expected")
        if exp is not None and not isinstance(exp, str):
            raise _row_error(i, "expected_not_text")
        exp = exp.strip() if isinstance(exp, str) else None
        if exp and len(exp) > caps["max_expected_chars"]:
            raise _row_error(i, "expected_too_long")
        rows.append({"input": text, "expected": exp or None})
    return rows


def replace_rows(db: Session, set_: LlmEvalSet, rows: list[dict[str, Any]]) -> None:
    from sqlalchemy import delete

    db.execute(delete(LlmEvalRow).where(LlmEvalRow.set_id == set_.id))
    db.add_all(
        LlmEvalRow(set_id=set_.id, position=i, input=r["input"], expected=r["expected"])
        for i, r in enumerate(rows)
    )
    set_.row_count = len(rows)
    set_.updated_at = datetime.now(UTC)


# --------------------------------------------------------------------- runs


def _config_error(check: str, reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "llm_eval_check_invalid",
        f"the check {check} is not valid: {reason}",
        check=check,
        reason=reason,
    )


def normalize_checks(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for c in raw[:10]:
        try:
            out.append(scoring.validate_check(c))
        except scoring.CheckInvalid as exc:
            raise _config_error(exc.check, exc.reason) from exc
    return out


def enabled_endpoint(db: Session, workspace_id: str, alias: str) -> LlmEndpoint:
    ep = db.scalar(
        select(LlmEndpoint).where(
            LlmEndpoint.workspace_id == workspace_id,
            LlmEndpoint.name == alias,
            LlmEndpoint.enabled.is_(True),
        )
    )
    if ep is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "llm_endpoint_not_found",
            "no enabled LLM endpoint with that name in this workspace",
            name=str(alias)[:64],
        )
    return ep


def check_start_caps(db: Session, workspace_id: str, caps: dict[str, Any]) -> None:
    active = db.scalar(
        select(func.count())
        .select_from(LlmEvalRun)
        .where(LlmEvalRun.workspace_id == workspace_id, LlmEvalRun.status.in_(ACTIVE))
    )
    if int(active or 0) >= caps["max_active_runs"]:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "llm_eval_run_active",
            "an evaluation is already running in this workspace, wait for it to finish",
        )
    today = db.scalar(
        select(func.count())
        .select_from(LlmEvalRun)
        .where(
            LlmEvalRun.workspace_id == workspace_id,
            LlmEvalRun.created_at >= datetime.now(UTC) - timedelta(days=1),
        )
    )
    if int(today or 0) >= caps["max_runs_per_day"]:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "llm_eval_runs_per_day",
            f"this workspace can start {caps['max_runs_per_day']} evaluations per day",
            max=caps["max_runs_per_day"],
            headers={"Retry-After": "3600"},
        )


def create_run(
    db: Session,
    user: Any,
    set_: LlmEvalSet,
    *,
    candidates: list[dict[str, Any]],
    checks: list[dict[str, Any]],
    judge: dict[str, Any] | None,
    budget_usd: float | None,
    max_tokens: int,
    app: Any,
) -> LlmEvalRun:
    caps = limits(db, set_.workspace_id)
    if not set_.row_count:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_set_empty",
            "this test set has no rows",
        )
    if not candidates:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_candidates_invalid",
            "pick at least one endpoint to test",
            reason="none",
        )
    if len(candidates) > caps["max_candidates"]:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_too_many_candidates",
            f"a run compares at most {caps['max_candidates']} candidates",
            max=caps["max_candidates"],
        )
    checks = normalize_checks(checks)
    if not checks and judge is None:
        raise _config_error("none", "no_checks")
    budget = budget_usd if budget_usd is not None else caps["default_budget_usd"]
    if budget <= 0 or budget > caps["max_budget_usd"]:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_budget_invalid",
            f"the run budget must be between 0 and {caps['max_budget_usd']} USD",
            max_usd=caps["max_budget_usd"],
        )
    check_start_caps(db, set_.workspace_id, caps)
    if judge is not None:
        enabled_endpoint(db, set_.workspace_id, judge["endpoint"])
    seen: set[tuple[str, str]] = set()
    cand_rows: list[LlmEvalCandidate] = []
    #: Registered prompt versions used by candidates: ``(prompt_id, version_id)`` (lineage).
    used_prompts: list[tuple[str, str]] = []
    for i, c in enumerate(candidates):
        ep = enabled_endpoint(db, set_.workspace_id, c["endpoint"])
        system = (c.get("system_prompt") or "").strip() or None
        prompt_ref = (c.get("prompt") or "").strip() or None
        prompt_label = None
        if prompt_ref:
            if system:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "llm_eval_candidates_invalid",
                    "give either a registered prompt or a system prompt, not both",
                    reason="prompt_and_system_prompt",
                )
            from pycaret_server.genai import prompts as genai_prompts

            p, v = genai_prompts.resolve_ref(db, set_.workspace_id, prompt_ref)
            system = genai_prompts.as_system_prompt(v).strip()[:MAX_SYSTEM_PROMPT] or None
            used_prompts.append((p.id, v.id))
            prompt_label = f"{p.name}@{v.version}"
        key = (ep.name, system or "")
        if key in seen:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "llm_eval_candidates_invalid",
                "two candidates are the same endpoint with the same prompt",
                reason="duplicate",
            )
        seen.add(key)
        label = (c.get("label") or "").strip() or (
            f"{ep.name} / {prompt_label}"
            if prompt_label
            else (ep.name if not system else f"{ep.name} #{i + 1}")
        )
        cand_rows.append(
            LlmEvalCandidate(
                position=i,
                label=label[:MAX_LABEL],
                alias=ep.name,
                model=ep.primary_model,
                system_prompt=system,
                status="queued",
            )
        )
    run = LlmEvalRun(
        set_id=set_.id,
        set_name=set_.name,
        workspace_id=set_.workspace_id,
        status="queued",
        config={"checks": checks, "judge": judge, "max_tokens": max_tokens},
        budget_micro=usd_to_micro(budget),
        rows_planned=set_.row_count,
        created_by=user.id,
    )
    db.add(run)
    db.flush()
    for c in cand_rows:
        c.run_id = run.id
        db.add(c)
    if used_prompts:
        from pycaret_server.genai.prompts import add_link

        for prompt_id, version_id in used_prompts:
            add_link(
                db, workspace_id=set_.workspace_id, prompt_id=prompt_id, version_id=version_id,
                kind="eval_run", ref=run.id, label=set_.name,
            )  # fmt: skip
    db.commit()
    from pycaret_server.llm_eval import runner

    runner.submit(app, run.id)
    return run


def reap_stale(queued_hours: float = 3.0, running_minutes: float = 60.0) -> int:
    """Fail runs nothing is working on any more (the server restarted mid-run)."""
    from sqlalchemy import update

    from pycaret_server.llm_endpoints.core import session_factory

    now = datetime.now(UTC)
    n = 0
    with session_factory()() as db:
        for state, limit in (
            ("queued", timedelta(hours=queued_hours)),
            ("running", timedelta(minutes=running_minutes)),
        ):
            for model in (LlmEvalCandidate,):
                db.execute(
                    update(model)
                    .where(model.status == state, model.updated_at < now - limit)
                    .values(status="failed", error_code="llm_eval_interrupted")
                )
            res = db.execute(
                update(LlmEvalRun)
                .where(LlmEvalRun.status == state, LlmEvalRun.updated_at < now - limit)
                .values(status="failed", error_code="llm_eval_interrupted", finished_at=now)
            )
            n += int(res.rowcount or 0)
        db.commit()
    return n
