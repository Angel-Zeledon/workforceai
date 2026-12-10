"""Study spec and the stateless ask / tell logic of a hyperparameter study.

A study is a spec plus a list of :class:`TrialRecord` (what the database keeps).
Everything here is a pure function of those two, so any process can compute the
next candidate, a pruning decision, the best trial or the importances, a study
survives restarts, and several workers can share one. optuna (MIT) is the search
backend for TPE; CMA-ES uses the ``cmaes`` package (MIT); random and grid are native.
"""

from __future__ import annotations

import importlib.util
import math
import random
import warnings
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from pycaret.core.hpo import pruners as _pruners
from pycaret.core.hpo import space as _space
from pycaret.core.hpo.space import HpoSpecError, ParamSpec

SAMPLERS = ("random", "grid", "tpe", "cmaes", "nsga2")
DIRECTIONS = ("maximize", "minimize")
OPS = ("<=", ">=")
RESOURCES = ("cv_folds", "iterations")
#: Absolute ceilings of one study, whatever the account.
HARD_MAX_TRIALS = 500
HARD_MAX_TIMEOUT_S = 6 * 3600
HARD_MAX_PARALLELISM = 16
MAX_OBJECTIVES = 3
MAX_CONSTRAINTS = 5
STATES = ("running", "complete", "pruned", "fail")
INSTALL_HINT = "optuna is not installed; install it with: pip install 'pycaret[tuning]'"
CMA_HINT = "the cmaes package is not installed; install it with: pip install 'pycaret[tuning]'"


def optuna_available() -> bool:
    return importlib.util.find_spec("optuna") is not None


def cmaes_available() -> bool:
    return importlib.util.find_spec("cmaes") is not None


def require_optuna() -> Any:
    try:
        import optuna
    except ImportError as exc:  # pragma: no cover
        raise HpoSpecError("hpo_sampler_unavailable", INSTALL_HINT, sampler="tpe") from exc
    return optuna


def available_samplers() -> list[str]:
    out = ["random", "grid"]
    if optuna_available():
        out.append("tpe")
        out.append("nsga2")
    if cmaes_available():
        out.append("cmaes")
    return out


# ---------------------------------------------------------------------- spec


@dataclass(frozen=True)
class Objective:
    metric: str
    direction: str = "maximize"

    @property
    def maximize(self) -> bool:
        return self.direction == "maximize"


@dataclass(frozen=True)
class Constraint:
    metric: str
    op: str
    value: float

    def ok(self, metrics: dict[str, Any]) -> bool:
        v = metrics.get(self.metric)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            return False
        return v <= self.value if self.op == "<=" else v >= self.value


@dataclass
class StudySpec:
    objectives: list[Objective]
    space: list[ParamSpec]
    constraints: list[Constraint] = field(default_factory=list)
    sampler: str = "tpe"
    seed: int = 0
    grid_points: int = 5
    pruner: dict[str, Any] = field(default_factory=lambda: {"name": "none"})
    max_trials: int = 20
    timeout_s: int | None = None
    parallelism: int = 1
    folds: int | None = None
    resource: str = "cv_folds"

    @property
    def multi(self) -> bool:
        return len(self.objectives) > 1

    def to_json(self) -> dict[str, Any]:
        return {
            "objectives": [{"metric": o.metric, "direction": o.direction} for o in self.objectives],
            "constraints": [{"metric": c.metric, "op": c.op, "value": c.value} for c in self.constraints],
            "space": _space.space_to_json(self.space),
            "sampler": {"name": self.sampler, "seed": self.seed, "grid_points": self.grid_points},
            "pruner": dict(self.pruner),
            "budget": {"max_trials": self.max_trials, "timeout_s": self.timeout_s, "parallelism": self.parallelism},
            "cv": {"folds": self.folds},
            "resource": self.resource,
        }


def _bad(reason: str, code: str = "hpo_spec_invalid") -> HpoSpecError:
    return HpoSpecError(code, reason, reason=reason)


def _int(raw: Any, name: str, low: int, high: int, default: int | None) -> int | None:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw != int(raw) or not low <= raw <= high:
        raise _bad(f"{name} must be a whole number between {low} and {high}")
    return int(raw)


