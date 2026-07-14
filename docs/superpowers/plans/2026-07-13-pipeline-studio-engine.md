# Pipeline Studio — Engine & Data Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a new, additive `PipelineSpec` entity (ordered, column-scoped transform steps + model selection) with an engine-side introspectable step catalog, a compiler that turns steps into a real `sklearn.pipeline.Pipeline`, and backend CRUD/validate/execute endpoints — reusing the existing `Run`/`Trial` dispatch machinery untouched in its decomposition logic.

**Architecture:** The engine gains a `pycaret/steps/` sub-package (registry + ~25 transform types + a compiler), mirroring the existing `ModelCard`/`ParameterCard` introspection pattern. The backend gains a `pipeline_specs` table (FK'd to a backing `Experiment`, reusing the existing Experiment-creation path) and a new router. Execution flows through the *existing* `dispatch_run()` (`services/api/pycaret_server/runs/dispatch.py`) and `RunOrchestrator`/`execute_trial_job()` (`services/api/pycaret_server/runs/orchestrator.py`), which gain one new optional field each to carry compiled preprocessing instead of `setup()` flags.

**Tech Stack:** Python 3.13, scikit-learn (ColumnTransformer/Pipeline composition), SQLAlchemy 2.0 declarative + Alembic, FastAPI + Pydantic, pytest.

## Global Constraints

- No upper-bound version pins on numpy/pandas/sklearn/scipy/joblib (AGENTS.md).
- Absolute imports only inside `pycaret/` and `pycaret_server/`; no star imports; lazy-import heavy optional deps inside the function that needs them (AGENTS.md).
- Type hints everywhere on new code; `from __future__ import annotations` at the top of every new module.
- Every public engine verb/dataclass follows the existing typed-result convention — no bare dicts/DataFrames from public API surfaces.
- Do not modify `docs/revamp/` (requires explicit user approval per `CLAUDE.md`).
- Do not modify `LICENSE`, any `version = …` in `pyproject.toml`, or push directly to `main`.
- The classic `Experiment.setup_params` flow, and every existing test that exercises it, must keep passing unmodified — every change in this plan is additive (new tables, new optional fields, new branches that no-op when unused).
- New top-level dependencies must be logged in `docs/revamp/DECISIONS.md` — this plan introduces **none** (the "embeddings" step reuses `TfidfVectorizer` + `TruncatedSVD`, both already transitive via scikit-learn).

## Implementation note vs. the spec

The design spec (`docs/superpowers/specs/2026-07-12-pipeline-studio-engine-design.md`) described "one touchpoint inside `RunOrchestrator`." Having now read the actual dispatch code, execution is decomposed across `dispatch.py::dispatch_run` (persists the `Run` + spawns `Trial`/`Job` rows) and `orchestrator.py` (`RunSpec`, `_build_experiment`, `execute_trial_job`, which workers — in-process or Redis — actually run). Both `Run.experiment_id` and `Trial.experiment_id` are `NOT NULL` in the current schema, so a `PipelineSpec` cannot stand fully apart from `Experiment` — it references a backing `Experiment` row (created via the *existing* experiment-creation service) whose `setup_params` stays `{}`. This keeps the "additive, reuse existing machinery" property from the spec; it just spans two existing files instead of one. Nothing here changes a decision the user made in brainstorming — it's a grounding correction found while reading the real dispatch path.

---

### Task 1: Engine — `StepCard` + step registry scaffold

**Files:**
- Modify: `packages/engine/pycaret/api/cards.py`
- Create: `packages/engine/pycaret/steps/__init__.py`
- Create: `packages/engine/pycaret/steps/base.py`
- Test: `packages/engine/tests/test_steps_registry.py`

**Interfaces:**
- Produces: `StepCard` (frozen dataclass, `.to_dict()`) in `pycaret/api/cards.py`, alongside `ModelCard`/`ParameterCard`.
- Produces: `pycaret.steps.base.TransformStep` (ABC), `pycaret.steps.base.register_step(step_cls)` (class decorator), `pycaret.steps.base.STEP_REGISTRY: dict[str, type[TransformStep]]`, `pycaret.steps.base.get_step(step_id: str) -> type[TransformStep]`.
- Consumes: `ParameterCard`, `ParameterKind` from `pycaret/api/cards.py` (already exist).

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_steps_registry.py
from __future__ import annotations

import pytest


def test_step_card_to_dict_round_trips_json():
    from pycaret.api.cards import ParameterCard, ParameterKind, StepCard

    card = StepCard(
        id="standard_scaler",
        name="Standard Scaler",
        category="scaling",
        description="Zero mean, unit variance.",
        applicable_dtypes=["numeric"],
        param_schema=[
            ParameterCard(name="with_mean", kind=ParameterKind.BOOL, default=True),
        ],
    )
    d = card.to_dict()
    assert d["id"] == "standard_scaler"
    assert d["param_schema"][0]["kind"] == "bool"
    import json

    json.dumps(d)  # must not raise


def test_register_step_and_get_step():
    from pycaret.steps.base import STEP_REGISTRY, TransformStep, get_step, register_step

    @register_step
    class _DummyStep(TransformStep):
        id = "dummy_step_for_test"
        name = "Dummy"
        category = "structural"
        applicable_dtypes = ["any"]

        @classmethod
        def param_schema(cls):
            return []

        @classmethod
        def build(cls, params):
            return "passthrough"

    assert "dummy_step_for_test" in STEP_REGISTRY
    assert get_step("dummy_step_for_test") is _DummyStep

    with pytest.raises(KeyError):
        get_step("does_not_exist")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_steps_registry.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'pycaret.steps'` (and `ImportError: cannot import name 'StepCard'`).

- [ ] **Step 3: Write minimal implementation**

Append to `packages/engine/pycaret/api/cards.py` (after `MetricCard`):

```python
@dataclass(frozen=True)
class StepCard:
    """Describes one registered Pipeline Studio transform step type.

    Attributes
    ----------
    id : str
        Registry key (e.g. "standard_scaler").
    name : str
        Human-readable name.
    category : str
        One of: structural, imputation, scaling, encoding, dimensionality,
        feature_selection, outliers, datetime, text.
    description : str
    applicable_dtypes : list[str]
        Column kinds this step may legally act on: any of "numeric",
        "categorical", "datetime", "text", "boolean", or "any".
    param_schema : list[ParameterCard]
        Parameters this step's `build()` accepts.
    changes_columns : bool
        True if this step adds/removes/renames columns (vs. only
        changing values in place). Drives schema simulation.
    """

    id: str
    name: str
    category: str
    description: str = ""
    applicable_dtypes: list[str] = field(default_factory=lambda: ["any"])
    param_schema: list[ParameterCard] = field(default_factory=list)
    changes_columns: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["param_schema"] = [p.to_dict() for p in self.param_schema]
        return d
```

Create `packages/engine/pycaret/steps/__init__.py`:

```python
"""Pipeline Studio transform-step catalog.

Importing this package registers every built-in step type (see
``base.STEP_REGISTRY``). Sub-modules are imported for their
registration side effects only — nothing else should import from
them directly; use ``pycaret.steps.base.get_step`` /
``pycaret.api.describe.list_steps``.
"""

from __future__ import annotations

from pycaret.steps import (  # noqa: F401
    structural,
    imputation,
    scaling,
    encoding,
    dimensionality,
    outliers,
    datetime_features,
    text,
)
from pycaret.steps.base import STEP_REGISTRY, TransformStep, get_step, register_step

__all__ = ["STEP_REGISTRY", "TransformStep", "get_step", "register_step"]
```

Create `packages/engine/pycaret/steps/base.py`:

```python
"""Step registry — the extension point for the Pipeline Studio catalog.

Registering a new transform type is: subclass ``TransformStep``, apply
``@register_step``. No other file needs to change — ``list_steps()``
(``pycaret/api/describe.py``) and the compiler
(``pycaret/steps/compiler.py``) both read off ``STEP_REGISTRY``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from pycaret.api.cards import ParameterCard, StepCard

STEP_REGISTRY: dict[str, type["TransformStep"]] = {}


class TransformStep(ABC):
    """Base class for one Pipeline Studio transform-step type.

    Subclasses are never instantiated by user code — they're a bundle
    of class-level metadata + a ``build()`` factory. The compiler calls
    ``build(params)`` to get a real sklearn-compatible transformer (or
    the strings ``"passthrough"`` / ``"drop"``), which it then wraps in
    a ``ColumnTransformer`` scoped to the step's selected columns.
    """

    id: ClassVar[str]
    name: ClassVar[str]
    category: ClassVar[str]
    description: ClassVar[str] = ""
    applicable_dtypes: ClassVar[list[str]] = ["any"]
    changes_columns: ClassVar[bool] = False

    @classmethod
    @abstractmethod
    def param_schema(cls) -> list[ParameterCard]:
        """Describe this step's configurable parameters."""

    @classmethod
    @abstractmethod
    def build(cls, params: dict[str, Any]) -> Any:
        """Return a fit-able sklearn-compatible transformer for ``params``,
        or the sklearn shorthand strings ``"passthrough"`` / ``"drop"``."""

    @classmethod
    def to_card(cls) -> StepCard:
        return StepCard(
            id=cls.id,
            name=cls.name,
            category=cls.category,
            description=cls.description,
            applicable_dtypes=list(cls.applicable_dtypes),
            param_schema=cls.param_schema(),
            changes_columns=cls.changes_columns,
        )


def register_step(step_cls: type[TransformStep]) -> type[TransformStep]:
    """Class decorator: registers ``step_cls`` under ``step_cls.id``."""
    if step_cls.id in STEP_REGISTRY:
        raise ValueError(f"step id {step_cls.id!r} already registered")
    STEP_REGISTRY[step_cls.id] = step_cls
    return step_cls


def get_step(step_id: str) -> type[TransformStep]:
    """Look up a registered step class by id. Raises ``KeyError`` if unknown."""
    try:
        return STEP_REGISTRY[step_id]
    except KeyError:
        raise KeyError(
            f"unknown step type {step_id!r}; registered types: {sorted(STEP_REGISTRY)}"
        ) from None
```

Note: `field` and `Any` must already be imported at the top of `cards.py` (they are — `field` is used by `ModelCard`, `Any` by all cards).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_steps_registry.py -v`
Expected: PASS (2 tests). Note: `pycaret/steps/__init__.py` imports 7 sub-modules that don't exist yet (`structural`, `imputation`, etc.) — create them as empty stub files (`"""Structural transform steps."""` + nothing else) for now so the import in `__init__.py` doesn't fail; Tasks 2-8 fill them in.

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/api/cards.py packages/engine/pycaret/steps/ packages/engine/tests/test_steps_registry.py
git commit -m "feat(engine): add StepCard + Pipeline Studio step registry scaffold"
```

---

### Task 2: Engine — structural + imputation steps

**Files:**
- Modify: `packages/engine/pycaret/steps/structural.py`
- Modify: `packages/engine/pycaret/steps/imputation.py`
- Test: `packages/engine/tests/test_steps_structural_imputation.py`

**Interfaces:**
- Consumes: `TransformStep`, `register_step` from Task 1.
- Produces: registers step ids `drop_columns`, `rename_columns`, `change_dtype`, `imputation` in `STEP_REGISTRY`.

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_steps_structural_imputation.py
from __future__ import annotations

import pandas as pd
import pytest


@pytest.fixture
def df():
    return pd.DataFrame(
        {
            "Edad": [25, None, 40, 35],
            "Ciudad": ["A", "B", None, "A"],
            "Precio": [10.0, 20.0, 30.0, 40.0],
        }
    )


def test_drop_columns_build_returns_sklearn_drop_shorthand():
    from pycaret.steps.base import get_step

    step = get_step("drop_columns")
    assert step.build({}) == "drop"


def test_rename_columns_transforms_and_reports_names(df):
    from pycaret.steps.base import get_step

    step = get_step("rename_columns")
    tr = step.build({"mapping": {"Edad": "Age"}})
    tr.fit(df[["Edad"]])
    out = tr.transform(df[["Edad"]])
    assert list(out.columns) == ["Age"]
    assert tr.get_feature_names_out(["Edad"]) == ["Age"]


def test_change_dtype_casts_column(df):
    from pycaret.steps.base import get_step

    step = get_step("change_dtype")
    tr = step.build({"dtype": "str"})
    tr.fit(df[["Edad"]])
    out = tr.transform(df[["Edad"]])
    assert out["Edad"].dtype == object


def test_imputation_simple_mean_fills_numeric(df):
    from pycaret.steps.base import get_step

    step = get_step("imputation")
    tr = step.build({"strategy": "mean"})
    tr.fit(df[["Edad"]])
    out = tr.transform(df[["Edad"]])
    assert not pd.isna(out).any().any()


def test_imputation_registers_all_expected_param_choices():
    from pycaret.steps.base import get_step

    schema = get_step("imputation").param_schema()
    strategy_param = next(p for p in schema if p.name == "strategy")
    assert set(strategy_param.choices) == {"mean", "median", "most_frequent", "constant"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_steps_structural_imputation.py -v`
Expected: FAIL — `KeyError: unknown step type 'drop_columns'`.

- [ ] **Step 3: Write minimal implementation**

`packages/engine/pycaret/steps/structural.py`:

```python
"""Structural transform steps: drop / rename / change dtype."""

from __future__ import annotations

from typing import Any

from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


@register_step
class DropColumnsStep(TransformStep):
    id = "drop_columns"
    name = "Drop columns"
    category = "structural"
    description = "Removes the selected columns entirely."
    applicable_dtypes = ["any"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> str:
        return "drop"


class _RenameColumnsTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, mapping: dict[str, str]) -> None:
        self.mapping = mapping

    def fit(self, X, y=None):  # noqa: N803
        return self

    def transform(self, X):  # noqa: N803
        return X.rename(columns=self.mapping)

    def get_feature_names_out(self, input_features=None) -> list[str]:
        cols = list(input_features) if input_features is not None else []
        return [self.mapping.get(c, c) for c in cols]


@register_step
class RenameColumnsStep(TransformStep):
    id = "rename_columns"
    name = "Rename columns"
    category = "structural"
    description = "Renames the selected columns per an old->new mapping."
    applicable_dtypes = ["any"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="mapping",
                kind=ParameterKind.UNKNOWN,
                default={},
                description="Old name -> new name mapping.",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _RenameColumnsTransformer:
        return _RenameColumnsTransformer(mapping=dict(params.get("mapping") or {}))


class _ChangeDtypeTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, dtype: str) -> None:
        self.dtype = dtype

    def fit(self, X, y=None):  # noqa: N803
        return self

    def transform(self, X):  # noqa: N803
        return X.astype(self.dtype)

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return list(input_features) if input_features is not None else []


@register_step
class ChangeDtypeStep(TransformStep):
    id = "change_dtype"
    name = "Change data type"
    category = "structural"
    description = "Casts the selected columns to a target dtype."
    applicable_dtypes = ["any"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="dtype",
                kind=ParameterKind.ENUM,
                default="str",
                choices=["str", "float", "int", "category", "bool"],
                description="Target pandas/numpy dtype name.",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _ChangeDtypeTransformer:
        return _ChangeDtypeTransformer(dtype=str(params.get("dtype", "str")))
```

`packages/engine/pycaret/steps/imputation.py`:

```python
"""Missing-value imputation step."""

from __future__ import annotations

from typing import Any

from sklearn.impute import SimpleImputer

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


@register_step
class ImputationStep(TransformStep):
    id = "imputation"
    name = "Imputation"
    category = "imputation"
    description = "Fills missing values using the selected strategy."
    applicable_dtypes = ["numeric", "categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="strategy",
                kind=ParameterKind.ENUM,
                default="mean",
                choices=["mean", "median", "most_frequent", "constant"],
                description="Imputation strategy (sklearn SimpleImputer).",
                required=True,
            ),
            ParameterCard(
                name="fill_value",
                kind=ParameterKind.STRING,
                default=None,
                description="Value used when strategy='constant'.",
            ),
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> SimpleImputer:
        strategy = params.get("strategy", "mean")
        fill_value = params.get("fill_value")
        kwargs: dict[str, Any] = {"strategy": strategy}
        if strategy == "constant":
            kwargs["fill_value"] = fill_value
        return SimpleImputer(**kwargs)
```

Add `ParameterKind.UNKNOWN` usage is already available (it exists per Task 1 read of `cards.py`).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_steps_structural_imputation.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/steps/structural.py packages/engine/pycaret/steps/imputation.py packages/engine/tests/test_steps_structural_imputation.py
git commit -m "feat(engine): add structural + imputation Pipeline Studio steps"
```

---

### Task 3: Engine — scaling and value-transform steps

**Files:**
- Modify: `packages/engine/pycaret/steps/scaling.py`
- Test: `packages/engine/tests/test_steps_scaling.py`

**Interfaces:**
- Produces: registers `standard_scaler`, `minmax_scaler`, `robust_scaler`, `maxabs_scaler`, `normalizer`, `quantile_transformer`, `power_transformer` (param `method`: `yeo-johnson`|`box-cox`), `log_transform` in `STEP_REGISTRY`.

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_steps_scaling.py
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret.steps.base import get_step

SCALER_IDS = [
    "standard_scaler",
    "minmax_scaler",
    "robust_scaler",
    "maxabs_scaler",
    "normalizer",
    "quantile_transformer",
]


@pytest.fixture
def numeric_df():
    return pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0, 5.0], "y": [10.0, 20.0, 30.0, 40.0, 50.0]})


@pytest.mark.parametrize("step_id", SCALER_IDS)
def test_scaler_fits_and_transforms(step_id, numeric_df):
    step = get_step(step_id)
    tr = step.build({})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    assert out.shape == numeric_df.shape


def test_power_transformer_yeo_johnson_handles_negatives(numeric_df):
    step = get_step("power_transformer")
    df = numeric_df.copy()
    df["x"] = df["x"] - 3  # introduce negatives
    tr = step.build({"method": "yeo-johnson"})
    tr.fit(df)
    out = tr.transform(df)
    assert not np.isnan(out).any()


def test_log_transform_requires_positive_values(numeric_df):
    step = get_step("log_transform")
    tr = step.build({})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    assert np.allclose(np.asarray(out)[:, 0], np.log1p(numeric_df["x"].to_numpy()))


def test_all_scaling_steps_registered_with_param_schema():
    for step_id in [*SCALER_IDS, "power_transformer", "log_transform"]:
        card = get_step(step_id).to_card()
        assert card.category == "scaling"
        assert card.applicable_dtypes == ["numeric"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_steps_scaling.py -v`
Expected: FAIL — `KeyError: unknown step type 'standard_scaler'`.

- [ ] **Step 3: Write minimal implementation**

`packages/engine/pycaret/steps/scaling.py`:

```python
"""Scaling and value-transform steps."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.preprocessing import (
    MaxAbsScaler,
    MinMaxScaler,
    Normalizer,
    PowerTransformer,
    QuantileTransformer,
    RobustScaler,
    StandardScaler,
)

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


def _numeric_scaling_step(step_id: str, name: str, description: str, cls):
    @register_step
    class _Step(TransformStep):
        id = step_id
        name = name  # noqa: A003
        category = "scaling"
        description = description
        applicable_dtypes = ["numeric"]
        changes_columns = False

        @classmethod
        def param_schema(cls_inner) -> list[ParameterCard]:
            return []

        @classmethod
        def build(cls_inner, params: dict[str, Any]):
            return cls()

    _Step.__name__ = f"{step_id.title().replace('_', '')}Step"
    return _Step


standard_scaler_step = _numeric_scaling_step(
    "standard_scaler", "Standard Scaler", "Zero mean, unit variance.", StandardScaler
)
minmax_scaler_step = _numeric_scaling_step(
    "minmax_scaler", "Min-Max Scaler", "Scales to a [0, 1] range.", MinMaxScaler
)
robust_scaler_step = _numeric_scaling_step(
    "robust_scaler",
    "Robust Scaler",
    "Scales using median/IQR — robust to outliers.",
    RobustScaler,
)
maxabs_scaler_step = _numeric_scaling_step(
    "maxabs_scaler", "MaxAbs Scaler", "Scales by the maximum absolute value.", MaxAbsScaler
)
normalizer_step = _numeric_scaling_step(
    "normalizer", "Normalizer", "Scales each row to unit norm.", Normalizer
)
quantile_transformer_step = _numeric_scaling_step(
    "quantile_transformer",
    "Quantile Transformer",
    "Maps values to a uniform (or normal) distribution.",
    QuantileTransformer,
)


@register_step
class PowerTransformerStep(TransformStep):
    id = "power_transformer"
    name = "Power Transformer"
    category = "scaling"
    description = "Box-Cox (positive-only) or Yeo-Johnson (handles negatives)."
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="method",
                kind=ParameterKind.ENUM,
                default="yeo-johnson",
                choices=["yeo-johnson", "box-cox"],
                description="box-cox requires strictly positive values.",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> PowerTransformer:
        return PowerTransformer(method=params.get("method", "yeo-johnson"))


class _Log1pTransformer(BaseEstimator, TransformerMixin):
    def fit(self, X, y=None):  # noqa: N803
        return self

    def transform(self, X):  # noqa: N803
        return np.log1p(np.asarray(X, dtype=float))

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return list(input_features) if input_features is not None else []


@register_step
class LogTransformStep(TransformStep):
    id = "log_transform"
    name = "Log Transform"
    category = "scaling"
    description = "log1p transform — requires values > -1."
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> _Log1pTransformer:
        return _Log1pTransformer()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_steps_scaling.py -v`
Expected: PASS (9 tests, 6 parametrized + 3).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/steps/scaling.py packages/engine/tests/test_steps_scaling.py
git commit -m "feat(engine): add scaling and value-transform Pipeline Studio steps"
```

---

### Task 4: Engine — encoding steps

**Files:**
- Modify: `packages/engine/pycaret/steps/encoding.py`
- Test: `packages/engine/tests/test_steps_encoding.py`

**Interfaces:**
- Produces: registers `one_hot_encoding`, `ordinal_encoding`, `label_encoding`, `frequency_encoding`, `target_encoding`, `binary_encoding`.

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_steps_encoding.py
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret.steps.base import get_step


@pytest.fixture
def cat_df():
    return pd.DataFrame({"Ciudad": ["A", "B", "A", "C", "B", "A"]})


@pytest.fixture
def target():
    return pd.Series([1, 0, 1, 0, 0, 1], name="y")


def test_one_hot_encoding_expands_columns(cat_df):
    step = get_step("one_hot_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = tr.transform(cat_df)
    assert np.asarray(out).shape[1] == 3  # A, B, C


def test_ordinal_encoding_returns_single_int_column(cat_df):
    step = get_step("ordinal_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = tr.transform(cat_df)
    assert np.asarray(out).shape[1] == 1


def test_label_encoding_is_integer_coded(cat_df):
    step = get_step("label_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = np.asarray(tr.transform(cat_df))
    assert set(np.unique(out)) <= {0.0, 1.0, 2.0}


def test_frequency_encoding_maps_to_counts(cat_df):
    step = get_step("frequency_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = np.asarray(tr.transform(cat_df)).ravel()
    # "A" appears 3 times out of 6 rows -> 0.5
    assert out[0] == pytest.approx(0.5)


def test_target_encoding_uses_y_mean_per_category(cat_df, target):
    step = get_step("target_encoding")
    tr = step.build({"smoothing": 0.0})
    tr.fit(cat_df, target)
    out = np.asarray(tr.transform(cat_df)).ravel()
    # category "A" rows (idx 0, 2, 5) -> target mean 1.0
    assert out[0] == pytest.approx(1.0)


def test_binary_encoding_produces_log2_columns(cat_df):
    step = get_step("binary_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = np.asarray(tr.transform(cat_df))
    # 3 categories -> ceil(log2(3)) = 2 binary columns
    assert out.shape[1] == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_steps_encoding.py -v`
Expected: FAIL — `KeyError: unknown step type 'one_hot_encoding'`.

- [ ] **Step 3: Write minimal implementation**

`packages/engine/pycaret/steps/encoding.py`:

```python
"""Categorical encoding steps."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder

from pycaret.api.cards import ParameterCard
from pycaret.steps.base import TransformStep, register_step


@register_step
class OneHotEncodingStep(TransformStep):
    id = "one_hot_encoding"
    name = "One-Hot Encoding"
    category = "encoding"
    description = "One column per category; recommended for low cardinality."
    applicable_dtypes = ["categorical"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> OneHotEncoder:
        return OneHotEncoder(sparse_output=False, handle_unknown="ignore")


@register_step
class OrdinalEncodingStep(TransformStep):
    id = "ordinal_encoding"
    name = "Ordinal Encoding"
    category = "encoding"
    description = "Integer-codes categories in the order they're first seen."
    applicable_dtypes = ["categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> OrdinalEncoder:
        return OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)


@register_step
class LabelEncodingStep(TransformStep):
    id = "label_encoding"
    name = "Label Encoding"
    category = "encoding"
    description = (
        "Integer-codes each column independently. Computationally identical "
        "to Ordinal Encoding; kept as a separate catalog entry because users "
        "commonly reach for it by that name for feature (not target) columns."
    )
    applicable_dtypes = ["categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> OrdinalEncoder:
        return OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)


class _FrequencyEncodingTransformer(BaseEstimator, TransformerMixin):
    def fit(self, X, y=None):  # noqa: N803
        df = pd.DataFrame(X)
        n = len(df)
        self.freq_maps_: list[dict[Any, float]] = [
            (df[c].value_counts() / n).to_dict() for c in df.columns
        ]
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        out = np.zeros(df.shape, dtype=float)
        for i, c in enumerate(df.columns):
            out[:, i] = df[c].map(self.freq_maps_[i]).fillna(0.0).to_numpy()
        return out

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return list(input_features) if input_features is not None else []


@register_step
class FrequencyEncodingStep(TransformStep):
    id = "frequency_encoding"
    name = "Frequency Encoding"
    category = "encoding"
    description = "Replaces each category with its relative frequency in training data."
    applicable_dtypes = ["categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> _FrequencyEncodingTransformer:
        return _FrequencyEncodingTransformer()


class _TargetEncodingTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, smoothing: float = 10.0) -> None:
        self.smoothing = smoothing

    def fit(self, X, y=None):  # noqa: N803
        if y is None:
            raise ValueError("target_encoding requires y at fit time")
        df = pd.DataFrame(X)
        y_arr = pd.Series(np.asarray(y), index=df.index)
        self.global_mean_ = float(y_arr.mean())
        self.category_means_: list[dict[Any, float]] = []
        for c in df.columns:
            grouped = y_arr.groupby(df[c])
            counts = grouped.count()
            means = grouped.mean()
            smoothed = (counts * means + self.smoothing * self.global_mean_) / (
                counts + self.smoothing
            )
            self.category_means_.append(smoothed.to_dict())
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        out = np.full(df.shape, self.global_mean_, dtype=float)
        for i, c in enumerate(df.columns):
            out[:, i] = df[c].map(self.category_means_[i]).fillna(self.global_mean_).to_numpy()
        return out

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return list(input_features) if input_features is not None else []


@register_step
class TargetEncodingStep(TransformStep):
    id = "target_encoding"
    name = "Target Encoding"
    category = "encoding"
    description = "Replaces each category with a smoothed mean of the target."
    applicable_dtypes = ["categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="smoothing",
                kind="float",
                default=10.0,
                description="Higher values pull rare categories toward the global mean.",
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _TargetEncodingTransformer:
        return _TargetEncodingTransformer(smoothing=float(params.get("smoothing", 10.0)))


class _BinaryEncodingTransformer(BaseEstimator, TransformerMixin):
    """Ordinal-codes then expands to ceil(log2(n_categories)) binary columns."""

    def fit(self, X, y=None):  # noqa: N803
        df = pd.DataFrame(X)
        self.ordinal_ = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)
        self.ordinal_.fit(df)
        n_categories = max(len(cats) for cats in self.ordinal_.categories_)
        self.n_bits_ = max(1, math.ceil(math.log2(max(n_categories, 2))))
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        codes = self.ordinal_.transform(df).astype(int)
        n_rows, n_cols = codes.shape
        out = np.zeros((n_rows, n_cols * self.n_bits_), dtype=float)
        for col in range(n_cols):
            for bit in range(self.n_bits_):
                out[:, col * self.n_bits_ + bit] = (codes[:, col] >> bit) & 1
        return out

    def get_feature_names_out(self, input_features=None) -> list[str]:
        cols = list(input_features) if input_features is not None else []
        return [f"{c}_bit{b}" for c in cols for b in range(self.n_bits_)]


@register_step
class BinaryEncodingStep(TransformStep):
    id = "binary_encoding"
    name = "Binary Encoding"
    category = "encoding"
    description = "Ordinal-codes then represents each code in binary — fewer columns than One-Hot for high cardinality."
    applicable_dtypes = ["categorical"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> _BinaryEncodingTransformer:
        return _BinaryEncodingTransformer()
```

Note: `ParameterCard.kind` is typed `ParameterKind` but `ParameterKind` is a `StrEnum`, so passing the plain string `"float"` for `TargetEncodingStep`'s smoothing param works at runtime (StrEnum members compare equal to their string value) but for consistency import and use `ParameterKind.FLOAT` instead of the bare string. Fix before running: replace `kind="float"` with `kind=ParameterKind.FLOAT` and add `ParameterKind` to the imports (`from pycaret.api.cards import ParameterCard, ParameterKind`).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_steps_encoding.py -v`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/steps/encoding.py packages/engine/tests/test_steps_encoding.py
git commit -m "feat(engine): add categorical encoding Pipeline Studio steps"
```

---

### Task 5: Engine — dimensionality and feature-selection steps

**Files:**
- Modify: `packages/engine/pycaret/steps/dimensionality.py`
- Test: `packages/engine/tests/test_steps_dimensionality.py`

**Interfaces:**
- Produces: registers `pca`, `feature_selection`, `low_variance_removal`, `correlation_removal`.

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_steps_dimensionality.py
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret.steps.base import get_step


@pytest.fixture
def numeric_df():
    rng = np.random.default_rng(0)
    x1 = rng.normal(size=200)
    return pd.DataFrame(
        {
            "x1": x1,
            "x2": x1 * 2.0 + rng.normal(scale=0.01, size=200),  # near-duplicate of x1
            "x3": rng.normal(size=200),
            "constant": np.ones(200),
        }
    )


@pytest.fixture
def target():
    rng = np.random.default_rng(0)
    return pd.Series(rng.integers(0, 2, size=200), name="y")


def test_pca_reduces_to_n_components(numeric_df):
    step = get_step("pca")
    tr = step.build({"n_components": 2})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    assert np.asarray(out).shape[1] == 2


def test_low_variance_removal_drops_constant_column(numeric_df):
    step = get_step("low_variance_removal")
    tr = step.build({"threshold": 0.0})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    assert np.asarray(out).shape[1] == 3  # "constant" dropped


def test_correlation_removal_drops_one_of_correlated_pair(numeric_df):
    step = get_step("correlation_removal")
    tr = step.build({"threshold": 0.95})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    # x1/x2 are ~perfectly correlated; one of them should be dropped.
    assert np.asarray(out).shape[1] <= 3


def test_feature_selection_uses_target(numeric_df, target):
    step = get_step("feature_selection")
    tr = step.build({})
    tr.fit(numeric_df, target)
    out = tr.transform(numeric_df)
    assert np.asarray(out).shape[1] <= numeric_df.shape[1]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_steps_dimensionality.py -v`
Expected: FAIL — `KeyError: unknown step type 'pca'`.

- [ ] **Step 3: Write minimal implementation**

`packages/engine/pycaret/steps/dimensionality.py`:

```python
"""Dimensionality-reduction and feature-selection steps."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.decomposition import PCA
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.feature_selection import SelectFromModel, VarianceThreshold

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


@register_step
class PCAStep(TransformStep):
    id = "pca"
    name = "PCA"
    category = "dimensionality"
    description = "Projects numeric columns onto principal components."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="n_components",
                kind=ParameterKind.INT,
                default=2,
                minimum=1,
                description="Number of principal components to keep.",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> PCA:
        return PCA(n_components=int(params.get("n_components", 2)))


@register_step
class LowVarianceRemovalStep(TransformStep):
    id = "low_variance_removal"
    name = "Low-Variance Removal"
    category = "feature_selection"
    description = "Drops numeric columns whose variance is at or below a threshold."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="threshold", kind=ParameterKind.FLOAT, default=0.0, minimum=0.0
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> VarianceThreshold:
        return VarianceThreshold(threshold=float(params.get("threshold", 0.0)))


class _CorrelationRemovalTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, threshold: float = 0.95) -> None:
        self.threshold = threshold

    def fit(self, X, y=None):  # noqa: N803
        df = pd.DataFrame(X)
        corr = df.corr().abs()
        upper = corr.where(np.triu(np.ones(corr.shape), k=1).astype(bool))
        self.drop_cols_ = [c for c in upper.columns if (upper[c] > self.threshold).any()]
        self.keep_cols_ = [c for c in df.columns if c not in self.drop_cols_]
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        return df[self.keep_cols_]

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return list(self.keep_cols_)


@register_step
class CorrelationRemovalStep(TransformStep):
    id = "correlation_removal"
    name = "Correlation Removal"
    category = "feature_selection"
    description = "Drops one column from each pair whose absolute correlation exceeds a threshold."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="threshold", kind=ParameterKind.FLOAT, default=0.95, minimum=0.0, maximum=1.0
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _CorrelationRemovalTransformer:
        return _CorrelationRemovalTransformer(threshold=float(params.get("threshold", 0.95)))


@register_step
class FeatureSelectionStep(TransformStep):
    id = "feature_selection"
    name = "Feature Selection"
    category = "feature_selection"
    description = "Keeps features whose importance (from an ExtraTrees model) is above the median."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> SelectFromModel:
        estimator = ExtraTreesClassifier(n_estimators=100, random_state=0)
        return SelectFromModel(estimator, threshold="median")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_steps_dimensionality.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/steps/dimensionality.py packages/engine/tests/test_steps_dimensionality.py
git commit -m "feat(engine): add dimensionality/feature-selection Pipeline Studio steps"
```

---

### Task 6: Engine — outlier-treatment steps

**Files:**
- Modify: `packages/engine/pycaret/steps/outliers.py`
- Test: `packages/engine/tests/test_steps_outliers.py`

**Interfaces:**
- Produces: registers `winsorization`, `outlier_treatment`.

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_steps_outliers.py
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret.steps.base import get_step


@pytest.fixture
def df_with_outlier():
    return pd.DataFrame({"x": [10.0, 11.0, 12.0, 13.0, 1000.0]})


def test_winsorization_clips_extreme_values(df_with_outlier):
    step = get_step("winsorization")
    tr = step.build({"limits": 0.1})
    tr.fit(df_with_outlier)
    out = np.asarray(tr.transform(df_with_outlier)).ravel()
    assert out.max() < 1000.0


def test_outlier_treatment_iqr_clips_to_bounds(df_with_outlier):
    step = get_step("outlier_treatment")
    tr = step.build({"method": "clip"})
    tr.fit(df_with_outlier)
    out = np.asarray(tr.transform(df_with_outlier)).ravel()
    assert out.max() < 1000.0
    assert len(out) == len(df_with_outlier)  # clip keeps row count
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_steps_outliers.py -v`
Expected: FAIL — `KeyError: unknown step type 'winsorization'`.

- [ ] **Step 3: Write minimal implementation**

`packages/engine/pycaret/steps/outliers.py`:

```python
"""Outlier-treatment steps."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


class _WinsorizationTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, limits: float = 0.05) -> None:
        self.limits = limits

    def fit(self, X, y=None):  # noqa: N803
        df = pd.DataFrame(X)
        self.lower_ = df.quantile(self.limits)
        self.upper_ = df.quantile(1 - self.limits)
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        return df.clip(lower=self.lower_, upper=self.upper_, axis=1)

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return list(input_features) if input_features is not None else []


@register_step
class WinsorizationStep(TransformStep):
    id = "winsorization"
    name = "Winsorization"
    category = "outliers"
    description = "Clips values below/above the given lower/upper quantile."
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="limits", kind=ParameterKind.FLOAT, default=0.05, minimum=0.0, maximum=0.5
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _WinsorizationTransformer:
        return _WinsorizationTransformer(limits=float(params.get("limits", 0.05)))


class _OutlierTreatmentTransformer(BaseEstimator, TransformerMixin):
    """IQR-based outlier treatment. ``method='clip'`` clips to the IQR
    fence; ``method='remove'`` is intentionally NOT supported here — row
    removal can't be expressed inside a ``ColumnTransformer`` step (it
    would desync X/y row counts). Use the engine's existing
    ``remove_outliers`` experiment-level flag for row removal instead;
    this step only supports clipping.
    """

    def fit(self, X, y=None):  # noqa: N803
        df = pd.DataFrame(X)
        q1 = df.quantile(0.25)
        q3 = df.quantile(0.75)
        iqr = q3 - q1
        self.lower_ = q1 - 1.5 * iqr
        self.upper_ = q3 + 1.5 * iqr
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        return df.clip(lower=self.lower_, upper=self.upper_, axis=1)

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return list(input_features) if input_features is not None else []


@register_step
class OutlierTreatmentStep(TransformStep):
    id = "outlier_treatment"
    name = "Outlier Treatment"
    category = "outliers"
    description = "Clips values outside the 1.5*IQR fence."
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="method",
                kind=ParameterKind.ENUM,
                default="clip",
                choices=["clip"],
                description="Only 'clip' is supported at the column-step level.",
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _OutlierTreatmentTransformer:
        return _OutlierTreatmentTransformer()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_steps_outliers.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/steps/outliers.py packages/engine/tests/test_steps_outliers.py
git commit -m "feat(engine): add outlier-treatment Pipeline Studio steps"
```

---

### Task 7: Engine — datetime and cyclical steps

**Files:**
- Modify: `packages/engine/pycaret/steps/datetime_features.py`
- Test: `packages/engine/tests/test_steps_datetime.py`

**Interfaces:**
- Produces: registers `date_extraction`, `cyclical_encoding`.

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_steps_datetime.py
from __future__ import annotations

import pandas as pd
import pytest

from pycaret.steps.base import get_step


@pytest.fixture
def date_df():
    return pd.DataFrame({"fecha": pd.to_datetime(["2026-01-15", "2026-06-30", "2026-12-01"])})


def test_date_extraction_adds_year_month_day_dow(date_df):
    step = get_step("date_extraction")
    tr = step.build({"parts": ["year", "month", "day", "dayofweek"]})
    tr.fit(date_df)
    out = tr.transform(date_df)
    assert list(out.columns) == ["fecha_year", "fecha_month", "fecha_day", "fecha_dayofweek"]
    assert out["fecha_year"].tolist() == [2026, 2026, 2026]
    assert out["fecha_month"].tolist() == [1, 6, 12]


def test_cyclical_encoding_produces_sin_cos_pair(date_df):
    step = get_step("cyclical_encoding")
    months = pd.DataFrame({"month": date_df["fecha"].dt.month})
    tr = step.build({"period": 12})
    tr.fit(months)
    out = tr.transform(months)
    assert list(out.columns) == ["month_sin", "month_cos"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_steps_datetime.py -v`
Expected: FAIL — `KeyError: unknown step type 'date_extraction'`.

- [ ] **Step 3: Write minimal implementation**

`packages/engine/pycaret/steps/datetime_features.py`:

```python
"""Date-part extraction and cyclical-encoding steps."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step

