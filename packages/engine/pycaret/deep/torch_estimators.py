"""PyTorch MLP estimators exposed through the sklearn estimator contract.

Why a wrapper class around ``skorch`` instead of registering ``skorch.NeuralNet``
directly:

1. **Flat hyperparameters.** skorch addresses nested state with a double-underscore
   convention (``module__hidden_units``, ``optimizer__lr``, ``callbacks__es__patience``).
   The container registry, the tuning grid and the UI's hyperparameter form all
   assume a flat ``get_params()`` namespace, and "learning_rate" is what a user
   is looking for — not "optimizer__lr".
2. **Lazy import.** Constructing a container calls ``class_def()``. If that
   touched ``torch``, merely *listing* the catalogue would cost seconds and
   hundreds of MB of RSS. Every framework import in this module lives inside
   ``fit``.
3. **Input coercion.** The engine's pipelines emit pandas DataFrames; skorch
   reads a DataFrame as a dict of named inputs.

Everything skorch is actually good at — the training loop, batching, device
placement, validation split, early stopping, ``predict_proba`` — is still
skorch's job. This module does not reimplement any of it.
"""

from __future__ import annotations

import math
from functools import partial
from typing import TYPE_CHECKING, Any

import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin, RegressorMixin
from sklearn.preprocessing import LabelEncoder

from pycaret.deep._common import (
    ACTIVATIONS,
    OPTIMIZERS,
    FrameworkStateMixin,
    as_float32_matrix,
    can_stratify,
    coerce_hidden_layers,
    resolve_weight_decay,
    validate_choice,
)

if TYPE_CHECKING:
    import pandas as pd

__all__ = ["TorchMLPClassifier", "TorchMLPRegressor"]


def _activation_layer(name: str) -> Any:
    """Map a hyperparameter string onto a ``torch.nn`` activation module."""
    import torch.nn as nn

    return {
        "relu": nn.ReLU,
        "tanh": nn.Tanh,
        "sigmoid": nn.Sigmoid,
        "elu": nn.ELU,
        "selu": nn.SELU,
    }[name]()


def _optimizer_class(name: str) -> Any:
    """Map a hyperparameter string onto a ``torch.optim`` class."""
    import torch.optim as optim

    return {
        "adam": optim.Adam,
        "adamw": optim.AdamW,
        "sgd": optim.SGD,
        "rmsprop": optim.RMSprop,
    }[name]


def _build_mlp(
    *,
    n_features: int,
    n_outputs: int,
    hidden_layers: tuple[int, ...],
    activation: str,
    dropout: float,
) -> Any:
    """Build the ``nn.Sequential`` stack. Returns raw logits / raw values."""
    import torch.nn as nn

    layers: list[Any] = []
    in_dim = n_features
    for units in hidden_layers:
        layers.append(nn.Linear(in_dim, units))
        layers.append(_activation_layer(activation))
        if dropout > 0.0:
            layers.append(nn.Dropout(float(dropout)))
        in_dim = units
    layers.append(nn.Linear(in_dim, n_outputs))
    return nn.Sequential(*layers)


def _resolve_device(device: str) -> str:
    """Resolve ``"auto"`` to cuda-when-present, otherwise honour the request."""
    if device != "auto":
        return device
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


class _BaseTorchMLP(FrameworkStateMixin, BaseEstimator):
    """Hyperparameters and fit plumbing shared by the classifier and regressor.

    All constructor arguments are stored verbatim and never mutated, which is
    what makes ``get_params`` / ``set_params`` round-trip and ``sklearn.clone``
    (and the engine's per-fold ``deepcopy``) correct.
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
        device: str = "cpu",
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
        self.device = device
        self.verbose = verbose

    # ------------------------------------------------------------------ helpers

    def _seed_everything(self) -> None:
        """Make a fit reproducible run-to-run.

        Seeded here rather than passed to skorch because weight initialisation
        happens when the module is constructed, which is before skorch sees it.
        """
        if self.random_state is None:
            return
        import torch

        np.random.seed(self.random_state)
        torch.manual_seed(self.random_state)

    def _train_split(self, y: np.ndarray | None = None) -> Any:
        """Hold-out split feeding early stopping, or ``None`` to train on everything.

        skorch's default is a 5-fold-style 20 % hold-out even when nothing
        monitors it, which silently throws away a fifth of the training data.
        With ``early_stopping=False`` there is nothing to monitor, so the whole
        training fold is used.

        ``y`` is given for classification: the hold-out is stratified when the
        fold allows it and a plain random hold-out otherwise (a class with a
        single member in a small fold would make a stratified split raise).
        """
        if not self.early_stopping:
            return None
        from skorch.dataset import ValidSplit

        fraction = float(self.validation_fraction)
        stratified = y is not None and can_stratify(y, math.ceil(fraction * len(y)))
        return ValidSplit(cv=fraction, stratified=stratified, random_state=self.random_state)

    def _callbacks(self) -> list[Any]:
        """Early-stopping callback list (empty when early stopping is off)."""
        if not self.early_stopping:
            return []
        from skorch.callbacks import EarlyStopping

        return [
            EarlyStopping(
                monitor="valid_loss",
                patience=int(self.early_stopping_patience),
                load_best=True,
            )
        ]

    def _common_net_kwargs(self) -> dict[str, Any]:
        """skorch constructor kwargs derived from the flat hyperparameters."""
        optimizer = validate_choice("optimizer", self.optimizer, OPTIMIZERS)
        return {
            "optimizer": _optimizer_class(optimizer),
            "lr": float(self.learning_rate),
            "optimizer__weight_decay": resolve_weight_decay(optimizer, self.weight_decay),
            "max_epochs": int(self.epochs),
            "batch_size": int(self.batch_size),
            "device": _resolve_device(self.device),
            "verbose": int(self.verbose),
        }

    def _module(self, n_features: int, n_outputs: int) -> Any:
        """Instantiate the network for a known input/output width."""
        return _build_mlp(
            n_features=n_features,
            n_outputs=n_outputs,
            hidden_layers=coerce_hidden_layers(self.hidden_layers),
            activation=validate_choice("activation", self.activation, ACTIVATIONS),
            dropout=float(self.dropout),
        )

    # ------------------------------------------------------------------ sklearn

    def __sklearn_is_fitted__(self) -> bool:
        """Used by ``sklearn.utils.validation.check_is_fitted``."""
        return hasattr(self, "net_")

    @property
    def history_(self) -> Any:
        """skorch's per-epoch training history — the loss curve the UI can plot."""
        return self.net_.history


