"""Derive the model / metric catalogues from the engine's own registries.

Why this module exists
----------------------
Until session 47 the introspection layer shipped a *hand-written* list of
``ModelCard`` literals covering classification and regression only. Three of
the five task types (clustering, anomaly, time series) therefore answered
``list_models()`` with ``[]``, which propagated all the way to an empty
algorithm dropdown in the web UI — a user could build a clustering pipeline
and then not be able to pick an algorithm at all.

The registries in ``pycaret.containers.models.*`` already know every model the
engine can train: each exposes ``get_all_model_containers(experiment)``. This
module builds a *static* stand-in for ``experiment`` so those registries can be
enumerated without a dataset, and maps each container onto a ``ModelCard``.
Adding a new container class to a registry therefore makes the model appear in
the UI with no change here — the requirement PORPUSE.md §7 states as
"automáticamente sin modificar código. No mantener listas manuales."

What the catalogue reflects
---------------------------
Container ``__init__`` bodies self-disable (``self.active = False``) when their
optional package is missing — XGBoost, LightGBM, CatBoost, kmodes, Prophet,
TBATS. Such a container never sets ``id``/``name``/``tune_grid``, so there is
nothing to build a card from: the catalogue lists exactly the models this
interpreter can actually train. That is the honest reading of
``ModelCard.is_available`` and avoids offering the user an algorithm that would
fail at fit time.

The static context
------------------
Container constructors read a handful of attributes off the experiment
(``seed`` / ``gpu_param`` / ``n_jobs_param`` / ``X_train`` and, for time
series, the seasonality vector). ``_CatalogueContext`` supplies neutral values
for all of them. Two consequences worth knowing:

- A few search ranges are dataset-shaped (``omp``'s ``n_nonzero_coefs`` is
  ``1..n_features``). Against the static context they are derived from a
  synthetic frame, so treat those bounds as indicative rather than exact.
- Seasonality is declared present with ``sp=12`` so the seasonal forecasters
  (``snaive``, ``stlf``, …) appear in the catalogue at all; a real experiment
  re-derives seasonality from the series.
"""

from __future__ import annotations

import inspect
import re
import warnings
from functools import cache
from typing import TYPE_CHECKING, Any

from pycaret.api.cards import MetricCard, ModelCard, ParameterCard, ParameterKind
from pycaret.api.param_knowledge import effect_for, is_specific_effect
from pycaret.api.traits import algorithm_traits
from pycaret.api.param_ranges import (
    docstring_valid_range,
    option_sort_key,
    sklearn_options,
    sklearn_valid_range,
)
from pycaret.core.tasks import TaskType

if TYPE_CHECKING:
    from collections.abc import Iterable

# Parameters every registry injects for plumbing rather than modelling. They
# are not knobs a user should be tuning from a form, and surfacing them would
# bury the real hyperparameters.
_INFRASTRUCTURE_PARAMS = frozenset(
    {
        "random_state",
        "n_jobs",
        "verbose",
        "verbosity",
        "silent",
        "warm_start",
        "copy_X",
        "copy",
        "memory",
    }
)

# Group labels used on the derived ``ParameterCard``s. The first holds the
# parameters the engine's own tuner searches (so they carry a real range); the
# second is the rest of the estimator's constructor surface.
_GROUP_SEARCHED = "Search space"
_GROUP_OTHER = "Other parameters"

# Human prose that the hand-written cards carried and the containers do not.
# This is an *override layer only* — catalogue membership comes from the
# registries. A model missing from this table still appears; it just falls back
# to the first sentence of its estimator's docstring.
_MODEL_DESCRIPTIONS: dict[tuple[TaskType, str], str] = {
    (TaskType.CLASSIFICATION, "lr"): "Linear model for binary/multiclass classification.",
}

