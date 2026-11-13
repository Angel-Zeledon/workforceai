"""Tuning grids for the deep-learning containers.

Defined once and shared by all four containers (Keras/PyTorch × classifier/
regressor) so that a head-to-head comparison tunes the *same* knobs over the
*same* ranges on both backends. If the grids drifted apart, a leaderboard would
be comparing search spaces as much as frameworks.

The grid is also the surface the UI reads to populate its hyperparameter form,
which is why the entries are the architecture decisions a user actually wants to
make — depth and width, activation, dropout, optimizer, learning rate, epochs,
batch size, early stopping — rather than framework plumbing.
"""

from __future__ import annotations

from typing import Any

from pycaret.internal.distributions import (
    Distribution,
    IntUniformDistribution,
    UniformDistribution,
)

__all__ = ["DEFAULT_HIDDEN_LAYERS", "deep_tune_distributions", "deep_tune_grid"]

# Depth/width ladder. Kept short on purpose: every extra entry multiplies CPU
# training time, and on tabular data the interesting axis is "is a net even
# competitive here", not the 9th architecture.
#
# Spelled as comma-separated strings rather than tuples: the model catalogue
# and the Studio form carry JSON scalars only, so a grid of tuples would be
# dropped from the hyperparameter card. The estimators parse both spellings.
_HIDDEN_LAYERS: list[str] = ["32", "64", "64,32", "128,64", "128,64,32"]

# The architecture a run starts from when the user picks nothing. It is a
# member of the grid so the catalogue card's default is one of its choices.
DEFAULT_HIDDEN_LAYERS = "64,32"


def deep_tune_grid() -> dict[str, list[Any]]:
    """Grid for random / grid search, identical for both backends."""
    grid: dict[str, list[Any]] = {
        "hidden_layers": list(_HIDDEN_LAYERS),
        "activation": ["relu", "tanh", "elu", "selu"],
        "dropout": [0.0, 0.1, 0.2, 0.3, 0.5],
        "optimizer": ["adam", "adamw", "sgd", "rmsprop"],
        "learning_rate": [1e-4, 5e-4, 1e-3, 5e-3, 1e-2],
        "epochs": [10, 25, 50, 100],
        "batch_size": [16, 32, 64, 128, 256],
        "early_stopping": [True, False],
        "weight_decay": [0.0, 1e-5, 1e-4, 1e-3, 1e-2],
    }
    return grid


def deep_tune_distributions() -> dict[str, Distribution]:
    """Continuous / integer distributions for optuna-style search.

    Only parameters with a meaningful ordering get a distribution; the
    categorical ones (activation, optimizer, architecture) are filled in from
    the grid by ``leftover_parameters_to_categorical_distributions``.

    Learning rate and weight decay are log-uniform because both matter by order
    of magnitude — a linear sampler spends nearly all its budget above 1e-2.
    """
    dists: dict[str, Distribution] = {
        "dropout": UniformDistribution(0.0, 0.5),
        "learning_rate": UniformDistribution(1e-5, 1e-1, log=True),
        "epochs": IntUniformDistribution(5, 100),
        "weight_decay": UniformDistribution(1e-6, 1e-1, log=True),
    }
    return dists