def parse_spec(raw: Any, *, default_metric: str | None = None) -> StudySpec:
    """Validate a study spec (the JSON shape in the design note)."""
    if not isinstance(raw, dict):
        raise _bad("the study spec must be an object")
    objs_raw = raw.get("objectives")
    if objs_raw is None and (raw.get("objective") or default_metric):
        o = raw.get("objective") or {}
        objs_raw = [{"metric": o.get("metric", default_metric), "direction": o.get("direction", "maximize")}]
    if not isinstance(objs_raw, list) or not 1 <= len(objs_raw) <= MAX_OBJECTIVES:
        raise _bad(f"give between 1 and {MAX_OBJECTIVES} objectives")
    objectives = []
    for o in objs_raw:
        if not isinstance(o, dict) or not isinstance(o.get("metric"), str) or not 0 < len(o["metric"]) <= 64:
            raise _bad("each objective needs a metric name")
        d = o.get("direction", "maximize")
        if d not in DIRECTIONS:
            raise _bad("direction must be maximize or minimize")
        objectives.append(Objective(o["metric"], d))
    if len({o.metric for o in objectives}) != len(objectives):
        raise _bad("objectives must use different metrics")

    constraints = []
    cr = raw.get("constraints") or []
    if not isinstance(cr, list) or len(cr) > MAX_CONSTRAINTS:
        raise _bad(f"at most {MAX_CONSTRAINTS} constraints")
    for c in cr:
        if (
            not isinstance(c, dict)
            or not isinstance(c.get("metric"), str)
            or c.get("op") not in OPS
            or isinstance(c.get("value"), bool)
            or not isinstance(c.get("value"), (int, float))
            or not math.isfinite(c["value"])
        ):
            raise _bad("a constraint needs metric, op (<= or >=) and a number")
        constraints.append(Constraint(c["metric"], c["op"], float(c["value"])))

    space = _space.parse_space(raw.get("space"))

    s = raw.get("sampler") or {}
    if isinstance(s, str):
        s = {"name": s}
    sampler = s.get("name", "tpe")
    if sampler not in SAMPLERS:
        raise HpoSpecError("hpo_sampler_invalid", f"unknown sampler {str(sampler)[:30]!r}", sampler=str(sampler)[:30])
    seed = _int(s.get("seed"), "seed", 0, 2**31 - 1, 0) or 0
    grid_points = _int(s.get("grid_points"), "grid_points", 1, 50, 5) or 5
    if sampler in ("tpe", "nsga2") and not optuna_available():
        raise HpoSpecError("hpo_sampler_unavailable", INSTALL_HINT, sampler=sampler)
    if sampler == "cmaes":
        if not cmaes_available():
            raise HpoSpecError("hpo_sampler_unavailable", CMA_HINT, sampler="cmaes")
        n_num = sum(1 for p in space if p.type in ("float", "int") and p.when_param is None)
        if n_num < 2 or len(objectives) > 1:
            raise HpoSpecError(
                "hpo_sampler_not_applicable",
                "cmaes needs at least two numeric parameters and a single objective",
                sampler="cmaes",
            )
    if sampler == "grid" and len(objectives) > 1:
        pass  # a grid is fine with several objectives

    pr = raw.get("pruner") or {"name": "none"}
    if isinstance(pr, str):
        pr = {"name": pr}
    pruner = _pruners.make_pruner(pr).to_json() if pr.get("name", "none") != "hyperband" else dict(pr)
    if pruner.get("name") != "none" and len(objectives) > 1:
        raise HpoSpecError("hpo_pruner_single_objective", "pruning needs a single objective")
    if pr.get("name") == "hyperband":
        _pruners.make_pruner(pr, max_resource=27)  # validates the knobs

    b = raw.get("budget") or {}
    max_trials = _int(b.get("max_trials"), "max_trials", 1, HARD_MAX_TRIALS, 20) or 20
    timeout_s = _int(b.get("timeout_s"), "timeout_s", 1, HARD_MAX_TIMEOUT_S, None)
    parallelism = _int(b.get("parallelism"), "parallelism", 1, HARD_MAX_PARALLELISM, 1) or 1
    cv = raw.get("cv") or {}
    folds = _int(cv.get("folds"), "folds", 2, 20, None)
    resource = raw.get("resource", "cv_folds")
    if resource not in RESOURCES:
        raise _bad("resource must be cv_folds or iterations")
    if sampler == "grid":
        n = _space.grid_size(space, grid_points, limit=HARD_MAX_TRIALS)
        if n > HARD_MAX_TRIALS:
            raise HpoSpecError(
                "hpo_grid_too_large", f"the grid has more than {HARD_MAX_TRIALS} combinations",
                limit=HARD_MAX_TRIALS,
            )
    return StudySpec(
        objectives=objectives, space=space, constraints=constraints, sampler=sampler, seed=seed,
        grid_points=grid_points, pruner=pruner, max_trials=max_trials, timeout_s=timeout_s,
        parallelism=parallelism, folds=folds, resource=resource,
    )