_VALID_PARTS = ("year", "month", "day", "dayofweek", "hour", "quarter")


class _DateExtractionTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, parts: list[str] | None = None) -> None:
        self.parts = parts or ["year", "month", "day", "dayofweek"]

    def fit(self, X, y=None):  # noqa: N803
        self.columns_ = list(pd.DataFrame(X).columns)
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        out = {}
        for c in df.columns:
            dt = pd.to_datetime(df[c])
            for part in self.parts:
                out[f"{c}_{part}"] = getattr(dt.dt, part)
        return pd.DataFrame(out, index=df.index)

    def get_feature_names_out(self, input_features=None) -> list[str]:
        cols = list(input_features) if input_features is not None else self.columns_
        return [f"{c}_{part}" for c in cols for part in self.parts]


@register_step
class DateExtractionStep(TransformStep):
    id = "date_extraction"
    name = "Date Extraction"
    category = "datetime"
    description = "Derives year/month/day/dayofweek/hour/quarter columns from a datetime column."
    applicable_dtypes = ["datetime"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="parts",
                kind=ParameterKind.LIST,
                default=["year", "month", "day", "dayofweek"],
                choices=list(_VALID_PARTS),
                description="Which date parts to extract.",
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _DateExtractionTransformer:
        return _DateExtractionTransformer(parts=list(params.get("parts") or []))


class _CyclicalEncodingTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, period: float = 12.0) -> None:
        self.period = period

    def fit(self, X, y=None):  # noqa: N803
        self.columns_ = list(pd.DataFrame(X).columns)
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        out = {}
        for c in df.columns:
            radians = 2 * np.pi * df[c].astype(float) / self.period
            out[f"{c}_sin"] = np.sin(radians)
            out[f"{c}_cos"] = np.cos(radians)
        return pd.DataFrame(out, index=df.index)

    def get_feature_names_out(self, input_features=None) -> list[str]:
        cols = list(input_features) if input_features is not None else self.columns_
        return [f"{c}_{suffix}" for c in cols for suffix in ("sin", "cos")]


