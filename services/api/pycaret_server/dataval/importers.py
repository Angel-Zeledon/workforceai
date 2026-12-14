"""Import validation suites written for other tools (Great Expectations, pandera).

Own parser over the documents those tools save as JSON or YAML (an expectation suite;
``DataFrameSchema.to_yaml()``). Nothing from either package is imported and nothing in
the document is executed: every expectation or check becomes one of our rules, or is
listed as skipped with a reason. A custom check written as Python code (a pandera lambda,
a GE custom expectation) has no document form we can run, so it is always skipped.

Result: :class:`ImportResult` with normalized ``rules`` (ready for a suite), the ``skipped``
items ``{source, code, detail}`` and the detected ``format``.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.dataval import rules as R

MAX_DOCUMENT_CHARS = 1_000_000
FORMATS = ("great_expectations", "pandera")


class ImportFailed(ValueError):
    """The document cannot be read (``code`` is a stable reason, ``args[0]`` English text)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class ImportResult:
    format: str
    name: str | None = None
    rules: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    total: int = 0


# ------------------------------------------------------------------- parsing


def parse_document(text: str) -> Any:
    """JSON, else YAML (safe loader: plain data only), from ``text``."""
    if not isinstance(text, str) or not text.strip():
        raise ImportFailed("import_empty", "the document is empty")
    if len(text) > MAX_DOCUMENT_CHARS:
        raise ImportFailed("import_too_large", "the document is larger than 1 MB")
    stripped = text.lstrip()
    if stripped[:1] in "{[":
        try:
            return json.loads(text)
        except ValueError as exc:
            raise ImportFailed("import_unreadable", "the document is not valid JSON") from exc
    try:
        import yaml

        return yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001 - any YAML error is a bad document
        raise ImportFailed("import_unreadable", "the document is not valid JSON or YAML") from exc


def detect(doc: Any) -> str | None:
    if not isinstance(doc, dict):
        return None
    if isinstance(doc.get("expectations"), list) or "expectation_suite_name" in doc:
        return "great_expectations"
    if doc.get("schema_type") in ("dataframe", None) and isinstance(doc.get("columns"), dict):
        return "pandera"
    return None


def import_suite(text: str, fmt: str = "auto") -> ImportResult:
    doc = parse_document(text)
    found = detect(doc)
    kind = found if fmt in ("auto", None, "") else fmt
    if kind not in FORMATS or found != kind:
        raise ImportFailed("import_format_unknown", "this is neither a Great Expectations suite nor a pandera schema")
    res = _from_ge(doc) if kind == "great_expectations" else _from_pandera(doc)
    return _finish(res)


def _finish(res: ImportResult) -> ImportResult:
    """Validate every produced rule; the ones we refuse move to ``skipped``."""
    good: list[dict[str, Any]] = []
    for raw, src in res._pending:  # type: ignore[attr-defined]
        try:
            good.append(R.normalize_rule(raw))
        except R.RuleInvalid as exc:
            res.skipped.append({"source": src, "code": "invalid_rule", "detail": str(exc)[:200]})
    if len(good) > R.MAX_RULES:
        for _ in good[R.MAX_RULES :]:
            res.skipped.append({"source": "-", "code": "too_many_rules", "detail": f"at most {R.MAX_RULES} rules"})
        good = good[: R.MAX_RULES]
    res.rules = R.normalize_rules(good) if good else []
    res.total = len(res.rules) + len(res.skipped)
    del res._pending  # type: ignore[attr-defined]
    return res


def _new(fmt: str, name: str | None) -> ImportResult:
    res = ImportResult(format=fmt, name=name)
    res._pending = []  # type: ignore[attr-defined]
    return res


def _add(res: ImportResult, rule: dict[str, Any], source: str, *, note: str | None = None) -> None:
    if note:
        rule["note"] = note[:200]
    res._pending.append((rule, source))  # type: ignore[attr-defined]


def _skip(res: ImportResult, source: str, code: str, detail: str = "") -> None:
    res.skipped.append({"source": source, "code": code, "detail": detail[:200]})


# --------------------------------------------------------------- formula text