# Free-form filter labels. Not derivable from the containers (nothing records
# "this is a tree ensemble"), so they are curated — but, again, they only
# decorate cards the registry produced.
_MODEL_TAGS: dict[tuple[TaskType, str], list[str]] = {
    (TaskType.CLASSIFICATION, "lr"): ["linear", "probabilistic"],
    (TaskType.CLASSIFICATION, "knn"): ["instance-based"],
    (TaskType.CLASSIFICATION, "nb"): ["probabilistic", "linear"],
    (TaskType.CLASSIFICATION, "dt"): ["tree"],
    (TaskType.CLASSIFICATION, "svm"): ["linear", "margin-based"],
    (TaskType.CLASSIFICATION, "rbfsvm"): ["margin-based"],
    (TaskType.CLASSIFICATION, "gpc"): ["probabilistic"],
    (TaskType.CLASSIFICATION, "mlp"): ["neural"],
    (TaskType.CLASSIFICATION, "ridge"): ["linear"],
    (TaskType.CLASSIFICATION, "rf"): ["tree", "ensemble"],
    (TaskType.CLASSIFICATION, "qda"): ["probabilistic"],
    (TaskType.CLASSIFICATION, "ada"): ["boosted"],
    (TaskType.CLASSIFICATION, "gbc"): ["boosted"],
    (TaskType.CLASSIFICATION, "lda"): ["linear", "probabilistic"],
    (TaskType.CLASSIFICATION, "et"): ["tree", "ensemble"],
    (TaskType.CLASSIFICATION, "xgboost"): ["boosted", "ensemble"],
    (TaskType.CLASSIFICATION, "lightgbm"): ["boosted", "ensemble"],
    (TaskType.CLASSIFICATION, "catboost"): ["boosted", "ensemble"],
    (TaskType.CLASSIFICATION, "dummy"): ["baseline"],
    (TaskType.CLASSIFICATION, "torch_mlp"): ["neural", "deep learning"],
    (TaskType.CLASSIFICATION, "keras_mlp"): ["neural", "deep learning"],
    (TaskType.REGRESSION, "lr"): ["linear"],
    (TaskType.REGRESSION, "lasso"): ["linear", "regularized"],
    (TaskType.REGRESSION, "ridge"): ["linear", "regularized"],
    (TaskType.REGRESSION, "en"): ["linear", "regularized"],
    (TaskType.REGRESSION, "lar"): ["linear"],
    (TaskType.REGRESSION, "llar"): ["linear", "regularized"],
    (TaskType.REGRESSION, "omp"): ["linear", "sparse"],
    (TaskType.REGRESSION, "br"): ["linear", "probabilistic"],
    (TaskType.REGRESSION, "ard"): ["linear", "probabilistic"],
    (TaskType.REGRESSION, "par"): ["linear", "online"],
    (TaskType.REGRESSION, "ransac"): ["linear", "robust"],
    (TaskType.REGRESSION, "tr"): ["linear", "robust"],
    (TaskType.REGRESSION, "huber"): ["linear", "robust"],
    (TaskType.REGRESSION, "kr"): ["kernel"],
    (TaskType.REGRESSION, "svm"): ["kernel"],
    (TaskType.REGRESSION, "knn"): ["instance-based"],
    (TaskType.REGRESSION, "dt"): ["tree"],
    (TaskType.REGRESSION, "rf"): ["tree", "ensemble"],
    (TaskType.REGRESSION, "et"): ["tree", "ensemble"],
    (TaskType.REGRESSION, "ada"): ["boosted"],
    (TaskType.REGRESSION, "gbr"): ["boosted"],
    (TaskType.REGRESSION, "mlp"): ["neural"],
    (TaskType.REGRESSION, "xgboost"): ["boosted", "ensemble"],
    (TaskType.REGRESSION, "lightgbm"): ["boosted", "ensemble"],
    (TaskType.REGRESSION, "catboost"): ["boosted", "ensemble"],
    (TaskType.REGRESSION, "dummy"): ["baseline"],
    (TaskType.REGRESSION, "torch_mlp"): ["neural", "deep learning"],
    (TaskType.REGRESSION, "keras_mlp"): ["neural", "deep learning"],
}