@register_step
class CyclicalEncodingStep(TransformStep):
    id = "cyclical_encoding"
    name = "Cyclical Variables"
    category = "datetime"
    description = "Encodes a periodic integer column (e.g. month, hour) as sin/cos pairs."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="period",
                kind=ParameterKind.FLOAT,
                default=12.0,
                description="The cycle length (12 for month, 24 for hour, 7 for day-of-week, ...).",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _CyclicalEncodingTransformer:
        return _CyclicalEncodingTransformer(period=float(params.get("period", 12.0)))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_steps_datetime.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/steps/datetime_features.py packages/engine/tests/test_steps_datetime.py
git commit -m "feat(engine): add date-extraction and cyclical-encoding Pipeline Studio steps"
```

---

### Task 8: Engine — text steps

**Files:**
- Modify: `packages/engine/pycaret/steps/text.py`
- Test: `packages/engine/tests/test_steps_text.py`

**Interfaces:**
- Produces: registers `tfidf`, `bag_of_words`, `embeddings`.
- Note: `embeddings` is implemented as `TfidfVectorizer` -> `TruncatedSVD` (a "lite" dense embedding), reusing only scikit-learn — no new dependency, per Global Constraints. If a real transformer-based embedding is wanted later, that's a separate, explicitly-approved dependency addition (log it in `docs/revamp/DECISIONS.md` per AGENTS.md when that happens).

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_steps_text.py
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret.steps.base import get_step


@pytest.fixture
def text_df():
    return pd.DataFrame(
        {
            "review": [
                "great product loved it",
                "terrible experience would not buy again",
                "average quality nothing special",
                "great value great quality",
            ]
        }
    )


def test_tfidf_produces_numeric_matrix(text_df):
    step = get_step("tfidf")
    tr = step.build({"max_features": 20})
    tr.fit(text_df["review"])
    out = tr.transform(text_df["review"])
    assert np.asarray(out.todense() if hasattr(out, "todense") else out).shape[0] == 4


def test_bag_of_words_counts_are_nonnegative_integers(text_df):
    step = get_step("bag_of_words")
    tr = step.build({"max_features": 20})
    tr.fit(text_df["review"])
    out = tr.transform(text_df["review"])
    arr = np.asarray(out.todense() if hasattr(out, "todense") else out)
    assert (arr >= 0).all()


def test_embeddings_produces_dense_fixed_width(text_df):
    step = get_step("embeddings")
    tr = step.build({"n_components": 2})
    tr.fit(text_df["review"])
    out = tr.transform(text_df["review"])
    assert np.asarray(out).shape == (4, 2)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_steps_text.py -v`
