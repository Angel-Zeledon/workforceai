"""Search space of a hyperparameter study: parse, validate, sample, enumerate.

The space is plain JSON (a list of parameter dicts) so the same shape works in
the UI, the REST API, the SDK and an LLM-written payload. Each entry::

    {"name": "learning_rate", "type": "float", "low": 1e-3, "high": 0.3, "log": true}
    {"name": "max_depth", "type": "int", "low": 2, "high": 12, "step": 1}
    {"name": "kernel", "type": "categorical", "choices": ["linear", "rbf", "poly"]}
    {"name": "degree", "type": "int", "low": 2, "high": 5,
     "when": {"param": "kernel", "in": ["poly"]}}

A parameter with ``when`` exists only if its parent (declared earlier) was sampled
and took one of the listed values: conditional spaces such as "degree only for
the polynomial kernel". random / grid sampling is native; the optuna helpers
import optuna lazily.
"""

from __future__ import annotations

import itertools
import math
import random
import re
from dataclasses import dataclass
from typing import Any

PARAM_TYPES = ("float", "int", "categorical", "bool")
MAX_PARAMS = 20
MAX_CHOICES = 50
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
#: Values a categorical choice may hold (JSON scalars).
_SCALARS = (str, int, float, bool, type(None))


class HpoSpecError(ValueError):
    """A study spec, search space or trial report that cannot be used (``code`` is stable)."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


@dataclass(frozen=True)
class ParamSpec:
    name: str
    type: str
    low: float | int | None = None
    high: float | int | None = None
    log: bool = False
    step: float | int | None = None
    choices: tuple[Any, ...] | None = None
    when_param: str | None = None
    when_in: tuple[Any, ...] | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "type": self.type}
        if self.type in ("float", "int"):
            out["low"], out["high"] = self.low, self.high
            if self.log:
                out["log"] = True
            if self.step is not None:
                out["step"] = self.step
        else:
            out["choices"] = list(self.choices or ())
        if self.when_param is not None:
            out["when"] = {"param": self.when_param, "in": list(self.when_in or ())}
        return out


def _num(value: Any, what: str, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise HpoSpecError(
            "hpo_space_invalid", f"{name}: {what} must be a finite number", reason=f"{name}: {what}"
        )
    return float(value)


def parse_space(raw: Any) -> list[ParamSpec]:
    """Validate a JSON space and return its parameters (order kept; parents first)."""
    if not isinstance(raw, list) or not raw:
        raise HpoSpecError("hpo_space_invalid", "the search space needs at least one parameter", reason="empty")
    if len(raw) > MAX_PARAMS:
        raise HpoSpecError(
            "hpo_space_invalid", f"at most {MAX_PARAMS} parameters", reason=f"more than {MAX_PARAMS} parameters"
        )
    specs: list[ParamSpec] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise HpoSpecError("hpo_space_invalid", "each parameter must be an object", reason="not an object")
        name = entry.get("name")
        if not isinstance(name, str) or not _NAME.match(name):
            raise HpoSpecError(
                "hpo_space_invalid", f"bad parameter name {name!r}", reason=f"bad name {str(name)[:40]}"
            )
        if name in seen:
            raise HpoSpecError("hpo_space_invalid", f"{name} appears twice", reason=f"{name} twice")
        ptype = entry.get("type")
        if ptype not in PARAM_TYPES:
            raise HpoSpecError(
                "hpo_space_invalid", f"{name}: type must be one of {PARAM_TYPES}", reason=f"{name}: type"
            )
        low = high = step = None
        log = bool(entry.get("log", False))
        choices: tuple[Any, ...] | None = None
        if ptype in ("float", "int"):
            lo = _num(entry.get("low"), "low", name)
            hi = _num(entry.get("high"), "high", name)
            if ptype == "int":
                if lo != int(lo) or hi != int(hi):
                    raise HpoSpecError(
                        "hpo_space_invalid", f"{name}: int bounds must be whole numbers", reason=f"{name}: bounds"
                    )
                lo, hi = int(lo), int(hi)
            if lo > hi or (ptype == "float" and lo == hi):
                raise HpoSpecError(
                    "hpo_space_invalid", f"{name}: low must be below high", reason=f"{name}: low >= high"
                )
            if log and lo <= 0:
                raise HpoSpecError(
                    "hpo_space_invalid", f"{name}: log scale needs low > 0", reason=f"{name}: log needs low > 0"
                )
            raw_step = entry.get("step")
            if raw_step is not None:
                st = _num(raw_step, "step", name)
                if st <= 0 or (ptype == "int" and st != int(st)):
                    raise HpoSpecError(
                        "hpo_space_invalid", f"{name}: step must be positive", reason=f"{name}: step"
                    )
                if log:
                    raise HpoSpecError(
                        "hpo_space_invalid", f"{name}: step and log cannot be combined", reason=f"{name}: step+log"
                    )
                step = int(st) if ptype == "int" else st
            low, high = lo, hi
        elif ptype == "bool":
            choices = (False, True)
        else:
            ch = entry.get("choices")
            if not isinstance(ch, list) or not ch or len(ch) > MAX_CHOICES:
                raise HpoSpecError(
                    "hpo_space_invalid",
                    f"{name}: choices must be a list of 1 to {MAX_CHOICES} values",
                    reason=f"{name}: choices",
                )
            if not all(isinstance(c, _SCALARS) for c in ch):
                raise HpoSpecError(
                    "hpo_space_invalid", f"{name}: choices must be plain values", reason=f"{name}: choice type"
                )
            if len({(type(c).__name__, c) for c in ch}) != len(ch):
                raise HpoSpecError(
                    "hpo_space_invalid", f"{name}: choices must be unique", reason=f"{name}: duplicate choices"
                )
            choices = tuple(ch)
        wp = win = None
        when = entry.get("when")
        if when is not None:
            if not isinstance(when, dict) or not isinstance(when.get("param"), str):
                raise HpoSpecError("hpo_space_invalid", f"{name}: bad when", reason=f"{name}: when")
            wp = when["param"]
            parent = next((s for s in specs if s.name == wp), None)
            if parent is None:
                raise HpoSpecError(
                    "hpo_space_invalid",
                    f"{name}: parent {wp!r} must be declared before it",
                    reason=f"{name}: unknown parent {wp[:40]}",
                )
            values = when.get("in")
            if not isinstance(values, list) or not values or len(values) > MAX_CHOICES:
                raise HpoSpecError("hpo_space_invalid", f"{name}: when.in needs values", reason=f"{name}: when.in")
            if not all(isinstance(v, _SCALARS) for v in values):
                raise HpoSpecError("hpo_space_invalid", f"{name}: when.in values", reason=f"{name}: when.in")
            win = tuple(values)
        specs.append(
            ParamSpec(
                name=name, type=ptype, low=low, high=high, log=log, step=step,
                choices=choices, when_param=wp, when_in=win,
            )
        )
        seen.add(name)
    return specs


def space_to_json(specs: list[ParamSpec]) -> list[dict[str, Any]]:
    return [s.to_json() for s in specs]


# ------------------------------------------------------------------ membership


def is_active(spec: ParamSpec, assignment: dict[str, Any]) -> bool:
    """Whether ``spec`` exists given the parents already sampled in ``assignment``."""
    if spec.when_param is None:
        return True
    if spec.when_param not in assignment:
        return False
    return any(_same(assignment[spec.when_param], v) for v in (spec.when_in or ()))


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def in_range(spec: ParamSpec, value: Any) -> bool:
    if spec.type in ("categorical", "bool"):
        return any(_same(value, c) for c in (spec.choices or ()))
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return False
    if spec.type == "int" and value != int(value):
        return False
    return spec.low <= value <= spec.high  # type: ignore[operator]


def check_assignment(specs: list[ParamSpec], params: dict[str, Any]) -> dict[str, Any]:
    """Params of an external worker's trial: every active param present and in range."""
    clean: dict[str, Any] = {}
    for s in specs:
        if not is_active(s, clean):
            if s.name in params:
                raise HpoSpecError("hpo_params_invalid", f"{s.name} is not active here", reason=s.name)
            continue
        if s.name not in params or not in_range(s, params[s.name]):
            raise HpoSpecError("hpo_params_invalid", f"bad value for {s.name}", reason=s.name)
        clean[s.name] = int(params[s.name]) if s.type == "int" else params[s.name]
    return clean


