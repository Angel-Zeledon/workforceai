"""Compiles a Pipeline Studio ``steps_json`` list into a real
``sklearn.pipeline.Pipeline``, and simulates the evolving column
schema for validation.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
from scipy import sparse as sp
from sklearn.base import BaseEstimator
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline as SkPipeline

from pycaret.steps.auto_impute import INPUT_STEP_NAME, OUTPUT_STEP_NAME, AutoImputer
from pycaret.steps.base import canonical_step_type, get_step


class StepValidationError(Exception):
    """Raised when a ``PipelineSpec``'s steps don't validate against the
    dataset schema — e.g. a step references a column that doesn't exist
    (or was already consumed by an earlier step)."""

    def __init__(self, step_id: str, message: str) -> None:
        self.step_id = step_id
        self.message = message
        super().__init__(f"step {step_id!r}: {message}")


def _opaque_name(step: dict[str, Any]) -> str:
    return f"<{canonical_step_type(step['type'])}:{step['id']}>"


def simulate_schema(
    steps: list[dict[str, Any]],
    initial_columns: list[str],
    column_dtypes: dict[str, str] | None = None,
) -> list[str]:
    """Return the column list surviving after applying every enabled step,
    in order. Raises ``StepValidationError`` on a bad column reference.

    See ``pycaret/steps/compiler.py`` module docstring / the design spec
    for the per-step-type schema-evolution rules.

    Parameters
    ----------
    column_dtypes : dict[str, str], optional
        Maps a column name to a dtype-kind string (one of the
        ``StepCard.applicable_dtypes`` vocabulary: "numeric",
        "categorical", "datetime", "text", "boolean", "any"). When
        provided, each step's selected ``columns`` are also checked
        against its ``StepCard.applicable_dtypes`` — a mismatch raises
        ``StepValidationError`` the same way a missing-column reference
        does. Columns absent from this mapping (e.g. a name derived by
        an earlier opaque step, whose dtype isn't tracked) are skipped.
        ``None`` (the default) disables dtype checking entirely, so
        existing callers that only pass ``initial_columns`` keep their
        original existence-only validation behavior.

        Known limitation: this mapping is not re-derived as steps run.
        A ``changes_columns=False`` encoder (e.g. ``target_encoding``)
        that turns a categorical column numeric in place, under the same
        name, leaves that name recorded at its original dtype for every
        later step. A spec that then applies a numeric-only step (e.g.
        ``standard_scaler``) to that same column will be rejected here
        even though ``compile_pipeline_spec`` would run it correctly.
        Only matters for same-column encode-then-scale chains.
    """
    schema = list(initial_columns)
    for step in steps:
        if not step.get("enabled", True):
            continue
        step_id = step["id"]
        step_type = step["type"]
        columns = list(step.get("columns") or [])
        step_cls = get_step(step_type)

        if not step_cls.is_available():
            # An optional-extra step whose dependency is not installed: say
            # so at validation time instead of failing later inside a run.
            raise StepValidationError(step_id, step_cls.missing_extra_message())

        param_error = step_cls.validate_params(dict(step.get("params") or {}))
        if param_error is not None:
            raise StepValidationError(step_id, param_error)

        missing = [c for c in columns if c not in schema]
        if missing:
            raise StepValidationError(
                step_id, f"columns {missing} do not exist at this point in the pipeline"
            )

        if column_dtypes is not None:
            applicable = list(step_cls.applicable_dtypes)
            if applicable and applicable != ["any"]:
                for c in columns:
                    dtype = column_dtypes.get(c)
                    if dtype is not None and dtype not in applicable:
                        raise StepValidationError(
                            step_id,
                            f"column {c!r} has dtype {dtype!r}, but step "
                            f"{step_type!r} only applies to {applicable}",
                        )

        if not step_cls.changes_columns:
            continue  # values change, column set doesn't

        if step_type == "drop_columns":
            schema = [c for c in schema if c not in columns]
        elif step_type == "rename_columns":
            mapping = dict((step.get("params") or {}).get("mapping") or {})
            # Mirrors the real ColumnTransformer: only the step's selected
            # ``columns`` are ever handed to the rename transformer, so only
            # mapping entries for those columns may take effect. Entries for
            # names outside ``columns`` (even if a coincidental schema match
            # exists) must not rename anything.
            schema = [mapping.get(c, c) if c in columns else c for c in schema]
        else:
            # Opaque block: original columns consumed, replaced by one
            # placeholder name. See module docstring.
            schema = [c for c in schema if c not in columns] + [_opaque_name(step)]

    return schema


def compile_pipeline_spec(
    steps: list[dict[str, Any]],
    initial_columns: list[str],
    *,
    auto_impute: bool = True,
    time_ordered: bool = False,
) -> SkPipeline:
    """Validate ``steps`` (raises ``StepValidationError`` on failure) and
    build the corresponding (unfitted) ``sklearn.pipeline.Pipeline``.

    Text-category steps (``StepCard.category == "text"``) are wrapped
    with a small column-squeeze so sklearn's text vectorizers receive a
    1-D iterable instead of a 2-D DataFrame slice, matching the shape
    the individual step tests (Task 8) exercise directly.

    With ``auto_impute`` (the default) the user's steps sit between two
    :class:`~pycaret.steps.auto_impute.AutoImputer` guards, so the fitted
    pipeline has a missing-value strategy for every column whatever the
    spec says: the input guard fills raw columns (except those a user
    ``imputation`` step handles) and checks the predict-time schema, the
    output guard fills what the steps produce. ``time_ordered`` (forecasting
    exogenous columns) carries the last value forward before the fallback.
    """
    simulate_schema(steps, initial_columns)  # raises on any invalid reference

    sk_steps: list[tuple[str, Any]] = []
    if auto_impute:
        sk_steps.append((INPUT_STEP_NAME, _input_guard(steps, time_ordered=time_ordered)))
    for step in steps:
        if not step.get("enabled", True):
            continue
        step_id = step["id"]
        step_type = step["type"]
        columns = list(step.get("columns") or [])
        params = dict(step.get("params") or {})
        step_cls = get_step(step_type)
        transformer = step_cls.build(params)

        if step_cls.category == "text":
            transformer = _TextColumnAdapter(transformer)

        ct = ColumnTransformer(
            [(step_id, transformer, columns)],
            remainder="passthrough",
            verbose_feature_names_out=False,
        )
        sk_steps.append((step_id, ct))

    if auto_impute:
        if len(sk_steps) > 1:  # only the user's steps can introduce a new NaN
            sk_steps.append(
                (OUTPUT_STEP_NAME, AutoImputer(check_schema=False, time_ordered=time_ordered))
            )
    elif not sk_steps:
        # Pipeline C from PORPUSE.md: no preprocessing steps at all.
        sk_steps = [("passthrough", "passthrough")]

    pipeline = SkPipeline(sk_steps)
    pipeline.set_output(transform="pandas")
    return pipeline


def _input_guard(steps: list[dict[str, Any]], *, time_ordered: bool) -> AutoImputer:
    """The leading :class:`AutoImputer` for ``steps``.

    Columns of a user ``imputation`` step keep the user's strategy; columns a
    ``datetime`` step parses keep their gaps (the step turns them into NaN
    features the output guard fills); text-step columns are filled with ``""``.
    """
    exclude: list[str] = []
    text: list[str] = []
    for step in steps:
        if not step.get("enabled", True):
            continue
        step_cls = get_step(step["type"])
        columns = [c for c in (step.get("columns") or []) if isinstance(c, str)]
        if step_cls.category in ("imputation", "datetime"):
            exclude += [c for c in columns if c not in exclude]
        elif step_cls.category == "text":
            text += [c for c in columns if c not in text]
    return AutoImputer(
        exclude=tuple(exclude),
        text_columns=tuple(c for c in text if c not in exclude),
        check_schema=True,
        time_ordered=time_ordered,
    )


class _TextColumnAdapter(BaseEstimator):
    """Squeezes a single-column DataFrame slice to a 1-D Series before
    handing it to a text vectorizer, which expects an iterable of
    strings rather than a 2-D array.

    Inherits ``BaseEstimator`` (rather than being a plain object) so it
    exposes ``get_params``/``set_params`` and is therefore ``clone()``-able
    — ``ColumnTransformer.fit_transform`` clones each unfitted transformer
    before use, which requires this.
    """

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    def fit(self, X: Any, y: Any = None) -> _TextColumnAdapter:  # noqa: N803
        self.inner.fit(self._squeeze(X), y)
        return self

    def transform(self, X: Any) -> Any:  # noqa: N803
        return self._densify(self.inner.transform(self._squeeze(X)))

    def fit_transform(self, X: Any, y: Any = None) -> Any:  # noqa: N803
        return self._densify(self.inner.fit_transform(self._squeeze(X), y))

    def get_feature_names_out(self, input_features: Any = None) -> Any:
        try:
            return self.inner.get_feature_names_out(input_features)
        except (AttributeError, TypeError):
            return getattr(self.inner, "get_feature_names_out", lambda: [])()

    def set_output(self, *, transform: str | None = None) -> _TextColumnAdapter:
        """Intentionally does *not* forward to ``self.inner.set_output``.

        This method's mere existence is what fixes the original crash:
        ``ColumnTransformer.set_output`` calls ``set_output`` on every
        wrapped transformer via ``_safe_set_output``, and raises
        ``ValueError`` if the transformer doesn't define the method at
        all. But text vectorizers (``TfidfVectorizer``/``CountVectorizer``)
        produce a sparse matrix, and sklearn's own pandas-output wrapping
        raises on sparse data regardless of density — so configuring
        ``self.inner`` for `"pandas"` output would just move the crash one
        level down. Instead we leave ``self.inner``'s output config alone
        (it stays sparse/default) and manually densify the result in
        ``transform``/``fit_transform`` below, which is safe independent
        of how sparse the fitted vocabulary happens to be.
        """
        return self

    @staticmethod
    def _densify(X: Any) -> Any:  # noqa: N803
        return X.toarray() if sp.issparse(X) else X

    @staticmethod
    def _squeeze(X: Any) -> pd.Series:  # noqa: N803
        df = pd.DataFrame(X)
        if df.shape[1] != 1:
            raise ValueError(
                f"_TextColumnAdapter expects exactly one column, got {df.shape[1]} columns."
            )
        return df.iloc[:, 0]