# The sklearn mixin comes first: sklearn >= 1.6 reads the estimator type from
# ``__sklearn_tags__``, and ``BaseEstimator``'s version does not chain to the
# mixin's. Listed after the base, ``is_classifier`` / ``is_regressor`` are False
# and AUC scoring, calibration and tuning silently break.
class TorchMLPClassifier(ClassifierMixin, _BaseTorchMLP):
    """Multi-layer perceptron classifier (PyTorch via skorch).

    The honest neural baseline: a dense feed-forward net on tabular features,
    trained with cross-entropy. It exists so that a network can be ranked in the
    same leaderboard, on the same folds, with the same metrics as a gradient
    boosting model — not because an MLP is expected to win on tabular data.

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
    device : str, default='cpu'
        Where to train: ``'cpu'``, ``'cuda'``, or ``'auto'`` for CUDA when
        available. The experiment passes ``'auto'`` only when it was set up with
        ``use_gpu``.
    verbose : int, default=0
        Per-epoch logging level of the underlying framework.

    Attributes
    ----------
    net_ : skorch.NeuralNetClassifier
        The fitted skorch net.
    classes_ : ndarray
        Original class labels, in the order ``predict_proba`` columns follow.
    """

    def fit(
        self,
        X: pd.DataFrame | np.ndarray,
        y: pd.Series | np.ndarray,
        **fit_kwargs: Any,
    ) -> TorchMLPClassifier:
        """Fit the network, returning ``self`` per the sklearn contract."""
        import torch
        from skorch import NeuralNetClassifier

        self._seed_everything()

        X_arr = as_float32_matrix(X)
        self._label_encoder_ = LabelEncoder()
        y_arr = self._label_encoder_.fit_transform(np.asarray(y).ravel()).astype(np.int64)
        self.classes_ = self._label_encoder_.classes_
        self.n_features_in_ = X_arr.shape[1]
        n_classes = len(self.classes_)
        if n_classes < 2:
            raise ValueError(f"Classification needs at least 2 classes, got {n_classes}.")

        self.net_ = NeuralNetClassifier(
            module=self._module(self.n_features_in_, n_classes),
            criterion=torch.nn.CrossEntropyLoss,
            train_split=self._train_split(y_arr),
            callbacks=self._callbacks(),
            # Explicit rather than skorch's 'auto': the module emits raw logits
            # and 'auto' would resolve differently under a different criterion.
            predict_nonlinearity=partial(torch.softmax, dim=-1),
            classes=np.arange(n_classes),
            **self._common_net_kwargs(),
        )
        self.net_.fit(X_arr, y_arr, **fit_kwargs)
        return self

    def predict(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        """Predict class labels, mapped back to the caller's original labels."""
        encoded = self.net_.predict(as_float32_matrix(X))
        return self._label_encoder_.inverse_transform(np.asarray(encoded).ravel())

    def predict_proba(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        """Class probabilities, columns ordered as ``self.classes_``."""
        return np.asarray(self.net_.predict_proba(as_float32_matrix(X)))


class TorchMLPRegressor(RegressorMixin, _BaseTorchMLP):
    """Multi-layer perceptron regressor (PyTorch via skorch).

    Same network and same hyperparameters as :class:`TorchMLPClassifier`, trained
    with mean squared error.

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
    device : str, default='cpu'
        Where to train: ``'cpu'``, ``'cuda'``, or ``'auto'`` for CUDA when
        available. The experiment passes ``'auto'`` only when it was set up with
        ``use_gpu``.
    verbose : int, default=0
        Per-epoch logging level of the underlying framework.

    Attributes
    ----------
    net_ : skorch.NeuralNetRegressor
        The fitted skorch net.
    """

    def fit(
        self,
        X: pd.DataFrame | np.ndarray,
        y: pd.Series | np.ndarray,
        **fit_kwargs: Any,
    ) -> TorchMLPRegressor:
        """Fit the network, returning ``self`` per the sklearn contract."""
        import torch
        from skorch import NeuralNetRegressor

        self._seed_everything()

        X_arr = as_float32_matrix(X)
        # skorch's regressor asserts a 2-D float target; a 1-D one raises a
        # ValueError that names neither the caller nor the fix.
        y_arr = np.asarray(y, dtype=np.float32).reshape(-1, 1)
        self.n_features_in_ = X_arr.shape[1]

        self.net_ = NeuralNetRegressor(
            module=self._module(self.n_features_in_, 1),
            criterion=torch.nn.MSELoss,
            train_split=self._train_split(),
            callbacks=self._callbacks(),
            **self._common_net_kwargs(),
        )
        self.net_.fit(X_arr, y_arr, **fit_kwargs)
        return self

    def predict(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        """Predict targets as a 1-D array (skorch returns an ``(n, 1)`` column)."""
        return np.asarray(self.net_.predict(as_float32_matrix(X))).ravel()