def col(name: str) -> str:
    """A column reference of the formula language."""
    name = str(name)
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) and name.lower() not in (
        "and", "or", "not", "true", "false", "null") else f"[{name.replace(']', '')}]"


def lit(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(float(value)) if isinstance(value, float) else str(value)
    text = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{text}'"


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int | float):
        return float(v) if math.isfinite(float(v)) else None
    if isinstance(v, str):
        try:
            f = float(v)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _pct(mostly: Any) -> float:
    m = _number(mostly)
    if m is None or not 0 <= m <= 1:
        return 0.0
    return round((1 - m) * 100, 6)


TYPE_NAMES: dict[str, str] = {
    "int": "integer", "integer": "integer", "int8": "integer", "int16": "integer", "int32": "integer",
    "int64": "integer", "uint8": "integer", "uint16": "integer", "uint32": "integer", "uint64": "integer",
    "bigint": "integer", "smallint": "integer", "long": "integer",
    "float": "numeric", "float16": "numeric", "float32": "numeric", "float64": "numeric", "double": "numeric",
    "number": "numeric", "numeric": "numeric", "decimal": "numeric", "real": "numeric",
    "str": "string", "string": "string", "object": "string", "text": "string", "varchar": "string",
    "unicode": "string", "char": "string",
    "bool": "boolean", "boolean": "boolean", "bool_": "boolean",
    "datetime": "datetime", "datetime64": "datetime", "timestamp": "datetime", "date": "datetime",
    "datetime64[ns]": "datetime", "datetime64[ns, utc]": "datetime",
}


def column_type(name: Any) -> str | None:
    key = str(name).strip().lower().replace("pandas.", "").replace("numpy.", "").replace("np.", "")
    key = key.replace("dtype(", "").rstrip(")")
    if key in TYPE_NAMES:
        return TYPE_NAMES[key]
    if key.startswith("datetime64"):
        return "datetime"
    if key.startswith(("timestamp", "datetime")):
        return "datetime"
    return None


# ---------------------------------------------------------- Great Expectations

_GE_AGGREGATES = {
    "expect_column_mean_to_be_between": "mean",
    "expect_column_median_to_be_between": "median",
    "expect_column_stdev_to_be_between": "std",
    "expect_column_min_to_be_between": "min",
    "expect_column_max_to_be_between": "max",
    "expect_column_sum_to_be_between": "sum",
    "expect_column_unique_value_count_to_be_between": "nunique",
    "expect_column_proportion_of_unique_values_to_be_between": "unique_pct",
}


def _ge_name(t: str) -> str:
    return t if t.startswith("expect_") else f"expect_{t}"


