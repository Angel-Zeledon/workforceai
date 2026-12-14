"""Tests of a model: the data-validation rules, plus ``relationships``.

A test is a data-validation rule (``not_null``, ``unique``, ``range``, ``allowed_set``, ``row_count``,
``expression``, ...: see ``dataval.rules``) or::

    {"type": "relationships", "column": "customer_id", "to_model": "customers", "to_column": "id"}

(``to_data`` names a dataset instead of a model). A ``fail`` test that fails keeps the new output
from being published; a ``warn`` test is only reported.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from pycaret_server.dataval import rules as vr
from pycaret_server.transforms.errors import TransformError

RANK = {"pass": 0, "warn": 1, "fail": 2}


def normalize(raw: Any) -> list[dict[str, Any]]:
    """Validate the tests of a model; raises :class:`TransformError` (``transform_test_invalid``)."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > vr.MAX_RULES:
        raise TransformError("transform_test_invalid", "tests must be a list", reason="list")
    plain: list[tuple[int, Any]] = []
    rel: list[tuple[int, dict[str, Any]]] = []
    for i, t in enumerate(raw):
        if isinstance(t, dict) and t.get("type") == "relationships":
            col, to_col = t.get("column"), t.get("to_column")
            target = t.get("to_model") or t.get("to_data")
            sev = t.get("severity", "fail")
            if not (isinstance(col, str) and isinstance(to_col, str) and isinstance(target, str) and col and to_col):
                raise TransformError(
                    "transform_test_invalid", "relationships needs column, to_column and to_model", reason=f"test {i + 1}"
                )
            if sev not in vr.SEVERITIES:
                raise TransformError("transform_test_invalid", "severity must be warn or fail", reason=f"test {i + 1}")
            item = {"type": "relationships", "column": col, "to_column": to_col, "severity": sev,
                    ("to_model" if t.get("to_model") else "to_data"): target}
            rel.append((i, item))
        else:
            plain.append((i, t))
    try:
        rules = vr.normalize_rules([t for _i, t in plain])
    except vr.RuleInvalid as exc:
        raise TransformError("transform_test_invalid", "a test is not valid", reason=str(exc)[:200]) from exc
    out = list(rules)
    for k, (_i, item) in enumerate(rel):
        item["id"] = f"relationships:{item['column']}" + (f"#{k + 1}" if k else "")
        out.append(item)
    return out


def run(
    frame: pd.DataFrame,
    tests: list[dict[str, Any]],
    *,
    load_other: Callable[[dict[str, Any]], pd.DataFrame | None],
    produced_at: datetime | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """``(status, results)``; status is ``pass`` | ``warn`` | ``fail`` (``none`` without tests)."""
    if not tests:
        return "none", []
    now = datetime.now(UTC)
    rules = [t for t in tests if t.get("type") != "relationships"]
    status, results = ("pass", [])
    if rules:
        status, results = vr.evaluate_all(frame, rules, vr.Context(now=now, produced_at=produced_at or now))
    for t in tests:
        if t.get("type") != "relationships":
            continue
        res = _relationship(frame, t, load_other)
        results.append(res)
        if RANK[res["status"]] > RANK[status]:
            status = res["status"]
    return status, results


def _relationship(frame: pd.DataFrame, t: dict[str, Any], load_other: Callable[[dict[str, Any]], Any]) -> dict[str, Any]:
    base = {"rule_id": t.get("id"), "type": "relationships", "severity": t["severity"]}
    if t["column"] not in frame.columns:
        return {**base, "status": _sev(t), "code": "test_column_missing", "message": f"column {t['column']} is missing"}
    other = load_other(t)
    if other is None or t["to_column"] not in other.columns:
        return {**base, "status": _sev(t), "code": "test_target_missing", "message": "the table to compare with is not available"}
    known = set(other[t["to_column"]].dropna().astype(str))
    values = frame[t["column"]].dropna().astype(str)
    missing = values[~values.isin(known)]
    if missing.empty:
        return {**base, "status": "pass", "code": "test_passed", "message": "every value has a match", "count": 0}
    return {
        **base,
        "status": _sev(t),
        "code": "test_relationship_broken",
        "message": f"{len(missing)} rows have no match in {t.get('to_model') or t.get('to_data')}",
        "count": int(len(missing)),
        "examples": [str(v) for v in missing.drop_duplicates().head(vr.EXAMPLES)],
    }


def _sev(t: dict[str, Any]) -> str:
    return "warn" if t.get("severity") == "warn" else "fail"
