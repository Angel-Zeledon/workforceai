"""Per-algorithm recipes: the preprocessing that goes before one model.

A pipeline has one list of Pipeline Studio steps (its *base* recipe). Different
algorithms want different things from the same data: distance and gradient
based models need comparable scales, trees ignore scale, some models cannot
take negative numbers. A model can therefore name a recipe:

``base``
    the pipeline's steps, untouched (the behaviour before recipes existed).
``auto``
    the base steps adapted to the algorithm's traits
    (:mod:`pycaret.api.traits`): scaling added at the end for a scale
    sensitive model whose numeric columns the base did not scale, pure
    scaling steps skipped for tree models, non-negative handling where the
    model requires it. Every other step is left exactly as the user wrote it.
    Each decision is reported as a coded note.
``custom``
    one of the spec's ``recipe_variants`` (a named list of steps), as written.

The automatic stages are *internal* steps (:data:`AUTO_SCALE`,
:data:`AUTO_NON_NEGATIVE`): they are not in the step catalogue, so a user spec
cannot contain them; the compiler appends them after the automatic
preparation, when every column is numeric.

The transformer classes here are pickled by reference into saved artifacts:
never rename them or their attributes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.core.tasks import TaskType
from pycaret.steps.base import canonical_step_type

#: Internal step types (never valid in a user spec).
AUTO_SCALE = "_auto_scale"
AUTO_NON_NEGATIVE = "_auto_non_negative"
AUTO_TYPES = frozenset({AUTO_SCALE, AUTO_NON_NEGATIVE})

#: Pipeline step names of the automatic stages.
AUTO_SCALE_STEP_NAME = "_auto_scale"
AUTO_NON_NEGATIVE_STEP_NAME = "_auto_non_negative"

RECIPE_MODES = ("base", "auto", "custom")

#: Steps that only rescale a column monotonically: pointless before a tree.
_DROPPABLE = frozenset(
    {
        "standard_scaler",
        "minmax_scaler",
        "robust_scaler",
        "maxabs_scaler",
        "power_transformer",
        "quantile_transformer",
    }
)


class RecipeError(ValueError):
    """A recipe request that cannot be honoured (coded, translatable)."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.params = params


# --------------------------------------------------------- automatic stages


class AutoScaler(BaseEstimator, TransformerMixin):
    """Standardises the numeric, non-binary columns not in ``exclude``."""

    def __init__(self, exclude: tuple[str, ...] = ()) -> None:
        self.exclude = exclude

    def fit(self, X: Any, y: Any = None) -> AutoScaler:  # noqa: N803
        df = pd.DataFrame(X)
        self.feature_names_in_ = np.asarray(df.columns, dtype=object)
        self.n_features_in_ = df.shape[1]
        skip = set(self.exclude or ())
        stats: dict[Any, tuple[float, float]] = {}
        for c in df.columns:
            s = df[c]
            if c in skip or pd.api.types.is_bool_dtype(s) or not pd.api.types.is_numeric_dtype(s):
                continue
            values = s.dropna()
            if values.empty or set(np.unique(values.to_numpy())) <= {0, 1}:
                continue
            std = float(values.std(ddof=0))
            stats[c] = (float(values.mean()), std if std > 0 else 1.0)
        self.stats_ = stats
        self.scaled_columns_ = [str(c) for c in stats]
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = pd.DataFrame(X).copy()
        for c, (mean, std) in self.stats_.items():
            if c in df.columns:
                df[c] = (df[c].astype(float) - mean) / std
        return df

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray:
        names = input_features if input_features is not None else self.feature_names_in_
        return np.asarray(list(names), dtype=object)


class NonNegativeShift(BaseEstimator, TransformerMixin):
    """Shifts each numeric column so its training minimum is 0; later values
    below that minimum are clipped to 0 (models like multinomial Naive Bayes
    reject negative input)."""

    def fit(self, X: Any, y: Any = None) -> NonNegativeShift:  # noqa: N803
        df = pd.DataFrame(X)
        self.feature_names_in_ = np.asarray(df.columns, dtype=object)
        self.n_features_in_ = df.shape[1]
        shifts: dict[Any, float] = {}
        for c in df.columns:
            s = df[c]
            if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
                low = float(s.min()) if s.notna().any() else 0.0
                shifts[c] = min(low, 0.0)
        self.shifts_ = shifts
        self.shifted_columns_ = [str(c) for c, v in shifts.items() if v < 0]
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = pd.DataFrame(X).copy()
        for c, low in self.shifts_.items():
            if c in df.columns:
                df[c] = (df[c].astype(float) - low).clip(lower=0.0)
        return df

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray:
        names = input_features if input_features is not None else self.feature_names_in_
        return np.asarray(list(names), dtype=object)