Expected: FAIL — `KeyError: unknown step type 'tfidf'`.

- [ ] **Step 3: Write minimal implementation**

`packages/engine/pycaret/steps/text.py`:

```python
"""Text-vectorization steps.

These steps operate on a single text column (as a 1-D input) rather
than a DataFrame slice, because sklearn's text vectorizers expect an
iterable of strings. The compiler (Task 10) special-cases ``category
== "text"`` steps to pass a squeezed Series instead of a DataFrame.
"""

from __future__ import annotations

from typing import Any

from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer
from sklearn.pipeline import Pipeline as SkPipeline

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


@register_step
class TfidfStep(TransformStep):
    id = "tfidf"
    name = "TF-IDF"
    category = "text"
    description = "Term-frequency / inverse-document-frequency vectorization."
    applicable_dtypes = ["text"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(name="max_features", kind=ParameterKind.INT, default=200, minimum=1)
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> TfidfVectorizer:
        return TfidfVectorizer(max_features=int(params.get("max_features", 200)))


@register_step
class BagOfWordsStep(TransformStep):
    id = "bag_of_words"
    name = "Bag of Words"
    category = "text"
    description = "Raw term-count vectorization."
    applicable_dtypes = ["text"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(name="max_features", kind=ParameterKind.INT, default=200, minimum=1)
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> CountVectorizer:
        return CountVectorizer(max_features=int(params.get("max_features", 200)))


@register_step
class EmbeddingsStep(TransformStep):
    id = "embeddings"
    name = "Embeddings (lite)"
    category = "text"
    description = (
        "Dense text embedding via TF-IDF + TruncatedSVD (a lightweight, "
        "dependency-free approximation — not a transformer-based embedding)."
    )
    applicable_dtypes = ["text"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(name="n_components", kind=ParameterKind.INT, default=50, minimum=1)
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> SkPipeline:
        n_components = int(params.get("n_components", 50))
        return SkPipeline(
            [
                ("tfidf", TfidfVectorizer(max_features=max(200, n_components * 4))),
                ("svd", TruncatedSVD(n_components=n_components, random_state=0)),
            ]
        )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_steps_text.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/steps/text.py packages/engine/tests/test_steps_text.py
git commit -m "feat(engine): add text-vectorization Pipeline Studio steps"
```

---

### Task 9: Engine — `list_steps()` / `describe_step()` introspection

**Files:**
- Modify: `packages/engine/pycaret/api/describe.py`
- Test: `packages/engine/tests/test_describe_steps.py`

**Interfaces:**
- Consumes: `STEP_REGISTRY` from `pycaret.steps.base` (Task 1), `pycaret.steps` package import (Tasks 2-8) so every step is registered.
- Produces: `pycaret.api.describe.list_steps() -> list[StepCard]`, `pycaret.api.describe.describe_step(step_id: str) -> StepCard`.

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_describe_steps.py
from __future__ import annotations

import pytest


def test_list_steps_includes_every_registered_type():
    from pycaret.api.describe import list_steps
    from pycaret.steps.base import STEP_REGISTRY

    cards = list_steps()
    assert {c.id for c in cards} == set(STEP_REGISTRY)
    assert len(cards) >= 24  # the full v1 catalog


def test_describe_step_returns_matching_card():
    from pycaret.api.describe import describe_step

    card = describe_step("standard_scaler")
    assert card.id == "standard_scaler"
    assert card.category == "scaling"


def test_describe_step_unknown_id_raises_key_error():
    from pycaret.api.describe import describe_step

    with pytest.raises(KeyError):
        describe_step("not_a_real_step")


def test_every_step_card_is_json_safe():
    import json

    from pycaret.api.describe import list_steps

    for card in list_steps():
        json.dumps(card.to_dict())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_describe_steps.py -v`
Expected: FAIL — `ImportError: cannot import name 'list_steps' from 'pycaret.api.describe'`.

- [ ] **Step 3: Write minimal implementation**

Append to `packages/engine/pycaret/api/describe.py` (near the existing `list_models`/`describe_model`, following the same style seen at lines 685-695):

```python
def list_steps() -> list[StepCard]:
    """Every registered Pipeline Studio transform-step type.

    Importing ``pycaret.steps`` registers the full built-in catalog as a
    side effect (see ``pycaret/steps/__init__.py``).
    """
    import pycaret.steps  # noqa: F401 — registers built-in steps
    from pycaret.steps.base import STEP_REGISTRY

    return [step_cls.to_card() for step_cls in STEP_REGISTRY.values()]


def describe_step(step_id: str) -> StepCard:
    """Describe one registered step type. Raises ``KeyError`` if unknown."""
    import pycaret.steps  # noqa: F401 — registers built-in steps
    from pycaret.steps.base import get_step

    return get_step(step_id).to_card()
```

Add `StepCard` to this file's existing import of card types from `pycaret.api.cards` (find the existing `from pycaret.api.cards import ModelCard, ...` line near the top and add `StepCard` to it).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_describe_steps.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/api/describe.py packages/engine/tests/test_describe_steps.py
git commit -m "feat(engine): expose list_steps/describe_step introspection for Pipeline Studio"
```

---

### Task 10: Engine — schema simulation + `compile_pipeline_spec` compiler

**Files:**
- Create: `packages/engine/pycaret/steps/compiler.py`
- Test: `packages/engine/tests/test_pipeline_compiler.py`

**Interfaces:**
- Consumes: `STEP_REGISTRY`/`get_step` (Task 1), all step `build()` implementations (Tasks 2-8).
- Produces:
  - `pycaret.steps.compiler.StepValidationError(step_id: str, message: str)` (exception).
  - `pycaret.steps.compiler.simulate_schema(steps: list[dict], initial_columns: list[str]) -> list[str]` — returns the column list surviving after every step, raising `StepValidationError` if a step references a column that doesn't exist at that point.
  - `pycaret.steps.compiler.compile_pipeline_spec(steps: list[dict], initial_columns: list[str]) -> sklearn.pipeline.Pipeline` — builds (but does not fit) the chained preprocessing pipeline. Raises `StepValidationError` on the same conditions as `simulate_schema`.

