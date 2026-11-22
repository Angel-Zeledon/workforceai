"""Single home for the per-algorithm tuning limits and defaults.

The web client reads them from ``GET /describe/models/{id}``
(``tuning_limits``, see :func:`tuning_limits`); it keeps no copy.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from pycaret.core.supervised import DEFAULT_MAX_GRID_SIZE

#: Grid search is refused above this many combinations (422, not a silent cap).
#: The engine's own default, so the two can never disagree.
MAX_GRID_COMBINATIONS = DEFAULT_MAX_GRID_SIZE
DEFAULT_TUNING_ITER = 10
DEFAULT_TUNING_FOLDS = 5
MIN_TUNING_ITER, MAX_TUNING_ITER = 1, 200
MIN_TUNING_FOLDS, MAX_TUNING_FOLDS = 2, 10

#: Random-search iterations a refused oversize grid falls back to: the grid
#: limit, capped at the largest ``n_iter`` a random search may ask for.
GRID_FALLBACK_ITER = min(MAX_GRID_COMBINATIONS, MAX_TUNING_ITER)

#: Bayesian (optuna / TPE) search: trial budget and wall-clock timeout (seconds).
DEFAULT_TUNING_TRIALS = 20
MIN_TUNING_TRIALS, MAX_TUNING_TRIALS = 1, 200
DEFAULT_TUNING_TIMEOUT_S = 600
MIN_TUNING_TIMEOUT_S, MAX_TUNING_TIMEOUT_S = 10, 3600

#: Why an ``optuna`` tuning request cannot run here (422 at save, trial error at run).
OPTUNA_MISSING = (
    "Bayesian search needs optuna, which is not installed on this server "
    "(install pycaret-server[tuning])"
)


def grid_combinations(grid_sizes: dict[str, int]) -> int:
    """Combinations an exhaustive grid over ``grid_sizes`` would try."""
    size = 1
    for n in grid_sizes.values():
        size *= max(n, 1)
    return size


def optuna_available() -> bool:
    """Whether this process can run Bayesian (optuna) tuning."""
    return importlib.util.find_spec("optuna") is not None


def tuning_limits() -> dict[str, Any]:
    """The limits and defaults the UI needs to render the tuning controls."""
    return {
        "max_grid_combinations": MAX_GRID_COMBINATIONS,
        "grid_fallback_iter": GRID_FALLBACK_ITER,
        "n_iter": {"default": DEFAULT_TUNING_ITER, "min": MIN_TUNING_ITER, "max": MAX_TUNING_ITER},
        "folds": {
            "default": DEFAULT_TUNING_FOLDS,
            "min": MIN_TUNING_FOLDS,
            "max": MAX_TUNING_FOLDS,
        },
        "n_trials": {
            "default": DEFAULT_TUNING_TRIALS,
            "min": MIN_TUNING_TRIALS,
            "max": MAX_TUNING_TRIALS,
        },
        "timeout_s": {
            "default": DEFAULT_TUNING_TIMEOUT_S,
            "min": MIN_TUNING_TIMEOUT_S,
            "max": MAX_TUNING_TIMEOUT_S,
        },
    }