def auto_scale_step(exclude: list[str]) -> dict[str, Any]:
    return {
        "id": AUTO_SCALE,
        "type": AUTO_SCALE,
        "columns": [],
        "params": {"exclude": list(exclude)},
        "enabled": True,
    }


def auto_non_negative_step() -> dict[str, Any]:
    return {
        "id": AUTO_NON_NEGATIVE,
        "type": AUTO_NON_NEGATIVE,
        "columns": [],
        "params": {},
        "enabled": True,
    }


def is_auto_step(step: dict[str, Any]) -> bool:
    return isinstance(step, dict) and step.get("type") in AUTO_TYPES


def auto_stages(steps: list[dict[str, Any]]) -> list[tuple[str, Any]]:
    """The pipeline stages for the internal steps in ``steps``."""
    stages: list[tuple[str, Any]] = []
    for step in steps:
        if step.get("type") == AUTO_SCALE:
            exclude = tuple((step.get("params") or {}).get("exclude") or ())
            stages.append((AUTO_SCALE_STEP_NAME, AutoScaler(exclude=exclude)))
        elif step.get("type") == AUTO_NON_NEGATIVE:
            stages.append((AUTO_NON_NEGATIVE_STEP_NAME, NonNegativeShift()))
    return stages


# -------------------------------------------------------------- resolution


@dataclass
class RecipeResolution:
    """The steps one model trains with, and why."""

    mode: str
    name: str
    steps: list[dict[str, Any]]
    variant_id: str | None = None
    notes: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "variant_id": self.variant_id,
            "name": self.name,
            "steps": self.steps,
            "auto_notes": self.notes,
        }


