"""Deterministic answer checks (pure functions, no I/O).

A check is a dict ``{"type": ..., **params}``:

- ``exact``      answer equals the expected text (``ignore_case`` default true, whitespace trimmed)
- ``contains``   answer contains ``value`` (or the expected text); ``ignore_case`` default true
- ``regex``      ``pattern`` matches somewhere in the answer
- ``json_valid`` the answer is a JSON document (a ```json fence around it is tolerated)
- ``json_schema`` the answer is JSON that satisfies ``schema`` (a small, safe subset)
- ``numeric``    the first number of the answer is within ``abs_tol`` / ``rel_tol`` of the
                 number in the expected text

Checks that need an expected answer are *skipped* on rows without one (``passed`` None):
they are neither right nor wrong. User-supplied regexes run against bounded text and
patterns that can blow up (nested quantifiers, back-references) are refused up front.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

CHECK_TYPES = ("exact", "contains", "regex", "json_valid", "json_schema", "numeric")
MAX_PATTERN = 200
MAX_SUBJECT = 8000
MAX_SCHEMA_BYTES = 8000
MAX_SCHEMA_DEPTH = 6
MAX_JSON_DEPTH = 24

_NESTED_QUANT = re.compile(r"[+*}]\s*\)\s*[+*{?]|\)\s*\{\s*\d*,\s*\d*\s*\}\s*[+*]")
_BACKREF = re.compile(r"\\[1-9]|\(\?P=|\\k<")
_NUMBER = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?")
_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*\n?(.*?)\n?\s*```\s*$", re.S)


class CheckInvalid(ValueError):
    """The check definition itself is wrong (``reason`` is a short machine word)."""

    def __init__(self, check: str, reason: str) -> None:
        super().__init__(f"{check}: {reason}")
        self.check = check
        self.reason = reason


@dataclass
class CheckResult:
    type: str
    passed: bool | None  # None = skipped
    score: float | None
    detail: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"type": self.type, "passed": self.passed, "score": self.score, "detail": self.detail}


# --------------------------------------------------------------- validation


def validate_check(check: Any) -> dict[str, Any]:
    """Return a clean copy of ``check`` or raise :class:`CheckInvalid`."""
    if not isinstance(check, dict):
        raise CheckInvalid("?", "not_an_object")
    kind = check.get("type")
    if kind not in CHECK_TYPES:
        raise CheckInvalid(str(kind)[:20], "unknown_type")
    out: dict[str, Any] = {"type": kind}
    if kind in ("exact", "contains"):
        out["ignore_case"] = bool(check.get("ignore_case", True))
    if kind == "contains" and check.get("value") not in (None, ""):
        value = check["value"]
        if not isinstance(value, str) or len(value) > 1000:
            raise CheckInvalid(kind, "bad_value")
        out["value"] = value
    if kind == "regex":
        pat = check.get("pattern")
        if not isinstance(pat, str) or not pat:
            raise CheckInvalid(kind, "pattern_required")
        out["pattern"] = pat
        out["ignore_case"] = bool(check.get("ignore_case", True))
        compile_pattern(pat, out["ignore_case"])
    if kind == "json_schema":
        schema = check.get("schema")
        validate_schema(schema)
        out["schema"] = schema
    if kind == "numeric":
        abs_tol = check.get("abs_tol", 0)
        rel_tol = check.get("rel_tol", 0)
        for v in (abs_tol, rel_tol):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or not math.isfinite(v):
                raise CheckInvalid(kind, "bad_tolerance")
        out["abs_tol"] = float(abs_tol)
        out["rel_tol"] = float(rel_tol)
    return out


def compile_pattern(pattern: str, ignore_case: bool = True) -> re.Pattern[str]:
    if len(pattern) > MAX_PATTERN:
        raise CheckInvalid("regex", "pattern_too_long")
    if _NESTED_QUANT.search(pattern) or _BACKREF.search(pattern):
        raise CheckInvalid("regex", "pattern_unsafe")
    try:
        return re.compile(pattern, re.I if ignore_case else 0)
    except re.error as exc:
        raise CheckInvalid("regex", "pattern_invalid") from exc


_SCHEMA_KEYS = {
    "type", "enum", "const", "required", "properties", "additionalProperties", "items",
    "minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum", "title",
    "description", "nullable",
}  # fmt: skip
_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}


def validate_schema(schema: Any, depth: int = 0) -> None:
    """Accept only the subset :func:`schema_errors` understands (and a bounded size)."""
    if depth == 0:
        try:
            if len(json.dumps(schema)) > MAX_SCHEMA_BYTES:
                raise CheckInvalid("json_schema", "schema_too_large")
        except (TypeError, ValueError) as exc:
            raise CheckInvalid("json_schema", "schema_invalid") from exc
    if not isinstance(schema, dict) or depth > MAX_SCHEMA_DEPTH:
        raise CheckInvalid("json_schema", "schema_invalid")
    for key, val in schema.items():
        if key not in _SCHEMA_KEYS:
            raise CheckInvalid("json_schema", "schema_keyword_unsupported")
        if key == "type" and not (
            val in _TYPES or (isinstance(val, list) and val and all(v in _TYPES for v in val))
        ):
            raise CheckInvalid("json_schema", "schema_invalid")
        if key == "required" and not (isinstance(val, list) and all(isinstance(v, str) for v in val)):
            raise CheckInvalid("json_schema", "schema_invalid")
        if key == "properties":
            if not isinstance(val, dict):
                raise CheckInvalid("json_schema", "schema_invalid")
            for sub in val.values():
                validate_schema(sub, depth + 1)
        if key == "items":
            validate_schema(val, depth + 1)
        if key == "additionalProperties" and not isinstance(val, bool):
            validate_schema(val, depth + 1)
        if key == "enum" and not isinstance(val, list):
            raise CheckInvalid("json_schema", "schema_invalid")


# ------------------------------------------------------------------ helpers


def parse_json(text: str) -> tuple[bool, Any]:
    """Parse a model answer as JSON (one markdown fence around it is tolerated)."""
    raw = text.strip()
    m = _FENCE.match(raw)
    if m:
        raw = m.group(1).strip()
    if not raw or len(raw) > 200_000:
        return False, None
    try:
        value = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return False, None
    return (True, value) if _depth(value) <= MAX_JSON_DEPTH else (False, None)


def _reject_constant(name: str) -> Any:
    raise ValueError(name)


def _depth(value: Any, level: int = 0) -> int:
    if level > MAX_JSON_DEPTH:
        return level
    if isinstance(value, dict):
        return max([_depth(v, level + 1) for v in value.values()] or [level + 1])
    if isinstance(value, list):
        return max([_depth(v, level + 1) for v in value] or [level + 1])
    return level


def _is_type(value: Any, kind: str) -> bool:
    if kind == "null":
        return value is None
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return (isinstance(value, int) and not isinstance(value, bool)) or (
            isinstance(value, float) and value.is_integer()
        )
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "string":
        return isinstance(value, str)
    if kind == "array":
        return isinstance(value, list)
    return isinstance(value, dict)


def schema_errors(value: Any, schema: dict[str, Any], path: str = "$", limit: int = 5) -> list[str]:
    """Why ``value`` breaks ``schema`` (empty = valid). Stops after ``limit`` problems."""
    errs: list[str] = []

    def add(msg: str) -> None:
        if len(errs) < limit:
            errs.append(f"{path}: {msg}")

    kinds = schema.get("type")
    if kinds is not None:
        kind_list = kinds if isinstance(kinds, list) else [kinds]
        if schema.get("nullable"):
            kind_list = [*kind_list, "null"]
        if not any(_is_type(value, k) for k in kind_list):
            add("wrong_type")
            return errs
    if "enum" in schema and value not in schema["enum"]:
        add("not_in_enum")
    if "const" in schema and value != schema["const"]:
        add("not_const")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            add("too_short")
        if len(value) > schema.get("maxLength", 10**9):
            add("too_long")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", -math.inf):
            add("below_minimum")
        if value > schema.get("maximum", math.inf):
            add("above_maximum")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            add("too_few_items")
        if len(value) > schema.get("maxItems", 10**9):
            add("too_many_items")
        item = schema.get("items")
        if isinstance(item, dict):
            for i, v in enumerate(value[:200]):
                errs += schema_errors(v, item, f"{path}[{i}]", limit - len(errs))[: max(0, limit - len(errs))]
                if len(errs) >= limit:
                    break
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                add(f"missing:{name}"[:60])
        props = schema.get("properties", {})
        for name, sub in props.items():
            if name in value and len(errs) < limit:
                errs += schema_errors(value[name], sub, f"{path}.{name}", limit - len(errs))
        extra = schema.get("additionalProperties", True)
        if extra is False:
            for name in value:
                if name not in props:
                    add(f"unexpected:{name}"[:60])
        elif isinstance(extra, dict):
            for name, v in value.items():
                if name not in props and len(errs) < limit:
                    errs += schema_errors(v, extra, f"{path}.{name}", limit - len(errs))
    return errs[:limit]


def parse_number(text: str) -> float | None:
    m = _NUMBER.search(text or "")
    if not m:
        return None
    try:
        v = float(m.group(0).replace(",", ""))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


# --------------------------------------------------------------------- run


def run_check(check: dict[str, Any], answer: str, expected: str | None) -> CheckResult:
    """Score one answer. ``check`` must come from :func:`validate_check`."""
    kind = check["type"]
    text = (answer or "")[:MAX_SUBJECT]
    exp = expected.strip() if expected is not None and expected.strip() else None

    def res(ok: bool, detail: str | None = None) -> CheckResult:
        return CheckResult(kind, ok, 1.0 if ok else 0.0, detail)

    if kind == "exact":
        if exp is None:
            return CheckResult(kind, None, None, "no_expected")
        a, b = text.strip(), exp
        if check.get("ignore_case", True):
            a, b = a.casefold(), b.casefold()
        return res(a == b)
    if kind == "contains":
        needle = check.get("value") or exp
        if not needle:
            return CheckResult(kind, None, None, "no_expected")
        if check.get("ignore_case", True):
            return res(needle.casefold() in text.casefold())
        return res(needle in text)
    if kind == "regex":
        pat = compile_pattern(check["pattern"], check.get("ignore_case", True))
        return res(pat.search(text) is not None)
    if kind == "json_valid":
        ok, _ = parse_json(text)
        return res(ok, None if ok else "not_json")
    if kind == "json_schema":
        ok, value = parse_json(text)
        if not ok:
            return res(False, "not_json")
        errs = schema_errors(value, check["schema"])
        return res(not errs, "; ".join(errs)[:200] if errs else None)
    if kind == "numeric":
        if exp is None:
            return CheckResult(kind, None, None, "no_expected")
        want, got = parse_number(exp), parse_number(text)
        if want is None:
            return CheckResult(kind, None, None, "expected_not_number")
        if got is None:
            return res(False, "no_number")
        tol = max(check.get("abs_tol", 0.0), check.get("rel_tol", 0.0) * abs(want))
        return res(abs(got - want) <= tol + 1e-12, f"got {got:g}, want {want:g}")
    raise CheckInvalid(str(kind), "unknown_type")


def score_row(
    checks: list[dict[str, Any]], answer: str, expected: str | None
) -> tuple[list[dict[str, Any]], bool | None]:
    """All checks on one answer: the details and the verdict (None when none applied)."""
    results = [run_check(c, answer, expected) for c in checks]
    applied = [r for r in results if r.passed is not None]
    verdict = all(r.passed for r in applied) if applied else None
    return [r.as_dict() for r in results], verdict