# Longer human names + blurbs for metrics. Containers carry terse ids ("AUC",
# "MAE"); these expand them for the UI without inventing membership.
_METRIC_PROSE: dict[str, tuple[str, str]] = {
    "Accuracy": ("Accuracy", "Classification accuracy (fraction correct)."),
    "AUC": ("Area Under the Curve", "ROC AUC (binary); weighted OvR for multiclass."),
    "Recall": ("Recall", "True-positive rate."),
    "Prec.": ("Precision", "Fraction of positive predictions that were correct."),
    "F1": ("F1 Score", "Harmonic mean of precision and recall."),
    "Kappa": ("Cohen's Kappa", "Agreement corrected for chance."),
    "MCC": ("Matthews Correlation Coefficient", "Balanced correlation for imbalanced classes."),
    "MAE": ("Mean Absolute Error", "Average absolute residual, in target units."),
    "MSE": ("Mean Squared Error", "Average squared residual; punishes large errors."),
    "RMSE": ("Root Mean Squared Error", "Square root of MSE, back in target units."),
    "R2": ("R-Squared", "Fraction of target variance the model explains."),
    "RMSLE": ("Root Mean Squared Log Error", "RMSE on log1p values; scale-insensitive."),
    "MAPE": ("Mean Absolute Percentage Error", "Average absolute error as a fraction of truth."),
    "SMAPE": ("Symmetric Mean Absolute Percentage Error", "MAPE symmetric in over/under-shoot."),
    "MASE": ("Mean Absolute Scaled Error", "Error scaled by a naive seasonal forecast."),
    "RMSSE": ("Root Mean Squared Scaled Error", "RMSE scaled by a naive seasonal forecast."),
    "COVERAGE": ("Prediction-Interval Coverage", "Fraction of truths inside the interval."),
    "Silhouette": ("Silhouette Score", "Cohesion vs. separation, in [-1, 1]."),
    "Calinski-Harabasz": ("Calinski-Harabasz Index", "Between/within cluster dispersion ratio."),
    "Davies-Bouldin": ("Davies-Bouldin Index", "Average worst-case cluster similarity."),
    "Homogeneity": ("Homogeneity Score", "Each cluster holds one true class (needs labels)."),
    "Rand Index": ("Adjusted Rand Index", "Agreement with true labels, chance-corrected."),
    "Completeness": ("Completeness Score", "Each true class lands in one cluster (needs labels)."),
}

# The metric ``compare_models`` sorts by when the caller passes none. Mirrors
# ``SupervisedExperimentMixin._compare_models_native`` for the supervised
# tasks; the unsupervised / TS defaults follow their own leaderboards.
_DEFAULT_METRIC_BY_TASK: dict[TaskType, str] = {
    TaskType.CLASSIFICATION: "Accuracy",
    TaskType.REGRESSION: "R2",
    TaskType.CLUSTERING: "Silhouette",
    TaskType.TIME_SERIES: "MASE",
}


class _CatalogueContext:
    """Static stand-in for an ``Experiment``, for registry enumeration only.

    Container constructors read experiment attributes to size their defaults
    and search grids. Nothing here is used to fit anything — the object exists
    so the registries can be walked without a dataset. Values are chosen to
    maximise the number of containers that stay ``active``: seasonality is
    declared present (otherwise every seasonal forecaster disables itself) and
    no prediction-interval / exogenous enforcement is requested.
    """

    def __init__(self) -> None:
        import numpy as np
        import pandas as pd

        # Ten columns, hundred rows: enough that size-gated defaults (KNN's
        # neighbour count, the MLP's batch size) resolve to their normal
        # branch instead of a degenerate one.
        self.X_train = pd.DataFrame(
            np.zeros((100, 10)), columns=[f"feature_{i}" for i in range(10)]
        )
        self.seed = 42
        self.gpu_param = False
        self.n_jobs_param = 1
        self.is_multiclass = False
        # Time-series specifics.
        self.seasonality_present = True
        self.primary_sp_to_use = 12
        self.all_sps_to_use = [12]
        self.strictly_positive = True
        self.seasonality_type = "mul"
        self.enforce_pi = False
        self.enforce_exogenous = False
        self.exogenous_present = False
        self.fe_target_rr = None
        self.index_type = "period"

    def get_engine(self, id: str) -> str | None:  # noqa: A002 — registry calls it `id`
        """Always the container's own default; engine selection is runtime state."""
        return None


def _registry_module(task: TaskType) -> Any:
    """Import the model-container module for ``task``.

    Imported lazily and per-task because the time-series registry drags in the
    whole sktime chain, which is an optional extra.
    """
    if task == TaskType.CLASSIFICATION:
        from pycaret.containers.models import classification as module
    elif task == TaskType.REGRESSION:
        from pycaret.containers.models import regression as module
    elif task == TaskType.CLUSTERING:
        from pycaret.containers.models import clustering as module
    elif task == TaskType.ANOMALY:
        from pycaret.containers.models import anomaly as module
    else:
        from pycaret.containers.models import time_series as module
    return module


def _metric_module(task: TaskType) -> Any:
    """Import the metric-container module for ``task``. Lazy, same reason."""
    if task == TaskType.CLASSIFICATION:
        from pycaret.containers.metrics import classification as module
    elif task == TaskType.REGRESSION:
        from pycaret.containers.metrics import regression as module
    elif task == TaskType.CLUSTERING:
        from pycaret.containers.metrics import clustering as module
    elif task == TaskType.ANOMALY:
        from pycaret.containers.metrics import anomaly as module
    else:
        from pycaret.containers.metrics import time_series as module
    return module


