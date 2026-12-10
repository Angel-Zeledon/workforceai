"""Early-stopping rules for trials that report intermediate values.

Pure python and stateless: a decision is a function of the trial being judged
and the other trials of the study (their reported ``{step: value}``), so it is
the same whichever process asks and survives a restart. Values are compared in
the metric's own units; ``maximize`` says which way is better.

- ``median`` / ``percentile``: stop a trial that is worse than the median (or the
  given percentile) of the finished trials at the same step.
- ``asha``: asynchronous successive halving. At each rung (resource
  ``min_resource * eta**k``) only the best ``1/eta`` of the trials that reached it go on.
- ``hyperband``: several ASHA brackets with different minimum resources; trials
  are spread over the brackets by number, each bracket judges only its own trials.
- ``threshold``: stop when the value leaves ``[lower, upper]`` or is not finite.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from pycaret.core.hpo.space import HpoSpecError

PRUNERS = ("none", "median", "percentile", "asha", "hyperband", "threshold")


@dataclass
class TrialView:
    """What a pruner may know about a trial."""

    number: int
    state: str = "running"
    intermediate: dict[int, float] = field(default_factory=dict)
    value: float | None = None


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _carry(view: TrialView, step: int) -> float | None:
    """Value reported at the last step not after ``step`` (None when none)."""
    best = None
    for s in sorted(view.intermediate):
        if s <= step:
            best = view.intermediate[s]
        else:
            break
    return best if _finite(best) else None


def _first_at_or_after(view: TrialView, step: float) -> float | None:
    for s in sorted(view.intermediate):
        if s >= step:
            v = view.intermediate[s]
            return v if _finite(v) else None
    return None


class Pruner:
    name = "none"

    def should_prune(self, current: TrialView, history: Sequence[TrialView], maximize: bool) -> bool:
        return False

    def to_json(self) -> dict[str, Any]:
        return {"name": self.name}


class PercentilePruner(Pruner):
    name = "percentile"

    def __init__(self, percentile: float = 25.0, n_startup_trials: int = 5, n_warmup_steps: int = 0, interval_steps: int = 1) -> None:
        if not 0 < percentile < 100:
            raise HpoSpecError("hpo_pruner_invalid", "percentile must be between 0 and 100", reason="percentile")
        self.percentile = float(percentile)
        self.n_startup_trials = max(0, int(n_startup_trials))
        self.n_warmup_steps = max(0, int(n_warmup_steps))
        self.interval_steps = max(1, int(interval_steps))

    def should_prune(self, current: TrialView, history: Sequence[TrialView], maximize: bool) -> bool:
        if not current.intermediate:
            return False
        step = max(current.intermediate)
        value = current.intermediate[step]
        if not _finite(value):
            return True
        if step < self.n_warmup_steps or (step - self.n_warmup_steps) % self.interval_steps:
            return False
        peers = []
        for t in history:
            if t.number == current.number or t.state != "complete":
                continue
            v = _carry(t, step)
            if v is not None:
                peers.append(v)
        if len(peers) < max(1, self.n_startup_trials):
            return False
        if maximize:
            return bool(value < np.percentile(peers, 100.0 - self.percentile))
        return bool(value > np.percentile(peers, self.percentile))

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name, "percentile": self.percentile, "n_startup_trials": self.n_startup_trials,
            "n_warmup_steps": self.n_warmup_steps, "interval_steps": self.interval_steps,
        }


class MedianPruner(PercentilePruner):
    name = "median"

    def __init__(self, n_startup_trials: int = 5, n_warmup_steps: int = 0, interval_steps: int = 1) -> None:
        super().__init__(50.0, n_startup_trials, n_warmup_steps, interval_steps)

    def to_json(self) -> dict[str, Any]:
        d = super().to_json()
        d.pop("percentile")
        d["name"] = self.name
        return d


class AshaPruner(Pruner):
    name = "asha"

    def __init__(self, min_resource: float = 1, reduction_factor: int = 3, min_early_stopping_rate: int = 0) -> None:
        if min_resource <= 0 or reduction_factor < 2 or min_early_stopping_rate < 0:
            raise HpoSpecError(
                "hpo_pruner_invalid", "min_resource > 0, reduction_factor >= 2, rate >= 0", reason="asha"
            )
        self.min_resource = float(min_resource)
        self.eta = int(reduction_factor)
        self.rate = int(min_early_stopping_rate)

    def rung_resource(self, k: int) -> float:
        return self.min_resource * self.eta ** (k + self.rate)

    def _top_rung(self, step: float) -> int | None:
        k = -1
        while self.rung_resource(k + 1) <= step:
            k += 1
            if k > 60:
                break
        return k if k >= 0 else None

    def _decide(self, current: TrialView, peers: Sequence[TrialView], maximize: bool) -> bool:
        if not current.intermediate:
            return False
        step = max(current.intermediate)
        if not _finite(current.intermediate[step]):
            return True
        k = self._top_rung(step)
        if k is None:
            return False
        res = self.rung_resource(k)
        mine = _first_at_or_after(current, res)
        if mine is None:
            return True
        others = []
        for t in peers:
            if t.number == current.number:
                continue
            v = _first_at_or_after(t, res)
            if v is not None:
                others.append(v)
        n = len(others) + 1
        keep = n // self.eta
        if keep < 1:
            return False
        better = sum(1 for v in others if (v > mine if maximize else v < mine))
        return better >= keep

    def should_prune(self, current: TrialView, history: Sequence[TrialView], maximize: bool) -> bool:
        return self._decide(current, history, maximize)

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name, "min_resource": self.min_resource, "reduction_factor": self.eta,
            "min_early_stopping_rate": self.rate,
        }


class HyperbandPruner(Pruner):
    name = "hyperband"

    def __init__(self, min_resource: float = 1, max_resource: float = 27, reduction_factor: int = 3) -> None:
        if min_resource <= 0 or max_resource < min_resource or reduction_factor < 2:
            raise HpoSpecError(
                "hpo_pruner_invalid", "0 < min_resource <= max_resource, reduction_factor >= 2", reason="hyperband"
            )
        self.min_resource = float(min_resource)
        self.max_resource = float(max_resource)
        self.eta = int(reduction_factor)
        self.n_brackets = int(math.floor(math.log(self.max_resource / self.min_resource, self.eta) + 1e-9)) + 1

    def bracket_of(self, number: int) -> int:
        return number % self.n_brackets

    def should_prune(self, current: TrialView, history: Sequence[TrialView], maximize: bool) -> bool:
        b = self.bracket_of(current.number)
        asha = AshaPruner(self.min_resource, self.eta, b)
        mine = [t for t in history if self.bracket_of(t.number) == b]
        return asha._decide(current, mine, maximize)

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name, "min_resource": self.min_resource, "max_resource": self.max_resource,
            "reduction_factor": self.eta,
        }


class ThresholdPruner(Pruner):
    name = "threshold"

    def __init__(self, lower: float | None = None, upper: float | None = None, n_warmup_steps: int = 0) -> None:
        if lower is None and upper is None:
            raise HpoSpecError("hpo_pruner_invalid", "give lower and/or upper", reason="threshold")
        if lower is not None and upper is not None and lower > upper:
            raise HpoSpecError("hpo_pruner_invalid", "lower must not exceed upper", reason="threshold")
        self.lower, self.upper, self.n_warmup_steps = lower, upper, max(0, int(n_warmup_steps))

    def should_prune(self, current: TrialView, history: Sequence[TrialView], maximize: bool) -> bool:
        if not current.intermediate:
            return False
        step = max(current.intermediate)
        v = current.intermediate[step]
        if not _finite(v):
            return True
        if step < self.n_warmup_steps:
            return False
        return bool((self.lower is not None and v < self.lower) or (self.upper is not None and v > self.upper))

    def to_json(self) -> dict[str, Any]:
        return {"name": self.name, "lower": self.lower, "upper": self.upper, "n_warmup_steps": self.n_warmup_steps}


def _opt_num(d: dict, key: str, default: Any = None) -> Any:
    v = d.get(key, default)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise HpoSpecError("hpo_pruner_invalid", f"{key} must be a number", reason=key)
    return v


def make_pruner(raw: dict[str, Any] | None, *, max_resource: float | None = None) -> Pruner:
    """Build a pruner from its JSON spec (``None`` or ``{"name": "none"}`` = never prune)."""
    if not raw:
        return Pruner()
    if not isinstance(raw, dict):
        raise HpoSpecError("hpo_pruner_invalid", "pruner must be an object", reason="shape")
    name = raw.get("name", "none")
    if name not in PRUNERS:
        raise HpoSpecError("hpo_pruner_invalid", f"unknown pruner {str(name)[:30]!r}", reason="name")
    if name == "none":
        return Pruner()
    if name == "median":
        return MedianPruner(
            int(_opt_num(raw, "n_startup_trials", 5)), int(_opt_num(raw, "n_warmup_steps", 0)),
            int(_opt_num(raw, "interval_steps", 1)),
        )
    if name == "percentile":
        return PercentilePruner(
            float(_opt_num(raw, "percentile", 25)), int(_opt_num(raw, "n_startup_trials", 5)),
            int(_opt_num(raw, "n_warmup_steps", 0)), int(_opt_num(raw, "interval_steps", 1)),
        )
    if name == "asha":
        return AshaPruner(
            _opt_num(raw, "min_resource", 1), int(_opt_num(raw, "reduction_factor", 3)),
            int(_opt_num(raw, "min_early_stopping_rate", 0)),
        )
    if name == "hyperband":
        mn = _opt_num(raw, "min_resource", 1)
        mx = _opt_num(raw, "max_resource", max_resource if max_resource else 27)
        return HyperbandPruner(mn, mx, int(_opt_num(raw, "reduction_factor", 3)))
    return ThresholdPruner(_opt_num(raw, "lower"), _opt_num(raw, "upper"), int(_opt_num(raw, "n_warmup_steps", 0)))


__all__ = [
    "PRUNERS",
    "AshaPruner",
    "HyperbandPruner",
    "MedianPruner",
    "PercentilePruner",
    "Pruner",
    "ThresholdPruner",
    "TrialView",
    "make_pruner",
]
