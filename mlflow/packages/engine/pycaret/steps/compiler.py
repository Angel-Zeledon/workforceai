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
from pycaret.steps.autoprep import AutoFeaturePrep, BoolToInt
from pycaret.steps.base import canonical_step_type, get_step
from pycaret.steps.dtypes import EMPTY, accepted_kinds, infer_kind, step_accepts
from pycaret.steps.recipes import auto_stages, is_auto_step
from pycaret.steps.validation import StepValidationError, check_step_specs

__all__ = ["StepValidationError", "compile_pipeline_spec", "simulate_schema"]

#: Name of the trailing automatic-preparation stage of every compiled pipeline.
AUTO_PREP_STEP = "auto_prepare"


class StepDtypeError(StepValidationError):
    """A step is configured on a column whose kind it cannot process.

    Carries the pieces a caller needs to build a coded, localized message:
    the step instance id and type, the column, its kind and the kinds the
    step accepts.
    """

    def __init__(
        self, step_id: str, step_type: str, column: str, dtype: str, accepted: list[str]
    ) -> None:
        self.step_type = step_type
        self.column = column
        self.dtype = dtype
        self.accepted = accepted
        StepValidationError.__init__(
            self,
            step_id,
            f"column {column!r} is {dtype}, but step {step_type!r} only applies to "
            f"{accepted} columns",
            code="step_step_id_cannot_run_on_column",
            step_type=step_type,
            column=column,
            dtype=dtype,
            accepted=", ".join(accepted),
        )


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
    check_step_specs(steps)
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
            raise StepValidationError(
                step_id, step_cls.missing_extra_message(), code="step_extra_missing"
            )

        param_error = step_cls.validate_params(dict(step.get("params") or {}))
        if param_error is not None:
            raise StepValidationError(
                step_id, param_error, code="step_params_invalid", reason=param_error
            )

        missing = [c for c in columns if c not in schema]
        if missing:
            raise StepValidationError(
                step_id,
                f"columns {missing} do not exist at this point in the pipeline",
                code="step_columns_missing",
                columns=missing,
            )

        if column_dtypes is not None:
            accepted = accepted_kinds(step_cls, dict(step.get("params") or {}))
            if accepted is not None:
                for c in columns:
                    dtype = column_dtypes.get(c)
                    if dtype is not None and dtype != EMPTY and dtype not in accepted:
                        raise StepDtypeError(step_id, step_type, c, dtype, sorted(accepted))

        added = step_cls.added_columns(columns, dict(step.get("params") or {}))
        if added is not None:
            # A step that builds new columns: it names them, so a later step can use them.
            if step_cls.changes_columns:
                schema = [c for c in schema if c not in columns]
            for name in dict.fromkeys(added):
                if name in schema:
                    raise StepValidationError(
                        step_id,
                        f"the step would add a second column named {name!r}",
                        code="step_new_column_collision",
                        step_type=canonical_step_type(step_type),
                        name=name,
                    )
                schema.append(name)
            continue

        if not step_cls.changes_columns:
            continue  # values change, column set doesn't

        if step_type == "drop_columns":
            schema = [c for c in schema if c not in columns]
        elif step_type == "rename_columns":
            mapping = dict((step.get("params") or {}).get("mapping") or {})
            renamed = [mapping.get(c, c) if c in columns else c for c in schema]
            for name in dict.fromkeys(renamed):
                if renamed.count(name) > 1:
                    raise StepValidationError(
                        step_id,
                        f"renaming would leave two columns named {name!r}",
                        code="step_rename_collision",
                        step_type="rename_columns",
                        name=name,
                    )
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

    The pipeline is ``[input guard, bool_to_int, *steps, output guard,
    auto_prepare]``. With ``auto_impute`` (the default) the two
    :class:`~pycaret.steps.auto_impute.AutoImputer` guards give numeric and
    boolean columns a missing-value strategy (and the input guard checks the
    predict-time schema); categorical / date / all-null columns are left to
    :class:`~pycaret.steps.autoprep.AutoFeaturePrep`. ``time_ordered``
    (forecasting exogenous columns) carries the last value forward before the
    fallback.
    """
    # Internal recipe stages (automatic scaling ...) are not user steps: they
    # are validated nowhere and appended after the automatic preparation.
    internal = [s for s in steps if is_auto_step(s)]
    steps = [s for s in steps if not is_auto_step(s)]
    simulate_schema(steps, initial_columns)  # raises on any invalid reference

    sk_steps: list[tuple[str, Any]] = []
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
            transformer = _TextColumnAdapter(transformer, step_id)

        ct = ColumnTransformer(
            [(step_id, transformer, KindFilter(columns, step_type, params))],
            remainder="passthrough",
            verbose_feature_names_out=False,
        )
        sk_steps.append((step_id, ct))

    # Order: input guard -> bool_to_int -> user steps -> output guard (only a
    # user step can introduce a new NaN) -> AutoFeaturePrep.
    if auto_impute and sk_steps:
        sk_steps.append(
            (OUTPUT_STEP_NAME, AutoImputer(check_schema=False, time_ordered=time_ordered))
        )
    head: list[tuple[str, Any]] = []
    if auto_impute:
        head.append((INPUT_STEP_NAME, _input_guard(steps, time_ordered=time_ordered)))
    sk_steps = [
        *head,
        ("bool_to_int", BoolToInt()),
        *sk_steps,
        (AUTO_PREP_STEP, AutoFeaturePrep()),
        *auto_stages(internal),
    ]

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
        if step_cls.category in ("imputation", "datetime") or step_cls.needs_raw_missing:
            exclude += [c for c in columns if c not in exclude]
        elif step_cls.category == "text":
            text += [c for c in columns if c not in text]
    return AutoImputer(
        exclude=tuple(exclude),
        text_columns=tuple(c for c in text if c not in exclude),
        check_schema=True,
        time_ordered=time_ordered,
    )


class KindFilter:
    """Column selector for a step: its configured columns that it can process.

    A ``ColumnTransformer`` calls this with the frame at fit time, so a
    numeric-only step configured on a string column (or a date step on a
    number) skips that column instead of crashing inside the estimator.
    Module-level and stateless so the pipeline stays picklable and clonable.
    """

    def __init__(self, columns: list[str], step_type: str, params: dict[str, Any]) -> None:
        self.columns = list(columns)
        self.step_type = step_type
        self.params = dict(params)

    def __call__(self, X: pd.DataFrame) -> list[str]:  # noqa: N803
        step_cls = get_step(self.step_type)
        if accepted_kinds(step_cls, self.params) is None:
            return list(self.columns)
        return [
            c
            for c in self.columns
            if c in X.columns and step_accepts(step_cls, infer_kind(X[c]), self.params)
        ]


class _TextColumnAdapter(BaseEstimator):
    """Squeezes a single-column DataFrame slice to a 1-D Series before
    handing it to a text vectorizer, which expects an iterable of
    strings rather than a 2-D array.

    Inherits ``BaseEstimator`` (rather than being a plain object) so it
    exposes ``get_params``/``set_params`` and is therefore ``clone()``-able
    — ``ColumnTransformer.fit_transform`` clones each unfitted transformer
    before use, which requires this.
    """

    def __init__(self, inner: Any, step_id: str = "") -> None:
        self.inner = inner
        self.step_id = step_id

    def _translate(self, exc: ValueError) -> Exception:
        """Turn the vocabulary failures of text data into coded step errors."""
        text = str(exc)
        if "empty vocabulary" in text:
            return StepValidationError(
                self.step_id,
                "the text column has no usable words (empty or only stop words)",
                code="step_text_empty_vocabulary",
            )
        if "TruncatedSVD" in text or "n_components(" in text:
            svd = getattr(self.inner, "named_steps", {}).get("svd")
            return StepValidationError(
                self.step_id,
                "the text has too few distinct words for the requested n_components",
                code="step_svd_vocabulary_too_small",
                n_components=getattr(svd, "n_components", 0),
            )
        return exc

    def fit(self, X: Any, y: Any = None) -> _TextColumnAdapter:  # noqa: N803
        try:
            self.inner.fit(self._squeeze(X), y)
        except ValueError as exc:
            raise self._translate(exc) from exc
        return self

    def transform(self, X: Any) -> Any:  # noqa: N803
        return self._densify(self.inner.transform(self._squeeze(X)))

    def fit_transform(self, X: Any, y: Any = None) -> Any:  # noqa: N803
        try:
            return self._densify(self.inner.fit_transform(self._squeeze(X), y))
        except ValueError as exc:
            raise self._translate(exc) from exc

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
        # Missing text is an empty document; numbers and other objects read as text.
        col = df.iloc[:, 0]
        return col.where(col.notna(), "").astype(str)
