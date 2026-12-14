"""On-demand (request-time) features: formulas evaluated over the request row.

A transform set is a named, ordered list of ``{name, expr, dtype}`` outputs. Each ``expr`` is a
formula of the data-prep expression language (:mod:`pycaret_server.dataprep.expr`): its own
parser, evaluated with pandas, no ``eval``/``exec``, no attribute access, no function that is
not on its list, a node/length cap and a time budget. Nothing a caller sends or a user saves
is ever run as code.

A deployment applies its transform sets after its feature lookups, so a formula can read the
request fields, the features read from the online store and the outputs of earlier formulas.
A value the caller sent for an output name wins (like looked-up features). A formula that
fails on a row gives ``null`` for that row (reported, never a failed prediction).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import status

from pycaret_server.dataprep import expr as dpx
from pycaret_server.dataprep.errors import DataPrepError, Deadline
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

MAX_INPUTS = 100
MAX_OUTPUTS = 50
MAX_EXPR_CHARS = 500
EVAL_SECONDS = 2.0
DTYPES = ("int", "float", "string", "bool", "timestamp")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,119}$")
FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_ .\-]{0,119}$")


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, code, message, **params)


def check_name(name: str) -> str:
    name = (name or "").strip()
    if not NAME_RE.fullmatch(name):
        raise _bad(
            "transform_name_invalid",
            "a transform set name starts with a letter and uses letters, digits or _ (120 max)",
        )
    return name


def validate(inputs: list[dict[str, Any]] | None, outputs: list[dict[str, Any]] | None) -> tuple[list[dict], list[dict]]:
    """Clean ``inputs`` / ``outputs``; every formula is parsed and may read only inputs or earlier outputs."""
    ins: list[dict[str, Any]] = []
    seen_in: set[str] = set()
    for i in inputs or []:
        name = str((i or {}).get("name") or "").strip()
        if not name or name in seen_in:
            continue
        if not FIELD_RE.fullmatch(name):
            raise _bad("transform_input_invalid", f"{name[:60]!r} is not a usable field name", field=name[:60])
        dtype = str((i or {}).get("dtype") or "float")
        if dtype not in DTYPES:
            raise _bad("transform_dtype_invalid", f"unknown type for {name[:60]}", field=name[:60])
        seen_in.add(name)
        ins.append({"name": name, "dtype": dtype})
    if len(ins) > MAX_INPUTS:
        raise _bad("transform_too_many_inputs", f"at most {MAX_INPUTS} input fields", max=MAX_INPUTS)
    outs: list[dict[str, Any]] = []
    known = set(seen_in)
    for o in outputs or []:
        name = str((o or {}).get("name") or "").strip()
        text = str((o or {}).get("expr") or "").strip()
        if not NAME_RE.fullmatch(name):
            raise _bad(
                "transform_output_name_invalid",
                "an output name starts with a letter and uses letters, digits or _ (120 max)",
            )
        if name in known:
            raise _bad("transform_output_duplicate", f"the name {name[:60]} is used twice", field=name[:60])
        if not text or len(text) > MAX_EXPR_CHARS:
            raise _bad(
                "transform_expression_invalid",
                f"the formula of {name[:60]} must have 1 to {MAX_EXPR_CHARS} characters",
                field=name[:60],
                reason="length",
            )
        try:
            tree = dpx.parse(text)
        except DataPrepError as exc:
            raise _bad(
                "transform_expression_invalid",
                f"the formula of {name[:60]} is not valid: {str(exc)[:160]}",
                field=name[:60],
                reason=str(exc)[:160],
            ) from exc
        unknown = sorted(c for c in dpx.columns_used(tree) if c not in known)
        if unknown:
            raise _bad(
                "transform_unknown_field",
                f"the formula of {name[:60]} reads {unknown[0][:60]}, which is not an input or an earlier output",
                field=name[:60],
                column=unknown[0][:60],
            )
        dtype = str((o or {}).get("dtype") or "float")
        if dtype not in DTYPES:
            raise _bad("transform_dtype_invalid", f"unknown type for {name[:60]}", field=name[:60])
        known.add(name)
        outs.append(
            {
                "name": name,
                "expr": text,
                "dtype": dtype,
                "description": (str((o or {}).get("description") or "").strip()[:300] or None),
            }
        )
    if not outs or len(outs) > MAX_OUTPUTS:
        raise _bad("transform_output_count", f"a transform set holds 1 to {MAX_OUTPUTS} formulas", max=MAX_OUTPUTS)
    return ins, outs


def _frame(rows: list[dict[str, Any]], inputs: list[dict[str, Any]]) -> Any:
    import pandas as pd

    df = pd.DataFrame(rows)
    df.columns = [str(c) for c in df.columns]
    for i in inputs:
        n = i["name"]
        if n not in df.columns:
            df[n] = None
        if i["dtype"] in ("int", "float"):
            df[n] = pd.to_numeric(df[n], errors="coerce")
        elif i["dtype"] == "bool":
            df[n] = df[n].map(lambda v: v if isinstance(v, bool) else (None if v is None else str(v).strip().lower() in ("1", "true", "yes", "y")))
    return df


def _plain(v: Any) -> Any:
    from pycaret_server.featstore.definition import jsonable

    return jsonable(v)


def run(
    rows: list[dict[str, Any]], inputs: list[dict[str, Any]], outputs: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Evaluate ``outputs`` over ``rows`` (not modified).

    Returns ``(values per row, errors)``: ``{output name: value}`` for every row (``None`` where the
    formula failed or the inputs were missing) and ``{output: code}`` for formulas that failed.
    """
    if not rows:
        return [], {}
    df = _frame(rows, inputs)
    out: list[dict[str, Any]] = [{} for _ in rows]
    errors: dict[str, str] = {}
    for o in outputs:
        name = o["name"]
        try:
            for c in dpx.columns_used(dpx.parse(o["expr"])):
                if c not in df.columns:
                    df[c] = None
            res = dpx.evaluate(o["expr"], df, Deadline(EVAL_SECONDS))
        except DataPrepError as exc:
            errors[name] = exc.code
            df[name] = None
            for r in out:
                r[name] = None
            continue
        df[name] = res
        vals = res.tolist()
        for r, v in zip(out, vals, strict=True):
            r[name] = _plain(v)
    return out, errors


