"""Shared plumbing for the deep-learning estimator wrappers.

The engine hands estimators a **pandas DataFrame** (every pipeline runs with
``set_output("pandas")``). Neither skorch nor SciKeras want a DataFrame — skorch
in particular interprets one as a *dict of named inputs* and would try to feed a
multi-input network. Coercing to a contiguous ``float32`` matrix here, once, is
what keeps the wrappers a thin adapter rather than a debugging surface.
"""

from __future__ import annotations

import math
import numbers
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    import pandas as pd

__all__ = [
    "ACTIVATIONS",
    "OPTIMIZERS",
    "as_float32_matrix",
    "FrameworkStateMixin",
    "can_stratify",
    "coerce_hidden_layers",
    "hidden_layers_spec",
    "resolve_weight_decay",
    "validate_choice",
    "validation_last_order",
]

# Kept identical across both backends on purpose: a user comparing `torch_mlp`
# against `keras_mlp` should be tuning the same vocabulary, not translating.
ACTIVATIONS: tuple[str, ...] = ("relu", "tanh", "sigmoid", "elu", "selu")
OPTIMIZERS: tuple[str, ...] = ("adam", "adamw", "sgd", "rmsprop")


def as_float32_matrix(X: pd.DataFrame | np.ndarray | Any) -> np.ndarray:
    """Return ``X`` as a C-contiguous 2-D ``float32`` array.

    ``float32`` rather than ``float64`` because both frameworks default their
    parameters to ``float32``; passing ``float64`` raises a dtype mismatch inside
    torch and silently downcasts inside Keras.
    """
    values = X.to_numpy() if hasattr(X, "to_numpy") else np.asarray(X)
    values = np.asarray(values, dtype=np.float32)
    if values.ndim == 1:
        values = values.reshape(-1, 1)
    if not np.isfinite(values).all():
        raise ValueError(
            "Deep-learning estimators require finite inputs; found NaN or inf after "
            "preprocessing. Add an imputation step to the experiment's preprocessing."
        )
    return np.ascontiguousarray(values)


def _layer_width(value: Any, original: Any) -> int:
    """One validated hidden-layer width (a positive integer, nothing else)."""
    if isinstance(value, (bool, np.bool_)):
        ok = False
    elif isinstance(value, numbers.Integral):
        ok = True
    elif isinstance(value, numbers.Real):
        ok = float(value).is_integer()
    elif isinstance(value, str):
        ok = value.isdigit()
    else:
        ok = False
    width = int(float(value)) if ok else 0
    if width <= 0:
        raise ValueError(
            "hidden_layers must be positive integer widths, for example '64,32' or (64, 32); "
            f"got {original!r}."
        )
    return width


def coerce_hidden_layers(hidden_layers: Any) -> tuple[int, ...]:
    """Normalise the ``hidden_layers`` hyperparameter to a tuple of positive ints.

    Accepts a tuple/list (``(64, 32)``), a bare int (``64`` gives one layer), a
    comma-separated string (``"64,32"``), or ``None``/``()`` (a linear model
    with no hidden layer, which is a legitimate baseline in a head-to-head
    comparison).

    The string form exists for the model catalogue and the Studio's manual
    form: both carry JSON scalars only, so a tuple default or a grid of tuples
    would be dropped from the hyperparameter card. The tuning grids use the
    string spelling for the same reason.

    Parsing is strict on purpose: an empty segment (``"64,,32"``), a blank or
    whitespace-only string, a fractional width or a non-positive width raises
    instead of silently building a different network.
    """
    if hidden_layers is None:
        return ()
    if isinstance(hidden_layers, str):
        parts = [p.strip() for p in hidden_layers.split(",")]
        if any(not p for p in parts):
            raise ValueError(
                "hidden_layers must be comma-separated positive integers such as '64,32' "
                f"(no empty entries); got {hidden_layers!r}. Use None for no hidden layer."
            )
        return tuple(_layer_width(p, hidden_layers) for p in parts)
    if isinstance(hidden_layers, (numbers.Number, np.number, np.bool_)):
        return (_layer_width(hidden_layers, hidden_layers),)
    return tuple(_layer_width(n, hidden_layers) for n in hidden_layers)


def hidden_layers_spec(layers: tuple[int, ...] | list[int]) -> str:
    """Inverse of :func:`coerce_hidden_layers` for the string form (``(64, 32)`` -> ``"64,32"``)."""
    return ",".join(str(int(n)) for n in layers)


