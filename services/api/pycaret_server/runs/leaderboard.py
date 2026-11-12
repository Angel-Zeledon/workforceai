"""Leaderboard helpers shared by every reader of ``Run.leaderboard``.

Supervised compare runs carry a baseline (dummy-model) row flagged
``"Baseline": True``. It stays visible in the leaderboard as a reference
point but is never the "best" model, even when it sorts first. Every
reader that wants the winning row must go through
:func:`best_leaderboard_row` instead of indexing ``rows[0]``.
"""

from __future__ import annotations

from typing import Any


def is_baseline_row(row: Any) -> bool:
    """Return True when ``row`` is the baseline reference row.

    Parameters
    ----------
    row : Any
        One leaderboard entry (normally a dict).

    Returns
    -------
    bool
        Whether the row is flagged ``"Baseline": True``.
    """
    return isinstance(row, dict) and bool(row.get("Baseline"))


def best_leaderboard_row(rows: Any) -> dict[str, Any] | None:
    """Return the top-ranked row, skipping the baseline reference row.

    Parameters
    ----------
    rows : list of dict or None
        A Run's leaderboard, already sorted best-first. Non-list values
        (legacy dict-shaped leaderboards, ``None``) yield ``None``.

    Returns
    -------
    dict or None
        The first non-baseline row, or ``None`` when there is none.
    """
    if not isinstance(rows, list):
        return None
    for row in rows:
        if isinstance(row, dict) and not is_baseline_row(row):
            return row
    return None


def split_baseline(rows: Any) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Split a leaderboard into its ranked rows and the baseline row.

    Parameters
    ----------
    rows : list of dict or None
        A Run's leaderboard, already sorted best-first.

    Returns
    -------
    tuple of (list of dict, dict or None)
        The non-baseline rows in their original order, and the baseline
        row (``None`` when the run has no baseline).
    """
    if not isinstance(rows, list):
        return [], None
    ranked: list[dict[str, Any]] = []
    baseline: dict[str, Any] | None = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if is_baseline_row(row):
            if baseline is None:
                baseline = row
        else:
            ranked.append(row)
    return ranked, baseline
