"""Group-aware cross-validation helpers.

sklearn's group splitters (``GroupKFold``, ``StratifiedGroupKFold``) need a
``groups=`` argument on every ``split`` call. Most callers of a splitter never
pass one: ``GridSearchCV``, ``StackingClassifier``, ``CalibratedClassifierCV``
and ``cross_validate`` only forward groups through metadata routing. So the
engine binds the experiment's group labels to the splitter itself
(:class:`GroupBoundSplitter`) and every caller gets group-aware folds for free.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.core.errors import ConfigurationError

#: ``fold_strategy`` values that split by group labels.
GROUP_FOLD_STRATEGIES: tuple[str, ...] = ("groupkfold", "stratifiedgroupkfold")


def is_group_strategy(strategy: Any) -> bool:
    """True when ``strategy`` is one of :data:`GROUP_FOLD_STRATEGIES`."""
    return isinstance(strategy, str) and strategy in GROUP_FOLD_STRATEGIES


class GroupBoundSplitter:
    """A CV splitter that carries its own group labels.

    Labels are stored as a ``pandas.Series`` keyed by row index, so the
    splitter works on any subset of the rows it was built for (an inner CV
    fold, the training set, or train + holdout at ``finalize_model``). An
    explicit ``groups=`` passed to :meth:`split` wins over the bound labels.

    Parameters
    ----------
    splitter : cross-validator
        The wrapped splitter, e.g. ``GroupKFold``. Attribute reads such as
        ``n_splits`` fall through to it.
    groups : pandas.Series
        One label per row, indexed like the frames that will be split.
    """

    def __init__(self, splitter: Any, groups: pd.Series) -> None:
        self.splitter = splitter
        self.groups = groups

    def split(self, X: Any, y: Any = None, groups: Any = None):
        if groups is None:
            groups = self.groups_for(X)
        return self.splitter.split(X, y, groups)

    def get_n_splits(self, X: Any = None, y: Any = None, groups: Any = None) -> int:
        return self.splitter.get_n_splits(X, y, groups)

    def groups_for(self, X: Any) -> np.ndarray:
        """Group labels for the rows of ``X``, looked up by its index.

        A frame without an index (a NumPy array) falls back to position, which
        is only safe when it has exactly as many rows as there are labels.
        """
        index = getattr(X, "index", None)
        if index is not None:
            missing = index.difference(self.groups.index)
            if len(missing):
                raise ConfigurationError(
                    f"{len(missing)} row(s) have no fold group label; the group labels "
                    "were bound to different rows than the ones being cross-validated.",
                    code="cv_group_rows_unlabelled",
                    n_rows=len(missing),
                )
            return self.groups.loc[index].to_numpy()
        if len(X) == len(self.groups):
            return self.groups.to_numpy()
        raise ConfigurationError(
            f"cannot match {len(X)} rows to {len(self.groups)} fold group labels "
            "without a row index.",
            code="cv_group_no_index",
            n_rows=len(X),
            n_labels=len(self.groups),
        )

    def __getattr__(self, name: str) -> Any:
        # Guard the attributes pickle / deepcopy probe before __init__ ran,
        # otherwise the lookup below recurses forever.
        if name.startswith("__") or name in ("splitter", "groups"):
            raise AttributeError(name)
        return getattr(self.splitter, name)

    def __repr__(self) -> str:
        return f"GroupBoundSplitter({self.splitter!r}, n_groups={self.groups.nunique()})"


class DropIfPresent(BaseEstimator, TransformerMixin):
    """Predict-time guard: drop ``columns`` when a frame still carries them.

    The ``fold_groups`` column identifies rows for CV; it is never a feature.
    Training drops it, but a deployed pipeline is fed whole records that still
    include it, so it is stripped first. Frames without it pass through.
    """

    def __init__(self, columns: list[str] | None = None) -> None:
        self.columns = columns

    def fit(self, X: Any, y: Any = None) -> DropIfPresent:
        return self

    def transform(self, X: Any) -> Any:
        cols = [c for c in (self.columns or []) if hasattr(X, "columns") and c in X.columns]
        return X.drop(columns=cols) if cols else X

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray:
        names = [] if input_features is None else list(input_features)
        return np.asarray([n for n in names if n not in set(self.columns or [])], dtype=object)
