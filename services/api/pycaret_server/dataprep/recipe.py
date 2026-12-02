"""Recipe schema (``version: 1``): structural validation and normalisation.

A recipe is plain JSON written by the web app, the REST API or an agent, so it
is never trusted: every field is checked here, unknown fields are dropped, sizes
are capped. Whether a column exists is checked later, per step, against the real
table (the engine), because the columns change as steps run.
"""

from __future__ import annotations

import re
from typing import Any

from pycaret_server.dataprep.errors import DataPrepError

VERSION = 1
MAX_STEPS = 30
MAX_INPUTS = 6
MAX_LIST = 100
MAX_NAME = 128
MAX_CONDITIONS = 20
MAX_VALUE_LEN = 500
ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")

OPS = (
    "join",
    "union",
    "filter",
    "select",
    "rename",
    "group_by",
    "pivot",
    "unpivot",
    "compute",
    "sort",
    "dedupe",
    "sample",
)
JOIN_HOW = ("inner", "left", "right", "outer")
AGG_FNS = ("count", "sum", "mean", "min", "max", "median", "nunique", "first", "last")
FILTER_OPERATORS = (
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "contains",
    "not_contains",
    "startswith",
    "endswith",
    "in",
    "not_in",
    "is_null",
    "not_null",
)
NO_VALUE_OPERATORS = ("is_null", "not_null")
ASOF_DIRECTIONS = ("backward", "forward", "nearest")


def bad(reason: str, step: str | None = None) -> DataPrepError:
    return DataPrepError(
        "dataprep_recipe_invalid",
        "The recipe is not valid: {reason}.",
        reason=reason,
        step=step or "",
    )


def _str(
    v: Any, what: str, step: str | None, *, maxlen: int = MAX_NAME, empty: bool = False
) -> str:
    if not isinstance(v, str):
        raise bad(f"{what} must be text", step)
    v = v.strip() if what != "value" else v
    if not v and not empty:
        raise bad(f"{what} is empty", step)
    if len(v) > maxlen or any(ord(c) < 32 for c in v):
        raise bad(f"{what} is too long or has control characters", step)
    return v


def _cols(v: Any, what: str, step: str, *, min_len: int = 1) -> list[str]:
    if not isinstance(v, list) or len(v) < min_len or len(v) > MAX_LIST:
        raise bad(
            f"{what} must be a list of 1 to {MAX_LIST} columns"
            if min_len
            else f"{what} must be a list",
            step,
        )
    out = [_str(c, what, step) for c in v]
    if len(set(out)) != len(out):
        raise bad(f"{what} has a column twice", step)
    return out


def _int(v: Any, what: str, step: str, lo: int, hi: int) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
        raise bad(f"{what} must be a whole number", step)
    v = int(v)
    if not lo <= v <= hi:
        raise bad(f"{what} must be between {lo} and {hi}", step)
    return v


def _choice(
    v: Any, what: str, step: str, options: tuple[str, ...], default: str | None = None
) -> str:
    if v is None and default is not None:
        return default
    if v not in options:
        raise bad(f"{what} must be one of {', '.join(options)}", step)
    return v


def _scalar(v: Any, step: str) -> Any:
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        if len(v) > MAX_VALUE_LEN:
            raise bad("a filter value is too long", step)
        return v
    raise bad("a filter value must be text, a number or true/false", step)


# ------------------------------------------------------------------- per op


