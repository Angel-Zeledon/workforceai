"""The holdout rows of a finished run, cut exactly as the engine cut them.

Impact, the decision optimizer, charts, cohorts, the model report and the
retrain comparison all score a saved model on "the rows it never saw". They
used to re-run a random ``train_test_split`` with the snapshot's top-level
``train_size`` / ``session_id`` (which live under ``setup_params``), so a run
with a group or out-of-time split was scored on rows it had trained on. Every
reader now asks this module, which reads the run's own validation settings and
calls the engine's :func:`pycaret.core.time_split.holdout_split`.
"""

from __future__ import annotations

from typing import Any

import pandas as pd


def split_settings(snap: dict[str, Any] | None) -> dict[str, Any]:
    """``{train_size, seed, fold_strategy, time_column, fold_groups}`` of a run snapshot."""
    snap = snap or {}
    setup = snap.get("setup_params") or {}

    def pick(key: str) -> Any:
        value = setup.get(key)
        return value if value is not None else snap.get(key)

    try:
        train_size = float(pick("train_size") or 0.7)
    except (TypeError, ValueError):
        train_size = 0.7
    try:
        seed = int(pick("session_id") or 0)
    except (TypeError, ValueError):
        seed = 0
    groups = setup.get("fold_groups")
    return {
        "train_size": train_size,
        "seed": seed,
        "fold_strategy": setup.get("fold_strategy"),
        "time_column": setup.get("time_column"),
        "fold_groups": groups if isinstance(groups, str) else None,
    }


def holdout_split(
    df: pd.DataFrame, target: str, task: str, snap: dict[str, Any] | None
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series, dict[str, Any] | None]:
    """``X_train, X_test, y_train, y_test, period`` for ``df`` under the run's settings.

    ``period`` describes an out-of-time cut (which dates were trained on and
    tested on), ``None`` for a random or group split. The group column stays
    in ``X`` (a saved pipeline drops it itself).
    """
    from pycaret.core.time_split import holdout_split as engine_split

    cfg = split_settings(snap)
    y = df[target]
    X = df.drop(columns=[target])
    group_col = cfg["fold_groups"]
    groups = X[group_col] if group_col and group_col in X.columns else None
    return engine_split(
        X,
        y,
        classification=task == "classification",
        train_size=cfg["train_size"],
        seed=cfg["seed"],
        fold_strategy=cfg["fold_strategy"],
        time_column=cfg["time_column"],
        groups=groups,
    )


def holdout_period(snap: dict[str, Any] | None, df: pd.DataFrame) -> dict[str, Any] | None:
    """Dates the holdout of an out-of-time run covers (``None`` for other runs)."""
    from pycaret.core.time_split import is_time_holdout, time_holdout_cut

    cfg = split_settings(snap)
    column = cfg["time_column"]
    if not is_time_holdout(cfg["fold_strategy"]) or not column or column not in df.columns:
        return None
    try:
        return time_holdout_cut(df[column], cfg["train_size"], column=column).to_dict()
    except ValueError:
        return None