Each step dict has the shape (matching the spec's `steps_json` entry): `{"id": str, "type": str, "columns": list[str], "params": dict, "enabled": bool}`.

Schema-simulation rule, per step, based on `StepCard.changes_columns`:
  - `changes_columns=False` (scalers, imputers, log/power transform, winsorization, outlier clip, change_dtype): columns unchanged; step's `columns` must be a subset of the current schema.
  - `changes_columns=True` and `id == "drop_columns"`: step's `columns` are removed from the schema.
  - `changes_columns=True` and `id == "rename_columns"`: step's `columns` are removed, `params["mapping"].values()` are added.
  - `changes_columns=True` (everything else — one-hot, encoders, PCA, feature selection, date extraction, cyclical, text): step's `columns` are removed from the selectable schema and replaced with one opaque placeholder name `f"<{step_id}:{step['id']}>"` per step, so a later step can't accidentally reference the original (now-consumed) names, and so the *count* of surviving "columns" for `remainder="passthrough"` bookkeeping stays correct without needing to know sklearn's data-dependent output names ahead of time.

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_pipeline_compiler.py
from __future__ import annotations

import pandas as pd
import pytest

from pycaret.steps.compiler import StepValidationError, compile_pipeline_spec, simulate_schema


def test_simulate_schema_tracks_drop_and_encode():
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": True},
        {
            "id": "s2",
            "type": "one_hot_encoding",
            "columns": ["Ciudad"],
            "params": {},
            "enabled": True,
        },
    ]
    remaining = simulate_schema(steps, initial_columns=["id", "Ciudad", "Edad"])
    assert "id" not in remaining
    assert "Ciudad" not in remaining  # consumed by one-hot
    assert "Edad" in remaining
    assert any(c.startswith("<one_hot_encoding:") for c in remaining)


def test_simulate_schema_disabled_step_is_skipped():
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": False},
    ]
    remaining = simulate_schema(steps, initial_columns=["id", "Edad"])
    assert "id" in remaining


def test_simulate_schema_raises_on_unknown_column():
    steps = [
        {
            "id": "s1",
            "type": "standard_scaler",
            "columns": ["does_not_exist"],
            "params": {},
            "enabled": True,
        },
    ]
    with pytest.raises(StepValidationError):
        simulate_schema(steps, initial_columns=["Edad"])


def test_simulate_schema_raises_on_column_consumed_by_earlier_step():
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["Edad"], "params": {}, "enabled": True},
        {
            "id": "s2",
            "type": "standard_scaler",
            "columns": ["Edad"],
            "params": {},
            "enabled": True,
        },
    ]
    with pytest.raises(StepValidationError):
        simulate_schema(steps, initial_columns=["Edad"])


def test_compile_pipeline_spec_pipeline_a_from_porpuse_examples():
    """Dataset -> drop -> impute -> one-hot -> StandardScaler -> PCA -> [model]."""
    df = pd.DataFrame(
        {
            "id": [1, 2, 3, 4, 5, 6],
            "Ciudad": ["A", "B", "A", "C", "B", "A"],
            "Edad": [25.0, None, 40.0, 35.0, 28.0, 50.0],
            "Ingreso": [1000.0, 2000.0, 1500.0, 3000.0, 2500.0, 1800.0],
        }
    )
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": True},
        {
            "id": "s2",
            "type": "imputation",
            "columns": ["Edad"],
            "params": {"strategy": "mean"},
            "enabled": True,
        },
        {
            "id": "s3",
            "type": "one_hot_encoding",
            "columns": ["Ciudad"],
            "params": {},
            "enabled": True,
        },
        {
            "id": "s4",
            "type": "standard_scaler",
            "columns": ["Ingreso"],
            "params": {},
            "enabled": True,
        },
    ]
    pipeline = compile_pipeline_spec(steps, initial_columns=list(df.columns))
    fitted = pipeline.fit_transform(df)
    assert fitted.shape[0] == 6


def test_compile_pipeline_spec_pipeline_c_no_scaling_passthrough():
    """Dataset -> [no scaling] -> [model]: an empty step list must compile
    to an identity-shaped pipeline (PORPUSE.md Pipeline C)."""
    df = pd.DataFrame({"x": [1.0, 2.0, 3.0]})
    pipeline = compile_pipeline_spec([], initial_columns=["x"])
    out = pipeline.fit_transform(df)
    assert out.shape == (3, 1)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_pipeline_compiler.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'pycaret.steps.compiler'`.

- [ ] **Step 3: Write minimal implementation**

`packages/engine/pycaret/steps/compiler.py`:

```python
"""Compiles a Pipeline Studio ``steps_json`` list into a real
``sklearn.pipeline.Pipeline``, and simulates the evolving column
schema for validation.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline as SkPipeline

from pycaret.steps.base import get_step


class StepValidationError(Exception):
    """Raised when a ``PipelineSpec``'s steps don't validate against the
    dataset schema — e.g. a step references a column that doesn't exist
    (or was already consumed by an earlier step)."""

    def __init__(self, step_id: str, message: str) -> None:
        self.step_id = step_id
        self.message = message
        super().__init__(f"step {step_id!r}: {message}")


def _opaque_name(step: dict[str, Any]) -> str:
    return f"<{step['type']}:{step['id']}>"


def simulate_schema(steps: list[dict[str, Any]], initial_columns: list[str]) -> list[str]:
    """Return the column list surviving after applying every enabled step,
    in order. Raises ``StepValidationError`` on a bad column reference.

    See ``pycaret/steps/compiler.py`` module docstring / the design spec
    for the per-step-type schema-evolution rules.
    """
    schema = list(initial_columns)
    for step in steps:
        if not step.get("enabled", True):
            continue
        step_id = step["id"]
        step_type = step["type"]
        columns = list(step.get("columns") or [])
        step_cls = get_step(step_type)

        missing = [c for c in columns if c not in schema]
        if missing:
            raise StepValidationError(
                step_id, f"columns {missing} do not exist at this point in the pipeline"
            )

        if not step_cls.changes_columns:
            continue  # values change, column set doesn't

        if step_type == "drop_columns":
            schema = [c for c in schema if c not in columns]
        elif step_type == "rename_columns":
            mapping = dict((step.get("params") or {}).get("mapping") or {})
            schema = [mapping.get(c, c) for c in schema]
        else:
            # Opaque block: original columns consumed, replaced by one
            # placeholder name. See module docstring.
            schema = [c for c in schema if c not in columns] + [_opaque_name(step)]

    return schema


def compile_pipeline_spec(
    steps: list[dict[str, Any]], initial_columns: list[str]
) -> SkPipeline:
    """Validate ``steps`` (raises ``StepValidationError`` on failure) and
    build the corresponding (unfitted) ``sklearn.pipeline.Pipeline``.

    Text-category steps (``StepCard.category == "text"``) are wrapped
    with a small column-squeeze so sklearn's text vectorizers receive a
    1-D iterable instead of a 2-D DataFrame slice, matching the shape
    the individual step tests (Task 8) exercise directly.
    """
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
            transformer = _TextColumnAdapter(transformer)

        ct = ColumnTransformer(
            [(step_id, transformer, columns)],
            remainder="passthrough",
            verbose_feature_names_out=False,
        )
        sk_steps.append((step_id, ct))

    if not sk_steps:
        # Pipeline C from PORPUSE.md: no preprocessing steps at all.
        sk_steps = [("passthrough", "passthrough")]

    pipeline = SkPipeline(sk_steps)
    pipeline.set_output(transform="pandas")
    return pipeline


class _TextColumnAdapter:
    """Squeezes a single-column DataFrame slice to a 1-D Series before
    handing it to a text vectorizer, which expects an iterable of
    strings rather than a 2-D array."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    def fit(self, X, y=None):  # noqa: N803
        self.inner.fit(self._squeeze(X), y)
        return self

    def transform(self, X):  # noqa: N803
        return self.inner.transform(self._squeeze(X))

    def fit_transform(self, X, y=None):  # noqa: N803
        return self.inner.fit_transform(self._squeeze(X), y)

    def get_feature_names_out(self, input_features=None):
        try:
            return self.inner.get_feature_names_out(input_features)
        except (AttributeError, TypeError):
            return getattr(self.inner, "get_feature_names_out", lambda: [])()

    @staticmethod
    def _squeeze(X):  # noqa: N803
        df = pd.DataFrame(X)
        return df.iloc[:, 0]
```

Note: `set_output(transform="pandas")` on the outer `Pipeline` requires every inner step to support it; `ColumnTransformer` does. Run the full test file and fix any `set_output` propagation error by calling `.set_output(transform="pandas")` on each `ct` before appending, if the outer call alone doesn't propagate (verify empirically — this is the one part of this task with real execution-order uncertainty; if the outer `set_output` call fails silently to propagate, add `ct.set_output(transform="pandas")` right after constructing each `ColumnTransformer` above).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_pipeline_compiler.py -v`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/steps/compiler.py packages/engine/tests/test_pipeline_compiler.py
git commit -m "feat(engine): add schema simulation + PipelineSpec compiler"
```

---

### Task 11: Engine — `Experiment.custom_preprocessing` hook

**Files:**
- Modify: `packages/engine/pycaret/core/experiment.py`
- Test: `packages/engine/tests/test_custom_preprocessing_hook.py`

**Interfaces:**
- Produces: `Experiment.__init__` gains `custom_preprocessing: Any | None = None` keyword-only param. When set, `_native_setup_supervised` uses it instead of building `transformers`/`ct` from `self.normalize`/`self.transformation` flags, and raises `ConfigurationError` if `custom_preprocessing` is combined with `normalize=True`, `transformation=True`, `remove_outliers=True`, or `feature_selection=True` (ambiguous — those flags describe the old built-in path).
- Consumes: nothing new from earlier tasks (the caller passes an already-`compile_pipeline_spec`-built, unfitted `sklearn.pipeline.Pipeline`).

- [ ] **Step 1: Write the failing test**

```python
# packages/engine/tests/test_custom_preprocessing_hook.py
from __future__ import annotations

import pandas as pd
import pytest
from sklearn.preprocessing import StandardScaler


def test_custom_preprocessing_used_instead_of_flags():
    from pycaret.tasks import ClassificationExperiment

    df = pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "y": [0, 1, 0, 1, 0, 1, 0, 1],
        }
    )
    custom = StandardScaler()
    exp = ClassificationExperiment(
        target="y", session_id=0, n_jobs=1, fold=2, custom_preprocessing=custom
    )
    exp.fit(df)
    assert exp._fit_state["preprocess_pipeline"] is not None


def test_custom_preprocessing_conflicts_with_normalize_flag():
    from pycaret.core.errors import ConfigurationError
    from pycaret.tasks import ClassificationExperiment

    df = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0], "y": [0, 1, 0, 1]})
    exp = ClassificationExperiment(
        target="y",
        session_id=0,
        n_jobs=1,
        fold=2,
        normalize=True,
        custom_preprocessing=StandardScaler(),
    )
    with pytest.raises(ConfigurationError):
        exp.fit(df)