# -------------------------------------------------------------------- trials


@dataclass
class TrialRecord:
    number: int
    state: str = "running"
    params: dict[str, Any] = field(default_factory=dict)
    values: list[float] | None = None
    metrics: dict[str, float] = field(default_factory=dict)
    intermediate: dict[int, float] = field(default_factory=dict)
    feasible: bool = True

    @property
    def value(self) -> float | None:
        return self.values[0] if self.values else None

    def view(self) -> _pruners.TrialView:
        return _pruners.TrialView(self.number, self.state, dict(self.intermediate), self.value)


def check_feasible(spec: StudySpec, metrics: dict[str, Any]) -> bool:
    return all(c.ok(metrics) for c in spec.constraints)


def finite_values(spec: StudySpec, values: Any) -> list[float]:
    """A trial's objective values: one finite float per objective, or HpoSpecError."""
    if isinstance(values, (int, float)) and not isinstance(values, bool):
        values = [values]
    if not isinstance(values, list) or len(values) != len(spec.objectives):
        raise HpoSpecError(
            "hpo_values_invalid", f"expected {len(spec.objectives)} value(s)", count=len(spec.objectives)
        )
    out = []
    for v in values:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise HpoSpecError("hpo_values_invalid", "values must be finite numbers", count=len(spec.objectives))
        out.append(float(v))
    return out


# ------------------------------------------------------------------- pruning


def should_prune(spec: StudySpec, current: TrialRecord, trials: list[TrialRecord], *, max_resource: float | None = None) -> bool:
    if spec.multi or spec.pruner.get("name", "none") == "none":
        return False
    pr = _pruners.make_pruner(spec.pruner, max_resource=max_resource)
    return pr.should_prune(current.view(), [t.view() for t in trials], spec.objectives[0].maximize)


# ------------------------------------------------------------------ best etc.


def pareto_front(points: list[tuple[Any, list[float]]], maximize: list[bool]) -> list[Any]:
    """Ids of the non-dominated points."""
    sign = [1.0 if m else -1.0 for m in maximize]
    pts = [(i, [v * s for v, s in zip(vals, sign, strict=True)]) for i, vals in points]
    front = []
    for i, a in pts:
        dominated = any(
            all(b[k] >= a[k] for k in range(len(a))) and any(b[k] > a[k] for k in range(len(a)))
            for j, b in pts
            if j != i
        )
        if not dominated:
            front.append(i)
    return front


def _eligible(trials: list[TrialRecord]) -> list[TrialRecord]:
    return [t for t in trials if t.state == "complete" and t.values is not None and t.feasible]


def best_trials(spec: StudySpec, trials: list[TrialRecord]) -> list[TrialRecord]:
    """The best feasible trial, or the Pareto front of feasible trials (several objectives)."""
    ok = _eligible(trials)
    if not ok:
        return []
    if not spec.multi:
        mx = spec.objectives[0].maximize
        return [sorted(ok, key=lambda t: (-t.values[0] if mx else t.values[0], t.number))[0]]  # type: ignore[index]
    ids = set(pareto_front([(t.number, t.values or []) for t in ok], [o.maximize for o in spec.objectives]))
    return sorted((t for t in ok if t.number in ids), key=lambda t: t.number)


