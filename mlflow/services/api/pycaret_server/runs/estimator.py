"""Pre-launch time estimate for a run. Pure: no database, no I/O.

Model: ``seconds ~= c * n_models * (rows * cols) ** ALPHA`` plus a fixed
overhead. ``c`` is the median of the ratios observed in past runs (robust to
outliers); the band comes from the spread of those ratios in log space (MAD),
so noisy history gives a wide range. With fewer than ``MIN_SAMPLES`` usable
samples we fall back to conservative heuristics (``HEURISTIC_*``), tuned to
overestimate on commodity CPUs rather than promise too little.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Literal

#: Sub-linear exponent on rows*cols: tree/linear models scale a bit under linearly.
ALPHA = 0.9
#: Fixed cost of a run (setup, preprocessing fit, serialisation), seconds.
OVERHEAD_SECONDS = 3.0
#: Past samples needed before history beats the heuristic.
MIN_SAMPLES = 3
#: Heuristic seconds for one model on one million cells (rows * cols).
HEURISTIC_UNIT_SECONDS = 4.0
#: Relative cost of each model kind (a plain fit is 1.0).
KIND_FACTOR = {"fit": 1.0, "compare": 1.0, "tune": 8.0, "ensemble": 3.0, "blend": 3.0, "stack": 4.0}
#: Relative cost per task.
TASK_FACTOR = {
    "classification": 1.0,
    "regression": 1.0,
    "clustering": 0.5,
    "anomaly": 0.5,
    "time_series": 2.0,
}
#: Seconds-per-cell cost of one pipeline step relative to a model fit.
STEP_FACTOR = 0.15
#: Heuristic band is deliberately wide.
HEURISTIC_LOW, HEURISTIC_HIGH = 0.4, 3.0
#: Clamp for the learned log-spread so the band is never absurd.
MIN_SIGMA, MAX_SIGMA = 0.15, 1.0
_Z80 = 1.2816  # 10th/90th percentile of the normal

Basis = Literal["history", "heuristic"]


@dataclass(frozen=True)
class Sample:
    n_rows: int
    n_cols: int
    n_models: int
    seconds: float


@dataclass(frozen=True)
class Estimate:
    low: float
    expected: float
    high: float
    basis: Basis
    n_samples: int

    def as_dict(self) -> dict:
        return {
            "low": self.low,
            "expected": self.expected,
            "high": self.high,
            "basis": self.basis,
            "n_samples": self.n_samples,
        }


def effective_models(kinds: list[str] | None, n_models: int | None) -> float:
    """Model-equivalents of the request: each kind weighted by its cost factor."""
    if kinds:
        return sum(KIND_FACTOR.get(k, 1.0) for k in kinds)
    return float(max(n_models or 1, 1))


def _work(n_rows: int, n_cols: int) -> float:
    return float(max(n_rows, 1) * max(n_cols, 1)) ** ALPHA


def _usable(s: Sample) -> bool:
    return s.n_rows > 0 and s.n_cols > 0 and s.n_models > 0 and s.seconds > 0 and math.isfinite(s.seconds)


def estimate(
    *,
    n_rows: int,
    n_cols: int,
    task: str = "classification",
    kinds: list[str] | None = None,
    n_models: int | None = None,
    n_steps: int = 0,
    history: list[Sample] | None = None,
) -> Estimate:
    """Estimate wall-clock seconds for a run about to be launched."""
    models = effective_models(kinds, n_models)
    work = _work(n_rows, n_cols)
    samples = [s for s in (history or []) if _usable(s)]

    if len(samples) >= MIN_SAMPLES:
        logs = [math.log(s.seconds / (s.n_models * _work(s.n_rows, s.n_cols))) for s in samples]
        med = statistics.median(logs)
        mad = statistics.median(abs(x - med) for x in logs)
        sigma = min(max(1.4826 * mad, MIN_SIGMA), MAX_SIGMA)
        # History already contains the task/steps it ran with; kind weights apply
        # only to the shape of this request.
        expected = math.exp(med) * models * work * (1 + STEP_FACTOR * max(n_steps, 0) / max(models, 1))
        expected = max(expected, 1.0)
        return Estimate(
            low=round(expected * math.exp(-_Z80 * sigma), 1),
            expected=round(expected, 1),
            high=round(expected * math.exp(_Z80 * sigma), 1),
            basis="history",
            n_samples=len(samples),
        )

    cells = (max(n_rows, 1) * max(n_cols, 1)) ** ALPHA / (1_000_000**ALPHA)
    unit = HEURISTIC_UNIT_SECONDS * TASK_FACTOR.get(task, 1.0) * cells
    expected = OVERHEAD_SECONDS + unit * (models + STEP_FACTOR * max(n_steps, 0))
    return Estimate(
        low=round(OVERHEAD_SECONDS + (expected - OVERHEAD_SECONDS) * HEURISTIC_LOW, 1),
        expected=round(expected, 1),
        high=round(OVERHEAD_SECONDS + (expected - OVERHEAD_SECONDS) * HEURISTIC_HIGH, 1),
        basis="heuristic",
        n_samples=len(samples),
    )
