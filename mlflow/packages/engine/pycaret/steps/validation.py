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
    parameter. ``code`` and the keyword ``params`` are the machine-readable
    twin of ``message`` (snake_case code plus the offending field, value and
    allowed range; ``step_id`` is always a param) so the API and the worker
    report the same error and the web renders it in the user's language.
    ``message`` stays the English sentence.
    """

    def __init__(
        self, step_id: str, message: str, *, code: str | None = None, **params: object
    ) -> None:
        self.step_id = step_id
        self.message = message
        self.code = code
        self.params: dict = {"step_id": step_id, **params}
        super().__init__(f"step {step_id!r}: {message}")

    def __reduce__(self) -> tuple[Any, ...]:
        # Survives a trip through a process pool (the default Exception pickling
        # would call ``__init__`` with the formatted message only).
        return (_rebuild, (self.step_id, self.message, self.code, self.params))


def _rebuild(
    step_id: str, message: str, code: str | None, params: dict[str, Any]
) -> StepValidationError:
    # Restores the fields directly: this is not a raise site, so it must not
    # look like one to the error-code scan (``code`` here is not a literal).
    exc = StepValidationError.__new__(StepValidationError)
    exc.step_id, exc.message, exc.code, exc.params = step_id, message, code, dict(params)
    Exception.__init__(exc, f"step {step_id!r}: {message}")
    return exc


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
    if kind in (ParameterKind.INT, ParameterKind.FLOAT):
        is_int = kind == ParameterKind.INT
        ok = (
            _is_number(value) and math.isfinite(value) and (not is_int or float(value).is_integer())
        )
        if not ok:
            raise StepValidationError(
                step_id,
                f"parameter {name!r} must be {'a whole number' if is_int else 'a number'}, "
                f"got {value!r}",
                code="step_param_type",
                expected="integer" if is_int else "number",
                step_type=step_type,
                field=name,
                value=value,
            )
        lo, hi = card.minimum, card.maximum
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            raise StepValidationError(
                step_id,
                f"parameter {name!r} must be {_range_text(lo, hi)}, got {value!r}",
                code="step_param_out_of_range",
                allowed=_range_text(lo, hi),
                step_type=step_type,
                field=name,
                value=value,
            )
    elif kind == ParameterKind.BOOL:
        if not isinstance(value, bool):
            raise StepValidationError(
                step_id,
                f"parameter {name!r} must be true or false, got {value!r}",
                code="step_param_type",
                expected="boolean",
                step_type=step_type,
                field=name,
                value=value,
            )
    elif kind == ParameterKind.ENUM and card.choices:
        if not any(value == c for c in card.choices):
            raise StepValidationError(
                step_id,
                f"parameter {name!r} must be one of {list(card.choices)}, got {value!r}",
                code="step_param_choice",
                allowed=", ".join(str(c) for c in card.choices),
                step_type=step_type,
                field=name,
                value=value,
            )
    elif kind == ParameterKind.LIST:
        if not isinstance(value, (list, tuple)) or (
            card.choices and not all(any(v == c for c in card.choices) for v in value)
        ):
            raise StepValidationError(
                step_id,
                f"parameter {name!r} must be a list drawn from {list(card.choices or [])}, "
                f"got {value!r}",
                code="step_param_choice",
                allowed=", ".join(str(c) for c in (card.choices or [])),
                step_type=step_type,
                field=name,
                value=value,
            )
    elif (
        kind == ParameterKind.STRING
        and not isinstance(value, str)
        # A constant fill may arrive as a JSON number; it is coerced to the
        # column's dtype when the imputer is fitted.
        and not (name == "fill_value" and _is_number(value))
    ):
        raise StepValidationError(
            step_id,
            f"parameter {name!r} must be text, got {value!r}",
            code="step_param_type",
            expected="text",
            step_type=step_type,
            field=name,
            value=value,
        )


def _check_rename_mapping(step_id: str, mapping: Any) -> None:
    if mapping is None:
        return
    if not isinstance(mapping, dict):
        raise StepValidationError(
            step_id,
            "parameter 'mapping' must be an object of old name to new name",
            code="step_param_type",
            value=mapping,
            expected="object",
            step_type="rename_columns",
            field="mapping",
        )
    for old, new in mapping.items():
        if not isinstance(new, str) or not new.strip():
            raise StepValidationError(
                step_id,
                f"the new name for {old!r} must be non-empty text, got {new!r}",
                code="step_param_type",
                value=new,
                expected="text",
                step_type="rename_columns",
                field="mapping",
            )
    names = list(mapping.values())
    for name in names:
        if names.count(name) > 1:
            raise StepValidationError(
                step_id,
                f"two columns would both be renamed to {name!r}",
                code="step_rename_collision",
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
        raise StepValidationError("", "steps must be a list", code="step_invalid_shape", position=0)
    seen: set[str] = set()
    for position, step in enumerate(steps, start=1):
        label = f"#{position}"
        if not isinstance(step, dict):
            raise StepValidationError(
                label,
                f"step {label} must be an object",
                code="step_invalid_shape",
                position=position,
            )
        step_id = step.get("id")
        if not isinstance(step_id, str) or not step_id.strip():
            raise StepValidationError(
                label, f"step {label} has no id", code="step_missing_id", position=position
            )
        if step_id in seen:
            raise StepValidationError(
                step_id, f"step id {step_id!r} is used twice", code="step_duplicate_id"
            )
        seen.add(step_id)
        raw_type = step.get("type")
        if not isinstance(raw_type, str) or not raw_type:
            raise StepValidationError(step_id, "the step has no type", code="step_missing_type")
        step_type = canonical_step_type(raw_type)
        if step_type not in STEP_REGISTRY:
            raise StepValidationError(
                step_id,
                f"unknown step type {raw_type!r}",
                code="step_unknown_type",
                step_type=raw_type,
            )
        columns = step.get("columns")
        if columns is not None and (
            not isinstance(columns, list) or not all(isinstance(c, str) for c in columns)
        ):
            raise StepValidationError(
                step_id,
                "columns must be a list of column names",
                code="step_columns_invalid",
                step_type=step_type,
            )
        params = step.get("params")
        if params is not None and not isinstance(params, dict):
            raise StepValidationError(
                step_id,
                "params must be an object of parameter values",
                code="step_params_not_object",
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
                raise StepValidationError(
                    step_id,
                    f"n_components={n_components} is more than the {len(columns)} "
                    "selected column(s)",
                    code="step_components_exceed_columns",
                    step_type=step_type,
                    n_components=n_components,
                    n_columns=len(columns),
                )
        elif step_type == "rename_columns":
            _check_rename_mapping(step_id, values.get("mapping"))
        elif step_type in _TEXT_ONE_COLUMN and columns is not None and len(columns) != 1:
            raise StepValidationError(
                step_id,
                f"text steps take exactly one column, got {len(columns)}",
                code="step_text_needs_one_column",
                step_type=step_type,
                count=len(columns),
            )
