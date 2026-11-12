"""Single home for the per-algorithm tuning limits and defaults.

The web client mirrors these in ``apps/web/src/components/AlgorithmTuning.tsx``.
"""

from __future__ import annotations

#: Grid search is refused above this many combinations (422, not a silent cap).
MAX_GRID_COMBINATIONS = 500
DEFAULT_TUNING_ITER = 10
DEFAULT_TUNING_FOLDS = 5
MIN_TUNING_ITER, MAX_TUNING_ITER = 1, 200
MIN_TUNING_FOLDS, MAX_TUNING_FOLDS = 2, 10