@cache
def model_containers(task: TaskType) -> dict[str, Any]:
    """Return ``{model_id: container}`` for ``task``, built once per process.

    Cached because instantiating a registry constructs every estimator class
    it holds, which is far too slow to repeat on each ``GET /describe/models``.
    The result only depends on which packages are importable, and that cannot
    change inside a running interpreter.
    """
    module = _registry_module(task)
    with warnings.catch_warnings():
        # Containers whose optional package is missing emit a soft-dependency
        # warning on the way to setting ``active = False``. That is expected
        # here — enumerating the registry is not an error condition.
        warnings.simplefilter("ignore")
        try:
            containers = dict(module.get_all_model_containers(_CatalogueContext(), False))
        except Exception:  # noqa: BLE001 — a broken registry must not 500 the UI
            return {}

    if task == TaskType.TIME_SERIES:
        # Mirror ``Experiment.models()``: containers whose ``model_type`` is
        # outside ``TSModelTypes`` (the ensemble forecaster) are engine
        # internals, not user-selectable algorithms.
        try:
            from pycaret.utils.time_series import TSModelTypes

            allowed = set(TSModelTypes)
            containers = {
                k: c for k, c in containers.items() if getattr(c, "model_type", None) in allowed
            }
        except Exception:  # noqa: BLE001
            pass

    return {k: c for k, c in containers.items() if not getattr(c, "is_special", False)}


@cache
def metric_containers(task: TaskType) -> dict[str, Any]:
    """Return ``{metric_id: container}`` for ``task``. Cached, same rationale."""
    module = _metric_module(task)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return dict(module.get_all_metric_containers({}, raise_errors=False))
        except Exception:  # noqa: BLE001
            return {}


# --------------------------------------------------------------------------
# container → ModelCard
# --------------------------------------------------------------------------


def _first_sentence(text: str) -> str:
    """Return the leading sentence of a docstring, collapsed to one line.

    Estimator docstrings open with a one-line summary ("Logistic Regression
    (aka logit, MaxEnt) classifier."), which is a better description for a
    developer than anything we could invent.
    """
    stripped = text.strip()
    if not stripped:
        return ""
    # Take the leading paragraph, then its first sentence.
    paragraph = stripped.split("\n\n", 1)[0]
    collapsed = re.sub(r"\s+", " ", paragraph).strip()
    match = re.search(r"^(.+?[.!?])(\s|$)", collapsed)
    sentence = match.group(1) if match else collapsed
    return sentence if len(sentence) <= 240 else sentence[:237].rstrip() + "…"


def _model_description(task: TaskType, model_id: str, class_def: type | None) -> str:
    """Curated prose if we have it, else the estimator's own summary line."""
    override = _MODEL_DESCRIPTIONS.get((task, model_id))
    if override:
        return override
    if class_def is None:
        return ""
    try:
        return _first_sentence(inspect.getdoc(class_def) or "")
    except Exception:  # noqa: BLE001
        return ""


# (family, module-path fragments); first match wins.
_FAMILY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Trees & ensembles", ("sklearn.ensemble", "sklearn.tree", "xgboost", "lightgbm", "catboost")),
    ("Linear models", ("sklearn.linear_model", "sklearn.discriminant_analysis")),
    ("Neighbors", ("sklearn.neighbors",)),
    ("Support vector machines", ("sklearn.svm",)),
    ("Naive Bayes", ("sklearn.naive_bayes",)),
    # ``pycaret.deep`` holds the optional torch / keras MLPs (``deep`` extras).
    ("Neural networks", ("sklearn.neural_network", "pycaret.deep")),
    ("Clustering", ("sklearn.cluster", "kmodes")),
    ("Anomaly detection", ("pyod",)),
    ("Forecasting", ("sktime", "statsmodels", "prophet")),
)


def model_family(task: TaskType, class_def: type | None) -> str:
    """Deterministic algorithm family from the estimator's module path.

    Module path first (first rule wins), then the task as a fallback for
    anomaly / time-series, else ``"Other"``.
    """
    module = str(getattr(class_def, "__module__", "") or "")
    for family, fragments in _FAMILY_RULES:
        if any(f in module for f in fragments):
            return family
    if task == TaskType.ANOMALY:
        return "Anomaly detection"
    if task == TaskType.TIME_SERIES:
        return "Forecasting"
    return "Other"


