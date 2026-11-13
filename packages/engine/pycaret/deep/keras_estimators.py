"""Keras 3 MLP estimators exposed through the sklearn estimator contract.

The rationale mirrors :mod:`pycaret.deep.torch_estimators`: SciKeras already
supplies the sklearn bridge (fit/predict/predict_proba, target encoding, param
routing), and this module is the thin adapter that gives it a **flat**
hyperparameter namespace and a **lazy** import.

SciKeras' own namespace is nested and framework-shaped — ``model__hidden_layers``,
``optimizer__learning_rate``, ``fit__validation_split``. The registry's tuning
grid and the UI hyperparameter form both key off ``get_params()``, so the names
a user tunes are the names defined here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin, RegressorMixin

from pycaret.deep._common import (
    ACTIVATIONS,
    OPTIMIZERS,
    FrameworkStateMixin,
    as_float32_matrix,
    coerce_hidden_layers,
    resolve_weight_decay,
    validate_choice,
    validation_last_order,
)

if TYPE_CHECKING:
    import pandas as pd

__all__ = ["KerasMLPClassifier", "KerasMLPRegressor"]


def build_keras_mlp(
    meta: dict[str, Any],
    hidden_layers: tuple[int, ...],
    activation: str,
    dropout: float,
    output_units: int,
    output_activation: str | None,
) -> Any:
    """Build the uncompiled Keras model SciKeras will compile and fit.

    Must stay a **module-level** function: SciKeras stores it on the estimator by
    reference, and a closure or lambda would make the fitted estimator
    unpicklable — which would break the joblib artifact every run persists.

    ``meta`` is SciKeras' introspection dict; ``n_features_in_`` is the only
    entry needed, and taking it from there is what lets the same function serve
    the classifier and the regressor.
    """
    import keras

    model = keras.Sequential()
    model.add(keras.layers.Input(shape=(meta["n_features_in_"],)))
    for units in hidden_layers:
        model.add(keras.layers.Dense(units, activation=activation))
        if dropout > 0.0:
            model.add(keras.layers.Dropout(float(dropout)))
    model.add(keras.layers.Dense(output_units, activation=output_activation))
    return model


class _BaseKerasMLP(FrameworkStateMixin, BaseEstimator):
    """Hyperparameters and fit plumbing shared by the classifier and regressor.

    Constructor arguments are stored verbatim so ``get_params`` / ``set_params``
    round-trip and ``sklearn.clone`` (plus the engine's per-fold ``deepcopy``)
    produce an untrained twin rather than a shared-state alias.
    """

    def __init__(
        self,
        hidden_layers: str | tuple[int, ...] | list[int] | int | None = (64, 32),
        activation: str = "relu",
        dropout: float = 0.0,
        optimizer: str = "adam",
        learning_rate: float = 1e-3,
        weight_decay: float | None = None,
        epochs: int = 30,
        batch_size: int = 32,
        early_stopping: bool = True,
        early_stopping_patience: int = 5,
        validation_fraction: float = 0.1,
        random_state: int | None = None,
        verbose: int = 0,
    ) -> None:
        self.hidden_layers = hidden_layers
        self.activation = activation
        self.dropout = dropout
        self.optimizer = optimizer
        self.learning_rate = learning_rate
        self.weight_decay = weight_decay
        self.epochs = epochs
        self.batch_size = batch_size
        self.early_stopping = early_stopping
        self.early_stopping_patience = early_stopping_patience
        self.validation_fraction = validation_fraction
        self.random_state = random_state
        self.verbose = verbose

    # ------------------------------------------------------------------ helpers

    def _seed_everything(self) -> None:
        """Seed Python, numpy and the active Keras backend in one call."""
        if self.random_state is None:
            return
        import keras

        keras.utils.set_random_seed(int(self.random_state))

    def _callbacks(self) -> list[Any]:
        """Early-stopping callback list (empty when early stopping is off)."""
        if not self.early_stopping:
            return []
        import keras

        return [
            keras.callbacks.EarlyStopping(
                monitor="val_loss",
                patience=int(self.early_stopping_patience),
                restore_best_weights=True,
            )
        ]

    def _common_wrapper_kwargs(self) -> dict[str, Any]:
        """SciKeras constructor kwargs derived from the flat hyperparameters."""
        optimizer = validate_choice("optimizer", self.optimizer, OPTIMIZERS)
        weight_decay = resolve_weight_decay(optimizer, self.weight_decay)
        kwargs: dict[str, Any] = {
            "optimizer": optimizer,
            "optimizer__learning_rate": float(self.learning_rate),
            # Keras optimizers take ``None`` for "no decay".
            "optimizer__weight_decay": weight_decay if weight_decay > 0.0 else None,
            "epochs": int(self.epochs),
            "batch_size": int(self.batch_size),
            "verbose": int(self.verbose),
            "model__hidden_layers": coerce_hidden_layers(self.hidden_layers),
            "model__activation": validate_choice("activation", self.activation, ACTIVATIONS),
            "model__dropout": float(self.dropout),
        }
        if self.early_stopping:
            # Routed to `keras.Model.fit`; without it `val_loss` never exists and
            # EarlyStopping silently never triggers.
            kwargs["fit__validation_split"] = float(self.validation_fraction)
        return kwargs

    def _fit_wrapper(
        self,
        wrapper_cls: type,
        X_arr: np.ndarray,
        y_arr: np.ndarray,
        fit_kwargs: dict[str, Any],
        *,
        stratify: bool,
        **wrapper_kwargs: Any,
    ) -> None:
        """Build the SciKeras wrapper, fit it and restore the best epoch.

        Two things Keras does not do on its own, done here so both backends
        behave the same:

        - **A random hold-out.** ``validation_split`` takes the last rows,
          unshuffled. The rows are reordered first so the held-out tail is a
          random sample, stratified for classification when the fold allows.
        - **Best weights in every case.** Depending on the Keras version,
          ``restore_best_weights`` only acts when early stopping actually
          fires; a run that reaches ``epochs`` first would keep its last epoch.
          The best weights are restored explicitly after ``fit``.
        """
        if self.early_stopping:
            order = validation_last_order(
                y_arr,
                float(self.validation_fraction),
                stratify=stratify,
                random_state=self.random_state,
            )
            X_arr, y_arr = X_arr[order], y_arr[order]
            sample_weight = fit_kwargs.get("sample_weight")
            if sample_weight is not None:
                fit_kwargs = {**fit_kwargs, "sample_weight": np.asarray(sample_weight)[order]}

        callbacks = self._callbacks()
        self.net_ = wrapper_cls(
            random_state=self.random_state,
            callbacks=callbacks,
            **wrapper_kwargs,
            **self._common_wrapper_kwargs(),
        )
        self.net_.fit(X_arr, y_arr, **fit_kwargs)
        for callback in callbacks:
            best = getattr(callback, "best_weights", None)
            if best is not None:
                self.net_.model_.set_weights(best)
                # Not needed after the restore; keeps a second copy of the
                # weights out of the pickled artifact.
                callback.best_weights = None

    # ------------------------------------------------------------------ sklearn

    def __sklearn_is_fitted__(self) -> bool:
        """Used by ``sklearn.utils.validation.check_is_fitted``."""
        return hasattr(self, "net_")

    @property
    def history_(self) -> Any:
        """Per-epoch Keras history — the loss curve the UI can plot."""
        return self.net_.history_


# The sklearn mixin comes first: sklearn >= 1.6 reads the estimator type from
# ``__sklearn_tags__``, and ``BaseEstimator``'s version does not chain to the
# mixin's. Listed after the base, ``is_classifier`` / ``is_regressor`` are False
# and AUC scoring, calibration and tuning silently break.
class KerasMLPClassifier(ClassifierMixin, _BaseKerasMLP):
    """Multi-layer perceptron classifier (Keras 3 via SciKeras).

    A dense feed-forward net on tabular features trained with sparse categorical
    cross-entropy. It is here to be cross-validated and ranked next to the
    classical models, on identical folds and identical metrics.

    Parameters
    ----------
    hidden_layers : str, tuple of int, int or None, default=(64, 32)
        Width of each hidden layer, input side first. A string such as
        ``"64,32"`` is read as comma-separated widths; ``None`` or ``()`` gives a
        linear model with no hidden layer.
    activation : {'relu', 'tanh', 'sigmoid', 'elu', 'selu'}, default='relu'
        Non-linearity applied after every hidden layer.
    dropout : float, default=0.0
        Fraction of hidden units switched off at random on each training step.
    optimizer : {'adam', 'adamw', 'sgd', 'rmsprop'}, default='adam'
        Algorithm that turns the gradients into weight updates.
    learning_rate : float, default=1e-3
        Size of each weight update.
    weight_decay : float, optional
        Penalty on large weights, applied by the optimizer. Unset means 0.01
        with ``adamw`` (its decoupled weight decay) and no penalty otherwise.
    epochs : int, default=30
        Maximum number of passes over the training fold; early stopping may end
        training sooner.
    batch_size : int, default=32
        Number of rows used for each weight update.
    early_stopping : bool, default=True
        Hold out ``validation_fraction`` of the training fold and stop once the
        validation loss stalls, restoring the best weights.
    early_stopping_patience : int, default=5
        Epochs without a lower validation loss before training stops.
    validation_fraction : float, default=0.1
        Share of the training fold held out to monitor early stopping.
    random_state : int, optional
        Seed for weight initialisation and batch shuffling.
    verbose : int, default=0
        Per-epoch logging level of the underlying framework.

    Attributes
    ----------
    net_ : scikeras.wrappers.KerasClassifier
        The fitted SciKeras wrapper; ``net_.model_`` is the raw Keras model.
    classes_ : ndarray
        Class labels in ``predict_proba`` column order.
    """

    def fit(
        self,
        X: pd.DataFrame | np.ndarray,
        y: pd.Series | np.ndarray,
        **fit_kwargs: Any,
    ) -> KerasMLPClassifier:
        """Fit the network, returning ``self`` per the sklearn contract."""
        from scikeras.wrappers import KerasClassifier

        self._seed_everything()

        X_arr = as_float32_matrix(X)
        y_arr = np.asarray(y).ravel()
        self.n_features_in_ = X_arr.shape[1]
        n_classes = len(np.unique(y_arr))
        if n_classes < 2:
            raise ValueError(f"Classification needs at least 2 classes, got {n_classes}.")

        self._fit_wrapper(
            KerasClassifier,
            X_arr,
            y_arr,
            fit_kwargs,
            stratify=True,
            model=build_keras_mlp,
            loss="sparse_categorical_crossentropy",
            # Softmax over n_classes even in the binary case, so predict_proba
            # always returns one column per class like every other classifier
            # in the registry.
            model__output_units=n_classes,
            model__output_activation="softmax",
        )
        self.classes_ = self.net_.classes_
        return self

    def predict(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        """Predict class labels."""
        return np.asarray(self.net_.predict(as_float32_matrix(X))).ravel()

    def predict_proba(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        """Class probabilities, columns ordered as ``self.classes_``."""
        return np.asarray(self.net_.predict_proba(as_float32_matrix(X)))


class KerasMLPRegressor(RegressorMixin, _BaseKerasMLP):
    """Multi-layer perceptron regressor (Keras 3 via SciKeras).

    Same network and hyperparameters as :class:`KerasMLPClassifier`, trained with
    mean squared error.

    Parameters
    ----------
    hidden_layers : str, tuple of int, int or None, default=(64, 32)
        Width of each hidden layer, input side first. A string such as
        ``"64,32"`` is read as comma-separated widths; ``None`` or ``()`` gives a
        linear model with no hidden layer.
    activation : {'relu', 'tanh', 'sigmoid', 'elu', 'selu'}, default='relu'
        Non-linearity applied after every hidden layer.
    dropout : float, default=0.0
        Fraction of hidden units switched off at random on each training step.
    optimizer : {'adam', 'adamw', 'sgd', 'rmsprop'}, default='adam'
        Algorithm that turns the gradients into weight updates.
    learning_rate : float, default=1e-3
        Size of each weight update.
    weight_decay : float, optional
        Penalty on large weights, applied by the optimizer. Unset means 0.01
        with ``adamw`` (its decoupled weight decay) and no penalty otherwise.
    epochs : int, default=30
        Maximum number of passes over the training fold; early stopping may end
        training sooner.
    batch_size : int, default=32
        Number of rows used for each weight update.
    early_stopping : bool, default=True
        Hold out ``validation_fraction`` of the training fold and stop once the
        validation loss stalls, restoring the best weights.
    early_stopping_patience : int, default=5
        Epochs without a lower validation loss before training stops.
    validation_fraction : float, default=0.1
        Share of the training fold held out to monitor early stopping.
    random_state : int, optional
        Seed for weight initialisation and batch shuffling.
    verbose : int, default=0
        Per-epoch logging level of the underlying framework.

    Attributes
    ----------
    net_ : scikeras.wrappers.KerasRegressor
        The fitted SciKeras wrapper; ``net_.model_`` is the raw Keras model.
    """

    def fit(
        self,
        X: pd.DataFrame | np.ndarray,
        y: pd.Series | np.ndarray,
        **fit_kwargs: Any,
    ) -> KerasMLPRegressor:
        """Fit the network, returning ``self`` per the sklearn contract."""
        from scikeras.wrappers import KerasRegressor

        self._seed_everything()

        X_arr = as_float32_matrix(X)
        y_arr = np.asarray(y, dtype=np.float32).ravel()
        self.n_features_in_ = X_arr.shape[1]

        self._fit_wrapper(
            KerasRegressor,
            X_arr,
            y_arr,
            fit_kwargs,
            stratify=False,
            model=build_keras_mlp,
            loss="mse",
            model__output_units=1,
            model__output_activation=None,
        )
        return self

    def predict(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        """Predict targets as a 1-D array."""
        return np.asarray(self.net_.predict(as_float32_matrix(X))).ravel()