def apply_rows(rows: list[dict[str, Any]], transforms: list[Any]) -> dict[str, Any]:
    """Add each transform's outputs to ``rows`` in place (a value the caller sent wins)."""
    applied: list[str] = []
    errors: dict[str, str] = {}
    dict_rows = [r for r in rows if isinstance(r, dict)]
    for t in transforms:
        values, errs = run(dict_rows, t.inputs or [], t.outputs or [])
        for r, v in zip(dict_rows, values, strict=True):
            for k, x in v.items():
                if r.get(k) is None:
                    r[k] = x
        applied.append(t.name)
        errors.update(errs)
    return {"sets": applied, "errors": errors}


def apply_frame(df: Any, transforms: list[Any]) -> tuple[Any, dict[str, Any]]:
    """Same as :func:`apply_rows` for a batch table (returns a new frame)."""
    out = df.copy()
    out.columns = [str(c) for c in out.columns]
    applied: list[str] = []
    errors: dict[str, str] = {}
    for t in transforms:
        rows = out.to_dict("records")
        values, errs = run(rows, t.inputs or [], t.outputs or [])
        for o in t.outputs or []:
            n = o["name"]
            col = [v.get(n) for v in values]
            if n in out.columns:
                out[n] = out[n].where(out[n].notna(), col)
            else:
                out[n] = col
        applied.append(t.name)
        errors.update(errs)
    return out, {"sets": applied, "errors": errors}