def _model_card(task: TaskType, container: Any, *, with_hyperparameters: bool) -> ModelCard:
    """Map one registry container onto the ``ModelCard`` UI contract."""
    class_def = getattr(container, "class_def", None)
    try:
        library = container.get_package_name()
    except Exception:  # noqa: BLE001
        library = ""
    model_id = str(container.id)
    return ModelCard(
        id=model_id,
        name=str(getattr(container, "name", model_id)),
        task=task.value,
        description=_model_description(task, model_id, class_def),
        library=library,
        gpu_enabled=bool(getattr(container, "is_gpu_enabled", False)),
        is_turbo=bool(getattr(container, "is_turbo", True)),
        # The container instantiated, so its estimator imported: the model is
        # trainable in this environment by construction.
        is_available=True,
        hyperparameters=(hyperparameter_cards(container, task) if with_hyperparameters else []),
        tags=list(_MODEL_TAGS.get((task, model_id), [])),
        family=model_family(task, class_def),
        traits=algorithm_traits(task, model_id).to_dict(),
    )


def model_cards(task: TaskType) -> list[ModelCard]:
    """Every user-selectable model for ``task``, sorted by display name."""
    cards = [
        _model_card(task, c, with_hyperparameters=False) for c in model_containers(task).values()
    ]
    return sorted(cards, key=lambda c: c.name.lower())


def model_card(task: TaskType, model_id: str) -> ModelCard | None:
    """One model's card *with* its hyperparameters, or ``None`` if unknown."""
    container = model_containers(task).get(model_id)
    if container is None:
        return None
    return _model_card(task, container, with_hyperparameters=True)


def tuning_space(task: TaskType, model_id: str, fixed: Iterable[str] = ()) -> dict[str, Any] | None:
    """What a tuning run of ``model_id`` would search, or ``None`` if unknown.

    Returns ``{"params": [...], "grid_sizes": {name: n_values}}``: ``params``
    are the searchable parameter names (``tune_grid`` plus
    ``tune_distribution``) and ``grid_sizes`` the discrete option counts used
    by grid search. Names in ``fixed`` (manual parameters) are excluded.
    """
    container = model_containers(task).get(model_id)
    if container is None:
        return None
    skip = set(fixed)
    grid = {
        k: len(list(v or []))
        for k, v in dict(getattr(container, "tune_grid", {}) or {}).items()
        if k not in skip
    }
    dist = dict(getattr(container, "tune_distribution", {}) or {})
    names = sorted((set(grid) | set(dist)) - skip)
    return {"params": names, "grid_sizes": grid}


# --------------------------------------------------------------------------
# container → MetricCard
# --------------------------------------------------------------------------


def metric_cards(task: TaskType) -> list[MetricCard]:
    """Every metric registered for ``task``.

    ``id`` is the container's ``display_name`` rather than its registry key
    because that is the string the leaderboard columns carry and therefore the
    string ``compare_models(sort=...)`` expects. Sending back ``"acc"`` would
    silently fail to sort.
    """
    default_id = _DEFAULT_METRIC_BY_TASK.get(task)
    cards: list[MetricCard] = []
    for container in metric_containers(task).values():
        display = str(getattr(container, "display_name", None) or container.name)
        name, description = _METRIC_PROSE.get(display, (str(container.name), ""))
        cards.append(
            MetricCard(
                id=display,
                name=name,
                task=task.value,
                greater_is_better=bool(getattr(container, "greater_is_better", True)),
                description=description,
                is_default=(display == default_id),
                is_available=True,
            )
        )
    return cards


# --------------------------------------------------------------------------
# container → list[ParameterCard]  (the manual-mode form schema)
# --------------------------------------------------------------------------


def _as_scalar(value: Any) -> tuple[bool, Any]:
    """Coerce ``value`` to a JSON-safe scalar.

    Returns ``(ok, coerced)``. ``ok`` is False for anything a form cannot
    round-trip — nested estimators, callables, dicts used as sentinel values
    (``class_weight={}``), numpy arrays. ``ModelCard.to_dict()`` is documented
    to survive ``json.dumps`` without a custom encoder, so anything unsafe has
    to be dropped rather than reprd into a lie.
    """
    if value is None or isinstance(value, str):
        return True, value
    if isinstance(value, bool):
        return True, value
    if isinstance(value, int):
        return True, int(value)
    if isinstance(value, float):
        # NaN / inf are not JSON.
        return (value == value and value not in (float("inf"), float("-inf"))), float(value)
    # numpy scalars quack like Python numbers but json.dumps rejects them.
    item = getattr(value, "item", None)
    if callable(item) and getattr(value, "shape", None) == ():
        try:
            return _as_scalar(item())
        except Exception:  # noqa: BLE001
            return False, None
    return False, None