def _join(p: dict, sid: str) -> dict:
    out: dict[str, Any] = {
        "with": _str(p.get("with"), "with", sid),
        "how": _choice(p.get("how"), "how", sid, JOIN_HOW, "left"),
        "coerce_keys": bool(p.get("coerce_keys", False)),
    }
    keys = p.get("keys", [])
    if not isinstance(keys, list) or len(keys) > 8:
        raise bad("keys must be a list of up to 8 pairs", sid)
    clean = []
    for k in keys:
        if not isinstance(k, dict):
            raise bad("each key needs a left and a right column", sid)
        clean.append(
            {"left": _str(k.get("left"), "key", sid), "right": _str(k.get("right"), "key", sid)}
        )
    out["keys"] = clean
    as_of = p.get("as_of")
    if as_of:
        if not isinstance(as_of, dict):
            raise bad("as_of must be an object", sid)
        tol = as_of.get("tolerance_days")
        if tol is not None and (
            isinstance(tol, bool) or not isinstance(tol, (int, float)) or tol < 0
        ):
            raise bad("tolerance_days must be a positive number", sid)
        out["as_of"] = {
            "left": _str(as_of.get("left"), "as_of column", sid),
            "right": _str(as_of.get("right"), "as_of column", sid),
            "direction": _choice(
                as_of.get("direction"), "direction", sid, ASOF_DIRECTIONS, "backward"
            ),
            "tolerance_days": tol,
        }
        if out["how"] not in ("left", "inner"):
            raise bad("an as-of join must be inner or left", sid)
    elif not clean:
        raise bad("a join needs at least one key pair", sid)
    suffix = p.get("suffix", "_right")
    out["suffix"] = _str(suffix, "suffix", sid, maxlen=16)
    return out


def _union(p: dict, sid: str) -> dict:
    origin = p.get("origin_column")
    return {
        "with": _str(p.get("with"), "with", sid),
        "origin_column": _str(origin, "origin_column", sid) if origin else None,
    }


def _filter(p: dict, sid: str) -> dict:
    conds = p.get("conditions")
    if not isinstance(conds, list) or not 1 <= len(conds) <= MAX_CONDITIONS:
        raise bad(f"a filter needs 1 to {MAX_CONDITIONS} conditions", sid)
    clean = []
    for c in conds:
        if not isinstance(c, dict):
            raise bad("each condition is an object", sid)
        op = _choice(c.get("operator"), "operator", sid, FILTER_OPERATORS)
        item: dict[str, Any] = {"column": _str(c.get("column"), "column", sid), "operator": op}
        if op not in NO_VALUE_OPERATORS:
            if op in ("in", "not_in"):
                vals = c.get("value")
                if not isinstance(vals, list) or not 1 <= len(vals) <= MAX_LIST:
                    raise bad("'in' needs a list of values", sid)
                item["value"] = [_scalar(v, sid) for v in vals]
            else:
                if "value" not in c or c["value"] is None:
                    raise bad("a condition needs a value", sid)
                item["value"] = _scalar(c["value"], sid)
        clean.append(item)
    return {"mode": _choice(p.get("mode"), "mode", sid, ("all", "any"), "all"), "conditions": clean}


def _select(p: dict, sid: str) -> dict:
    return {
        "mode": _choice(p.get("mode"), "mode", sid, ("keep", "drop"), "keep"),
        "columns": _cols(p.get("columns"), "columns", sid),
    }


def _rename(p: dict, sid: str) -> dict:
    items = p.get("renames")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_LIST:
        raise bad("renames must be a list of pairs", sid)
    clean = []
    for it in items:
        if not isinstance(it, dict):
            raise bad("each rename needs from and to", sid)
        clean.append(
            {"from": _str(it.get("from"), "column", sid), "to": _str(it.get("to"), "new name", sid)}
        )
    if len({c["from"] for c in clean}) != len(clean):
        raise bad("a column is renamed twice", sid)
    return {"renames": clean}