def _from_ge(doc: dict[str, Any]) -> ImportResult:  # noqa: C901, PLR0912, PLR0915
    name = doc.get("expectation_suite_name") or doc.get("name")
    res = _new("great_expectations", str(name)[:80] if name else None)
    for i, e in enumerate(doc.get("expectations") or []):
        if not isinstance(e, dict):
            _skip(res, f"#{i + 1}", "invalid_rule", "not an object")
            continue
        raw_type = str(e.get("expectation_type") or e.get("type") or "")
        t = _ge_name(raw_type)
        kw = e.get("kwargs") if isinstance(e.get("kwargs"), dict) else {}
        meta = e.get("meta") if isinstance(e.get("meta"), dict) else {}
        sev = "warn" if str(meta.get("severity", "")).lower() in ("warn", "warning") else "fail"
        c = kw.get("column")
        mostly = _pct(kw.get("mostly", 1))
        note = f"imported: {t}"
        if kw.get("row_condition"):
            _skip(res, t, "row_condition_unsupported", "row_condition is not imported")
            continue

        def add(rule: dict[str, Any], *, _t: str = t, _sev: str = sev, _note: str = note) -> None:
            _add(res, {"severity": _sev, **rule}, _t, note=_note)

        if t == "expect_column_to_exist":
            add({"type": "column_exists", "column": c})
        elif t == "expect_column_values_to_not_be_null":
            add({"type": "not_null", "column": c, "max_null_pct": mostly})
        elif t == "expect_column_values_to_be_null":
            add({"type": "expression", "expr": f"isnull({col(c)})", "max_violation_pct": mostly})
        elif t == "expect_column_values_to_be_unique":
            add({"type": "unique", "columns": [c], "max_violation_pct": mostly})
        elif t == "expect_compound_columns_to_be_unique":
            add({"type": "unique", "columns": list(kw.get("column_list") or [])[:5], "max_violation_pct": mostly})
        elif t == "expect_column_values_to_be_between":
            lo, hi = _number(kw.get("min_value")), _number(kw.get("max_value"))
            if (kw.get("min_value") is not None and lo is None) or (kw.get("max_value") is not None and hi is None):
                _skip(res, t, "non_numeric_bounds", "only numeric bounds are imported")
            elif kw.get("strict_min") or kw.get("strict_max"):
                parts = []
                if lo is not None:
                    parts.append(f"{col(c)} {'>' if kw.get('strict_min') else '>='} {lit(lo)}")
                if hi is not None:
                    parts.append(f"{col(c)} {'<' if kw.get('strict_max') else '<='} {lit(hi)}")
                add({"type": "expression", "expr": " and ".join(parts), "when": f"notnull({col(c)})",
                     "max_violation_pct": mostly})
            else:
                rule: dict[str, Any] = {"type": "range", "column": c, "max_violation_pct": mostly}
                if lo is not None:
                    rule["min"] = lo
                if hi is not None:
                    rule["max"] = hi
                add(rule)
        elif t in ("expect_column_values_to_be_in_set", "expect_column_distinct_values_to_be_in_set"):
            add({"type": "allowed_set", "column": c, "values": list(kw.get("value_set") or []),
                 "max_violation_pct": mostly})
        elif t == "expect_column_values_to_not_be_in_set":
            vals = [lit(v) for v in (kw.get("value_set") or [])][:20]
            if not vals:
                _skip(res, t, "invalid_arguments", "value_set is empty")
            else:
                add({"type": "expression", "expr": f"not isin({col(c)}, {', '.join(vals)})",
                     "when": f"notnull({col(c)})", "max_violation_pct": mostly})
        elif t == "expect_column_values_to_match_regex":
            add({"type": "regex", "column": c, "pattern": kw.get("regex"), "max_violation_pct": mostly})
        elif t == "expect_column_values_to_not_match_regex":
            add({"type": "regex", "column": c, "pattern": kw.get("regex"), "negate": True, "max_violation_pct": mostly})
        elif t in ("expect_column_values_to_be_of_type", "expect_column_values_to_be_in_type_list"):
            names = kw.get("type_list") or [kw.get("type_")] if t.endswith("type_list") else [kw.get("type_")]
            kinds = {column_type(n) for n in names if n}
            if len(kinds) == 1 and None not in kinds:
                add({"type": "column_type", "column": c, "dtype": kinds.pop(), "max_violation_pct": mostly})
            else:
                _skip(res, t, "type_unsupported", ", ".join(str(n) for n in names)[:80])
        elif t == "expect_column_values_to_be_dateutil_parseable":
            add({"type": "column_type", "column": c, "dtype": "datetime", "max_violation_pct": mostly})
        elif t == "expect_column_value_lengths_to_be_between":
            lo, hi = _number(kw.get("min_value")), _number(kw.get("max_value"))
            parts = []
            if lo is not None:
                parts.append(f"len({col(c)}) >= {lit(int(lo))}")
            if hi is not None:
                parts.append(f"len({col(c)}) <= {lit(int(hi))}")
            if not parts:
                _skip(res, t, "invalid_arguments", "no bounds")
            else:
                add({"type": "expression", "expr": " and ".join(parts), "when": f"notnull({col(c)})",
                     "max_violation_pct": mostly})
        elif t == "expect_column_value_lengths_to_equal":
            n = _number(kw.get("value"))
            if n is None:
                _skip(res, t, "invalid_arguments", "value is not a number")
            else:
                add({"type": "expression", "expr": f"len({col(c)}) == {lit(int(n))}",
                     "when": f"notnull({col(c)})", "max_violation_pct": mostly})
        elif t in ("expect_column_pair_values_a_to_be_greater_than_b", "expect_column_pair_values_to_be_equal"):
            a, b = kw.get("column_A"), kw.get("column_B")
            if t.endswith("equal"):
                op = "=="
            else:
                op = ">=" if kw.get("or_equal") else ">"
            add({"type": "cross_column", "left": a, "op": op, "right": b, "max_violation_pct": mostly})
        elif t in _GE_AGGREGATES:
            lo, hi = _number(kw.get("min_value")), _number(kw.get("max_value"))
            rule = {"type": "aggregate", "stat": _GE_AGGREGATES[t], "column": c}
            if lo is not None:
                rule["min"] = lo
            if hi is not None:
                rule["max"] = hi
            add(rule)
        elif t == "expect_table_row_count_to_be_between":
            rule = {"type": "row_count"}
            if kw.get("min_value") is not None:
                rule["min"] = kw["min_value"]
            if kw.get("max_value") is not None:
                rule["max"] = kw["max_value"]
            add(rule)
        elif t == "expect_table_row_count_to_equal":
            add({"type": "row_count", "min": kw.get("value"), "max": kw.get("value")})
        elif t == "expect_table_column_count_to_equal":
            add({"type": "aggregate", "stat": "column_count", "min": kw.get("value"), "max": kw.get("value")})
        elif t == "expect_table_column_count_to_be_between":
            rule = {"type": "aggregate", "stat": "column_count"}
            if kw.get("min_value") is not None:
                rule["min"] = kw["min_value"]
            if kw.get("max_value") is not None:
                rule["max"] = kw["max_value"]
            add(rule)
        elif t in ("expect_table_columns_to_match_set", "expect_table_columns_to_match_ordered_list"):
            cols = kw.get("column_set") or kw.get("column_list") or []
            for cname in list(cols)[:R.MAX_RULES]:
                add({"type": "column_exists", "column": cname})
            if t.endswith("ordered_list"):
                _skip(res, t, "order_not_checked", "column order is not checked")
        else:
            _skip(res, t or f"#{i + 1}", "unsupported_expectation", "no equivalent rule")
    return res