def history(spec: StudySpec, trials: list[TrialRecord]) -> list[dict[str, Any]]:
    """Per trial (by number): its first objective value and the best feasible value so far."""
    mx = spec.objectives[0].maximize
    best: float | None = None
    out = []
    for t in sorted(trials, key=lambda x: x.number):
        v = t.value if t.state == "complete" else None
        if v is not None and t.feasible and (best is None or (v > best if mx else v < best)):
            best = v
        out.append({
            "number": t.number, "state": t.state, "value": v, "best_so_far": best,
            "feasible": t.feasible, "values": t.values,
        })
    return out


def parallel_coordinates(spec: StudySpec, trials: list[TrialRecord]) -> dict[str, Any]:
    names = [p.name for p in spec.space]
    rows = [
        {"number": t.number, "params": {n: t.params.get(n) for n in names}, "value": t.value, "state": t.state}
        for t in sorted(trials, key=lambda x: x.number)
        if t.state in ("complete", "pruned")
    ]
    return {"params": names, "objective": spec.objectives[0].metric, "rows": rows}


def importance(spec: StudySpec, trials: list[TrialRecord]) -> dict[str, float]:
    """Share of the objective's variation each parameter explains (sums to 1).

    optuna's fANOVA-style evaluator when available, else a rank-correlation estimate.
    """
    ok = [t for t in _eligible(trials)]
    if len(ok) < 4:
        return {}
    if optuna_available():
        try:
            return _optuna_importance(spec, ok)
        except Exception:  # noqa: BLE001 - fall back to the simple estimate
            pass
    return _rank_importance(spec, ok)


def _optuna_importance(spec: StudySpec, ok: list[TrialRecord]) -> dict[str, float]:
    optuna = require_optuna()
    previous = optuna.logging.get_verbosity()
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    try:
        return _fanova(spec, ok, optuna)
    finally:
        optuna.logging.set_verbosity(previous)


def _fanova(spec: StudySpec, ok: list[TrialRecord], optuna: Any) -> dict[str, float]:
    from optuna.importance import FanovaImportanceEvaluator, get_param_importances
    from optuna.trial import TrialState, create_trial

    study = optuna.create_study(direction="maximize" if spec.objectives[0].maximize else "minimize")
    by_name = {p.name: p for p in spec.space}
    common = set.intersection(*(set(t.params) for t in ok))
    names = [n for n in by_name if n in common]
    if not names:
        raise ValueError("no parameter is present in every trial")
    for t in ok:
        params = {n: t.params[n] for n in names}
        study.add_trial(
            create_trial(
                state=TrialState.COMPLETE, value=float(t.values[0]),  # type: ignore[index]
                params=params, distributions={n: _space.optuna_distribution(by_name[n]) for n in names},
            )
        )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = get_param_importances(study, evaluator=FanovaImportanceEvaluator(seed=spec.seed), params=names)
    total = float(sum(float(v) for v in raw.values())) or 1.0
    return {str(k): float(float(v) / total) for k, v in raw.items()}


def _ranks(a: np.ndarray) -> np.ndarray:
    return np.argsort(np.argsort(a, kind="stable"), kind="stable").astype(float)


def _rank_importance(spec: StudySpec, ok: list[TrialRecord]) -> dict[str, float]:
    ys = np.array([t.values[0] for t in ok], dtype=float)  # type: ignore[index]
    scores: dict[str, float] = {}
    for p in spec.space:
        rows = [(t.params[p.name], y) for t, y in zip(ok, ys, strict=True) if p.name in t.params]
        if len(rows) < 4:
            continue
        if p.type in ("categorical", "bool"):
            choices = list(p.choices or ())
            xs = np.array([next(i for i, c in enumerate(choices) if _space._same(v, c)) for v, _ in rows], dtype=float)
        else:
            xs = np.array([float(v) for v, _ in rows])
        y = np.array([y for _, y in rows])
        if np.ptp(xs) == 0 or np.ptp(y) == 0:
            scores[p.name] = 0.0
            continue
        rx, ry = _ranks(xs), _ranks(y)
        c = np.corrcoef(rx, ry)[0, 1]
        scores[p.name] = 0.0 if not math.isfinite(float(c)) else abs(float(c))
    total = sum(scores.values())
    if total <= 0:
        return {k: 0.0 for k in scores}
    return {k: v / total for k, v in sorted(scores.items(), key=lambda kv: -kv[1])}