def _enabled(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [s for s in steps if s.get("enabled", True)]


def scaled_columns(steps: list[dict[str, Any]]) -> list[str]:
    """Names (as they stand after ``steps``) of the columns a user step scaled."""
    cols: list[str] = []
    for step in _enabled(steps):
        kind = canonical_step_type(step["type"])
        selected = list(step.get("columns") or [])
        params = step.get("params") or {}
        if kind in _DROPPABLE:
            cols += [c for c in selected if c not in cols]
        elif kind == "rename_columns":
            mapping = dict(params.get("mapping") or {})
            cols = [mapping.get(c, c) if c in selected else c for c in cols]
        elif kind == "drop_columns":
            cols = [c for c in cols if c not in selected]
        elif kind == "pca":
            cols = [c for c in cols if c not in selected]
            cols += [f"pca{i}" for i in range(int(params.get("n_components", 2)))]
    return list(dict.fromkeys(cols))


def _depended_on(steps: list[dict[str, Any]], index: int) -> bool:
    """Whether a step after ``steps[index]`` needs its columns scaled."""
    names = set(steps[index].get("columns") or [])
    for later in steps[index + 1 :]:
        if not later.get("enabled", True):
            continue
        kind = canonical_step_type(later["type"])
        selected = set(later.get("columns") or [])
        if kind == "rename_columns":
            mapping = dict((later.get("params") or {}).get("mapping") or {})
            names = {mapping.get(c, c) if c in selected else c for c in names}
        elif kind == "drop_columns":
            names -= selected
        elif names & selected and kind not in _DROPPABLE:
            return True
    return False


def resolve_recipe(
    task: TaskType,
    model_id: str,
    steps: list[dict[str, Any]],
    recipe: dict[str, Any] | None = None,
    variants: list[dict[str, Any]] | None = None,
) -> RecipeResolution:
    """The steps ``model_id`` trains with under ``recipe`` (see module docs)."""
    from pycaret.api.traits import algorithm_traits

    spec = recipe or {}
    mode = spec.get("mode", "base")
    if mode not in RECIPE_MODES:
        raise RecipeError(
            "recipe_mode_invalid",
            f"recipe mode must be one of {list(RECIPE_MODES)}, got {mode!r}",
            mode=str(mode),
        )
    steps = list(steps or [])
    if task == TaskType.TIME_SERIES or mode == "base":
        return RecipeResolution("base", "Base", steps)
    if mode == "custom":
        variant_id = spec.get("variant_id")
        found = next((v for v in (variants or []) if v.get("id") == variant_id), None)
        if found is None:
            raise RecipeError(
                "recipe_variant_not_found",
                f"recipe variant {variant_id!r} does not exist",
                variant_id=str(variant_id),
            )
        return RecipeResolution(
            "custom",
            str(found.get("name") or variant_id),
            list(found.get("steps") or []),
            variant_id=str(variant_id),
        )

    traits = algorithm_traits(task, model_id)
    out = list(steps)
    notes: list[dict[str, Any]] = []
    if traits.tree_based:
        dropped = [
            s["id"]
            for i, s in enumerate(steps)
            if s.get("enabled", True)
            and canonical_step_type(s["type"]) in _DROPPABLE
            and not _depended_on(steps, i)
        ]
        if dropped:
            out = [s for s in steps if s["id"] not in dropped]
            notes.append({"code": "recipe_scaling_dropped", "params": {"steps": dropped}})
    elif traits.needs_non_negative:
        out.append(auto_non_negative_step())
        notes.append({"code": "recipe_non_negative_added", "params": {"reason": traits.reason}})
    elif traits.scale_sensitive:
        out.append(auto_scale_step(scaled_columns(steps)))
        notes.append({"code": "recipe_scaling_added", "params": {"reason": traits.reason}})
    if not notes:
        notes.append({"code": "recipe_base_used", "params": {}})
    return RecipeResolution("auto", "Automatic", out, notes=notes)


# ----------------------------------------------------------- what was applied


def describe_fitted(pipeline: Any, steps: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Every transformation of a fitted compiled recipe, in order."""
    from pycaret.steps.auto_impute import INPUT_STEP_NAME
    from pycaret.steps.compiler import AUTO_PREP_STEP

    types = {s.get("id"): s.get("type") for s in steps or []}
    out: list[dict[str, Any]] = []
    for name, stage in pipeline.steps:
        if name == INPUT_STEP_NAME:
            filled = [str(c) for c, v in getattr(stage, "fill_values_", {}).items()]
            out.append({"kind": "fill_missing", "columns": filled})
        elif name == AUTO_PREP_STEP:
            out.append({"kind": "auto_prepare", "notes": list(getattr(stage, "notes_", []))})
        elif name == AUTO_SCALE_STEP_NAME:
            out.append({"kind": "auto_scale", "columns": list(stage.scaled_columns_)})
        elif name == AUTO_NON_NEGATIVE_STEP_NAME:
            out.append({"kind": "auto_non_negative", "columns": list(stage.shifted_columns_)})
        elif name in types:
            cols = []
            for tname, _t, tcols in getattr(stage, "transformers_", []):
                if tname == name and isinstance(tcols, list):
                    cols = [str(c) for c in tcols]
            out.append(
                {"kind": "step", "step_id": name, "type": str(types[name]), "columns": cols}
            )
    return out


def _output_sources(
    transformer: Any, cols: list[str], sources: dict[str, list[str]]
) -> dict[str, list[str]]:
    from pycaret.steps.structural import _RenameColumnsTransformer

    try:
        names = [str(n) for n in transformer.get_feature_names_out(cols)]
    except Exception:  # noqa: BLE001 - opaque transformer: treat as unchanged
        names = list(cols)
    union = list(dict.fromkeys(s for c in cols for s in sources.get(c, [c])))
    out: dict[str, list[str]] = {}
    mapping = transformer.mapping if isinstance(transformer, _RenameColumnsTransformer) else None
    for n in names:
        if n in cols:
            out[n] = list(sources.get(n, [n]))
        elif mapping is not None:
            origin = next((c for c in cols if mapping.get(c, c) == n), None)
            out[n] = list(sources.get(origin, [origin])) if origin else union
        else:
            parents = sorted((c for c in cols if n.startswith(f"{c}_")), key=len, reverse=True)
            out[n] = list(sources.get(parents[0], [parents[0]])) if parents else union
    return out


def feature_sources(pipeline: Any, input_columns: list[str]) -> dict[str, list[str]]:
    """For each column the model sees, the original columns it came from."""
    from pycaret.steps.autoprep import AutoFeaturePrep
    from sklearn.compose import ColumnTransformer

    sources: dict[str, list[str]] = {str(c): [str(c)] for c in input_columns}
    for _name, stage in pipeline.steps:
        if isinstance(stage, ColumnTransformer):
            nxt: dict[str, list[str]] = {}
            used: set[str] = set()
            for tname, trans, cols in stage.transformers_:
                if tname == "remainder" or not isinstance(cols, list):
                    continue
                cols = [str(c) for c in cols]
                used.update(cols)
                if isinstance(trans, str):
                    if trans == "passthrough":
                        nxt.update({c: list(sources.get(c, [c])) for c in cols})
                    continue
                nxt.update(_output_sources(trans, cols, sources))
            for c in getattr(stage, "feature_names_in_", []):
                if str(c) not in used:
                    nxt[str(c)] = list(sources.get(str(c), [str(c)]))
            sources = nxt
        elif isinstance(stage, AutoFeaturePrep):
            nxt = {}
            for c, action, info in stage._plan:
                if action == "drop":
                    continue
                origin = list(sources.get(str(c), [str(c)]))
                if action == "date":
                    for part in info:
                        nxt[f"{c}_{part}"] = origin
                else:
                    nxt[str(c)] = origin
            sources = nxt
    return sources