# --------------------------------------------------------------------- random


def _quantise(spec: ParamSpec, x: float) -> float | int:
    if spec.step is not None:
        k = round((x - spec.low) / spec.step)  # type: ignore[operator]
        x = spec.low + k * spec.step  # type: ignore[operator]
        if x > spec.high:  # type: ignore[operator]
            x = spec.low + math.floor((spec.high - spec.low) / spec.step) * spec.step  # type: ignore[operator]
    x = min(max(x, spec.low), spec.high)  # type: ignore[type-var]
    return int(round(x)) if spec.type == "int" else float(x)


def sample_one(spec: ParamSpec, rng: random.Random) -> Any:
    if spec.type in ("categorical", "bool"):
        return rng.choice(list(spec.choices or ()))
    lo, hi = float(spec.low), float(spec.high)  # type: ignore[arg-type]
    if spec.type == "int" and spec.step is None and not spec.log:
        return rng.randint(int(lo), int(hi))
    if spec.log:
        x = math.exp(rng.uniform(math.log(lo), math.log(hi)))
        return _quantise(spec, x)
    return _quantise(spec, rng.uniform(lo, hi))


def sample_native(specs: list[ParamSpec], rng: random.Random) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for s in specs:
        if is_active(s, out):
            out[s.name] = sample_one(s, rng)
    return out


