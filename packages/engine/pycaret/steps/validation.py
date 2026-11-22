"""Structure and parameter validation for Pipeline Studio step lists.

Everything here is dataset-free: it looks only at the step dicts and at each
step type's ``ParameterCard`` bounds. ``simulate_schema`` (which adds the
column checks) and every API route that saves a spec call
:func:`check_step_specs` first, so a malformed spec is a coded, translatable
error instead of a ``KeyError`` or an sklearn message deep inside a worker.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret.api.cards import ParameterKind
from pycaret.steps.base import STEP_REGISTRY, canonical_step_type, get_step

#: Text steps that read exactly one column.
_TEXT_ONE_COLUMN = ("tfidf", "bag_of_words", "svd_text_features")


class StepValidationError(Exception):
    """Raised when a ``PipelineSpec``'s steps are invalid.

    Covers a bad column reference (a column that does not exist, or was already
    consumed by an earlier step), a malformed step and an out-of-range
    parameter. ``code`` / ``params`` are optional: when set they name the
    problem in a machine-readable, translatable way (snake_case code plus the
    offending field, value and allowed range) so the API and the worker report
    the same error and the web renders it in the user's language. ``message``
    stays the English sentence.
    """

    def __init__(
        self,
        step_id: str,
        message: str,
        *,
        code: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> None:
        self.step_id = step_id
        self.message = message
        self.code = code
        self.params: dict[str, Any] = dict(params or {})
        super().__init__(f"step {step_id!r}: {message}")

    def __reduce__(self) -> tuple[Any, ...]:
        # Survives a trip through a process pool (the default Exception pickling
        # would call ``__init__`` with the formatted message only).
        return (_rebuild, (self.step_id, self.message, self.code, self.params))


def _rebuild(
    step_id: str, message: str, code: str | None, params: dict[str, Any]
) -> StepValidationError:
    return StepValidationError(step_id, message, code=code, params=params)


def coded(step_id: str, code: str, message: str, **params: Any) -> StepValidationError:
    """Build a coded :class:`StepValidationError` (``step_id`` is always a param)."""
    return StepValidationError(step_id, message, code=code, params={"step_id": step_id, **params})


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _range_text(minimum: float | None, maximum: float | None) -> str:
    if minimum is not None and maximum is not None:
        return f"{_fmt(minimum)} to {_fmt(maximum)}"
    if minimum is not None:
        return f">= {_fmt(minimum)}"
    return f"<= {_fmt(maximum)}" if maximum is not None else ""


def _check_param_value(step_id: str, step_type: str, card: Any, value: Any) -> None:
    """Validate one parameter value against its ``ParameterCard``."""
    name, kind = card.name, card.kind
    base = {"step_type": step_type, "field": name, "value": value}
    if kind in (ParameterKind.INT, ParameterKind.FLOAT):
        is_int = kind == ParameterKind.INT
        ok = (
            _is_number(value) and math.isfinite(value) and (not is_int or float(value).is_integer())
        )
        if not ok:
            raise coded(
                step_id,
                "step_param_type",
                f"parameter {name!r} must be {'a whole number' if is_int else 'a number'}, "
                f"got {value!r}",
                expected="integer" if is_int else "number",
                **base,
            )
        lo, hi = card.minimum, card.maximum
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            raise coded(
                step_id,
                "step_param_out_of_range",
                f"parameter {name!r} must be {_range_text(lo, hi)}, got {value!r}",
                allowed=_range_text(lo, hi),
                **base,
            )
    elif kind == ParameterKind.BOOL:
        if not isinstance(value, bool):
            raise coded(
                step_id,
                "step_param_type",
                f"parameter {name!r} must be true or false, got {value!r}",
                expected="boolean",
                **base,
            )
    elif kind == ParameterKind.ENUM and card.choices:
        if not any(value == c for c in card.choices):
            raise coded(
                step_id,
                "step_param_choice",
                f"parameter {name!r} must be one of {list(card.choices)}, got {value!r}",
                allowed=", ".join(str(c) for c in card.choices),
                **base,
            )
    elif kind == ParameterKind.LIST:
        if not isinstance(value, (list, tuple)) or (
            card.choices and not all(any(v == c for c in card.choices) for v in value)
        ):
            raise coded(
                step_id,
                "step_param_choice",
                f"parameter {name!r} must be a list drawn from {list(card.choices or [])}, "
                f"got {value!r}",
                allowed=", ".join(str(c) for c in (card.choices or [])),
                **base,
            )
    elif kind == ParameterKind.STRING and not isinstance(value, str):
        raise coded(
            step_id,
            "step_param_type",
            f"parameter {name!r} must be text, got {value!r}",
            expected="text",
            **base,
        )


def _check_rename_mapping(step_id: str, mapping: Any) -> None:
    if mapping is None:
        return
    base = {"step_type": "rename_columns", "field": "mapping"}
    if not isinstance(mapping, dict):
        raise coded(
            step_id,
            "step_param_type",
            "parameter 'mapping' must be an object of old name to new name",
            value=mapping,
            expected="object",
            **base,
        )
    for old, new in mapping.items():
        if not isinstance(new, str) or not new.strip():
            raise coded(
                step_id,
                "step_param_type",
                f"the new name for {old!r} must be non-empty text, got {new!r}",
                value=new,
                expected="text",
                **base,
            )
    names = list(mapping.values())
    for name in names:
        if names.count(name) > 1:
            raise coded(
                step_id,
                "step_rename_collision",
                f"two columns would both be renamed to {name!r}",
                step_type="rename_columns",
                name=name,
            )


def check_step_specs(steps: Any) -> None:
    """Validate the structure and parameters of every step, without a dataset.

    Raises :class:`StepValidationError` (coded) for a step that is not an
    object, has no ``id`` / ``type``, repeats another step's ``id``, names an
    unknown type, selects ``columns`` that are not a list of names, carries
    ``params`` that are not an object, or has a parameter outside what its
    ``ParameterCard`` allows (type, range, choices).
    """
    if not isinstance(steps, list):
        raise coded("", "step_invalid_shape", "steps must be a list", position=0)
    seen: set[str] = set()
    for position, step in enumerate(steps, start=1):
        label = f"#{position}"
        if not isinstance(step, dict):
            raise coded(
                label, "step_invalid_shape", f"step {label} must be an object", position=position
            )
        step_id = step.get("id")
        if not isinstance(step_id, str) or not step_id.strip():
            raise coded(label, "step_missing_id", f"step {label} has no id", position=position)
        if step_id in seen:
            raise coded(step_id, "step_duplicate_id", f"step id {step_id!r} is used twice")
        seen.add(step_id)
        raw_type = step.get("type")
        if not isinstance(raw_type, str) or not raw_type:
            raise coded(step_id, "step_missing_type", "the step has no type")
        step_type = canonical_step_type(raw_type)
        if step_type not in STEP_REGISTRY:
            raise coded(
                step_id, "step_unknown_type", f"unknown step type {raw_type!r}", step_type=raw_type
            )
        columns = step.get("columns")
        if columns is not None and (
            not isinstance(columns, list) or not all(isinstance(c, str) for c in columns)
        ):
            raise coded(
                step_id,
                "step_columns_invalid",
                "columns must be a list of column names",
                step_type=step_type,
            )
        params = step.get("params")
        if params is not None and not isinstance(params, dict):
            raise coded(
                step_id,
                "step_params_invalid",
                "params must be an object of parameter values",
                step_type=step_type,
            )
        if not step.get("enabled", True):
            continue
        values = dict(params or {})
        for card in get_step(step_type).param_schema():
            if values.get(card.name) is not None:
                _check_param_value(step_id, step_type, card, values[card.name])
        if step_type == "pca" and columns:
            n_components = int(values.get("n_components", 2))
            if n_components > len(columns):
                raise coded(
                    step_id,
                    "step_components_exceed_columns",
                    f"n_components={n_components} is more than the {len(columns)} "
                    "selected column(s)",
                    step_type=step_type,
                    n_components=n_components,
                    n_columns=len(columns),
                )
        elif step_type == "rename_columns":
            _check_rename_mapping(step_id, values.get("mapping"))
        elif step_type in _TEXT_ONE_COLUMN and columns is not None and len(columns) != 1:
            raise coded(
                step_id,
                "step_text_needs_one_column",
                f"text steps take exactly one column, got {len(columns)}",
                step_type=step_type,
                count=len(columns),
            )