# ------------------------------------------------------------------- suggest


def _penalised(spec: StudySpec, trials: list[TrialRecord]) -> dict[int, list[float]]:
    """Values handed to a sampler: infeasible trials get a value worse than any feasible one."""
    feas = _eligible(trials)
    out: dict[int, list[float]] = {}
    k = len(spec.objectives)
    worst: list[float | None] = []
    spread: list[float] = []
    for i, o in enumerate(spec.objectives):
        vs = [t.values[i] for t in feas if t.values]
        if not vs:
            worst.append(None)
            spread.append(1.0)
            continue
        worst.append(min(vs) if o.maximize else max(vs))
        spread.append((max(vs) - min(vs)) or 1.0)
    for t in trials:
        if t.state != "complete" or not t.values:
            continue
        if t.feasible:
            out[t.number] = list(t.values)
        else:
            vals = []
            for i in range(k):
                base = worst[i] if worst[i] is not None else t.values[i]
                vals.append(base - spread[i] if spec.objectives[i].maximize else base + spread[i])
            out[t.number] = vals
    return out


def suggest(spec: StudySpec, trials: list[TrialRecord], number: int) -> dict[str, Any] | None:
    """Parameters of trial ``number`` (``None``: a grid with nothing left to try)."""
    if spec.sampler == "random":
        return _space.sample_native(spec.space, random.Random(f"{spec.seed}:{number}"))
    if spec.sampler == "grid":
        pts = _space.grid_points(spec.space, spec.grid_points, limit=HARD_MAX_TRIALS)
        used = [t.params for t in trials]
        for p in pts:
            if p not in used:
                return p
        return None
    if spec.sampler == "cmaes":
        return _cma_suggest(spec, trials, number)
    return _tpe_suggest(spec, trials, number)


#: NSGA-II keeps generations in a trial attribute named after the sampler class; a study rebuilt
#: from stored trials has to restore it, or every ask would look like generation 0.
_NSGA_GENERATION_KEY = "NSGAIISampler:generation"