def _group_by(p: dict, sid: str) -> dict:
    keys = p.get("keys", [])
    keys = _cols(keys, "keys", sid, min_len=0) if keys else []
    aggs = p.get("aggregations")
    if not isinstance(aggs, list) or not 1 <= len(aggs) <= MAX_LIST:
        raise bad("a group by needs at least one calculation", sid)
    clean = []
    for a in aggs:
        if not isinstance(a, dict):
            raise bad("each calculation is an object", sid)
        fn = _choice(a.get("fn"), "fn", sid, AGG_FNS)
        col = a.get("column", "*")
        col = "*" if col in (None, "", "*") else _str(col, "column", sid)
        if col == "*" and fn != "count":
            raise bad("only 'count' can count rows without a column", sid)
        name = a.get("as")
        item = {"fn": fn, "column": col, "as": _str(name, "as", sid) if name else None}
        clean.append(item)
    return {"keys": keys, "aggregations": clean}


def _pivot(p: dict, sid: str) -> dict:
    return {
        "index": _cols(p.get("index"), "index", sid),
        "columns": _str(p.get("columns"), "columns", sid),
        "values": _str(p.get("values"), "values", sid),
        "agg": _choice(p.get("agg"), "agg", sid, AGG_FNS, "sum"),
    }


def _unpivot(p: dict, sid: str) -> dict:
    return {
        "id_columns": _cols(p.get("id_columns", []), "id_columns", sid, min_len=0)
        if p.get("id_columns")
        else [],
        "value_columns": _cols(p.get("value_columns"), "value_columns", sid),
        "name_column": _str(p.get("name_column") or "variable", "name_column", sid),
        "value_column": _str(p.get("value_column") or "value", "value_column", sid),
    }


def _compute(p: dict, sid: str) -> dict:
    expr = p.get("expression")
    if not isinstance(expr, str) or not expr.strip():
        raise bad("a formula is empty", sid)
    if len(expr) > 1000:
        raise DataPrepError(
            "dataprep_expr_too_complex",
            "The formula is too long or too complex (limit {cap}).",
            cap=1000,
        )
    return {
        "name": _str(p.get("name"), "name", sid),
        "expression": expr.strip(),
        "overwrite": bool(p.get("overwrite", False)),
    }


def _sort(p: dict, sid: str) -> dict:
    items = p.get("by")
    if not isinstance(items, list) or not 1 <= len(items) <= 10:
        raise bad("sort needs 1 to 10 columns", sid)
    clean = []
    for it in items:
        if not isinstance(it, dict):
            raise bad("each sort item is an object", sid)
        clean.append(
            {
                "column": _str(it.get("column"), "column", sid),
                "ascending": bool(it.get("ascending", True)),
            }
        )
    return {"by": clean}


def _dedupe(p: dict, sid: str) -> dict:
    cols = p.get("columns") or []
    return {
        "columns": _cols(cols, "columns", sid, min_len=0) if cols else [],
        "keep": _choice(p.get("keep"), "keep", sid, ("first", "last", "none"), "first"),
    }


def _sample(p: dict, sid: str) -> dict:
    n, frac = p.get("n"), p.get("fraction")
    if (n is None) == (frac is None):
        raise bad("sample needs either n or fraction", sid)
    out: dict[str, Any] = {"seed": _int(p.get("seed", 0), "seed", sid, 0, 2**31 - 1)}
    if n is not None:
        out["n"] = _int(n, "n", sid, 1, 100_000_000)
    else:
        if isinstance(frac, bool) or not isinstance(frac, (int, float)) or not 0 < frac <= 1:
            raise bad("fraction must be above 0 and at most 1", sid)
        out["fraction"] = float(frac)
    return out


_VALIDATORS = {
    "join": _join,
    "union": _union,
    "filter": _filter,
    "select": _select,
    "rename": _rename,
    "group_by": _group_by,
    "pivot": _pivot,
    "unpivot": _unpivot,
    "compute": _compute,
    "sort": _sort,
    "dedupe": _dedupe,
    "sample": _sample,
}