```

Note: adjust `exp._fit_state["preprocess_pipeline"]` to whatever the actual internal state-storage attribute name is — inspect `_native_setup_supervised` (already read: it builds a local `preprocess_pipeline` variable) and how it gets attached to `self` a few lines further down in the method (read `packages/engine/pycaret/core/experiment.py` past line 680 before writing this step, to confirm the exact attribute name it's stored under — likely `self._fit_state` or individual `self.pipeline_` — match whatever's actually there rather than guessing further).

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest packages/engine/tests/test_custom_preprocessing_hook.py -v`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'custom_preprocessing'`.

- [ ] **Step 3: Write minimal implementation**

In `packages/engine/pycaret/core/experiment.py`:

1. Add `custom_preprocessing: Any | None = None,` to `Experiment.__init__`'s keyword-only parameter list (after `feature_selection: bool = False,`), and `self.custom_preprocessing = custom_preprocessing` in the body (after `self.feature_selection = feature_selection`). Add one line to the class docstring's `Parameters` section: `custom_preprocessing : sklearn transformer, optional` / `    Pre-built preprocessing pipeline (e.g. from` `` `pycaret.steps.compiler.compile_pipeline_spec`) ``. When set, overrides` / `    normalize/transformation/remove_outliers/feature_selection.`.

2. At the top of `_native_setup_supervised`, right after computing `numeric_cols`/`categorical_cols` (after the line `categorical_cols = [c for c in X.columns if c not in numeric_cols]`), add the conflict guard:

```python
        if self.custom_preprocessing is not None and (
            self.normalize or self.transformation or self.remove_outliers or self.feature_selection
        ):
            raise ConfigurationError(
                "custom_preprocessing cannot be combined with normalize / "
                "transformation / remove_outliers / feature_selection — those "
                "flags describe the built-in preprocessing path; a custom "
                "pipeline replaces it entirely."
            )
```

3. Replace the transformer-building block (the code from `transformers: list = []` through `preprocess_pipeline = SkPipeline([("preprocess", ct)])`, i.e. lines 565-607 as read earlier) with a branch that uses `self.custom_preprocessing` when set:

```python
        if self.custom_preprocessing is not None:
            preprocess_pipeline = self.custom_preprocessing
            preprocess_pipeline.fit(X_train)
            ordered_cols = list(
                preprocess_pipeline.get_feature_names_out()
                if hasattr(preprocess_pipeline, "get_feature_names_out")
                else X_train.columns
            )
            X_train_transformed = _pd.DataFrame(
                preprocess_pipeline.transform(X_train), columns=ordered_cols, index=X_train.index
            )
            X_test_transformed = _pd.DataFrame(
                preprocess_pipeline.transform(X_test), columns=ordered_cols, index=X_test.index
            )
        else:
            transformers: list = []
            if numeric_cols:
                num_steps: list = [("imputer", SimpleImputer(strategy="mean"))]
                if self.transformation:
                    from sklearn.preprocessing import PowerTransformer

                    num_steps.append(
                        ("transformer", PowerTransformer(method="yeo-johnson", standardize=False))
                    )
                if self.normalize:
                    from sklearn.preprocessing import StandardScaler

                    num_steps.append(("scaler", StandardScaler()))
                num_pipe = SkPipeline(num_steps) if len(num_steps) > 1 else num_steps[0][1]
                transformers.append(("numerical_pipeline", num_pipe, numeric_cols))
            if categorical_cols:
                cat_pipe = SkPipeline(
                    [
                        ("imputer", SimpleImputer(strategy="most_frequent")),
                        (
                            "encoder",
                            OrdinalEncoder(
                                handle_unknown="use_encoded_value",
                                unknown_value=-1,
                            ),
                        ),
                    ]
                )
                transformers.append(("categorical_pipeline", cat_pipe, categorical_cols))

            if not transformers:
                preprocess_pipeline = SkPipeline([("preprocess", "passthrough")])
                X_train_transformed = X_train.copy()
                X_test_transformed = X_test.copy()
            else:
                ct = ColumnTransformer(transformers, remainder="drop", verbose_feature_names_out=False)
                ct.fit(X_train)
                preprocess_pipeline = SkPipeline([("preprocess", ct)])

                ordered_cols = numeric_cols + categorical_cols
                X_train_transformed = _pd.DataFrame(
                    ct.transform(X_train),
                    columns=ordered_cols,
                    index=X_train.index,
                )
                X_test_transformed = _pd.DataFrame(
                    ct.transform(X_test),
                    columns=ordered_cols,
                    index=X_test.index,
                )
```

This is a like-for-like refactor of the existing block (same variable names/behavior when `custom_preprocessing is None`) plus one new branch — verify by diffing against the original before committing that the `else` branch is byte-for-byte the previous behavior.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest packages/engine/tests/test_custom_preprocessing_hook.py -v`
Expected: PASS (2 tests). Then run the full existing suite to confirm no regression:

Run: `uv run pytest packages/engine/tests/ -q`
Expected: all tests that passed before this task still pass (same pass count plus the new files' tests).

- [ ] **Step 5: Commit**

```bash
git add packages/engine/pycaret/core/experiment.py packages/engine/tests/test_custom_preprocessing_hook.py
git commit -m "feat(engine): add Experiment.custom_preprocessing hook for Pipeline Studio"
```

---

### Task 12: Backend — `pipeline_specs` table + `Run` FK columns (DB model + migration)

**Files:**
- Modify: `services/api/pycaret_server/db/models.py`
- Modify: `services/api/pycaret_server/db/__init__.py` (export `PipelineSpec` if that file re-exports model classes — check its current contents first; it almost certainly does, matching the `from pycaret_server.db import Artifact, Experiment, Job, Project, Run, Trial, get_session` import seen in `orchestrator.py`)
- Create: `services/api/pycaret_server/migrations/versions/<timestamp>_<hash>_add_pipeline_specs.py`
- Test: `services/api/tests/test_pipeline_specs_model.py`

**Interfaces:**
- Produces: `PipelineSpec` SQLAlchemy model (`__tablename__ = "pipeline_specs"`), `Run.pipeline_spec_id: str | None`, `Run.pipeline_spec_version: int | None`.

- [ ] **Step 1: Write the failing test**

```python
# services/api/tests/test_pipeline_specs_model.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def db_session(tmp_path):
    from pycaret_server.db import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)
    with Session() as s:
        yield s


def _make_user_workspace_project_experiment(s):
    from pycaret_server.db import Experiment, Project, User, Workspace

    user = User(email="u@example.com", hashed_password="x", display_name="U")
    s.add(user)
    s.flush()
    ws = Workspace(name="WS", created_by=user.id)
    s.add(ws)
    s.flush()
    proj = Project(workspace_id=ws.id, name="P", created_by=user.id)
    s.add(proj)
    s.flush()
    exp = Experiment(
        project_id=proj.id, name="E", task="classification", setup_params={}, created_by=user.id
    )
    s.add(exp)
    s.flush()
    return user, exp


def test_pipeline_spec_round_trips_and_versions(db_session):
    from pycaret_server.db import PipelineSpec

    user, exp = _make_user_workspace_project_experiment(db_session)
    spec_v1 = PipelineSpec(
        experiment_id=exp.id,
        dataset_id=None,
        name="My Pipeline",
        family_id="fam-1",
        version=1,
        steps_json=[{"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": True}],
        model_selection_json={"mode": "single", "model_id": "rf"},
        created_by=user.id,
    )
    db_session.add(spec_v1)
    db_session.commit()
    db_session.refresh(spec_v1)
    assert spec_v1.id is not None

    spec_v2 = PipelineSpec(
        experiment_id=exp.id,
        name="My Pipeline",
        family_id="fam-1",
        version=2,
        steps_json=spec_v1.steps_json,
        model_selection_json=spec_v1.model_selection_json,
        created_by=user.id,
    )
    db_session.add(spec_v2)
    db_session.commit()

    from sqlalchemy import select

    versions = db_session.scalars(
        select(PipelineSpec)
        .where(PipelineSpec.family_id == "fam-1")
        .order_by(PipelineSpec.version)
    ).all()
    assert [v.version for v in versions] == [1, 2]


def test_run_carries_optional_pipeline_spec_link(db_session):
    from pycaret_server.db import PipelineSpec, Run

    user, exp = _make_user_workspace_project_experiment(db_session)
    spec = PipelineSpec(
        experiment_id=exp.id,
        family_id="fam-2",
        version=1,
        steps_json=[],
        model_selection_json={"mode": "single", "model_id": "lr"},
        created_by=user.id,
    )
    db_session.add(spec)
    db_session.flush()

    run = Run(experiment_id=exp.id, created_by=user.id, pipeline_spec_id=spec.id, pipeline_spec_version=1)
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)
    assert run.pipeline_spec_id == spec.id
    assert run.pipeline_spec_version == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_model.py -v`
Expected: FAIL — `ImportError: cannot import name 'PipelineSpec' from 'pycaret_server.db'`.

- [ ] **Step 3: Write minimal implementation**

In `services/api/pycaret_server/db/models.py`, add after the `Experiment` class (before the `# Phase 0 model:` comment block that precedes `Run`):

```python
class PipelineSpec(UUIDMixin, TimestampMixin, Base):
    """Pipeline Studio visual recipe: ordered, column-scoped transform
    steps + model selection. Additive alongside ``Experiment`` — every
    ``PipelineSpec`` is attached to a backing ``Experiment`` (created via
    the existing experiment-creation service) whose ``setup_params``
    stays ``{}``, since preprocessing comes from ``steps_json`` instead.

    Versioned like the ``Pipeline`` artifact table: edits create a new
    row (same ``family_id``, ``version + 1``) rather than mutating.
    Named ``PipelineSpec`` (not ``Pipeline``) to avoid colliding with
    the existing fitted-artifact table.
    """

    __tablename__ = "pipeline_specs"

    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_id: Mapped[str | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    family_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    steps_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    model_selection_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    experiment: Mapped[Experiment] = relationship()
```

Then, inside the `Run` class, add two columns after `snapshot` (before the `experiment: Mapped[Experiment] = relationship(...)` line):

```python
    # Pipeline Studio linkage (additive, both nullable — a Run created
    # from the classic Experiment/setup_params flow leaves these unset).
    pipeline_spec_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipeline_specs.id", ondelete="SET NULL"), index=True
    )
    pipeline_spec_version: Mapped[int | None] = mapped_column(Integer)
```

Update the module's top docstring table (lines 8-24) to add `- pipeline_specs             Pipeline Studio visual recipe (steps + model selection)`.

Check `services/api/pycaret_server/db/__init__.py` and add `PipelineSpec` to whatever `__all__`/import list already re-exports `Experiment`, `Run`, etc.

Create the migration (follow the exact style of the file read in research — `20260517_1300_e5f6a8b9c0d1_session33_git_auto_publish.py`). Generate the revision id/down_revision by checking the current head first:

Run: `cd services/api && uv run alembic heads`

Then create `services/api/pycaret_server/migrations/versions/<YYYYMMDD>_<HHMM>_<newhash>_add_pipeline_specs.py` (pick a fresh 12-hex-char id not already in the versions directory, matching the existing convention) with `down_revision` set to whatever `alembic heads` printed:

```python
"""Add pipeline_specs table + Run pipeline-spec linkage.

Revision ID: <newhash>
Revises: <current head>
Create Date: <today, UTC, ISO-ish to match sibling files>

Additive: a new table for Pipeline Studio's visual recipes, plus two
nullable FK columns on ``runs`` so a Run can (optionally) trace back to
the PipelineSpec version that produced it. No existing column changes.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "<newhash>"
down_revision = "<current head>"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pipeline_specs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "experiment_id",
            sa.String(length=36),
            sa.ForeignKey("experiments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.String(length=36),
            sa.ForeignKey("datasets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("family_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("steps_json", sa.JSON(), nullable=False),
        sa.Column("model_selection_json", sa.JSON(), nullable=False),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_pipeline_specs_experiment_id", "pipeline_specs", ["experiment_id"]
    )
    op.create_index("ix_pipeline_specs_dataset_id", "pipeline_specs", ["dataset_id"])
    op.create_index("ix_pipeline_specs_family_id", "pipeline_specs", ["family_id"])

    with op.batch_alter_table("runs") as batch:
        batch.add_column(
            sa.Column(
                "pipeline_spec_id",
                sa.String(length=36),
                sa.ForeignKey("pipeline_specs.id", ondelete="SET NULL"),
                nullable=True,
            )
        )
        batch.add_column(sa.Column("pipeline_spec_version", sa.Integer(), nullable=True))
    op.create_index("ix_runs_pipeline_spec_id", "runs", ["pipeline_spec_id"])


def downgrade() -> None:
    op.drop_index("ix_runs_pipeline_spec_id", table_name="runs")
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("pipeline_spec_version")
        batch.drop_column("pipeline_spec_id")
    op.drop_index("ix_pipeline_specs_family_id", table_name="pipeline_specs")
    op.drop_index("ix_pipeline_specs_dataset_id", table_name="pipeline_specs")
    op.drop_index("ix_pipeline_specs_experiment_id", table_name="pipeline_specs")
    op.drop_table("pipeline_specs")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_model.py -v`
Expected: PASS (2 tests). Note this test uses `Base.metadata.create_all`, not Alembic, so it validates the model directly; separately verify the migration applies cleanly: `cd services/api && uv run alembic upgrade head` against a scratch SQLite DB, then `uv run alembic downgrade -1` to confirm the downgrade path also runs without error.

- [ ] **Step 5: Commit**

```bash
git add services/api/pycaret_server/db/models.py services/api/pycaret_server/db/__init__.py services/api/pycaret_server/migrations/versions/ services/api/tests/test_pipeline_specs_model.py
git commit -m "feat(server): add pipeline_specs table + Run pipeline-spec linkage"
```

---

### Task 13: Backend — Pydantic schemas + CRUD/validate router endpoints

**Files:**
- Modify: `services/api/pycaret_server/api/schemas.py`
- Create: `services/api/pycaret_server/api/pipeline_specs.py`
- Test: `services/api/tests/test_pipeline_specs_api.py`

