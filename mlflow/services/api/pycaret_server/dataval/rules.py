"""Validation rules: pure functions over a DataFrame (no database, no I/O).

A rule is a dict ``{"type": ..., "severity": "fail"|"warn", ...params}``. Evaluating one
returns a result dict with ``status`` (pass | warn | fail), a stable ``code`` plus
``params`` (so the web can word it in any language), an English ``message`` and the
numbers behind it. A rule whose severity is ``warn`` never reports ``fail``.
"""

from __future__ import annotations

import math
import re
import warnings
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Callable

import numpy as np
import pandas as pd

RULE_TYPES = (
    "column_exists",
    "column_type",
    "not_null",
    "unique",
    "range",
    "allowed_set",
    "regex",
    "row_count",
    "freshness",
    "distribution",
    "cross_column",
    "required_if",
    "expression",
    "aggregate",
)
SEVERITIES = ("warn", "fail")
COLUMN_TYPES = ("numeric", "integer", "string", "boolean", "datetime")
OPS = ("<", "<=", ">", ">=", "==", "!=")
MAX_RULES = 100
MAX_SET_VALUES = 500
MAX_PATTERN = 200
MAX_EXPR_CHARS = 500
MAX_REGEX_ROWS = 50_000
MAX_DIST_ROWS = 100_000
#: Rows a row-level rule (expression, quarantine) looks at in one evaluation.
MAX_EXPR_ROWS = 500_000
MAX_EXPR_SECONDS = 10.0
EXAMPLES = 5
AGGREGATE_STATS = (
    "mean",
    "median",
    "std",
    "min",
    "max",
    "sum",
    "nunique",
    "unique_pct",
    "null_pct",
    "column_count",
)

#: Parameters each rule type accepts (besides ``type``, ``severity``, ``id``, ``note``).
PARAMS: dict[str, tuple[str, ...]] = {
    "column_exists": ("column",),
    "column_type": ("column", "dtype", "max_violation_pct"),
    "not_null": ("column", "max_null_pct"),
    "unique": ("columns", "max_violation_pct"),
    "range": ("column", "min", "max", "max_violation_pct"),
    "allowed_set": ("column", "values", "max_violation_pct"),
    "regex": ("column", "pattern", "negate", "max_violation_pct"),
    "row_count": ("min", "max"),
    "freshness": ("max_age_hours", "column"),
    "distribution": ("column", "method", "warn_at", "fail_at"),
    "cross_column": ("left", "op", "right", "max_violation_pct"),
    "required_if": ("column", "when_column", "when_equals", "max_violation_pct"),
    "expression": ("expr", "when", "max_violation_pct"),
    "aggregate": ("stat", "column", "min", "max"),
}


class RuleInvalid(ValueError):
    """A rule definition the API refuses; ``args[0]`` is a short English reason."""


@dataclass
class Context:
    """What a rule may need besides the table itself."""

    now: datetime
    #: When the data was produced (version created / last refreshed), for ``freshness``.
    produced_at: datetime | None = None
    #: Loads the reference table lazily (``None`` when there is none).
    reference: Callable[[], pd.DataFrame | None] | None = None


# --------------------------------------------------------------------- validation