# ----------------------------------------------------------------------- grid


def _axis(spec: ParamSpec, points: int) -> list[Any]:
    if spec.type in ("categorical", "bool"):
        return list(spec.choices or ())
    lo, hi = spec.low, spec.high
    if spec.type == "int" and spec.step is None and not spec.log:
        n = int(hi) - int(lo) + 1  # type: ignore[arg-type]
        if n <= points:
            return list(range(int(lo), int(hi) + 1))  # type: ignore[arg-type]
    if spec.step is not None:
        n = int(math.floor((hi - lo) / spec.step)) + 1  # type: ignore[operator]
        vals = [lo + i * spec.step for i in range(n)]  # type: ignore[operator]
        if len(vals) > points:
            idx = {round(i * (len(vals) - 1) / (points - 1)) for i in range(points)} if points > 1 else {0}
            vals = [vals[i] for i in sorted(idx)]
        return [int(v) if spec.type == "int" else float(v) for v in vals]
    if points <= 1:
        return [_quantise(spec, float(lo))]  # type: ignore[arg-type]
    if spec.log:
        a, b = math.log(lo), math.log(hi)  # type: ignore[arg-type]
        raw = [math.exp(a + (b - a) * i / (points - 1)) for i in range(points)]
    else:
        raw = [lo + (hi - lo) * i / (points - 1) for i in range(points)]  # type: ignore[operator]
    out: list[Any] = []
    for x in raw:
        v = _quantise(spec, x)
        if v not in out:
            out.append(v)
    return out


def grid_points(specs: list[ParamSpec], points_per_axis: int = 5, limit: int | None = None) -> list[dict[str, Any]]:
    """Every combination of the active parameters (conditional branches expanded).

    ``limit`` stops the enumeration one past the limit, so a huge space is detected
    without building it.
    """
    points_per_axis = max(1, int(points_per_axis))
    results: list[dict[str, Any]] = []

    def walk(i: int, cur: dict[str, Any]) -> bool:
        if limit is not None and len(results) > limit:
            return False
        if i == len(specs):
            results.append(dict(cur))
            return True
        s = specs[i]
        if not is_active(s, cur):
            return walk(i + 1, cur)
        for v in _axis(s, points_per_axis):
            cur[s.name] = v
            if not walk(i + 1, cur):
                del cur[s.name]
                return False
            del cur[s.name]
        return True

    walk(0, {})
    return results