# -------------------------------------------------------------------- pandera

_PANDERA_COMPARE = {
    "greater_than": ">",
    "greater_than_or_equal_to": ">=",
    "less_than": "<",
    "less_than_or_equal_to": "<=",
    "equal_to": "==",
    "not_equal_to": "!=",
}


def _from_pandera(doc: dict[str, Any]) -> ImportResult:  # noqa: C901, PLR0912, PLR0915
    res = _new("pandera", str(doc.get("name"))[:80] if doc.get("name") else None)
    columns = doc.get("columns") if isinstance(doc.get("columns"), dict) else {}
    for cname, spec in list(columns.items()):
        if not isinstance(spec, dict):
            continue
        if spec.get("regex"):
            _skip(res, str(cname), "column_regex_unsupported", "columns given by a pattern are not imported")
            continue
        src = f"{cname}"
        if spec.get("required", True):
            _add(res, {"type": "column_exists", "column": cname, "severity": "fail"}, src, note="imported: pandera column")
        dt = spec.get("dtype")
        if dt:
            kind = column_type(dt)
            if kind is None:
                _skip(res, f"{cname}.dtype", "type_unsupported", str(dt))
            else:
                _add(res, {"type": "column_type", "column": cname, "dtype": kind}, f"{cname}.dtype",
                     note=f"imported: pandera dtype {dt}")
        if spec.get("nullable") is False:
            _add(res, {"type": "not_null", "column": cname}, f"{cname}.nullable", note="imported: pandera nullable=False")
        if spec.get("unique"):
            _add(res, {"type": "unique", "columns": [cname]}, f"{cname}.unique", note="imported: pandera unique")
        checks = spec.get("checks")
        for ck_name, ck_val in _iter_checks(checks):
            _pandera_check(res, str(cname), ck_name, ck_val)
    for ck_name, ck_val in _iter_checks(doc.get("checks")):
        _skip(res, f"dataframe.{ck_name}", "dataframe_check_unsupported", "table-level checks are not imported")
    uq = doc.get("unique")
    if isinstance(uq, list) and uq:
        _add(res, {"type": "unique", "columns": [str(u) for u in uq][:5]}, "dataframe.unique",
             note="imported: pandera unique")
    return res