**Interfaces:**
- Consumes: `PipelineSpec`, `Experiment`, `Project` from `pycaret_server.db` (Task 12); `_require_access` from `pycaret_server.api.workspaces` (existing, seen in `experiments.py`); `simulate_schema`, `StepValidationError` from `pycaret.steps.compiler` (Task 10).
- Produces: `PipelineSpecCreate`, `PipelineSpecResponse` Pydantic models; router at `pipeline_specs.router` with `POST/GET /projects/{project_id}/pipeline-specs`, `GET/PATCH /pipeline-specs/{id}`, `GET /pipeline-specs/family/{family_id}/versions`, `POST /pipeline-specs/{id}/validate`.

- [ ] **Step 1: Write the failing test**

```python
# services/api/tests/test_pipeline_specs_api.py
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    app = create_app()
    with TestClient(app) as c:
        yield c


def _bootstrap_and_project(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    tokens = r.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers
    )
    project_id = r.json()["id"]
    return headers, project_id


def test_create_pipeline_spec_creates_backing_experiment(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "My Pipeline",
            "task": "classification",
            "target_column": "y",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["version"] == 1
    assert body["name"] == "My Pipeline"
    assert body["experiment_id"]


def test_patch_pipeline_spec_creates_new_version(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "P",
            "task": "classification",
            "target_column": "y",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    spec_id = r.json()["id"]
    family_id = r.json()["family_id"]

    r2 = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}",
        json={"steps": [{"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": True}]},
        headers=headers,
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["version"] == 2
    assert r2.json()["family_id"] == family_id
    assert r2.json()["id"] != spec_id

    versions = client.get(
        f"/api/v1/pipeline-specs/family/{family_id}/versions", headers=headers
    ).json()
    assert [v["version"] for v in versions] == [1, 2]


def test_validate_rejects_unknown_column(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "P",
            "task": "classification",
            "target_column": "y",
            "steps": [
                {
                    "id": "s1",
                    "type": "standard_scaler",
                    "columns": ["nope"],
                    "params": {},
                    "enabled": True,
                }
            ],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    spec_id = r.json()["id"]

    r2 = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/validate",
        json={"available_columns": ["x", "y"]},
        headers=headers,
    )
    assert r2.status_code == 200
    body = r2.json()
    assert body["valid"] is False
    assert body["errors"][0]["step_id"] == "s1"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_api.py -v`
