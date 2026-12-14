"""Human-readable allowed ranges for estimator hyperparameters.

Prefers scikit-learn's own ``_parameter_constraints`` (authoritative and
machine-readable); falls back to the docstring's type line for estimators that
lack it (xgboost, lightgbm, catboost, ...). Best-effort: anything unparsable
yields ``None``, never an exception. When a constraint is understood only in
part, the text says "or other forms" instead of claiming the list is complete.
"""

from __future__ import annotations

import numbers
import re
from typing import Any

# Natural reading order for pick-one values (sets have no order of their own).
_OPTION_ORDER = [
    "gini", "entropy", "log_loss", "squared_error", "absolute_error", "friedman_mse", "poisson",
    "uniform", "distance",
    "auto", "sqrt", "log2",
    "linear", "poly", "rbf", "sigmoid", "precomputed",
    "l2", "l1", "elasticnet", "None",
    "lbfgs", "adam", "sgd", "liblinear", "newton-cg", "newton-cholesky", "sag", "saga",
    "svd", "cholesky", "lsqr", "eigen", "sparse_cg",
    "relu", "tanh", "logistic", "identity",
    "ward", "complete", "average", "single",
    "constant", "optimal", "invscaling", "adaptive",
    "balanced", "balanced_subsample",
]  # fmt: skip
_ORDER_INDEX = {name: i for i, name in enumerate(_OPTION_ORDER)}


def option_sort_key(value: str) -> tuple[int, str]:
    """Sort key giving pick-one values their natural (documentation) order."""
    return (_ORDER_INDEX.get(value, len(_OPTION_ORDER)), value)


def _bound(value: Any) -> str:
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


def _is_interval(c: Any) -> bool:
    return hasattr(c, "left") and hasattr(c, "right") and hasattr(c, "closed")


def _interval_compact(c: Any) -> str:
    """Stand-alone form: ``> 0``, ``integer ≥ 1``, ``0 – 1``."""
    lo, hi = c.left, c.right
    closed = c.closed
    is_int = c.type is numbers.Integral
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
        return f"{prefix}{'≥' if closed in ('left', 'both') else '>'} {_bound(lo)}"
    return f"{prefix}{'≤' if closed in ('right', 'both') else '<'} {_bound(hi)}"


def _interval_in_context(c: Any) -> str:
    """Form used beside other alternatives: ``an integer ≥ 1``, ``a fraction in (0, 1]``."""
    lo, hi, closed = c.left, c.right, c.closed
    if c.type is numbers.Integral:
        return "an " + _interval_compact(c)
    if lo is not None and hi is not None:
        open_b = "[" if closed in ("left", "both") else "("
        close_b = "]" if closed in ("right", "both") else ")"
        return f"a fraction in {open_b}{_bound(lo)}, {_bound(hi)}{close_b}"
    if lo is None and hi is None:
        return "a number"  # the compact form is the bare word "number"
    return "a number " + _interval_compact(c)


def _join(parts: list[str]) -> str:
    if len(parts) <= 2:
        return " or ".join(parts)
    return ", ".join(parts[:-1]) + ", or " + parts[-1]


_IGNORED_STRINGS = {"random_state", "verbose", "no_validation"}


def _render_constraints(constraints: list[Any]) -> str | None:
    options: list[str] = []
    intervals: list[Any] = []
    types: list[str] = []
    has_none = False
    boolean = False
    other = False
    for c in constraints:
        if c is None:
            has_none = True
        elif c == "boolean" or c is bool:
            boolean = True
        elif _is_interval(c):
            intervals.append(c)
        elif hasattr(c, "options"):
            options.extend(str(o) for o in c.options if o is not None)
            has_none = has_none or any(o is None for o in c.options)
        elif c in (int, numbers.Integral):
            types.append("integer")
        elif c in (float, numbers.Real):
            types.append("number")
        elif type(c).__name__ == "Hidden":
            continue
        elif isinstance(c, str) and c in _IGNORED_STRINGS:
            continue
        else:
            other = True
    options = sorted(dict.fromkeys(options), key=option_sort_key)

    if intervals:
        types = []
    parts: list[str] = []
    mixed = (
        sum(bool(x) for x in (has_none, options, intervals, types, boolean)) > 1
        or len(intervals) > 1
        or other
    )
    if has_none:
        parts.append("None")
    if boolean:
        parts.append("True or False")
    if options:
        parts.append(
            f"a choice ({', '.join(options)})" if mixed else "one of: " + ", ".join(options)
        )
    for iv in intervals:
        parts.append(_interval_in_context(iv) if mixed else _interval_compact(iv))
    if mixed:
        parts.extend(dict.fromkeys(("an " if t == "integer" else "a ") + t for t in types))
    else:
        parts.extend(dict.fromkeys(types))
    if not parts or (other and parts == ["None"]):
        return None
    if other:
        parts.append("other forms")
    return _join(parts)


def sklearn_valid_range(class_def: type | None, name: str) -> str | None:
    """Render ``class_def._parameter_constraints[name]``, if the estimator has them."""
    if name == "hidden_layer_sizes":
        return "tuple of integers ≥ 1"
    constraints = getattr(class_def, "_parameter_constraints", None)
    if not isinstance(constraints, dict) or name not in constraints:
        return None
    try:
        return _render_constraints(list(constraints[name]))
    except Exception:  # noqa: BLE001
        return None


def sklearn_options(class_def: type | None, name: str) -> list[str] | None:
    """The allowed string values of a pick-one parameter, when sklearn declares them."""
    constraints = getattr(class_def, "_parameter_constraints", None)
    if not isinstance(constraints, dict) or name not in constraints:
        return None
    found: list[str] = []
    for c in constraints[name]:
        if hasattr(c, "options") and not _is_interval(c):
            found.extend(str(o) for o in c.options if o is not None)
        elif c is None:
            found.append("None")
    return found or None


_TYPE_NAMES = {"int": "integer", "float": "number", "bool": "True or False", "str": "text"}


def docstring_valid_range(type_line: str | None) -> str | None:
    """Turn a numpydoc type line (``{"a", "b"}, default="a"``) into a range string.

    Only informative forms are returned: a choice list or a multi-type union.
    A bare type word or ``None`` says nothing the control does not already show.
    """
    if not type_line:
        return None
    text = re.sub(r",?\s*(default|optional).*$", "", type_line.strip(), flags=re.I).strip()
    if not text:
        return None
    choices = re.match(r"^\{(.+)\}$", text)
    if choices:
        items = [i.strip().strip("'\"") for i in choices.group(1).split(",") if i.strip()]
        items = sorted(dict.fromkeys(items), key=option_sort_key)
        return "one of: " + ", ".join(items) if items else None
    if re.fullmatch(r"(int|float|str|bool)( or (int|float|str|bool))+", text):
        return " or ".join(_TYPE_NAMES.get(t, t) for t in text.split(" or "))
    return None