def _iter_checks(checks: Any) -> list[tuple[str, Any]]:
    if checks is None:
        return []
    if isinstance(checks, dict):
        return [(str(k), v) for k, v in checks.items()]
    if isinstance(checks, list):
        out: list[tuple[str, Any]] = []
        for c in checks:
            if isinstance(c, dict):
                out.extend((str(k), v) for k, v in c.items())
        return out
    return []


def _pandera_check(res: ImportResult, c: str, name: str, val: Any) -> None:  # noqa: C901, PLR0912
    src = f"{c}.{name}"
    note = f"imported: pandera {name}"
    nn = f"notnull({col(c)})"
    if name in _PANDERA_COMPARE:
        n = _number(val)
        expr = f"{col(c)} {_PANDERA_COMPARE[name]} {lit(n) if n is not None else lit(val)}"
        _add(res, {"type": "expression", "expr": expr, "when": nn}, src, note=note)
    elif name == "in_range" and isinstance(val, dict):
        lo, hi = _number(val.get("min_value")), _number(val.get("max_value"))
        inc_lo, inc_hi = val.get("include_min", True), val.get("include_max", True)
        if (val.get("min_value") is not None and lo is None) or (val.get("max_value") is not None and hi is None):
            _skip(res, src, "non_numeric_bounds", "only numeric bounds are imported")
        elif inc_lo is not False and inc_hi is not False:
            rule: dict[str, Any] = {"type": "range", "column": c}
            if lo is not None:
                rule["min"] = lo
            if hi is not None:
                rule["max"] = hi
            _add(res, rule, src, note=note)
        else:
            parts = []
            if lo is not None:
                parts.append(f"{col(c)} {'>=' if inc_lo is not False else '>'} {lit(lo)}")
            if hi is not None:
                parts.append(f"{col(c)} {'<=' if inc_hi is not False else '<'} {lit(hi)}")
            _add(res, {"type": "expression", "expr": " and ".join(parts), "when": nn}, src, note=note)
    elif name == "isin" and isinstance(val, list):
        _add(res, {"type": "allowed_set", "column": c, "values": val}, src, note=note)
    elif name == "notin" and isinstance(val, list):
        vals = [lit(v) for v in val][:20]
        _add(res, {"type": "expression", "expr": f"not isin({col(c)}, {', '.join(vals)})", "when": nn}, src, note=note)
    elif name == "str_matches" and isinstance(val, str):
        # pandera matches from the start of the text (``re.match``); our rule matches the whole text.
        pattern = val if val.endswith("$") else f"{val}.*"
        _add(res, {"type": "regex", "column": c, "pattern": pattern}, src, note=note)
    elif name == "str_contains" and isinstance(val, str):
        _add(res, {"type": "expression", "expr": f"contains({col(c)}, {lit(val)})", "when": nn}, src, note=note)
    elif name == "str_startswith" and isinstance(val, str):
        _add(res, {"type": "expression", "expr": f"startswith({col(c)}, {lit(val)})", "when": nn}, src, note=note)
    elif name == "str_endswith" and isinstance(val, str):
        _add(res, {"type": "expression", "expr": f"endswith({col(c)}, {lit(val)})", "when": nn}, src, note=note)
    elif name == "str_length" and isinstance(val, dict):
        lo, hi = _number(val.get("min_value")), _number(val.get("max_value"))
        parts = []
        if lo is not None:
            parts.append(f"len({col(c)}) >= {lit(int(lo))}")
        if hi is not None:
            parts.append(f"len({col(c)}) <= {lit(int(hi))}")
        if parts:
            _add(res, {"type": "expression", "expr": " and ".join(parts), "when": nn}, src, note=note)
        else:
            _skip(res, src, "invalid_arguments", "no bounds")
    elif name in ("unique_values_eq", "custom", "lambda") or not isinstance(name, str):
        _skip(res, src, "custom_check_no_code", "checks written as code are never run")
    else:
        _skip(res, src, "unsupported_check", "no equivalent rule")
