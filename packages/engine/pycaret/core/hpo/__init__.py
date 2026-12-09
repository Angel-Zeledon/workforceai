"""Hyperparameter optimization studies: search space, samplers, pruners, ask / tell.

See ``study.py`` for the stateless study logic and ``tabular.py`` for the
built-in cross-validation objective. ``interface.py`` defines the thin
"launch a job with hyperparameters, read back a metric" contract custom
training jobs implement.
"""

from pycaret.core.hpo.pruners import PRUNERS, make_pruner
from pycaret.core.hpo.space import HpoSpecError, ParamSpec, parse_space
from pycaret.core.hpo.study import (
    StudySpec,
    TrialRecord,
    available_samplers,
    best_trials,
    history,
    importance,
    parse_spec,
    should_prune,
    suggest,
)

__all__ = [
    "PRUNERS",
    "HpoSpecError",
    "ParamSpec",
    "StudySpec",
    "TrialRecord",
    "available_samplers",
    "best_trials",
    "history",
    "importance",
    "make_pruner",
    "parse_space",
    "parse_spec",
    "should_prune",
    "suggest",
]
