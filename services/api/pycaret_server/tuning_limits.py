"""Single home for the per-algorithm tuning limits and defaults.

The web client mirrors these in ``apps/web/src/components/AlgorithmTuning.tsx``.
"""

from __future__ import annotations

import importlib.util

#: Grid search is refused above this many combinations (422, not a silent cap).
MAX_GRID_COMBINATIONS = 500
DEFAULT_TUNING_ITER = 10
DEFAULT_TUNING_FOLDS = 5
MIN_TUNING_ITER, MAX_TUNING_ITER = 1, 200
MIN_TUNING_FOLDS, MAX_TUNING_FOLDS = 2, 10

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


def optuna_available() -> bool:
    """Whether this process can run Bayesian (optuna) tuning."""
    return importlib.util.find_spec("optuna") is not None