def nsga_population(spec: StudySpec) -> int:
    """Individuals per generation: small budgets need small generations to evolve at all."""
    return max(4, min(24, spec.max_trials // 4))


def _tpe_suggest(spec: StudySpec, trials: list[TrialRecord], number: int) -> dict[str, Any]:
    optuna = require_optuna()
    from optuna.trial import TrialState, create_trial

    by_name = {p.name: p for p in spec.space}
    pop = nsga_population(spec)
    if spec.sampler == "nsga2":
        sampler = optuna.samplers.NSGAIISampler(population_size=pop, seed=spec.seed + number)
    else:
        startup = min(10, max(3, spec.max_trials // 4))
        sampler = optuna.samplers.TPESampler(
            seed=spec.seed + number, n_startup_trials=startup, constant_liar=spec.parallelism > 1 and not spec.multi
        )
    added = 0
    directions = ["maximize" if o.maximize else "minimize" for o in spec.objectives]
    previous = optuna.logging.get_verbosity()
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    try:
        study = optuna.create_study(directions=directions, sampler=sampler)
        pen = _penalised(spec, trials)
        for t in sorted(trials, key=lambda x: x.number):
            if t.state == "fail":
                continue
            params = {n: v for n, v in t.params.items() if n in by_name}
            if not params or not all(_space.in_range(by_name[n], v) for n, v in params.items()):
                continue
            dists = {n: _space.optuna_distribution(by_name[n]) for n in params}
            attrs = {_NSGA_GENERATION_KEY: added // pop} if spec.sampler == "nsga2" else None
            try:
                if t.state == "complete" and t.number in pen:
                    ot = create_trial(
                        state=TrialState.COMPLETE, values=pen[t.number], params=params, distributions=dists,
                        system_attrs=attrs,
                    )
                elif t.state == "pruned" and not spec.multi and t.intermediate:
                    ot = create_trial(
                        state=TrialState.PRUNED, params=params, distributions=dists, system_attrs=attrs,
                        intermediate_values={int(k): float(v) for k, v in t.intermediate.items() if math.isfinite(v)},
                    )
                elif t.state == "running":
                    ot = create_trial(state=TrialState.RUNNING, params=params, distributions=dists, system_attrs=attrs)
                else:
                    continue
                study.add_trial(ot)
                added += 1
            except Exception:  # noqa: BLE001 - a trial the sampler cannot take is just not used
                continue
        trial = study.ask()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return _space.suggest_define_by_run(trial, spec.space)
    finally:
        optuna.logging.set_verbosity(previous)


def _encode(p: ParamSpec, v: float) -> float:
    lo, hi = float(p.low), float(p.high)  # type: ignore[arg-type]
    if p.type == "int":
        lo, hi = lo - 0.5, hi + 0.5
    if p.log:
        lo, hi, v = math.log(lo), math.log(hi), math.log(max(v, 1e-300))
    return min(1.0, max(0.0, (v - lo) / (hi - lo)))


def _decode(p: ParamSpec, u: float) -> Any:
    lo, hi = float(p.low), float(p.high)  # type: ignore[arg-type]
    if p.type == "int":
        lo, hi = lo - 0.5, hi + 0.5
    if p.log:
        x = math.exp(math.log(lo) + u * (math.log(hi) - math.log(lo)))
    else:
        x = lo + u * (hi - lo)
    return _space._quantise(p, x)


def _cma_suggest(spec: StudySpec, trials: list[TrialRecord], number: int) -> dict[str, Any]:
    import cmaes

    num = [p for p in spec.space if p.type in ("float", "int") and p.when_param is None]
    d = len(num)
    opt = cmaes.CMA(mean=np.full(d, 0.5), sigma=0.3, bounds=np.array([[0.0, 1.0]] * d), seed=spec.seed)
    popsize = opt.population_size
    mx = spec.objectives[0].maximize
    pen = _penalised(spec, trials)
    seq = sorted((t for t in trials if all(p.name in t.params for p in num)), key=lambda t: t.number)
    worst = max((abs(v[0]) for v in pen.values()), default=1.0) + 1.0
    told = 0
    for g in range(len(seq) // popsize):
        chunk = seq[g * popsize : (g + 1) * popsize]
        if any(t.state == "running" for t in chunk):
            break
        sols = []
        for t in chunk:
            if t.number in pen:
                v = pen[t.number][0]
                f = -v if mx else v
            elif t.state == "pruned" and t.intermediate:
                last = t.intermediate[max(t.intermediate)]
                f = -last if mx else last
            else:
                f = worst * 10  # a failed trial is the worst of its generation
            sols.append((np.array([_encode(p, float(t.params[p.name])) for p in num]), float(f)))
        opt.tell(sols)
        told += 1
    pos = len(seq) - told * popsize
    x = None
    for _ in range(max(1, pos + 1)):
        x = opt.ask()
    rng = random.Random(f"{spec.seed}:{number}")
    out: dict[str, Any] = {}
    num_names = {p.name: i for i, p in enumerate(num)}
    for p in spec.space:
        if not _space.is_active(p, out):
            continue
        if p.name in num_names:
            out[p.name] = _decode(p, float(x[num_names[p.name]]))  # type: ignore[index]
        else:
            out[p.name] = _space.sample_one(p, rng)
    return out


__all__ = [
    "DIRECTIONS",
    "HARD_MAX_PARALLELISM",
    "HARD_MAX_TIMEOUT_S",
    "HARD_MAX_TRIALS",
    "SAMPLERS",
    "Constraint",
    "Objective",
    "StudySpec",
    "TrialRecord",
    "available_samplers",
    "best_trials",
    "check_feasible",
    "cmaes_available",
    "finite_values",
    "history",
    "importance",
    "optuna_available",
    "parallel_coordinates",
    "parse_spec",
    "pareto_front",
    "should_prune",
    "suggest",
]
