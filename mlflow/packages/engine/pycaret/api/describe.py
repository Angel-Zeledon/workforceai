"""Static + runtime introspection functions for the UI / agent.

Every model and metric in the returned cards is *derived* from the engine's own
container registries (``pycaret.containers.models.*`` /
``pycaret.containers.metrics.*``) by :mod:`pycaret.api.catalogue`. There is no
hand-maintained catalogue: a model class added to a registry shows up in
``list_models`` — and therefore in the UI's algorithm dropdown — with no change
here. Only the setup-parameter schema below is hand-written, because
``Experiment.fit``'s keyword surface is defined in this codebase rather than
discovered from a registry.

``list_available_models(experiment)`` narrows the same catalogue to one live
experiment's task.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pycaret.api.cards import MetricCard, ModelCard, ParameterCard, ParameterKind, StepCard
from pycaret.api.schemas import SetupParamSchema
from pycaret.core.errors import ConfigurationError, UnknownModelError
from pycaret.core.tasks import TaskType

if TYPE_CHECKING:
    from pycaret.core.experiment import Experiment


# -----------------------------------------------------------------------------
# Setup-parameter schema (the common kwargs accepted by every Experiment.fit).
#
# This is the same cross-task core — task subclasses may extend it. A React
# form can render directly from the returned `SetupParamSchema`.
# -----------------------------------------------------------------------------


def _common_setup_params(task: TaskType) -> list[ParameterCard]:
    """Return the schema of every ``setup(...)`` knob exposed for ``task``.

    Hand-curated so each task only sees the params it actually accepts —
    e.g. clustering has no ``train_size``, time-series has no ``normalize``.
    Adding a new param? Add it here once, set the right group + help, and
    the React form picks it up automatically (no client work needed).
    """
    is_supervised = task in (TaskType.CLASSIFICATION, TaskType.REGRESSION)
    is_unsupervised = task in (TaskType.CLUSTERING, TaskType.ANOMALY)
    is_time_series = task == TaskType.TIME_SERIES

    if task == TaskType.CLASSIFICATION:
        fold_default = "stratifiedkfold"
        fold_choices = [
            "kfold",
            "stratifiedkfold",
            "groupkfold",
            "stratifiedgroupkfold",
            "time_holdout",
        ]
    elif task == TaskType.REGRESSION:
        fold_default = "kfold"
        fold_choices = ["kfold", "groupkfold", "time_holdout"]
    elif task == TaskType.TIME_SERIES:
        fold_default = "expanding"
        fold_choices = ["expanding", "sliding"]
    else:
        fold_default = "kfold"
        fold_choices = ["kfold"]

    params: list[ParameterCard] = []

    # ─── Data ──────────────────────────────────────────────────────
    if is_supervised:
        params.append(
            ParameterCard(
                name="target",
                kind=ParameterKind.COLUMN,
                required=True,
                group="Data",
                description="Column the model will learn to predict.",
            )
        )
        params.append(
            ParameterCard(
                name="train_size",
                kind=ParameterKind.FLOAT,
                default=0.7,
                minimum=0.1,
                maximum=0.99,
                group="Data",
                description=(
                    "Fraction of rows used for training; the remainder becomes "
                    "the holdout used to evaluate the final model."
                ),
            )
        )
    if is_time_series:
        params.append(
            ParameterCard(
                name="fh",
                kind=ParameterKind.INT,
                default=1,
                minimum=1,
                group="Data",
                description="Forecast horizon — how many steps ahead to predict.",
            )
        )
        params.append(
            ParameterCard(
                name="seasonal_period",
                kind=ParameterKind.INT,
                default=None,
                minimum=1,
                group="Data",
                description=(
                    "Seasonality length in steps (e.g. 12 for monthly with "
                    "yearly cycle). None lets the engine auto-detect."
                ),
            )
        )

    # ─── Preprocessing ────────────────────────────────────────────
    params.append(
        ParameterCard(
            name="preprocess",
            kind=ParameterKind.BOOL,
            default=True,
            group="Preprocessing",
            description=(
                "Master switch — when off, the dataset is fed to the model "
                "untouched. Useful when your data is already pipelined."
            ),
        )
    )
    if not is_time_series:
        params.append(
            ParameterCard(
                name="normalize",
                kind=ParameterKind.BOOL,
                default=False,
                group="Preprocessing",
                description=(
                    "Scale numeric features to zero-mean / unit-variance. "
                    "Helps distance-based models (KNN, SVM, neural nets)."
                ),
            )
        )
        params.append(
            ParameterCard(
                name="transformation",
                kind=ParameterKind.BOOL,
                default=False,
                group="Preprocessing",
                description=(
                    "Apply a power transform (Yeo-Johnson) to push numeric "
                    "features toward a Gaussian distribution."
                ),
            )
        )
    if is_supervised:
        params.append(
            ParameterCard(
                name="remove_outliers",
                kind=ParameterKind.BOOL,
                default=False,
                group="Preprocessing",
                description=(
                    "Drop rows flagged as outliers by Isolation Forest before "
                    "training. Off by default — outliers are sometimes signal."
                ),
            )
        )

    # ─── Feature engineering ──────────────────────────────────────
    if not is_time_series:
        params.append(
            ParameterCard(
                name="feature_selection",
                kind=ParameterKind.BOOL,
                default=False,
                group="Feature engineering",
                description=(
                    "Run a quick importance pass and drop low-signal features "
                    "before training. Speeds up high-cardinality datasets."
                ),
            )
        )

    # ─── Cross-validation ─────────────────────────────────────────
    if not is_unsupervised:
        params.append(
            ParameterCard(
                name="fold",
                kind=ParameterKind.INT,
                default=3 if is_time_series else 10,
                minimum=2,
                maximum=100,
                group="Cross-validation",
                description=("Number of CV folds. Higher = more stable metrics, slower runs."),
            )
        )
        params.append(
            ParameterCard(
                name="fold_strategy",
                kind=ParameterKind.ENUM,
                default=fold_default,
                choices=fold_choices,
                group="Cross-validation",
                description=(
                    "How to split each fold. Stratified preserves class balance "
                    "for classification; group strategies keep every group in "
                    "one fold (they need fold_groups); time_holdout tests on the "
                    "most recent rows by time_column; expanding/sliding are "
                    "time-series safe."
                ),
            )
        )
    if is_supervised:
        params.append(
            ParameterCard(
                name="fold_groups",
                kind=ParameterKind.COLUMN,
                default=None,
                group="Cross-validation",
                description=(
                    "Column whose value identifies a group of related rows (a "
                    "patient, a store, a user). Every group stays whole: in one "
                    "CV fold and on one side of the train/test split, so scores "
                    "don't leak between related rows. The column is not used as "
                    "a feature. Needs a group fold_strategy."
                ),
            )
        )
        params.append(
            ParameterCard(
                name="time_column",
                kind=ParameterKind.COLUMN,
                default=None,
                group="Cross-validation",
                description=(
                    "Date column for out-of-time validation (fold_strategy="
                    "'time_holdout'): the most recent rows are the test, and "
                    "every fold is scored on rows later than the ones it "
                    "learned from, like the model will be used next month."
                ),
            )
        )

    # ─── Reproducibility ──────────────────────────────────────────
    params.append(
        ParameterCard(
            name="session_id",
            kind=ParameterKind.INT,
            default=None,
            group="Reproducibility",
            description=(
                "Random seed. Pin this to make a run reproducible row-for-row; "
                "leave None to let the engine pick a fresh seed."
            ),
        )
    )

    # ─── Compute ──────────────────────────────────────────────────
    params.append(
        ParameterCard(
            name="n_jobs",
            kind=ParameterKind.INT,
            default=-1,
            group="Compute",
            description="Parallel worker count. -1 uses every CPU core.",
        )
    )
    params.append(
        ParameterCard(
            name="use_gpu",
            kind=ParameterKind.BOOL,
            default=False,
            group="Compute",
            description=(
                "Route GPU-capable models (XGBoost / LightGBM / CatBoost) to "
                "their GPU backends. Quietly ignored when no GPU is visible."
            ),
        )
    )

    # ─── Logging ──────────────────────────────────────────────────
    params.append(
        ParameterCard(
            name="log_experiment",
            kind=ParameterKind.BOOL,
            default=False,
            group="Logging",
            description=(
                "Capture every engine event in the run's structured log. "
                "Always on for the platform — toggle this off only when "
                "running the engine standalone."
            ),
        )
    )
    params.append(
        ParameterCard(
            name="verbose",
            kind=ParameterKind.BOOL,
            default=False,
            group="Logging",
            description="Print engine progress to stdout (notebook-style).",
        )
    )
    return params


# -----------------------------------------------------------------------------
# Public API
# -----------------------------------------------------------------------------


def _coerce_task(task: TaskType | str) -> TaskType:
    if isinstance(task, TaskType):
        return task
    try:
        return TaskType(task)
    except ValueError as e:
        raise ConfigurationError(
            f"Unknown task: {task!r}", code="task_unknown", task=str(task)
        ) from e


def list_models(task: TaskType | str) -> list[ModelCard]:
    """Return every model the engine can train for ``task``.

    Derived from the task's container registry, so the list covers all five
    task types and grows automatically when a container class is added.
    ``hyperparameters`` is left empty here — deriving it means instantiating
    and introspecting every estimator, which would make an
    all-models response an order of magnitude more expensive for data the
    caller usually doesn't want. Ask ``describe_model`` for one model's knobs.
    """
    from pycaret.api import catalogue

    return catalogue.model_cards(_coerce_task(task))


def describe_model(task: TaskType | str, model_id: str) -> ModelCard:
    """Return one model's card, including its derived hyperparameters.

    This is the schema the UI's manual mode renders: every constructor
    parameter with its name, render kind, engine-effective default and — for
    the parameters the tuner searches — its range.
    """
    from pycaret.api import catalogue

    task = _coerce_task(task)
    card = catalogue.model_card(task, model_id)
    if card is None:
        raise UnknownModelError(f"{model_id!r} is not a registered model for task {task!r}.")
    return card


def list_metrics(task: TaskType | str) -> list[MetricCard]:
    """Return every metric registered for ``task``, from its metric registry.

    ``MetricCard.id`` is the leaderboard column name (the container's
    ``display_name``), which is what ``compare_models(sort=...)`` matches on.
    """
    from pycaret.api import catalogue

    return catalogue.metric_cards(_coerce_task(task))


def describe_setup_params(task: TaskType | str) -> SetupParamSchema:
    """Return the schema describing every parameter `setup(...)` accepts.

    Schema is task-aware — params that don't apply to the chosen task
    (e.g. ``train_size`` for clustering) are filtered out. Groups are
    emitted in display order: Data → Preprocessing → Feature engineering
    → Cross-validation → Reproducibility → Compute → Logging.
    """
    task = _coerce_task(task)
    params = _common_setup_params(task)
    groups: list[str] = []
    seen: set[str] = set()
    for p in params:
        if p.group and p.group not in seen:
            groups.append(p.group)
            seen.add(p.group)
    return SetupParamSchema(task=task.value, parameters=params, groups=groups)


def list_available_models(experiment: Experiment) -> list[ModelCard]:
    """Runtime-aware model list for a specific live experiment.

    Flags `is_available=False` on cards whose library is missing. Uses the
    static registry as the source of truth for card metadata — availability
    is the only runtime-derived field.
    """
    from dataclasses import replace

    cards = list_models(experiment.task)
    available = _available_libraries()
    return [
        replace(card, is_available=(card.library in available or card.library == "sklearn"))
        for card in cards
    ]


def _available_libraries() -> set[str]:
    """Return the set of optional-dep libraries importable in this env."""
    from importlib.util import find_spec

    libs = {"sklearn"}  # always present as a core dep
    for name in ("xgboost", "catboost", "lightgbm", "sktime", "pyod"):
        if find_spec(name) is not None:
            libs.add(name)
    return libs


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
