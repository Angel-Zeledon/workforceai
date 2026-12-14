"""The condition of a rule: validated when saved, evaluated when the event arrives."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from fastapi import status

from pycaret_server.actions import catalog
from pycaret_server.actions.errors import ActionError
from pycaret_server.errors import ApiError
from pycaret_server.pred_schedules import output
from pycaret_server.pred_schedules.errors import RunError

MAX_MIN_ROWS = 1_000_000


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def _num(v: Any, name: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise _bad("action_condition_invalid", f"{name} must be a number", field=name)
    try:
        return float(v)
    except ValueError as exc:
        raise _bad("action_condition_invalid", f"{name} must be a number", field=name) from exc


def normalise(trigger: str, cond: Any) -> dict[str, Any]:
    """The canonical condition of ``trigger``; 422 (coded) when it makes no sense."""
    if trigger not in catalog.TRIGGERS:
        raise _bad("action_trigger_unknown", f"unknown trigger {trigger!r}", trigger=trigger)
    if cond is None:
        cond = {}
    if not isinstance(cond, dict):
        raise _bad("action_condition_invalid", "condition must be an object", field="condition")
    out: dict[str, Any] = {}
    if trigger == "prediction.completed":
        sid = cond.get("schedule_id")
        if sid not in (None, ""):
            if not isinstance(sid, str) or len(sid) > 64:
                raise _bad("action_condition_invalid", "schedule_id must be text", field="schedule_id")
            out["schedule_id"] = sid
        col = cond.get("column")
        raw_min = cond.get("min_rows", 1)
        if isinstance(raw_min, bool) or not isinstance(raw_min, int) or not 1 <= raw_min <= MAX_MIN_ROWS:
            raise _bad(
                "action_condition_invalid",
                f"min_rows must be a whole number from 1 to {MAX_MIN_ROWS}",
                field="min_rows",
            )
        out["min_rows"] = raw_min
        if col not in (None, ""):
            if not isinstance(col, str) or len(col.strip()) > 128:
                raise _bad("action_condition_invalid", "column must be text", field="column")
            op = cond.get("op", ">=")
            if op not in catalog.OPS:
                raise _bad("action_condition_op_invalid", f"unknown operator {op!r}", op=str(op)[:20])
            out["column"], out["op"] = col.strip(), op
            if op not in ("is_empty", "not_empty"):
                value = cond.get("value")
                if isinstance(value, bool) or value is None or not isinstance(value, (int, float, str)):
                    raise _bad("action_condition_invalid", "value is required", field="value")
                if isinstance(value, str) and len(value) > 200:
                    raise _bad("action_condition_invalid", "value is too long", field="value")
                if op in (">", ">=", "<", "<="):
                    value = _num(value, "value")
                out["value"] = value
    elif trigger == "drift.alert":
        v = cond.get("min_psi")
        if v not in (None, ""):
            out["min_psi"] = _num(v, "min_psi")
            if out["min_psi"] < 0:
                raise _bad("action_condition_invalid", "min_psi cannot be negative", field="min_psi")
    elif trigger == "retrain.finished":
        outs = cond.get("outcomes")
        if outs not in (None, []):
            if not isinstance(outs, list) or any(o not in catalog.RETRAIN_OUTCOMES for o in outs):
                raise _bad(
                    "action_condition_invalid",
                    "outcomes must be some of promoted, kept, failed",
                    field="outcomes",
                )
            out["outcomes"] = sorted(set(outs))
    return out


def describe(trigger: str, cond: dict[str, Any]) -> str:
    """The condition as a short English phrase (used in messages)."""
    if trigger == "prediction.completed" and cond.get("column"):
        op = cond.get("op", ">=")
        tail = "" if op in ("is_empty", "not_empty") else f" {cond.get('value')}"
        return f"{cond['column']} {op}{tail}"
    return ""


@dataclass
class Verdict:
    fire: bool
    count: int | None = None
    #: Why it did not fire although it should have been checkable (logged as skipped).
    error: ActionError | None = None
    info: dict[str, Any] = field(default_factory=dict)


def evaluate_prediction(cond: dict[str, Any], table: pd.DataFrame | None, rows_out: int) -> Verdict:
    """Count the rows of the delivered result that satisfy the condition."""
    need = int(cond.get("min_rows", 1))
    col = cond.get("column")
    if not col:
        n = int(len(table)) if table is not None else int(rows_out)
        return Verdict(fire=n >= need, count=n)
    if table is None or col not in table.columns:
        return Verdict(
            fire=False,
            error=ActionError(
                f"the result has no column {col!r}", code="action_column_missing", column=str(col)[:80]
            ),
        )
    numeric_op = cond.get("op", ">=") in (">", ">=", "<", "<=")
    if numeric_op and len(table) and pd.to_numeric(table[col], errors="coerce").notna().sum() == 0:
        return Verdict(
            fire=False,
            error=ActionError(
                "the condition needs a number but the column holds text",
                code="action_condition_needs_number",
                column=str(col)[:80],
            ),
        )
    try:
        mask = output._compare(table[col], cond.get("op", ">="), cond.get("value"))  # noqa: SLF001
    except RunError as exc:
        return Verdict(
            fire=False,
            error=ActionError(
                "the condition needs a number but the column holds text",
                code="action_condition_needs_number",
                column=str(col)[:80],
            ),
            info={"detail": str(exc)[:100]},
        )
    n = int(mask.fillna(False).sum())
    return Verdict(fire=n >= need, count=n)


def evaluate_event(trigger: str, cond: dict[str, Any], payload: dict[str, Any]) -> Verdict:
    """Events without a result table: drift (min PSI) and retraining (outcomes)."""
    if trigger == "drift.alert":
        floor = cond.get("min_psi")
        psi = payload.get("max_psi")
        if floor is not None and (not isinstance(psi, (int, float)) or psi < floor):
            return Verdict(fire=False)
        return Verdict(fire=True, count=len(payload.get("breached_features") or []))
    if trigger == "retrain.finished":
        if payload.get("status") not in catalog.RETRAIN_OUTCOMES:
            return Verdict(fire=False)  # pending / skipped decisions are not "finished"
        outs = cond.get("outcomes")
        return Verdict(fire=not outs or payload.get("status") in outs)
    return Verdict(fire=True)
