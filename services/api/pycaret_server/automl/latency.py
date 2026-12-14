"""Prediction speed of a freshly trained model, measured once on holdout rows.

Stored in ``Trial.explain["latency"]`` so the leaderboard can weigh accuracy
against speed (the "efficient frontier") without loading every model again.
The numbers are this server's; another machine will differ, but the ranking
between models of one run holds.
"""

from __future__ import annotations

import time
from typing import Any

MAX_ROWS = 1000
#: Repeats of the single-row call (the median is kept).
SINGLE_REPEATS = 5
#: Give up measuring after this many seconds (a very slow model gets ``None``).
TIME_CAP_S = 5.0


def measure(pipeline: Any, X: Any) -> dict[str, Any] | None:  # noqa: N803
    """``{"rows", "ms_per_1k_rows", "ms_single_row"}``, or ``None`` when it cannot run."""
    try:
        n = min(len(X), MAX_ROWS)
        if n == 0:
            return None
        batch = X.iloc[:n] if hasattr(X, "iloc") else X[:n]
        one = X.iloc[:1] if hasattr(X, "iloc") else X[:1]
        start = time.perf_counter()
        pipeline.predict(batch)
        batch_s = time.perf_counter() - start
        singles: list[float] = []
        budget = time.perf_counter() + TIME_CAP_S
        for _ in range(SINGLE_REPEATS):
            if time.perf_counter() > budget:
                break
            s = time.perf_counter()
            pipeline.predict(one)
            singles.append(time.perf_counter() - s)
        singles.sort()
        single_ms = singles[len(singles) // 2] * 1000 if singles else None
        return {
            "rows": int(n),
            "ms_per_1k_rows": round(batch_s * 1000 * 1000 / n, 3),
            "ms_single_row": round(single_ms, 3) if single_ms is not None else None,
        }
    except Exception:  # noqa: BLE001 - speed is informative, never a failure
        return None


def from_experiment(exp: Any, pipeline: Any) -> dict[str, Any] | None:
    """Measure on the experiment's holdout rows (raw inputs, as served)."""
    state = getattr(exp, "_fit_state", None) or {}
    X = state.get("X_test")  # noqa: N806
    if X is None:
        return None
    return measure(pipeline, X)
