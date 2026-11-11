"""Human-readable allowed ranges for estimator hyperparameters.

Prefers scikit-learn's own ``_parameter_constraints`` (authoritative and
machine-readable); falls back to the docstring's type line for estimators that
lack it (xgboost, lightgbm, catboost, ...). Best-effort: anything unparsable
yields ``None``, never an exception.
"""

from __future__ import annotations

import numbers
import re
from typing import Any


def _bound(value: Any) -> str:
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


def _interval(c: Any) -> str | None:
    lo, hi = getattr(c, "left", None), getattr(c, "right", None)
    closed = getattr(c, "closed", "both")
    is_int = getattr(c, "type", None) is numbers.Integral
    prefix = "integer " if is_int else ""
    if lo is None and hi is None:
        return "integer" if is_int else "number"
    if lo is not None and hi is not None:
        if closed == "both":
            return f"{prefix}{_bound(lo)} – {_bound(hi)}"
        left_op = "≥" if closed == "left" else ">"
        right_op = "≤" if closed == "right" else "<"
        return f"{prefix}{left_op} {_bound(lo)} and {right_op} {_bound(hi)}"
    if lo is not None:
        op = "≥" if closed in ("left", "both") else ">"
        return f"{prefix}{op} {_bound(lo)}"
    op = "≤" if closed in ("right", "both") else "<"
    return f"{prefix}{op} {_bound(hi)}"


def _render_constraints(constraints: list[Any]) -> str | None:
    options: list[str] = []
    intervals: list[str] = []
    types: list[str] = []
    has_none = False
    boolean = False
    for c in constraints:
        if c is None:
            has_none = True
        elif c == "boolean":
            boolean = True
        elif hasattr(c, "options") and not hasattr(c, "left"):
            options.extend(sorted(str(o) for o in c.options if o is not None))
            if any(o is None for o in c.options):
                has_none = True
        elif hasattr(c, "left") and hasattr(c, "right"):
            rendered = _interval(c)
            if rendered:
                intervals.append(rendered)
        elif c in (int, numbers.Integral):
            types.append("integer")
        elif c in (float, numbers.Real):
            types.append("number")
        elif c is bool:
            boolean = True
    if boolean:
        return "True or False"
    # Drop plain types already covered by an interval.
    if intervals:
        types = []
    parts: list[str] = []
    if has_none:
        parts.append("None")
    if options:
        parts.append("one of: " + ", ".join(options))
    parts.extend(intervals)
    parts.extend(dict.fromkeys(types))
    return " or ".join(parts) if parts else None


def sklearn_valid_range(class_def: type | None, name: str) -> str | None:
    """Render ``class_def._parameter_constraints[name]``, if the estimator has them."""
    constraints = getattr(class_def, "_parameter_constraints", None)
    if not isinstance(constraints, dict) or name not in constraints:
        return None
    try:
        return _render_constraints(list(constraints[name]))
    except Exception:  # noqa: BLE001
        return None


_TYPE_NAMES = {"int": "integer", "float": "number", "bool": "True or False", "str": "text"}


def docstring_valid_range(type_line: str | None) -> str | None:
    """Turn a numpydoc type line (``{"a", "b"}, default="a"``) into a range string."""
    if not type_line:
        return None
    text = re.sub(r",?\s*(default|optional).*$", "", type_line.strip(), flags=re.I).strip()
    if not text:
        return None
    choices = re.match(r"^\{(.+)\}$", text)
    if choices:
        items = [i.strip().strip("'\"") for i in choices.group(1).split(",") if i.strip()]
        return "one of: " + ", ".join(items) if items else None
    simple = _TYPE_NAMES.get(text)
    if simple:
        return simple
    if re.fullmatch(r"(int|float|str|bool)( or (int|float|str|bool|None))+", text):
        return " or ".join(_TYPE_NAMES.get(t, t) for t in text.split(" or "))
    return None
