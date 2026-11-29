"""LLM candidates of a pipeline: validate, preview, price, confirm and start.

The candidates live in the pipeline model selection under ``llm``::

    {"text_column": "body", "max_rows": 200,
     "candidates": [{"alias": "support", "mode": "few_shot", "k": 4}]}

``prepare_execute`` runs before the run exists (so a refusal leaves nothing behind);
``start`` runs after it and queues the evaluation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints.models import LlmEndpoint
from pycaret_server.llm_endpoints.prices import micro_to_usd, usd_to_micro
from pycaret_server.llm_vs.data import Holdout, build_holdout, detect_text_columns, setup_split
from pycaret_server.llm_vs.estimate import EndpointInfo, endpoint_info, estimate_candidate
from pycaret_server.llm_vs.frame import repaired_frame
from pycaret_server.llm_vs.models import LlmVsCandidate
from pycaret_server.llm_vs.prompt import (
    DEFAULT_ROWS,
    MAX_ROWS,
    MAX_SHOTS,
    MODES,
    template_preview,
)

MAX_CANDIDATES = 5
DEFAULT_SHOTS = 4
#: A confirmed amount may be this much (micro-USD) under the new estimate: display rounding.
CONFIRM_SLACK_MICRO = 10_000


def _invalid(field_: str, message: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "llmvs_invalid_candidate",
        f"LLM candidate: {field_} " + message,
        field=field_,
    )


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def normalize(task: str, selection: dict[str, Any] | None) -> dict[str, Any] | None:
    """The cleaned ``llm`` block of a selection (``None`` when there are no candidates).

    Raises 422 for a wrong shape. No database access: usable at save time.
    """
    llm = (selection or {}).get("llm")
    if llm is None:
        return None
    if not isinstance(llm, dict):
        raise _invalid("llm", "must be an object")
    raw = llm.get("candidates") or []
    if not isinstance(raw, list):
        raise _invalid("candidates", "must be a list")
    if not raw:
        return None
    if task != "classification":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llmvs_classification_only",
            "LLM candidates are only available for classification",
        )
    if len(raw) > MAX_CANDIDATES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llmvs_too_many_candidates",
            f"at most {MAX_CANDIDATES} LLM candidates per run",
            max=MAX_CANDIDATES,
        )
    max_rows = llm.get("max_rows", DEFAULT_ROWS)
    if not _is_int(max_rows) or not 1 <= max_rows <= MAX_ROWS:
        raise _invalid("max_rows", f"must be a whole number from 1 to {MAX_ROWS}")
    text_column = llm.get("text_column")
    if text_column is not None and (
        not isinstance(text_column, str) or not 0 < len(text_column) <= 200
    ):
        raise _invalid("text_column", "must be a column name")
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()
    for i, c in enumerate(raw):
        if not isinstance(c, dict):
            raise _invalid(f"candidates[{i}]", "must be an object")
        alias = c.get("alias")
        if not isinstance(alias, str) or not 0 < len(alias) <= 64:
            raise _invalid(f"candidates[{i}].alias", "must be an endpoint name")
        mode = c.get("mode", "zero_shot")
        if mode not in MODES:
            raise _invalid(f"candidates[{i}].mode", "must be zero_shot or few_shot")
        k = c.get("k", DEFAULT_SHOTS) if mode == "few_shot" else 0
        if mode == "few_shot" and (not _is_int(k) or not 1 <= k <= MAX_SHOTS):
            raise _invalid(f"candidates[{i}].k", f"must be a whole number from 1 to {MAX_SHOTS}")
        key = (alias, mode, k)
        if key in seen:
            raise _invalid(f"candidates[{i}]", "is listed twice")
        seen.add(key)
        out.append({"alias": alias, "mode": mode, "k": k})
    return {"text_column": text_column, "max_rows": max_rows, "candidates": out}


# --------------------------------------------------------------- availability


def unavailable_reason(
    db: Session,
    user: Any,
    workspace_id: str,
    task: str,
    df: pd.DataFrame | None,
    target: str | None,
    setup_params: dict[str, Any],
) -> tuple[str | None, list[str]]:
    """``(reason, text_columns)``: ``reason`` is ``None`` when LLM candidates can be offered."""
    if not get_settings().llm_endpoints_enabled:
        return "flag_off", []
    if demo.is_demo(user):
        return "demo", []
    if task != "classification":
        return "not_classification", []
    has_endpoint = (
        db.scalar(
            select(LlmEndpoint.id)
            .where(LlmEndpoint.workspace_id == workspace_id, LlmEndpoint.enabled.is_(True))
            .limit(1)
        )
        is not None
    )
    if not has_endpoint:
        return "no_endpoint", []
    if df is None or not target or target not in df.columns:
        return "no_data", []
    cols = detect_text_columns(df, target)
    if not cols:
        return "no_text_column", []
    try:
        setup_split(setup_params)
    except ApiError:
        return "group_split", cols
    return None, cols


def endpoints_overview(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    out = []
    for ep in db.scalars(
        select(LlmEndpoint)
        .where(LlmEndpoint.workspace_id == workspace_id, LlmEndpoint.enabled.is_(True))
        .order_by(LlmEndpoint.name)
    ):
        info = endpoint_info(db, workspace_id, ep.name)
        out.append(
            {
                "alias": info.name,
                "model": info.model,
                "price_known": info.price is not None,
                "input_per_mtok": info.price[0] if info.price else None,
                "output_per_mtok": info.price[1] if info.price else None,
                "local": info.local,
                "budget_remaining_usd": (
                    micro_to_usd(info.remaining_micro) if info.remaining_micro is not None else None
                ),
            }
        )
    return out


# ------------------------------------------------------------------ preview


def preview(
    db: Session,
    user: Any,
    *,
    workspace_id: str,
    task: str,
    df: pd.DataFrame | None,
    target: str | None,
    setup_params: dict[str, Any],
    steps: list[Any] | None,
    llm: dict[str, Any] | None,
    text_column: str | None,
    max_rows: int,
) -> dict[str, Any]:
    """What the Models step shows: whether it is offered, the template, estimates."""
    prepared_df = df
    setup = dict(setup_params)
    if df is not None and target and target in df.columns and task == "classification":
        try:
            prepared_df, setup = repaired_frame(df, target, task, setup_params, steps)
        except ApiError:
            prepared_df = df
    reason, cols = unavailable_reason(db, user, workspace_id, task, prepared_df, target, setup)
    out: dict[str, Any] = {
        "available": reason is None,
        "reason": reason,
        "text_columns": cols,
        "text_column": None,
        "labels": [],
        "holdout_rows": None,
        "sample_rows": None,
        "template": template_preview(),
        "default_rows": DEFAULT_ROWS,
        "max_rows": MAX_ROWS,
        "max_shots": MAX_SHOTS,
        "endpoints": [],
        "estimates": [],
        "total_cost_usd": None,
        "total_cost_micro": None,
    }
    if reason is not None or prepared_df is None or target is None:
        return out
    out["endpoints"] = endpoints_overview(db, workspace_id)
    column = text_column or (llm or {}).get("text_column") or cols[0]
    out["text_column"] = column
    try:
        h = build_holdout(prepared_df, target, column, setup, max_rows)
    except ValueError:  # a class too small to split, like the engine would fail
        out.update(available=False, reason="no_data")
        return out
    out["labels"] = h.labels
    out["holdout_rows"] = h.holdout_rows
    out["sample_rows"] = len(h.sample)
    total = 0
    unknown = False
    remaining: dict[str, int | None] = {}
    for c in (llm or {}).get("candidates", []):
        info = endpoint_info(db, workspace_id, c["alias"])
        est = estimate_candidate(h, c["mode"], c["k"], info)
        remaining.setdefault(info.name, info.remaining_micro)
        left = remaining[info.name]
        if left is not None and est["cost_micro"] is not None:
            est["fits_budget"] = est["cost_micro"] <= left
            remaining[info.name] = left - est["cost_micro"]
        est.update(alias=c["alias"], mode=c["mode"], k=c["k"])
        out["estimates"].append(est)
        if est["cost_micro"] is None:
            unknown = True
        else:
            total += est["cost_micro"]
    if out["estimates"]:
        out["total_cost_micro"] = None if unknown else total
        out["total_cost_usd"] = None if unknown else micro_to_usd(total)
    return out


# --------------------------------------------------------- execute / start


@dataclass
class Prepared:
    holdout: Holdout
    text_column: str
    max_rows: int
    items: list[tuple[dict[str, Any], dict[str, Any], EndpointInfo]] = field(default_factory=list)
    total_micro: int = 0


def prepare_execute(
    db: Session,
    user: Any,
    *,
    workspace_id: str,
    task: str,
    df: pd.DataFrame | None,
    target: str | None,
    setup_params: dict[str, Any],
    steps: list[Any] | None,
    llm: dict[str, Any],
    confirm_usd: float | None,
) -> Prepared:
    """Check everything an LLM run needs and that the user confirmed its cost.

    Raises before any run exists: flag off, demo, viewer, no data, no text column, unknown
    endpoint or price, budget too small, cost not confirmed.
    """
    from pycaret_server.api.workspaces import _require_access

    if not get_settings().llm_endpoints_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "llm_endpoints_disabled",
            "LLM endpoints are not enabled on this server",
        )
    if demo.is_demo(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "llmvs_demo_blocked",
            "demo accounts cannot call LLM endpoints",
        )
    member = _require_access(user, db, workspace_id)
    if member is not None and member.role == "viewer":
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_is_read_only",
            "your workspace role is read-only",
        )
    if df is None or not target or target not in df.columns:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llmvs_data_unavailable",
            "the data could not be read to prepare the LLM candidates",
        )
    prepared_df, setup = repaired_frame(df, target, task, setup_params, steps)
    column = llm.get("text_column")
    if not column:
        cols = detect_text_columns(prepared_df, target)
        if not cols:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "llmvs_no_text_column",
                "this data has no text column for an LLM to read",
            )
        column = cols[0]
    try:
        h = build_holdout(prepared_df, target, column, setup, llm["max_rows"])
    except ValueError as exc:  # a class too small to split, like the engine would fail
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llmvs_data_unavailable",
            "the data could not be read to prepare the LLM candidates",
        ) from exc
    prep = Prepared(h, column, llm["max_rows"])
    remaining: dict[str, int | None] = {}
    for c in llm["candidates"]:
        info = endpoint_info(db, workspace_id, c["alias"])
        if info.price is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "llmvs_price_unknown",
                f"add a price for the model of endpoint {info.name} before using it here",
                name=info.name,
            )
        est = estimate_candidate(h, c["mode"], c["k"], info)
        remaining.setdefault(info.name, info.remaining_micro)
        left = remaining[info.name]
        cost = int(est["cost_micro"] or 0)
        if left is not None:
            if cost > left:
                raise ApiError(
                    status.HTTP_402_PAYMENT_REQUIRED,
                    "llmvs_budget_insufficient",
                    f"the monthly budget left on endpoint {info.name} is smaller than this run",
                    name=info.name,
                    estimate_usd=micro_to_usd(cost),
                    remaining_usd=micro_to_usd(left),
                )
            remaining[info.name] = left - cost
        prep.items.append((c, est, info))
        prep.total_micro += cost
    confirmed = usd_to_micro(confirm_usd) if confirm_usd is not None else None
    if confirmed is None or confirmed + CONFIRM_SLACK_MICRO < prep.total_micro:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "llmvs_confirm_required",
            f"confirm the estimated cost of {micro_to_usd(prep.total_micro)} USD to run the LLM candidates",
            estimate_usd=micro_to_usd(prep.total_micro),
        )
    return prep


def start(
    db: Session, run_id: str, workspace_id: str, user_id: str, prep: Prepared, app: Any
) -> None:
    """Create the candidate rows of the run and queue their evaluation."""
    from pycaret_server.llm_vs import runner

    for c, est, info in prep.items:
        db.add(
            LlmVsCandidate(
                run_id=run_id,
                workspace_id=workspace_id,
                endpoint_id=info.id,
                alias=info.name,
                model=info.model,
                mode=c["mode"],
                k_shots=c["k"],
                max_rows=prep.max_rows,
                text_column=prep.text_column,
                status="queued",
                rows_planned=int(est["rows"]),
                estimate_micro=int(est["cost_micro"] or 0),
                confirmed_micro=prep.total_micro,
                created_by=user_id,
            )
        )
    db.commit()
    runner.submit(app, run_id)


def reap_stale(queued_hours: float = 3.0, running_minutes: float = 30.0) -> int:
    """Fail candidates nothing is working on any more (the server restarted mid-run)."""
    from pycaret_server.llm_endpoints.core import session_factory

    now = datetime.now(UTC)
    n = 0
    with session_factory()() as db:
        for state, limit in (
            ("queued", timedelta(hours=queued_hours)),
            ("running", timedelta(minutes=running_minutes)),
        ):
            res = db.execute(
                update(LlmVsCandidate)
                .where(LlmVsCandidate.status == state, LlmVsCandidate.updated_at < now - limit)
                .values(status="failed", error_code="llmvs_interrupted", finished_at=now)
            )
            n += int(res.rowcount or 0)
        db.commit()
    return n