Expected: FAIL — 404s (router not mounted / doesn't exist yet).

- [ ] **Step 3: Write minimal implementation**

Add to `services/api/pycaret_server/api/schemas.py` (matching the style of the existing `ExperimentCreate`/`ExperimentResponse` pair found next to it):

```python
class PipelineSpecCreate(BaseModel):
    name: str
    task: str
    target_column: str | None = None
    dataset_id: str | None = None
    steps: list[dict[str, Any]] = Field(default_factory=list)
    model_selection: dict[str, Any] = Field(default_factory=dict)


class PipelineSpecUpdate(BaseModel):
    name: str | None = None
    steps: list[dict[str, Any]] | None = None
    model_selection: dict[str, Any] | None = None


class PipelineSpecResponse(BaseModel):
    id: str
    experiment_id: str
    dataset_id: str | None
    name: str
    family_id: str
    version: int
    steps: list[dict[str, Any]]
    model_selection: dict[str, Any]
    created_at: datetime
    created_by: str


class PipelineSpecValidateRequest(BaseModel):
    available_columns: list[str]


class PipelineSpecValidationError(BaseModel):
    step_id: str
    message: str


class PipelineSpecValidateResponse(BaseModel):
    valid: bool
    errors: list[PipelineSpecValidationError] = Field(default_factory=list)
    remaining_columns: list[str] = Field(default_factory=list)
```

Check the top of `schemas.py` for its existing `Field`/`datetime`/`Any` imports and extend them rather than re-importing.

Create `services/api/pycaret_server/api/pipeline_specs.py`:

```python
"""Pipeline Studio: PipelineSpec CRUD + validate (Sub-project A).

Execution (``/pipeline-specs/{id}/execute``) is added in Task 14 once
the dispatch-path wiring exists — this file only covers the design-time
surface: create, read, version, validate.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pycaret.core.tasks import TaskType
from pycaret.steps.compiler import StepValidationError, simulate_schema
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.schemas import (
    PipelineSpecCreate,
    PipelineSpecResponse,
    PipelineSpecUpdate,
    PipelineSpecValidateRequest,
    PipelineSpecValidateResponse,
    PipelineSpecValidationError,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Experiment, PipelineSpec, Project, get_db

router = APIRouter(tags=["pipeline-specs"])


def _serialize(spec: PipelineSpec) -> PipelineSpecResponse:
    return PipelineSpecResponse(
        id=spec.id,
        experiment_id=spec.experiment_id,
        dataset_id=spec.dataset_id,
        name=spec.name,
        family_id=spec.family_id,
        version=spec.version,
        steps=list(spec.steps_json or []),
        model_selection=dict(spec.model_selection_json or {}),
        created_at=spec.created_at,
        created_by=spec.created_by,
    )


def _project_for(db: Session, project_id: str, user: CurrentUser) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    _require_access(user, db, p.workspace_id)
    return p


@router.post(
    "/projects/{project_id}/pipeline-specs",
    response_model=PipelineSpecResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_pipeline_spec(
    project_id: str,
    payload: PipelineSpecCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    _project_for(db, project_id, user)
    try:
        TaskType(payload.task)
    except ValueError as e:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"invalid task {payload.task!r}; must be one of {[t.value for t in TaskType]}",
        ) from e

    # Reuse the existing Experiment-creation path as the backing container
    # (Run.experiment_id is NOT NULL, so every PipelineSpec needs one).
    experiment = Experiment(
        project_id=project_id,
        name=f"pipeline-studio:{payload.name}",
        task=payload.task,
        target=payload.target_column,
        setup_params={},
        created_by=user.id,
    )
    db.add(experiment)
    db.flush()

    spec = PipelineSpec(
        experiment_id=experiment.id,
        dataset_id=payload.dataset_id,
        name=payload.name,
        family_id=str(uuid.uuid4()),
        version=1,
        steps_json=list(payload.steps),
        model_selection_json=dict(payload.model_selection),
        created_by=user.id,
    )
    db.add(spec)
    db.commit()
    db.refresh(spec)
    return _serialize(spec)


@router.get(
    "/projects/{project_id}/pipeline-specs", response_model=list[PipelineSpecResponse]
)
def list_pipeline_specs(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[PipelineSpecResponse]:
    _project_for(db, project_id, user)
    # Latest version per family: fetch all for this project's experiments,
    # keep the max version seen per family_id.
    exp_ids = list(
        db.scalars(select(Experiment.id).where(Experiment.project_id == project_id)).all()
    )
    if not exp_ids:
        return []
    rows = db.scalars(
        select(PipelineSpec).where(PipelineSpec.experiment_id.in_(exp_ids))
    ).all()
    latest: dict[str, PipelineSpec] = {}
    for row in rows:
        current = latest.get(row.family_id)
        if current is None or row.version > current.version:
            latest[row.family_id] = row
    return [_serialize(s) for s in latest.values()]


@router.get("/pipeline-specs/{spec_id}", response_model=PipelineSpecResponse)
def get_pipeline_spec(
    spec_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    spec = db.get(PipelineSpec, spec_id)
    if spec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pipeline spec not found")
    exp = db.get(Experiment, spec.experiment_id)
    proj = db.get(Project, exp.project_id)
    _require_access(user, db, proj.workspace_id)
    return _serialize(spec)


@router.get(
    "/pipeline-specs/family/{family_id}/versions",
    response_model=list[PipelineSpecResponse],
)
def list_pipeline_spec_versions(
    family_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[PipelineSpecResponse]:
    rows = db.scalars(
        select(PipelineSpec)
        .where(PipelineSpec.family_id == family_id)
        .order_by(PipelineSpec.version)
    ).all()
    if not rows:
        return []
    exp = db.get(Experiment, rows[0].experiment_id)
    proj = db.get(Project, exp.project_id)
    _require_access(user, db, proj.workspace_id)
    return [_serialize(s) for s in rows]


@router.patch(
    "/pipeline-specs/{spec_id}",
    response_model=PipelineSpecResponse,
    status_code=status.HTTP_201_CREATED,
)
def update_pipeline_spec(
    spec_id: str,
    payload: PipelineSpecUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    """Editing never mutates — it inserts the next version in the family."""
    current = db.get(PipelineSpec, spec_id)
    if current is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pipeline spec not found")
    exp = db.get(Experiment, current.experiment_id)
    proj = db.get(Project, exp.project_id)
    _require_access(user, db, proj.workspace_id)

    latest_version = db.scalar(
        select(PipelineSpec.version)
        .where(PipelineSpec.family_id == current.family_id)
        .order_by(PipelineSpec.version.desc())
        .limit(1)
    )

    new_spec = PipelineSpec(
        experiment_id=current.experiment_id,
        dataset_id=current.dataset_id,
        name=payload.name if payload.name is not None else current.name,
        family_id=current.family_id,
        version=(latest_version or current.version) + 1,
        steps_json=payload.steps if payload.steps is not None else list(current.steps_json or []),
        model_selection_json=(
            payload.model_selection
            if payload.model_selection is not None
            else dict(current.model_selection_json or {})
        ),
        created_by=user.id,
    )
    db.add(new_spec)
    db.commit()
    db.refresh(new_spec)
    return _serialize(new_spec)


@router.post(
    "/pipeline-specs/{spec_id}/validate", response_model=PipelineSpecValidateResponse
)
def validate_pipeline_spec(
    spec_id: str,
    payload: PipelineSpecValidateRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecValidateResponse:
    spec = db.get(PipelineSpec, spec_id)
    if spec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pipeline spec not found")
    exp = db.get(Experiment, spec.experiment_id)
    proj = db.get(Project, exp.project_id)
    _require_access(user, db, proj.workspace_id)

    try:
        remaining = simulate_schema(list(spec.steps_json or []), payload.available_columns)
    except StepValidationError as e:
        return PipelineSpecValidateResponse(
            valid=False,
            errors=[PipelineSpecValidationError(step_id=e.step_id, message=e.message)],
        )
    return PipelineSpecValidateResponse(valid=True, remaining_columns=remaining)
```

Note: `_require_access` and `CurrentUser` import paths are copied verbatim from `experiments.py` (Task-research reading confirmed both exist at those paths).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_api.py -v`
Expected: still FAIL at this point (router isn't mounted in `app.py` yet — that's Task 15). Confirm the failure mode changed from "404 route not mounted anywhere" to a clean 404 with the app otherwise loading — if `client.post(...)` returns a connection-level error instead of a clean 404, stop and mount the router now (pull Task 15's one-line `app.py` change forward) rather than leaving this test red for two tasks.

- [ ] **Step 5: Commit**

```bash
git add services/api/pycaret_server/api/schemas.py services/api/pycaret_server/api/pipeline_specs.py services/api/tests/test_pipeline_specs_api.py
git commit -m "feat(server): add PipelineSpec CRUD + validate endpoints"
```

---

### Task 14: Backend — `/execute` endpoint + dispatch/orchestrator wiring

**Files:**
- Modify: `services/api/pycaret_server/runs/dispatch.py`
- Modify: `services/api/pycaret_server/runs/orchestrator.py`
- Modify: `services/api/pycaret_server/api/pipeline_specs.py`
- Modify: `services/api/pycaret_server/api/schemas.py`
- Test: `services/api/tests/test_pipeline_specs_execute.py`

**Interfaces:**
- Consumes: `compile_pipeline_spec` (Task 10), `dispatch_run` (existing), `PipelineSpec` (Task 12).
- Produces: `dispatch_run(..., pipeline_spec: PipelineSpec | None = None)` optional kwarg; `RunSpec.pipeline_spec_steps: list[dict] | None = None` field; `POST /pipeline-specs/{id}/execute` endpoint returning a `RunResponse`-shaped body (reuse the existing `RunResponse` schema — check `schemas.py` for its exact shape and reuse it rather than inventing a new one).

- [ ] **Step 1: Write the failing test**

```python
# services/api/tests/test_pipeline_specs_execute.py
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    app = create_app()
    with TestClient(app) as c:
        yield c
    reset_orchestrator()


def _bootstrap_and_project(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    tokens = r.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers
    )
    return headers, r.json()["id"]


def test_execute_pipeline_spec_runs_to_completion_with_custom_steps(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "Iris Pipeline",
            "task": "classification",
            "target_column": "target",
            "steps": [
                {
                    "id": "s1",
                    "type": "standard_scaler",
                    "columns": ["sepal length (cm)"],
                    "params": {},
                    "enabled": True,
                }
            ],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    spec_id = r.json()["id"]

    r2 = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r2.status_code == 201, r2.text
    run_id = r2.json()["id"]
    assert r2.json()["pipeline_spec_id"] == spec_id
    assert r2.json()["pipeline_spec_version"] == 1

    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=30)

    r3 = client.get(f"/api/v1/runs/{run_id}", headers=headers)
    assert r3.json()["status"] == "succeeded", r3.json()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_execute.py -v`
Expected: FAIL — 404 on `/pipeline-specs/{spec_id}/execute` (doesn't exist yet).

- [ ] **Step 3: Write minimal implementation**

In `services/api/pycaret_server/runs/orchestrator.py`:

1. Add `pipeline_spec_steps: list[dict[str, Any]] | None = None` to the `RunSpec` dataclass (after `setup_params`).
2. In `_build_experiment`, after computing `kwargs`, add:

```python
    pipeline_spec_steps = kwargs.pop("_pipeline_spec_steps", None)
    if pipeline_spec_steps is not None:
        from pycaret.steps.compiler import compile_pipeline_spec

        initial_columns = kwargs.pop("_pipeline_spec_columns", [])
        kwargs["custom_preprocessing"] = compile_pipeline_spec(
            pipeline_spec_steps, initial_columns=initial_columns
        )
```

Change the call sites so `_build_experiment` receives these two extra keys through `setup_params` (simplest: in `_execute` and `execute_trial_job`, before calling `_build_experiment(spec.task, ..., spec.setup_params)`, build the kwargs dict as `{**spec.setup_params, "_pipeline_spec_steps": spec.pipeline_spec_steps, "_pipeline_spec_columns": ...}` only when `spec.pipeline_spec_steps` is not `None`; otherwise pass `spec.setup_params` unchanged). Concretely, in `_build_experiment`'s signature, change from `def _build_experiment(task, target, setup_params)` to also accept the columns explicitly rather than smuggling them through `kwargs` — the smuggling-via-`kwargs.pop` approach above only works if `_build_experiment`'s `kwargs = dict(setup_params)` line already ran; re-read `_build_experiment`'s exact body (already captured above) — `kwargs: dict[str, Any] = dict(setup_params)` is the first line, so the pop-based approach works as long as `pipeline_spec_steps`/`pipeline_spec_columns` are literally present as keys inside the `setup_params` dict passed in. The cleanest way to guarantee that without touching `Experiment.setup_params` semantics used elsewhere: in `_execute` and `execute_trial_job`, compute `effective_setup_params` right before the `_build_experiment(...)` call:

```python
        effective_setup_params = dict(spec.setup_params)
        if spec.pipeline_spec_steps is not None:
            effective_setup_params["_pipeline_spec_steps"] = spec.pipeline_spec_steps
            effective_setup_params["_pipeline_spec_columns"] = list(df.columns)
```

and pass `effective_setup_params` instead of `spec.setup_params` to `_build_experiment(...)` at both call sites (`_execute`'s non-search branch, and `execute_trial_job`'s single call). Leave the `plan == "search"` branch alone — search-plan variants are out of scope for `PipelineSpec` execution in this task (a `PipelineSpec` always dispatches as `plan="create"` or `plan="compare"`, never `"search"`).

3. In `execute_trial_job`, when building `spec = RunSpec(...)`, add `pipeline_spec_steps=payload.get("pipeline_spec_steps")` to the constructor call.

In `services/api/pycaret_server/runs/dispatch.py`:

1. Change `dispatch_run`'s signature to add `pipeline_spec: "PipelineSpec | None" = None` (import `PipelineSpec` from `pycaret_server.db` at the top, next to the existing `DataSource, Experiment, Job, Project, Run, Trial` import).
2. After building the `snapshot` dict (right after its literal definition), add:

```python
    if pipeline_spec is not None:
        snapshot["pipeline_spec_steps"] = list(pipeline_spec.steps_json or [])
```

3. When constructing the `Run(...)` row, add `pipeline_spec_id=pipeline_spec.id if pipeline_spec else None` and `pipeline_spec_version=pipeline_spec.version if pipeline_spec else None`.

No changes are needed in `_spawn_trials`/`_spawn_search_trials` — they already do `trial_snapshot = {**snapshot, ...}` and `job_payload = {**trial_snapshot, ...}`, so `pipeline_spec_steps` flows through to every Job payload automatically once it's in `snapshot`.

Add an `ExecuteRequest` schema to `services/api/pycaret_server/api/schemas.py`:

```python
class PipelineSpecExecuteRequest(BaseModel):
    sklearn_dataset: str | None = None
    data_inline: list[dict[str, Any]] | None = None
    data_source_id: str | None = None
```

Append to `services/api/pycaret_server/api/pipeline_specs.py`:

```python
@router.post(
    "/pipeline-specs/{spec_id}/execute",
    response_model=RunResponse,
    status_code=status.HTTP_201_CREATED,
)
def execute_pipeline_spec(
    spec_id: str,
    payload: PipelineSpecExecuteRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RunResponse:
    spec = db.get(PipelineSpec, spec_id)
    if spec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "pipeline spec not found")
    experiment = db.get(Experiment, spec.experiment_id)
    proj = db.get(Project, experiment.project_id)
    _require_access(user, db, proj.workspace_id)

    model_selection = dict(spec.model_selection_json or {})
    mode = model_selection.get("mode", "single")
    run_payload = RunCreate(
        plan="compare" if mode == "compare" else "create",
        model_id=model_selection.get("model_id"),
        plan_params={
            k: v
            for k, v in model_selection.items()
            if k not in ("mode", "model_id")
        },
        sklearn_dataset=payload.sklearn_dataset,
        data_inline=payload.data_inline,
        data_source_id=payload.data_source_id,
    )
    run = dispatch_run(db, experiment, run_payload, user_id=user.id, pipeline_spec=spec)
    return _run_to_response(run)
```

Add the two new imports at the top of `pipeline_specs.py`: `from pycaret_server.api.schemas import PipelineSpecExecuteRequest, RunCreate, RunResponse` (merge into the existing schemas import line) and `from pycaret_server.runs.dispatch import dispatch_run`. For `_run_to_response`, check `services/api/pycaret_server/api/runs.py` for its existing `Run` -> `RunResponse` serialization helper (used by `submit_run`) and import/reuse that exact function rather than writing a second one — grep for `def _serialize` or `def _to_response` in `runs.py` and use whatever name is actually there.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_execute.py -v`
Expected: PASS. Note: `dispatch_run`'s existing `_spawn_trials` submits real Trial-Jobs to the in-process orchestrator's thread pool, so this test genuinely runs `ClassificationExperiment.fit()` + `create_model("lr")` against the `iris` sklearn dataset with a `StandardScaler` custom step on `sepal length (cm)` — expect it to take a few seconds; if it hangs, check that `PYCARET_RUNS_BACKEND` defaults to in-process in test settings (confirmed by the `monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")` in the fixture — verify this env var name against `pycaret_server/config.py`'s actual settings field name before relying on it, adjusting the fixture if the real name differs).

Then re-run the full server suite for regression:

Run: `uv run --package pycaret-server pytest services/api/tests/ -q`
Expected: every previously-passing test still passes (existing `dispatch_run(...)` callers that don't pass `pipeline_spec=` are unaffected since it defaults to `None`).

- [ ] **Step 5: Commit**

```bash
git add services/api/pycaret_server/runs/dispatch.py services/api/pycaret_server/runs/orchestrator.py services/api/pycaret_server/api/pipeline_specs.py services/api/pycaret_server/api/schemas.py services/api/tests/test_pipeline_specs_execute.py
git commit -m "feat(server): wire PipelineSpec execution through the existing Run/Trial dispatch path"
```

---

### Task 15: Backend — mount router, expose step catalog, final regression pass

**Files:**
- Modify: `services/api/pycaret_server/app.py`
- Create: `services/api/pycaret_server/api/pipeline_steps.py`
- Test: `services/api/tests/test_pipeline_steps_catalog.py`

**Interfaces:**
- Produces: `GET /api/v1/pipeline-steps/catalog` returning `list[StepCard.to_dict()]`; `pipeline_specs.router` and `pipeline_steps.router` mounted in the app.

- [ ] **Step 1: Write the failing test**

```python
# services/api/tests/test_pipeline_steps_catalog.py
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_catalog_lists_every_registered_step(client: TestClient):
    r = client.get("/api/v1/pipeline-steps/catalog")
    assert r.status_code == 200
    ids = {s["id"] for s in r.json()}
    assert "standard_scaler" in ids
    assert "one_hot_encoding" in ids
    assert len(ids) >= 24


def test_openapi_includes_pipeline_spec_routes(client: TestClient):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert any("/pipeline-specs" in p for p in paths)
    assert any("/pipeline-steps/catalog" in p for p in paths)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_steps_catalog.py -v`
Expected: FAIL — 404.

- [ ] **Step 3: Write minimal implementation**

Create `services/api/pycaret_server/api/pipeline_steps.py`:

```python
"""Read-only introspection of the engine's Pipeline Studio step catalog."""

from __future__ import annotations

from fastapi import APIRouter
from pycaret.api.describe import list_steps

router = APIRouter(prefix="/pipeline-steps", tags=["pipeline-steps"])


@router.get("/catalog")
def get_step_catalog() -> list[dict]:
    return [card.to_dict() for card in list_steps()]
```

In `services/api/pycaret_server/app.py`:

1. Add `pipeline_specs,` and `pipeline_steps,` to the `from pycaret_server.api import (...)` block (alphabetically, matching the existing sorted-import convention visible in the file).
2. Add both routers next to the other `app.include_router(...)` calls (find the loop or list at line ~180 that does `app.include_router(router, prefix="/api/v1")` for every imported router module — confirm whether it's a manual list or a loop over the imported modules before editing; add `pipeline_specs.router` and `pipeline_steps.router` to whichever form is actually there).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_steps_catalog.py -v`
Expected: PASS (2 tests).

Then run the **full** engine + server suites as the final regression gate for this sub-project:

Run: `uv run pytest packages/engine/tests/ -q`
Expected: all pass (existing tests + every new test file from Tasks 1-11).

Run: `uv run --package pycaret-server pytest services/api/tests/ -q`
Expected: all pass (existing tests + every new test file from Tasks 12-15), including the two tests from Task 13 that were left red pending this task's router-mount.

Run: `uv run ruff check packages/engine/ services/api/`
Expected: clean (fix any lint findings before committing).

- [ ] **Step 5: Commit**

```bash
git add services/api/pycaret_server/app.py services/api/pycaret_server/api/pipeline_steps.py services/api/tests/test_pipeline_steps_catalog.py
git commit -m "feat(server): mount Pipeline Studio routers + expose step catalog endpoint"
```

---

## Self-Review

**1. Spec coverage:**
- §1 scope (steps + model selection, dataset-scoped, no new frontend/recommendation-engine/connectors/export) — Tasks 1-15 stay within this; nothing here touches `apps/web/`.
- §2 relationship to Experiment — Task 12 (`PipelineSpec.experiment_id`), Task 13 (auto-creates the backing Experiment), Global Constraints note documents the dispatch.py/orchestrator.py correction.
- §3 data model (`PipelineSpec`, `steps_json`, `model_selection_json`, `family_id`/`version`) — Task 12.
- §4 step registry/compiler, full ~25-item catalog — Tasks 1 (scaffold), 2-8 (all step types), 9 (introspection), 10 (compiler + schema simulation).
- §5 API + execution, one dispatch touchpoint — Tasks 13 (CRUD/validate), 14 (execute wiring).
- §6 validation/error handling (structured per-step errors, all-or-nothing) — Task 10 (`StepValidationError`), Task 13 (`/validate` endpoint surfaces it).
- §7 testing (unit per step type, PORPUSE.md worked examples as fixtures, API integration, regression) — Task 10's compiler test literally uses Pipeline A/C from PORPUSE.md; every task ends with a regression run; Task 15 runs both full suites.

**2. Placeholder scan:** No TBD/TODO markers. Two spots intentionally flag "verify empirically against the real file" (Task 10's `set_output` propagation, Task 14's `PYCARET_RUNS_BACKEND` setting name, Task 11's exact `_fit_state` attribute name) rather than guessing at unread code — each names exactly what to check and what to do based on the result, not an open-ended "handle it."

**3. Type consistency:** `StepCard`/`TransformStep.to_card()` used consistently from Task 1 through Task 15. `steps_json` shape (`id`/`type`/`columns`/`params`/`enabled`) is identical across the DB model (Task 12), the compiler (Task 10), the Pydantic schema (Task 13), and every test fixture. `PipelineSpec.family_id`/`version` semantics match the existing `Pipeline` artifact table's convention (Task 12 docstring cross-references it). `dispatch_run(..., pipeline_spec=...)` and `RunSpec.pipeline_spec_steps` names are used identically across Tasks 13/14.