def _num(value: Any, name: str, *, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise RuleInvalid(f"{name} must be a number")
    if lo is not None and value < lo:
        raise RuleInvalid(f"{name} must be at least {lo:g}")
    if hi is not None and value > hi:
        raise RuleInvalid(f"{name} must be at most {hi:g}")
    return float(value)


def _col(value: Any, name: str = "column") -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise RuleInvalid(f"{name} must be a column name")
    return value


def unsafe_pattern(pattern: str) -> str | None:
    """Why a regex is refused (``None`` when it is fine): too long, invalid or backtracking-prone."""
    if len(pattern) > MAX_PATTERN:
        return f"pattern longer than {MAX_PATTERN} characters"
    try:
        re.compile(pattern)
    except re.error:
        return "pattern is not a valid regular expression"
    # A quantified group that itself holds a quantifier or an alternation can backtrack
    # exponentially on a long value: refused instead of run.
    if re.search(r"\((?:[^()\\]|\\.)*(?:[+*]|\{\d*,\d*\}|\|)(?:[^()\\]|\\.)*\)\s*(?:[+*]|\{)", pattern):
        return "pattern nests repetitions, which can hang the server"
    return None


def _expr_text(value: Any, name: str) -> str:
    """A formula of the data-prep expression language (parsed, never executed as code)."""
    from pycaret_server.dataprep import expr as dpx
    from pycaret_server.dataprep.errors import DataPrepError

    if not isinstance(value, str) or not value.strip():
        raise RuleInvalid(f"{name} must be a formula")
    text = value.strip()
    if len(text) > MAX_EXPR_CHARS:
        raise RuleInvalid(f"{name} is longer than {MAX_EXPR_CHARS} characters")
    try:
        dpx.parse(text)
    except DataPrepError as exc:
        raise RuleInvalid(f"{name}: {str(exc)[:160]}") from exc
    return text


def normalize_rule(raw: Any, index: int = 0) -> dict[str, Any]:
    """Validate one rule and return it in canonical form (raises :class:`RuleInvalid`)."""
    if not isinstance(raw, dict):
        raise RuleInvalid("a rule must be an object")
    rtype = raw.get("type")
    if rtype not in RULE_TYPES:
        raise RuleInvalid(f"unknown rule type {str(rtype)[:40]!r}")
    unknown = set(raw) - set(PARAMS[rtype]) - {"type", "severity", "id", "note"}
    if unknown:
        raise RuleInvalid(f"{rtype} does not take {sorted(unknown)[0]!r}")
    severity = raw.get("severity", "fail")
    if severity not in SEVERITIES:
        raise RuleInvalid("severity must be warn or fail")
    out: dict[str, Any] = {"type": rtype, "severity": severity}
    note = raw.get("note")
    if note is not None:
        if not isinstance(note, str) or len(note) > 200:
            raise RuleInvalid("note must be text of at most 200 characters")
        out["note"] = note

    def pct(name: str, default: float) -> None:
        out[name] = _num(raw.get(name, default), name, lo=0, hi=100)

    if rtype == "column_exists":
        out["column"] = _col(raw.get("column"))
    elif rtype == "column_type":
        out["column"] = _col(raw.get("column"))
        if raw.get("dtype") not in COLUMN_TYPES:
            raise RuleInvalid(f"dtype must be one of {', '.join(COLUMN_TYPES)}")
        out["dtype"] = raw["dtype"]
        pct("max_violation_pct", 0)
    elif rtype == "not_null":
        out["column"] = _col(raw.get("column"))
        pct("max_null_pct", 0)
    elif rtype == "unique":
        cols = raw.get("columns")
        if isinstance(cols, str):
            cols = [cols]
        if not isinstance(cols, list) or not 1 <= len(cols) <= 5:
            raise RuleInvalid("columns must list 1 to 5 column names")
        out["columns"] = [_col(c, "columns") for c in cols]
        pct("max_violation_pct", 0)
    elif rtype == "range":
        out["column"] = _col(raw.get("column"))
        if raw.get("min") is None and raw.get("max") is None:
            raise RuleInvalid("range needs min, max or both")
        for k in ("min", "max"):
            if raw.get(k) is not None:
                out[k] = _num(raw[k], k)
        if "min" in out and "max" in out and out["min"] > out["max"]:
            raise RuleInvalid("min must not be above max")
        pct("max_violation_pct", 0)
    elif rtype == "allowed_set":
        out["column"] = _col(raw.get("column"))
        vals = raw.get("values")
        if not isinstance(vals, list) or not 1 <= len(vals) <= MAX_SET_VALUES:
            raise RuleInvalid(f"values must list 1 to {MAX_SET_VALUES} values")
        if any(isinstance(v, dict | list) or v is None for v in vals):
            raise RuleInvalid("values must be plain numbers, text or booleans")
        out["values"] = [v if isinstance(v, int | float | bool) else str(v)[:200] for v in vals]
        pct("max_violation_pct", 0)
    elif rtype == "regex":
        out["column"] = _col(raw.get("column"))
        pat = raw.get("pattern")
        if not isinstance(pat, str) or not pat:
            raise RuleInvalid("pattern must be text")
        why = unsafe_pattern(pat)
        if why:
            raise RuleInvalid(why)
        out["pattern"] = pat
        if raw.get("negate"):
            out["negate"] = True
        pct("max_violation_pct", 0)
    elif rtype == "row_count":
        if raw.get("min") is None and raw.get("max") is None:
            raise RuleInvalid("row_count needs min, max or both")
        for k in ("min", "max"):
            if raw.get(k) is not None:
                out[k] = int(_num(raw[k], k, lo=0))
        if "min" in out and "max" in out and out["min"] > out["max"]:
            raise RuleInvalid("min must not be above max")
    elif rtype == "freshness":
        out["max_age_hours"] = _num(raw.get("max_age_hours"), "max_age_hours", lo=0.01, hi=87_600)
        if raw.get("column") is not None:
            out["column"] = _col(raw["column"])
    elif rtype == "distribution":
        out["column"] = _col(raw.get("column"))
        method = raw.get("method", "psi")
        if method not in ("psi", "ks"):
            raise RuleInvalid("method must be psi or ks")
        out["method"] = method
        warn = 0.1
        fail = 0.25 if method == "psi" else 0.2
        out["warn_at"] = _num(raw.get("warn_at", warn), "warn_at", lo=0, hi=100)
        out["fail_at"] = _num(raw.get("fail_at", fail), "fail_at", lo=0, hi=100)
        if out["warn_at"] > out["fail_at"]:
            raise RuleInvalid("warn_at must not be above fail_at")
    elif rtype == "cross_column":
        out["left"] = _col(raw.get("left"), "left")
        out["right"] = _col(raw.get("right"), "right")
        if raw.get("op") not in OPS:
            raise RuleInvalid(f"op must be one of {' '.join(OPS)}")
        out["op"] = raw["op"]
        pct("max_violation_pct", 0)
    elif rtype == "required_if":
        out["column"] = _col(raw.get("column"))
        out["when_column"] = _col(raw.get("when_column"), "when_column")
        we = raw.get("when_equals")
        if isinstance(we, dict | list) or we is None:
            raise RuleInvalid("when_equals must be a number, text or boolean")
        out["when_equals"] = we if isinstance(we, int | float | bool) else str(we)[:200]
        pct("max_violation_pct", 0)
    elif rtype == "expression":
        out["expr"] = _expr_text(raw.get("expr"), "expr")
        if raw.get("when") not in (None, ""):
            out["when"] = _expr_text(raw["when"], "when")
        pct("max_violation_pct", 0)
    elif rtype == "aggregate":
        stat = raw.get("stat")
        if stat not in AGGREGATE_STATS:
            raise RuleInvalid(f"stat must be one of {', '.join(AGGREGATE_STATS)}")
        out["stat"] = stat
        if stat != "column_count":
            out["column"] = _col(raw.get("column"))
        if raw.get("min") is None and raw.get("max") is None:
            raise RuleInvalid("aggregate needs min, max or both")
        for k in ("min", "max"):
            if raw.get(k) is not None:
                out[k] = _num(raw[k], k)
        if "min" in out and "max" in out and out["min"] > out["max"]:
            raise RuleInvalid("min must not be above max")
    rid = raw.get("id")
    if rid is not None:
        if not isinstance(rid, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", rid):
            raise RuleInvalid("id must be 1 to 64 letters, digits or _ . : -")
        out["id"] = rid
    return out


def normalize_rules(raw: Any) -> list[dict[str, Any]]:
    """Validate a list of rules and give each a unique id (raises ``RuleInvalid(index, reason)``)."""
    if not isinstance(raw, list) or len(raw) > MAX_RULES:
        raise RuleInvalid(f"rules must be a list of at most {MAX_RULES}")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, r in enumerate(raw):
        try:
            n = normalize_rule(r, i)
        except RuleInvalid as exc:
            raise RuleInvalid(f"rule {i + 1}: {exc}") from exc
        base = n.get("id") or f"{n['type']}:{n.get('column') or n.get('left') or ','.join(n.get('columns', [])) or i + 1}"
        rid, k = base, 2
        while rid in seen:
            rid, k = f"{base}#{k}", k + 1
        seen.add(rid)
        n["id"] = rid
        out.append(n)
    return out


# --------------------------------------------------------------------- evaluation


def _norm(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _numeric(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def _datetime(s: pd.Series) -> pd.Series:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return pd.to_datetime(s, errors="coerce", utc=True)


def _type_mask(s: pd.Series, dtype: str) -> pd.Series:
    """True where a non-null value fits ``dtype`` (index aligned with ``s.dropna()``)."""
    v = s.dropna()
    if dtype == "numeric":
        return _numeric(v).notna()
    if dtype == "integer":
        n = _numeric(v)
        return n.notna() & (n == np.floor(n.fillna(0)))
    if dtype == "boolean":
        if pd.api.types.is_bool_dtype(v):
            return pd.Series(True, index=v.index)
        return v.map(_norm).str.lower().isin(("true", "false", "0", "1", "yes", "no"))
    if dtype == "datetime":
        if pd.api.types.is_datetime64_any_dtype(v):
            return pd.Series(True, index=v.index)
        return _datetime(v).notna()
    # string: text that is not just a number
    if pd.api.types.is_numeric_dtype(v) or pd.api.types.is_bool_dtype(v):
        return pd.Series(False, index=v.index)
    return v.map(lambda x: isinstance(x, str))


def _result(rule: dict, status: str, code: str, message: str, **extra: Any) -> dict[str, Any]:
    if status == "fail" and rule.get("severity") == "warn":
        status = "warn"
    return {
        "rule_id": rule.get("id"),
        "type": rule["type"],
        "severity": rule.get("severity", "fail"),
        "status": status,
        "code": code,
        "message": message,
        **extra,
    }


def _examples(values: pd.Series) -> list[Any]:
    out = []
    for v in values.head(EXAMPLES).tolist():
        out.append(v if isinstance(v, int | float | bool | str) and not (isinstance(v, float) and not math.isfinite(v)) else str(v))
    return [x if not isinstance(x, str) else x[:80] for x in out]


def _tolerance(
    rule: dict, bad: int, total: int, code: str, label: str, examples: list[Any] | None = None, **p: Any
) -> dict[str, Any]:
    pct = 0.0 if total == 0 else 100.0 * bad / total
    cap = float(rule.get("max_violation_pct", 0))
    params = {"violations": bad, "checked": total, "pct": round(pct, 3), "max_pct": cap, **p}
    if pct > cap:
        return _result(
            rule, "fail", code, f"{label}: {bad} of {total} values ({pct:.2f}%) break the rule, "
            f"{cap:g}% allowed", params=params, examples=examples or [],
        )
    return _result(rule, "pass", "ok", f"{label}: within the allowed {cap:g}%", params=params)


def _missing(rule: dict, col: str) -> dict[str, Any]:
    return _result(rule, "fail", "column_missing", f"column {col!r} is not in the data", params={"column": col})


def ks_statistic(a: np.ndarray, b: np.ndarray) -> float:
    """Two-sample Kolmogorov-Smirnov distance (largest gap between the two CDFs)."""
    a, b = np.sort(a), np.sort(b)
    allv = np.concatenate([a, b])
    cdf_a = np.searchsorted(a, allv, side="right") / a.size
    cdf_b = np.searchsorted(b, allv, side="right") / b.size
    return float(np.max(np.abs(cdf_a - cdf_b)))


def ks_pvalue(d: float, n: int, m: int) -> float:
    """Asymptotic p-value of the two-sample KS statistic."""
    if n == 0 or m == 0:
        return 1.0
    en = math.sqrt(n * m / (n + m))
    lam = (en + 0.12 + 0.11 / en) * d
    if lam < 0.2:
        return 1.0
    total = sum((-1) ** (k - 1) * math.exp(-2 * k * k * lam * lam) for k in range(1, 101))
    return float(min(1.0, max(0.0, 2 * total)))


def _distribution(df: pd.DataFrame, rule: dict, ctx: Context) -> dict[str, Any]:
    col = rule["column"]
    if col not in df.columns:
        return _missing(rule, col)
    ref = ctx.reference() if ctx.reference else None
    if ref is None:
        return _result(rule, "pass", "no_reference", "no earlier version to compare with yet",
                       params={"column": col})
    if col not in ref.columns:
        return _result(rule, "fail", "column_missing", f"column {col!r} is not in the reference data",
                       params={"column": col})
    from pycaret_server.drift_monitor import _psi, _psi_categorical

    cur, base = df[col].dropna(), ref[col].dropna()
    if len(cur) > MAX_DIST_ROWS:
        cur = cur.sample(MAX_DIST_ROWS, random_state=0)
    if len(base) > MAX_DIST_ROWS:
        base = base.sample(MAX_DIST_ROWS, random_state=0)
    if len(cur) < 2 or len(base) < 2:
        return _result(rule, "pass", "no_reference", "too few values to compare", params={"column": col})
    cn, bn = _numeric(cur), _numeric(base)
    numeric = cn.notna().mean() > 0.9 and bn.notna().mean() > 0.9
    method = rule["method"]
    if numeric:
        c, b = cn.dropna().to_numpy(float), bn.dropna().to_numpy(float)
        if method == "ks":
            value = ks_statistic(c, b)
            extra = {"p_value": round(ks_pvalue(value, c.size, b.size), 6)}
        else:
            value, extra = _psi(b.tolist(), c.tolist()), {}
    else:
        if method == "ks":
            return _result(rule, "fail", "ks_needs_numbers",
                           f"KS needs a numeric column; {col!r} is text, use psi", params={"column": col})
        value, extra = _psi_categorical(base.map(_norm).tolist(), cur.map(_norm).tolist()), {}
    value = round(float(value), 5)
    status = "fail" if value >= rule["fail_at"] else "warn" if value >= rule["warn_at"] else "pass"
    params = {"column": col, "method": method, "value": value, "warn_at": rule["warn_at"],
              "fail_at": rule["fail_at"], **extra}
    if status == "pass":
        return _result(rule, "pass", "ok", f"{method.upper()} {value:g} on {col!r}: no shift", params=params)
    return _result(rule, status, "drift", f"{method.upper()} {value:g} on {col!r} passed "
                   f"{rule['warn_at' if status == 'warn' else 'fail_at']:g}", params=params)


def _eval_formula(df: pd.DataFrame, text: str) -> pd.Series:
    """``text`` over ``df`` as a True/False Series (nulls count as False)."""
    from pycaret_server.dataprep import expr as dpx
    from pycaret_server.dataprep.errors import Deadline

    out = dpx.evaluate(text, df, Deadline(MAX_EXPR_SECONDS))
    if pd.api.types.is_bool_dtype(out.dtype) and not pd.api.types.is_extension_array_dtype(out.dtype):
        return out.astype(bool)
    obj = out.astype(object)
    values = {v for v in obj.dropna().unique().tolist()}
    if not values <= {True, False}:
        raise ValueError("not_boolean")
    return obj.where(obj.notna(), False).astype(bool)


def _expr_rows(df: pd.DataFrame) -> pd.DataFrame:
    return df if len(df) <= MAX_EXPR_ROWS else df.head(MAX_EXPR_ROWS)


def _formula_columns(*texts: str) -> set[str]:
    from pycaret_server.dataprep import expr as dpx

    cols: set[str] = set()
    for t in texts:
        cols |= dpx.columns_used(dpx.parse(t))
    return cols


def _expression_mask(df: pd.DataFrame, rule: dict[str, Any]) -> tuple[pd.Series, pd.Series]:
    """``(violations, checked)`` row masks of an ``expression`` rule over ``df`` (index of ``df``)."""
    frame = _expr_rows(df)
    ok = _eval_formula(frame, rule["expr"])
    checked = _eval_formula(frame, rule["when"]) if rule.get("when") else pd.Series(True, index=frame.index)
    return (~ok) & checked, checked


def _expression(df: pd.DataFrame, rule: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.dataprep.errors import DataPrepError

    texts = [rule["expr"], *([rule["when"]] if rule.get("when") else [])]
    missing = sorted(c for c in _formula_columns(*texts) if c not in df.columns)
    if missing:
        return _missing(rule, missing[0])
    try:
        bad, checked = _expression_mask(df, rule)
    except DataPrepError as exc:
        return _result(rule, "fail", "expression_error", f"the formula could not run: {str(exc)[:160]}",
                       params={"expr": rule["expr"][:200]})
    except ValueError:
        return _result(rule, "fail", "expression_not_boolean",
                       "the formula must give true or false for each row", params={"expr": rule["expr"][:200]})
    frame = _expr_rows(df)
    first = _formula_columns(rule["expr"])
    ex = _examples(frame.loc[bad, sorted(first)[0]]) if first and bool(bad.any()) else []
    return _tolerance(rule, int(bad.sum()), int(checked.sum()), "expression_failed",
                      f"rows where {rule['expr'][:80]}", ex, expr=rule["expr"][:200])


def _stat_of(df: pd.DataFrame, stat: str, col: str | None) -> float | None:
    if stat == "column_count":
        return float(len(df.columns))
    s = df[col]
    if stat == "nunique":
        return float(s.nunique())
    if stat == "unique_pct":
        nn = s.dropna()
        return None if not len(nn) else 100.0 * nn.nunique() / len(nn)
    if stat == "null_pct":
        return 0.0 if not len(s) else 100.0 * float(s.isna().sum()) / len(s)
    num = _numeric(s).dropna()
    if not len(num):
        return None
    return float(getattr(num, stat)())


def _aggregate(df: pd.DataFrame, rule: dict[str, Any]) -> dict[str, Any]:
    stat, col = rule["stat"], rule.get("column")
    if col is not None and col not in df.columns:
        return _missing(rule, col)
    value = _stat_of(df, stat, col)
    lo, hi = rule.get("min"), rule.get("max")
    params = {"column": col, "stat": stat, "value": None if value is None else round(value, 6), "min": lo, "max": hi}
    if value is None or (lo is not None and value < lo) or (hi is not None and value > hi):
        shown = "no numbers" if value is None else f"{value:.6g}"
        return _result(rule, "fail", "aggregate_out_of_range",
                       f"{stat} of {col or 'the table'} is {shown}, expected {lo if lo is not None else 'any'} "
                       f"to {hi if hi is not None else 'any'}", params=params)
    return _result(rule, "pass", "ok", f"{stat} of {col or 'the table'} is {value:.6g}", params=params)


# ------------------------------------------------------------------ row masks

#: Rule types that can say which rows break them (the others judge the table as a whole).
ROW_LEVEL = (
    "not_null",
    "column_type",
    "range",
    "allowed_set",
    "regex",
    "cross_column",
    "required_if",
    "unique",
    "expression",
)


def violation_mask(df: pd.DataFrame, rule: dict[str, Any]) -> pd.Series | None:
    """True for each row of ``df`` that breaks ``rule``; ``None`` when the rule is not row-level
    or cannot run (missing column, bad formula). The index is the index of ``df``."""
    t = rule["type"]
    if t not in ROW_LEVEL:
        return None
    try:
        return _violation_mask(df, rule)
    except Exception:  # noqa: BLE001 - a rule that cannot run quarantines nothing
        return None


def _violation_mask(df: pd.DataFrame, rule: dict[str, Any]) -> pd.Series | None:  # noqa: C901
    t = rule["type"]
    false = pd.Series(False, index=df.index)
    if t == "unique":
        if any(c not in df.columns for c in rule["columns"]):
            return None
        return df.duplicated(subset=rule["columns"], keep="first")
    if t == "expression":
        if any(c not in df.columns for c in _formula_columns(rule["expr"], *([rule["when"]] if rule.get("when") else []))):
            return None
        bad, _ = _expression_mask(df, rule)
        return bad.reindex(df.index, fill_value=False)
    if t == "cross_column":
        l, r = rule["left"], rule["right"]
        if l not in df.columns or r not in df.columns:
            return None
        both = df[[l, r]].dropna()
        a, b = _numeric(both[l]), _numeric(both[r])
        if not (a.notna().all() and b.notna().all()):
            a, b = _datetime(both[l]), _datetime(both[r])
            if a.isna().any() or b.isna().any():
                a, b = both[l].map(_norm), both[r].map(_norm)
        ok = {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "==": a == b, "!=": a != b}[rule["op"]]
        return (~ok).reindex(df.index, fill_value=False)
    if t == "required_if":
        c, w = rule["column"], rule["when_column"]
        if c not in df.columns or w not in df.columns:
            return None
        hit = df[w].notna() & (df[w].map(_norm) == _norm(rule["when_equals"]))
        return hit & df[c].isna()
    c = rule["column"]
    if c not in df.columns:
        return None
    s = df[c]
    if t == "not_null":
        return s.isna()
    v = s.dropna()
    if t == "column_type":
        return (~_type_mask(s, rule["dtype"])).reindex(df.index, fill_value=False)
    if t == "range":
        num = _numeric(v)
        bad = num.isna()
        if rule.get("min") is not None:
            bad |= num < rule["min"]
        if rule.get("max") is not None:
            bad |= num > rule["max"]
        return bad.reindex(df.index, fill_value=False)
    if t == "allowed_set":
        allowed = {_norm(x) for x in rule["values"]}
        return (~v.map(_norm).isin(allowed)).reindex(df.index, fill_value=False)
    if t == "regex":
        if unsafe_pattern(rule["pattern"]):
            return false
        text = v.map(lambda x: _norm(x)[:500])
        ok = text.str.fullmatch(rule["pattern"])
        if rule.get("negate"):
            ok = ~ok
        return (~ok).reindex(df.index, fill_value=False)
    return None


def quarantine_plan(
    df: pd.DataFrame, rules_: list[dict[str, Any]], *, limit: int = 1000
) -> tuple[list[dict[str, Any]], int, pd.Series]:
    """Rows that break a ``fail``-severity row-level rule.

    Returns ``(items, total, mask)``: ``items`` holds up to ``limit`` of
    ``{"position", "reasons": [{"rule_id", "type", "code"}]}`` (position = row number in ``df``),
    ``total`` how many rows are bad, ``mask`` the bad rows of ``df`` (its index).
    """
    frame = df if len(df) <= MAX_EXPR_ROWS else df.head(MAX_EXPR_ROWS)
    bad_any = pd.Series(False, index=frame.index)
    per_rule: list[tuple[dict[str, Any], pd.Series]] = []
    for r in rules_:
        if r.get("severity", "fail") != "fail":
            continue
        m = violation_mask(frame, r)
        if m is None or not bool(m.any()):
            continue
        m = m.reindex(frame.index, fill_value=False).astype(bool)
        per_rule.append((r, m))
        bad_any |= m
    positions = np.flatnonzero(bad_any.to_numpy())
    items: list[dict[str, Any]] = []
    for pos in positions[:limit]:
        reasons = [
            {"rule_id": r.get("id"), "type": r["type"], "code": _REASON_CODE.get(r["type"], "rule_failed")}
            for r, m in per_rule
            if bool(m.iloc[int(pos)])
        ]
        items.append({"position": int(pos), "reasons": reasons})
    return items, int(len(positions)), bad_any


_REASON_CODE = {
    "not_null": "null_pct",
    "column_type": "type_mismatch",
    "range": "out_of_range",
    "allowed_set": "not_allowed",
    "regex": "regex_mismatch",
    "cross_column": "compare_violation",
    "required_if": "required_missing",
    "unique": "duplicates",
    "expression": "expression_failed",
}


def evaluate(df: pd.DataFrame, rule: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Run one (normalized) rule; never raises for data problems."""
    try:
        return _evaluate(df, rule, ctx)
    except Exception as exc:  # noqa: BLE001 - a rule that cannot run is reported, not fatal
        return _result(rule, "fail", "rule_error", f"the rule could not run ({type(exc).__name__})",
                       params={"error": type(exc).__name__})


def _evaluate(df: pd.DataFrame, rule: dict[str, Any], ctx: Context) -> dict[str, Any]:  # noqa: C901
    t = rule["type"]
    n = len(df)
    if t == "column_exists":
        c = rule["column"]
        if c in df.columns:
            return _result(rule, "pass", "ok", f"column {c!r} exists", params={"column": c})
        return _missing(rule, c)
    if t == "row_count":
        lo, hi = rule.get("min"), rule.get("max")
        bad = (lo is not None and n < lo) or (hi is not None and n > hi)
        params = {"rows": n, "min": lo, "max": hi}
        if bad:
            return _result(rule, "fail", "rows_out_of_range", f"{n} rows, expected {lo if lo is not None else 0} to {hi if hi is not None else 'any'}", params=params)
        return _result(rule, "pass", "ok", f"{n} rows", params=params)
    if t == "freshness":
        hours = float(rule["max_age_hours"])
        if rule.get("column"):
            c = rule["column"]
            if c not in df.columns:
                return _missing(rule, c)
            newest = _datetime(df[c]).max()
            if pd.isna(newest):
                return _result(rule, "fail", "stale", f"column {c!r} has no dates", params={"column": c, "max_age_hours": hours})
            when = newest.to_pydatetime()
        else:
            when = ctx.produced_at
            if when is None:
                return _result(rule, "pass", "ok", "no production time known", params={"max_age_hours": hours})
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        age = (ctx.now - when).total_seconds() / 3600.0
        params = {"age_hours": round(age, 2), "max_age_hours": hours, "column": rule.get("column")}
        if age > hours:
            return _result(rule, "fail", "stale", f"data is {age:.1f} h old, at most {hours:g} h allowed", params=params)
        return _result(rule, "pass", "ok", f"data is {age:.1f} h old", params=params)
    if t == "unique":
        cols = rule["columns"]
        miss = [c for c in cols if c not in df.columns]
        if miss:
            return _missing(rule, miss[0])
        dup = df.duplicated(subset=cols, keep="first")
        return _tolerance(rule, int(dup.sum()), n, "duplicates", f"duplicates in {', '.join(cols)}",
                          _examples(df.loc[dup, cols[0]]), columns=cols)
    if t == "cross_column":
        l, r = rule["left"], rule["right"]
        for c in (l, r):
            if c not in df.columns:
                return _missing(rule, c)
        both = df[[l, r]].dropna()
        a, b = _numeric(both[l]), _numeric(both[r])
        if a.notna().all() and b.notna().all():
            pass
        else:
            a, b = _datetime(both[l]), _datetime(both[r])
            if a.isna().any() or b.isna().any():
                a, b = both[l].map(_norm), both[r].map(_norm)
        ok = {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "==": a == b, "!=": a != b}[rule["op"]]
        return _tolerance(rule, int((~ok).sum()), len(both), "compare_violation",
                          f"{l} {rule['op']} {r}", _examples(both.loc[~ok, l]), left=l, right=r, op=rule["op"])
    if t == "required_if":
        c, w = rule["column"], rule["when_column"]
        for x in (c, w):
            if x not in df.columns:
                return _missing(rule, x)
        hit = df[w].notna() & (df[w].map(_norm) == _norm(rule["when_equals"]))
        bad = hit & df[c].isna()
        return _tolerance(rule, int(bad.sum()), int(hit.sum()), "required_missing",
                          f"{c} required when {w} = {rule['when_equals']}", column=c, when_column=w)
    if t == "distribution":
        return _distribution(df, rule, ctx)
    if t == "expression":
        return _expression(df, rule)
    if t == "aggregate":
        return _aggregate(df, rule)

    c = rule["column"]
    if c not in df.columns:
        return _missing(rule, c)
    s = df[c]
    if t == "not_null":
        nulls = int(s.isna().sum())
        pct = 0.0 if n == 0 else 100.0 * nulls / n
        cap = float(rule["max_null_pct"])
        params = {"column": c, "nulls": nulls, "pct": round(pct, 3), "max_pct": cap, "rows": n}
        if pct > cap:
            return _result(rule, "fail", "null_pct", f"{c!r} has {pct:.2f}% empty values, {cap:g}% allowed", params=params)
        return _result(rule, "pass", "ok", f"{c!r} has {pct:.2f}% empty values", params=params)
    v = s.dropna()
    if t == "column_type":
        ok = _type_mask(s, rule["dtype"])
        return _tolerance(rule, int((~ok).sum()), len(v), "type_mismatch", f"{c!r} as {rule['dtype']}",
                          _examples(v[~ok]), column=c, dtype=rule["dtype"])
    if t == "range":
        num = _numeric(v)
        lo, hi = rule.get("min"), rule.get("max")
        bad = num.isna()
        if lo is not None:
            bad |= num < lo
        if hi is not None:
            bad |= num > hi
        return _tolerance(rule, int(bad.sum()), len(v), "out_of_range", f"{c!r} between {lo} and {hi}",
                          _examples(v[bad]), column=c, min=lo, max=hi)
    if t == "allowed_set":
        allowed = {_norm(x) for x in rule["values"]}
        bad = ~v.map(_norm).isin(allowed)
        return _tolerance(rule, int(bad.sum()), len(v), "not_allowed", f"{c!r} in the allowed set",
                          _examples(v[bad]), column=c)
    if t == "regex":
        why = unsafe_pattern(rule["pattern"])
        if why:
            return _result(rule, "fail", "rule_error", why, params={"column": c})
        sample = v if len(v) <= MAX_REGEX_ROWS else v.sample(MAX_REGEX_ROWS, random_state=0)
        text = sample.map(lambda x: _norm(x)[:500])
        ok = text.str.fullmatch(rule["pattern"])
        if rule.get("negate"):
            ok = ~ok
        return _tolerance(rule, int((~ok).sum()), len(text), "regex_mismatch", f"{c!r} matches the pattern",
                          _examples(sample[~ok]), column=c)
    raise RuleInvalid(f"unknown rule type {t}")


def evaluate_all(
    df: pd.DataFrame, rules: list[dict[str, Any]], ctx: Context
) -> tuple[str, list[dict[str, Any]]]:
    """``(status, results)``: the worst status of the rules (pass < warn < fail)."""
    results = [evaluate(df, r, ctx) for r in rules]
    rank = {"pass": 0, "warn": 1, "fail": 2}
    worst = max((r["status"] for r in results), key=lambda s: rank[s], default="pass")
    return worst, results


# ------------------------------------------------------------------------ suggest


def column_stats(df: pd.DataFrame, max_columns: int = 200) -> dict[str, dict[str, Any]]:
    """Per-column facts used by suggest and by the version diff."""
    out: dict[str, dict[str, Any]] = {}
    n = len(df)
    for col in list(df.columns)[:max_columns]:
        s = df[col]
        nn = s.dropna()
        info: dict[str, Any] = {
            "dtype": str(s.dtype),
            "null_pct": round(100.0 * (n - len(nn)) / n, 3) if n else 0.0,
            "distinct": int(nn.nunique()) if len(nn) else 0,
        }
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s) and len(nn):
            info.update(min=float(nn.min()), max=float(nn.max()), mean=round(float(nn.mean()), 6))
        out[str(col)] = info
    return out


def suggest_rules(df: pd.DataFrame, *, has_reference: bool = False, max_columns: int = 60) -> list[dict[str, Any]]:
    """Propose a starting suite from what the data looks like today."""
    n = len(df)
    rules: list[dict[str, Any]] = []
    if n:
        rules.append({"type": "row_count", "min": max(1, n // 2), "max": max(10, n * 3),
                      "severity": "warn", "note": "from the current row count"})
    stats = column_stats(df, max_columns)
    for col, st in stats.items():
        s = df[col].dropna()
        rules.append({"type": "column_exists", "column": col})
        nullp = st["null_pct"]
        rules.append({"type": "not_null", "column": col,
                      "max_null_pct": 0 if nullp == 0 else min(100.0, round(nullp * 1.5 + 1, 1)),
                      "severity": "fail" if nullp == 0 else "warn"})
        if not len(s):
            continue
        is_num = pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col])
        if is_num:
            rules.append({"type": "column_type", "column": col,
                          "dtype": "integer" if (s == np.floor(s)).all() else "numeric"})
            lo, hi = float(s.min()), float(s.max())
            span = hi - lo
            pad = span * 0.1 if span else max(abs(lo) * 0.1, 1.0)
            rules.append({"type": "range", "column": col, "min": round(lo - pad, 6),
                          "max": round(hi + pad, 6), "severity": "warn"})
            if has_reference and st["distinct"] > 10:
                rules.append({"type": "distribution", "column": col, "method": "psi", "severity": "warn"})
        elif st["distinct"] <= 20 and n >= 50:
            rules.append({"type": "allowed_set", "column": col,
                          "values": [v if isinstance(v, int | float | bool) else str(v)
                                     for v in sorted(s.unique().tolist(), key=str)],
                          "severity": "warn"})
        if n >= 20 and st["distinct"] == len(s) == n:
            rules.append({"type": "unique", "columns": [col]})
    return rules[:MAX_RULES]