def validate_recipe(raw: Any) -> dict:
    """Return the normalised recipe; raise :class:`DataPrepError` when it is not valid.

    Defaults are filled in: a step's ``source`` is the previous step (the first
    input for the first step), ``output`` is the last step.
    """
    if not isinstance(raw, dict):
        raise bad("the recipe must be an object")
    version = raw.get("version", VERSION)
    if version != VERSION:
        raise DataPrepError(
            "dataprep_version_unsupported",
            "This recipe version ({version}) is not supported.",
            version=str(version)[:20],
        )
    inputs = raw.get("inputs")
    if not isinstance(inputs, list) or not inputs:
        raise bad("the recipe needs at least one input dataset")
    if len(inputs) > MAX_INPUTS:
        raise DataPrepError(
            "dataprep_too_many_inputs",
            "A recipe can use at most {cap} datasets.",
            cap=MAX_INPUTS,
        )
    names: set[str] = set()
    clean_inputs = []
    for i in inputs:
        if not isinstance(i, dict):
            raise bad("each input is an object")
        alias = i.get("alias")
        if not isinstance(alias, str) or not ALIAS.fullmatch(alias):
            raise bad(
                "an input name must start with a letter and use letters, digits or _ (32 max)"
            )
        ds_id = i.get("data_source_id")
        if not isinstance(ds_id, str) or not ds_id or len(ds_id) > 64:
            raise bad("each input needs a data_source_id")
        if alias in names:
            raise bad(f"the name {alias} is used twice")
        names.add(alias)
        clean_inputs.append({"alias": alias, "data_source_id": ds_id})

    steps = raw.get("steps")
    if not isinstance(steps, list) or not steps:
        raise bad("the recipe needs at least one step")
    if len(steps) > MAX_STEPS:
        raise DataPrepError(
            "dataprep_too_many_steps",
            "A recipe can have at most {cap} steps.",
            cap=MAX_STEPS,
        )
    clean_steps = []
    prev = clean_inputs[0]["alias"]
    for n, s in enumerate(steps, 1):
        if not isinstance(s, dict):
            raise bad("each step is an object")
        sid = s.get("id") or f"s{n}"
        if not isinstance(sid, str) or not ALIAS.fullmatch(sid):
            raise bad("a step id must start with a letter and use letters, digits or _")
        if sid in names:
            raise bad(f"the name {sid} is used twice")
        op = s.get("op")
        if op not in _VALIDATORS:
            raise DataPrepError(
                "dataprep_unknown_op",
                "Unknown operation: {op}.",
                op=str(op)[:40],
                step=sid,
            )
        src = s.get("source") or prev
        if not isinstance(src, str) or src not in names:
            raise DataPrepError(
                "dataprep_unknown_input",
                "A step reads from {alias}, which is not an input or an earlier step.",
                alias=str(src)[:40],
                step=sid,
            )
        body = _VALIDATORS[op](s, sid)
        if "with" in body and body["with"] not in names:
            raise DataPrepError(
                "dataprep_unknown_input",
                "A step reads from {alias}, which is not an input or an earlier step.",
                alias=str(body["with"])[:40],
                step=sid,
            )
        names.add(sid)
        clean_steps.append({"id": sid, "op": op, "source": src, **body})
        prev = sid
    output = raw.get("output") or prev
    if output not in {s["id"] for s in clean_steps}:
        raise bad("the output must be one of the steps")
    target = raw.get("target")
    return {
        "version": VERSION,
        "target": _str(target, "target", None) if target else None,
        "inputs": clean_inputs,
        "steps": clean_steps,
        "output": output,
    }


def used_steps(recipe: dict) -> list[dict]:
    """Steps that feed the output, in order (a step nothing reads is not run)."""
    by_id = {s["id"]: s for s in recipe["steps"]}
    need: set[str] = set()
    stack = [recipe["output"]]
    while stack:
        sid = stack.pop()
        if sid in need or sid not in by_id:
            continue
        need.add(sid)
        s = by_id[sid]
        stack.append(s["source"])
        if s.get("with"):
            stack.append(s["with"])
    return [s for s in recipe["steps"] if s["id"] in need]