def grid_size(specs: list[ParamSpec], points_per_axis: int = 5, limit: int | None = None) -> int:
    return len(grid_points(specs, points_per_axis, limit))


# --------------------------------------------------------------------- optuna


def optuna_distribution(spec: ParamSpec) -> Any:
    from optuna import distributions as d

    if spec.type in ("categorical", "bool"):
        return d.CategoricalDistribution(list(spec.choices or ()))
    if spec.type == "int":
        return d.IntDistribution(int(spec.low), int(spec.high), log=spec.log, step=int(spec.step or 1))
    return d.FloatDistribution(float(spec.low), float(spec.high), log=spec.log, step=spec.step)


def suggest_define_by_run(trial: Any, specs: list[ParamSpec]) -> dict[str, Any]:
    """Sample ``specs`` through an optuna trial, honouring conditional parameters."""
    out: dict[str, Any] = {}
    for s in specs:
        if not is_active(s, out):
            continue
        if s.type in ("categorical", "bool"):
            out[s.name] = trial.suggest_categorical(s.name, list(s.choices or ()))
        elif s.type == "int":
            out[s.name] = int(
                trial.suggest_int(s.name, int(s.low), int(s.high), log=s.log, step=int(s.step or 1))
            )
        else:
            out[s.name] = float(trial.suggest_float(s.name, float(s.low), float(s.high), log=s.log, step=s.step))
    return out


# ------------------------------------------------------------------- defaults


def space_from_registry(container: Any | None) -> list[dict[str, Any]]:
    """Default editable space for an engine registry container.

    Real ranges (``tune_distribution``) win over the discrete ``tune_grid``; entries
    that cannot be expressed as JSON (objects, callables) are left out.
    """
    if container is None:
        return []
    out: dict[str, dict[str, Any]] = {}
    for name, values in (getattr(container, "tune_grid", None) or {}).items():
        try:
            vals = list(values)
        except TypeError:
            continue
        if not vals or not all(isinstance(v, _SCALARS) for v in vals) or len(vals) > MAX_CHOICES:
            continue
        if len({(type(v).__name__, v) for v in vals}) != len(vals):
            continue
        out[name] = {"name": name, "type": "categorical", "choices": vals}
    for name, dist in (getattr(container, "tune_distribution", None) or {}).items():
        entry = _distribution_json(name, dist)
        if entry is not None:
            out[name] = entry
    keep = []
    for entry in out.values():
        if _NAME.match(entry["name"]):
            keep.append(entry)
    return keep[:MAX_PARAMS]


def _distribution_json(name: str, dist: Any) -> dict[str, Any] | None:
    lower = getattr(dist, "lower", None)
    upper = getattr(dist, "upper", None)
    if lower is None or upper is None:
        return None
    kind = type(dist).__name__.lower()
    try:
        if "int" in kind:
            return {
                "name": name, "type": "int", "low": int(lower), "high": int(upper),
                "log": bool(getattr(dist, "log", False)),
            }
        if lower < upper:
            return {
                "name": name, "type": "float", "low": float(lower), "high": float(upper),
                "log": bool(getattr(dist, "log", False)),
            }
    except (TypeError, ValueError):
        return None
    return None


def combos_hint(specs: list[ParamSpec]) -> int:
    """Rough count of distinct points of a fully discrete space (for the UI hint)."""
    n = 1
    for s in specs:
        if s.type in ("categorical", "bool"):
            n *= len(s.choices or ())
        elif s.type == "int" and s.step is None:
            n *= int(s.high) - int(s.low) + 1  # type: ignore[arg-type]
        else:
            return -1
    return n


__all__ = [
    "MAX_CHOICES",
    "MAX_PARAMS",
    "PARAM_TYPES",
    "HpoSpecError",
    "ParamSpec",
    "check_assignment",
    "combos_hint",
    "grid_points",
    "grid_size",
    "in_range",
    "is_active",
    "optuna_distribution",
    "parse_space",
    "sample_native",
    "sample_one",
    "space_from_registry",
    "space_to_json",
    "suggest_define_by_run",
]

_ = itertools  # (kept for callers extending grid helpers)