def validate_choice(name: str, value: str, allowed: tuple[str, ...]) -> str:
    """Fail fast on an unknown categorical hyperparameter.

    Tuning grids are user-editable from the UI, so a typo here would otherwise
    surface as an opaque ``AttributeError`` from deep inside the framework.
    """
    lowered = str(value).lower()
    if lowered not in allowed:
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}.")
    return lowered


# AdamW's whole point is its decoupled weight decay; with a decay of 0 it is
# Adam. Both frameworks would otherwise each apply their own default (torch
# 0.01, Keras 0.004), so the backends resolve "unset" to the same value here.
ADAMW_DEFAULT_WEIGHT_DECAY = 0.01


def resolve_weight_decay(optimizer: str, weight_decay: float | None) -> float:
    """The weight decay a fit actually uses.

    ``None`` means "the optimizer's sensible default": ``0.01`` for ``adamw``
    and no penalty for the others. An explicit value always wins.
    """
    if weight_decay is None:
        return ADAMW_DEFAULT_WEIGHT_DECAY if optimizer == "adamw" else 0.0
    value = float(weight_decay)
    if value < 0.0 or not math.isfinite(value):
        raise ValueError(f"weight_decay must be a non-negative number, got {weight_decay!r}.")
    return value


def can_stratify(y: np.ndarray, n_valid: int) -> bool:
    """Whether a stratified hold-out of ``n_valid`` rows is possible for ``y``.

    ``StratifiedShuffleSplit`` raises when a class has fewer than two members or
    either side is smaller than the number of classes. A small, imbalanced CV
    fold hits that easily, so callers fall back to a plain random hold-out
    rather than failing the trial.
    """
    _, counts = np.unique(np.asarray(y).ravel(), return_counts=True)
    n_classes = len(counts)
    n_train = len(np.asarray(y).ravel()) - n_valid
    return bool(counts.min() >= 2 and n_valid >= n_classes and n_train >= n_classes)


def validation_last_order(
    y: np.ndarray,
    validation_fraction: float,
    *,
    stratify: bool,
    random_state: int | None,
) -> np.ndarray:
    """Row order that puts a random (stratified when possible) hold-out last.

    Keras' ``validation_split`` always takes the *last* rows of the training
    data, unshuffled. Reordering the rows first turns that into a proper random
    hold-out without having to encode a separate ``validation_data`` target
    behind SciKeras' back. The hold-out size matches Keras' own arithmetic
    (``n - floor(n * (1 - fraction))``) so the rows Keras holds out are exactly
    the ones chosen here.
    """
    from sklearn.model_selection import ShuffleSplit, StratifiedShuffleSplit

    n = len(y)
    n_valid = n - int(math.floor(n * (1.0 - float(validation_fraction))))
    if n_valid <= 0 or n_valid >= n:
        return np.arange(n)
    splitter_cls = StratifiedShuffleSplit if stratify and can_stratify(y, n_valid) else ShuffleSplit
    splitter = splitter_cls(n_splits=1, test_size=n_valid, random_state=random_state)
    train_idx, valid_idx = next(splitter.split(np.zeros((n, 1)), y))
    return np.concatenate([train_idx, valid_idx])


class FrameworkStateMixin:
    """Pickle the fitted framework object as nested bytes.

    A saved PyCaret pipeline that contains one of these estimators references
    skorch / SciKeras objects. Unpickled the ordinary way, loading it without
    the extra fails with a bare ``ModuleNotFoundError: No module named
    'skorch'`` from deep inside ``joblib.load``, at every load site (the engine's
    ``load_model``, the server's downloads, plots and predictions). Storing
    ``net_`` as nested bytes defers that import to ``__setstate__``, which can
    name the extra to install. Must precede ``BaseEstimator`` in the MRO.
    """

    def __getstate__(self) -> dict[str, Any]:
        # ``object.__getstate__`` may hand back ``__dict__`` itself; copy it so
        # pickling never mutates the live estimator.
        state = dict(super().__getstate__())  # type: ignore[misc]
        if "net_" in state:
            import pickle

            state["_net_pickle_"] = pickle.dumps(
                state.pop("net_"), protocol=pickle.HIGHEST_PROTOCOL
            )
        return state

    def __setstate__(self, state: dict[str, Any]) -> None:
        state = dict(state)
        payload = state.pop("_net_pickle_", None)
        if payload is not None:
            import pickle

            from pycaret.deep._availability import missing_extra_message

            try:
                state["net_"] = pickle.loads(payload)
            except ModuleNotFoundError as exc:
                message = missing_extra_message(exc.name)
                if message is None:
                    raise
                raise ModuleNotFoundError(message, name=exc.name) from exc
        super().__setstate__(state)  # type: ignore[misc]