def _numeric_bounds(values: Iterable[Any]) -> tuple[float | None, float | None]:
    """Min/max over the numeric members of ``values`` (``None`` when empty)."""
    nums = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not nums:
        return None, None
    return float(min(nums)), float(max(nums))


def _kind_from_choices(choices: list[Any]) -> tuple[ParameterKind, list[Any] | None, Any, Any]:
    """Infer ``(kind, choices, minimum, maximum)`` from a search-grid list.

    Numeric grids become a bounded INT/FLOAT rather than an ENUM: the engine
    generates them with ``np_list_arange`` and they routinely run to thousands
    of entries, which is a range, not a dropdown.
    """
    if not choices:
        return ParameterKind.UNKNOWN, None, None, None
    if all(isinstance(v, bool) for v in choices):
        return ParameterKind.BOOL, None, None, None
    numeric = [v for v in choices if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if numeric and len(numeric) == len(choices):
        lo, hi = _numeric_bounds(numeric)
        if all(isinstance(v, int) for v in numeric):
            return ParameterKind.INT, None, lo, hi
        return ParameterKind.FLOAT, None, lo, hi
    strings = [v for v in choices if isinstance(v, str)]
    if strings:
        # Mixed string/None grids (``max_features=[None, "sqrt", "log2"]``)
        # keep the strings; ``None`` is reachable through the form's
        # "— none —" option because the parameter is not required.
        return ParameterKind.ENUM, strings, None, None
    return ParameterKind.UNKNOWN, None, None, None


def _kind_from_default(default: Any) -> ParameterKind:
    """Last-resort render hint, taken from the default value's Python type."""
    if isinstance(default, bool):
        return ParameterKind.BOOL
    if isinstance(default, int):
        return ParameterKind.INT
    if isinstance(default, float):
        return ParameterKind.FLOAT
    if isinstance(default, str):
        return ParameterKind.STRING
    return ParameterKind.UNKNOWN


def _signature_defaults(class_def: type) -> dict[str, Any]:
    """Declared constructor defaults, keyed by parameter name.

    ``get_params()`` is preferred where available because it reflects the
    container's own ``args`` overrides; this is the fallback for estimators
    that refuse to instantiate without arguments.
    """
    try:
        signature = inspect.signature(class_def.__init__)
    except (TypeError, ValueError):
        return {}
    out: dict[str, Any] = {}
    for name, param in signature.parameters.items():
        if name == "self" or param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        out[name] = None if param.default is inspect.Parameter.empty else param.default
    return out


def _effective_defaults(container: Any) -> dict[str, Any]:
    """The parameter values a run would actually start from.

    Instantiating with the container's ``args`` matters: PyCaret pins things
    like ``max_iter=1000`` on logistic regression, and a form that showed
    sklearn's 100 would be showing a number the engine never uses.
    """
    class_def = getattr(container, "class_def", None)
    if class_def is None:
        return {}
    args = dict(getattr(container, "args", {}) or {})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for attempt in (args, {}):
            try:
                instance = class_def(**attempt)
                return dict(instance.get_params(deep=False))
            except Exception:  # noqa: BLE001 — fall through to the signature
                continue
    return _signature_defaults(class_def)


_PARAM_HEADING = re.compile(r"^\s*(Parameters|Args|Arguments)\s*$")
_SECTION_RULE = re.compile(r"^\s*-{3,}\s*$")
_PARAM_LINE = re.compile(r"^(\w+)\s*:\s*(.*)$")


_RST_ROLE = re.compile(r":(?:\w+:)?\w+:`~?([^`<]*?)(?:\s*<[^>]*>)?`")
_MAX_LONG_DESCRIPTION = 700


def _clean_rst(text: str) -> str:
    """Strip the RST markup numpydoc prose carries, leaving plain text."""
    text = _RST_ROLE.sub(r"\1", text)
    text = re.sub(r"``([^`]*)``", r"\1", text)
    text = re.sub(r"`([^`]*)`_{0,2}", r"\1", text)
    text = re.sub(r"\.\. \w+::.*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _long_description(lines: list[str]) -> str:
    """The entry's full first paragraph, cleaned and length-capped."""
    paragraph: list[str] = []
    for line in lines:
        if not line.strip():
            if paragraph:
                break
            continue
        if line.lstrip().startswith(".. "):
            break
        paragraph.append(line)
    text = _clean_rst(" ".join(paragraph))
    sentences = re.split(r"(?<=[.!?])\s+", text)
    # A trailing "...as follows:" sentence introduces a list we do not carry.
    if len(sentences) > 1 and sentences[-1].endswith(":"):
        sentences.pop()
    kept: list[str] = []
    for sentence in sentences:
        if kept and len(" ".join([*kept, sentence])) > _MAX_LONG_DESCRIPTION:
            break
        kept.append(sentence)
    text = " ".join(kept).rstrip(":").rstrip()
    if len(text) > _MAX_LONG_DESCRIPTION:
        text = text[: _MAX_LONG_DESCRIPTION - 1].rstrip() + "…"
    return text


def _docstring_param_help(class_def: type | None) -> dict[str, str]:
    """Extract ``{parameter: first sentence}`` from a numpydoc docstring."""
    return {k: v[0] for k, v in _docstring_param_entries(class_def).items()}


def _docstring_param_entries(class_def: type | None) -> dict[str, tuple[str, str, str]]:
    """Extract ``{parameter: (first sentence, long description, type line)}``.

    sklearn, pyod and sktime all document their constructor arguments in the
    same numpydoc block. Reading it is what lets the manual form explain what
    ``C`` or ``n_estimators`` mean without anyone re-typing scikit-learn's
    documentation into this repo. Best-effort by design: an unparsable
    docstring yields no help text, never an exception.
    """
    if class_def is None:
        return {}
    try:
        doc = inspect.getdoc(class_def) or ""
    except Exception:  # noqa: BLE001
        return {}
    lines = doc.splitlines()
    start = None
    for i in range(len(lines) - 1):
        if _PARAM_HEADING.match(lines[i]) and _SECTION_RULE.match(lines[i + 1]):
            start = i + 2
            break
    if start is None:
        return {}

    out: dict[str, tuple[str, str, str]] = {}
    current: str | None = None
    type_line = ""
    buffer: list[str] = []

    def _flush() -> None:
        if current and buffer:
            text = _first_sentence(_clean_rst(" ".join(buffer)))
            if text:
                out.setdefault(current, (text, _long_description(buffer), type_line))

    for i in range(start, len(lines)):
        line = lines[i]
        # A new numpydoc section ("Attributes\n----------") ends the block.
        if _SECTION_RULE.match(line):
            buffer = buffer[:-1]  # the heading we just consumed isn't prose
            break
        if not line.strip():
            buffer.append("")
            continue
        match = _PARAM_LINE.match(line)
        if match and not line.startswith((" ", "\t")):
            _flush()
            current = match.group(1)
            type_line = match.group(2)
            buffer = []
            continue
        if current:
            buffer.append(line.strip())
    _flush()
    return out


def _default_contradicts_kind(kind: ParameterKind, choices: list[Any] | None, default: Any) -> bool:
    """True when ``default``'s type cannot belong to the ``kind`` inferred from a search space."""
    if default is None:
        return False
    is_number = isinstance(default, (int, float)) and not isinstance(default, bool)
    if kind in (ParameterKind.INT, ParameterKind.FLOAT):
        return not is_number
    if kind == ParameterKind.ENUM and choices:
        if all(isinstance(c, str) for c in choices):
            return not isinstance(default, str)
        if all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in choices):
            return not is_number
    return False


def _resolve_effect(
    name: str,
    family: str,
    class_name: str | None,
    class_def: type | None,
    choices: list[Any] | None,
) -> dict[str, Any] | None:
    """Pick the effect note for one parameter, trimming pick-one notes to real options."""
    effect = effect_for(name, family, class_name)
    if effect is None or effect.get("kind") != "choice":
        return effect
    allowed = sklearn_options(class_def, name)
    if allowed is None and choices:
        allowed = ["None" if c is None else str(c) for c in choices]
    if allowed is None:
        # Without the real option list an unfiltered map could list values the
        # estimator rejects; the class-specific maps below it stay as written.
        if not is_specific_effect(name, family, class_name):
            return None
        allowed = list(effect["options"])
    options: dict[str, str] = {k: v for k, v in effect["options"].items() if k in allowed}
    if not options:
        return None
    effect["options"] = dict(sorted(options.items(), key=lambda kv: option_sort_key(kv[0])))
    return effect


def hyperparameter_cards(
    container: Any, task: TaskType = TaskType.CLASSIFICATION
) -> list[ParameterCard]:
    """Derive the manual-mode form schema for one model container.

    Every parameter of the estimator's constructor is surfaced with its name,
    render kind, and the default the engine would actually use. Parameters the
    engine's own tuner searches additionally carry a range, taken from the
    container's ``tune_distribution`` (real bounds) or ``tune_grid`` (the
    discrete fallback) — these are grouped first because they are the knobs
    that demonstrably matter for this model.

    Names are the raw Python identifiers on purpose: they map 1:1 onto the
    generated Python export, so a developer can move between the form and the
    script without a translation table.
    """
    class_def = getattr(container, "class_def", None)
    if class_def is None:
        return []

    from pycaret.internal.distributions import (
        CategoricalDistribution,
        DiscreteUniformDistribution,
        IntUniformDistribution,
        UniformDistribution,
    )

    defaults = _effective_defaults(container)
    if not defaults:
        defaults = _signature_defaults(class_def)
    tune_grid = dict(getattr(container, "tune_grid", {}) or {})
    tune_dist = dict(getattr(container, "tune_distribution", {}) or {})
    entries = _docstring_param_entries(class_def)
    family = model_family(task, class_def)
    class_name = getattr(class_def, "__name__", None)

    names = sorted((set(defaults) | set(tune_grid) | set(tune_dist)) - _INFRASTRUCTURE_PARAMS)

    cards: list[ParameterCard] = []
    for name in names:
        searched = name in tune_grid or name in tune_dist
        kind: ParameterKind = ParameterKind.UNKNOWN
        choices: list[Any] | None = None
        minimum: float | None = None
        maximum: float | None = None

        distribution = tune_dist.get(name)
        if isinstance(distribution, (UniformDistribution, DiscreteUniformDistribution)):
            kind = ParameterKind.FLOAT
            minimum, maximum = float(distribution.lower), float(distribution.upper)
        elif isinstance(distribution, IntUniformDistribution):
            kind = ParameterKind.INT
            minimum, maximum = float(distribution.lower), float(distribution.upper)
        else:
            raw = (
                list(distribution.values)
                if isinstance(distribution, CategoricalDistribution)
                else list(tune_grid.get(name, []) or [])
            )
            safe = [coerced for ok, coerced in (_as_scalar(v) for v in raw) if ok]
            kind, choices, minimum, maximum = _kind_from_choices(safe)

        default_ok, default_value = _as_scalar(defaults.get(name))
        if not default_ok:
            default_value = None
        if kind == ParameterKind.UNKNOWN:
            kind = _kind_from_default(default_value)
        # A bool default overrules a numeric-looking grid: ``[True, False]``
        # coerces to ints under some numpy grids.
        if isinstance(default_value, bool) and kind in (ParameterKind.INT, ParameterKind.FLOAT):
            kind, choices, minimum, maximum = ParameterKind.BOOL, None, None, None
        # A default whose type contradicts the search-space kind (e.g.
        # ``max_features="sqrt"`` beside a float range) means the space only
        # covers part of the legal values. Fall back to ``unknown`` so the
        # UI/validators accept anything; min/max/choices stay as hints.
        if _default_contradicts_kind(kind, choices, default_value):
            kind = ParameterKind.UNKNOWN

        short, long_text, type_line = entries.get(name, ("", "", ""))
        valid_range = sklearn_valid_range(class_def, name) or docstring_valid_range(type_line)
        cards.append(
            ParameterCard(
                name=name,
                kind=kind,
                default=default_value,
                description=short,
                long_description=long_text,
                valid_range=valid_range,
                effect=_resolve_effect(name, family, class_name, class_def, choices),
                choices=choices,
                minimum=minimum,
                maximum=maximum,
                required=False,
                group=_GROUP_SEARCHED if searched else _GROUP_OTHER,
            )
        )

    # Searched parameters first — they are the ones with a demonstrated effect
    # on this estimator — then everything else, each block alphabetical.
    cards.sort(key=lambda c: (c.group != _GROUP_SEARCHED, c.name))
    return cards


def parameter_groups(cards: list[ParameterCard]) -> list[str]:
    """Group labels in display order, for a ``SetupParamSchema``-shaped form."""
    seen: list[str] = []
    for card in cards:
        if card.group and card.group not in seen:
            seen.append(card.group)
    return seen
