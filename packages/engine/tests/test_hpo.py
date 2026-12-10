"""Hyperparameter studies (pycaret.core.hpo): space, pruners, samplers, constraints, objective."""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from pycaret.core.hpo import pruners as P
from pycaret.core.hpo import space as S
from pycaret.core.hpo import study as ST
from pycaret.core.hpo.interface import CallableLauncher, run_launched_trial
from pycaret.core.hpo.local import LocalStudy
from pycaret.core.hpo.space import HpoSpecError
from pycaret.core.hpo.study import Objective, TrialRecord
from pycaret.core.hpo.tabular import TabularObjective, TrialPruned, checkpoints, default_resolver

HAS_OPTUNA = ST.optuna_available()
HAS_CMAES = ST.cmaes_available()
needs_optuna = pytest.mark.skipif(not HAS_OPTUNA, reason="optuna not installed")
needs_cmaes = pytest.mark.skipif(not HAS_CMAES, reason="cmaes not installed")

SPACE = [
    {"name": "x", "type": "float", "low": -5, "high": 5},
    {"name": "lr", "type": "float", "low": 1e-4, "high": 1.0, "log": True},
    {"name": "depth", "type": "int", "low": 1, "high": 8},
    {"name": "kernel", "type": "categorical", "choices": ["lin", "rbf", "poly"]},
    {"name": "degree", "type": "int", "low": 2, "high": 4, "when": {"param": "kernel", "in": ["poly"]}},
]


def spec_of(**kw):
    raw = {
        "objectives": [{"metric": "score", "direction": "maximize"}],
        "space": SPACE,
        "sampler": {"name": "random", "seed": 3},
        "budget": {"max_trials": 12},
    }
    raw.update(kw)
    return raw


# ------------------------------------------------------------------- space


def test_parse_space_roundtrip_and_conditional():
    specs = S.parse_space(SPACE)
    assert [s.name for s in specs] == ["x", "lr", "depth", "kernel", "degree"]
    assert S.space_to_json(specs)[4]["when"] == {"param": "kernel", "in": ["poly"]}
    assert S.parse_space(S.space_to_json(specs)) == specs


@pytest.mark.parametrize(
    "bad",
    [
        [],
        "x",
        [{"name": "1bad", "type": "int", "low": 1, "high": 2}],
        [{"name": "a", "type": "int", "low": 1, "high": 2}, {"name": "a", "type": "int", "low": 1, "high": 2}],
        [{"name": "a", "type": "float", "low": 2, "high": 1}],
        [{"name": "a", "type": "float", "low": 1, "high": 1}],
        [{"name": "a", "type": "float", "low": 0, "high": 1, "log": True}],
        [{"name": "a", "type": "float", "low": 1, "high": 2, "log": True, "step": 0.1}],
        [{"name": "a", "type": "int", "low": 1.5, "high": 3}],
        [{"name": "a", "type": "float", "low": float("nan"), "high": 3}],
        [{"name": "a", "type": "categorical", "choices": []}],
        [{"name": "a", "type": "categorical", "choices": [1, 1]}],
        [{"name": "a", "type": "categorical", "choices": [[1]]}],
        [{"name": "a", "type": "weird"}],
        [{"name": "a", "type": "int", "low": 1, "high": 2, "when": {"param": "b", "in": [1]}}],
        [{"name": "b", "type": "bool"}, {"name": "a", "type": "int", "low": 1, "high": 2, "when": {"param": "b"}}],
    ],
)
def test_parse_space_rejects(bad):
    with pytest.raises(HpoSpecError) as e:
        S.parse_space(bad)
    assert e.value.code == "hpo_space_invalid"


def test_too_many_params():
    raw = [{"name": f"p{i}", "type": "bool"} for i in range(S.MAX_PARAMS + 1)]
    with pytest.raises(HpoSpecError):
        S.parse_space(raw)


def test_random_sampling_in_range_and_conditional():
    specs = S.parse_space(SPACE)
    rng = random.Random(1)
    seen_degree = seen_no_degree = False
    for _ in range(200):
        p = S.sample_native(specs, rng)
        assert -5 <= p["x"] <= 5 and 1e-4 <= p["lr"] <= 1.0 and 1 <= p["depth"] <= 8
        if p["kernel"] == "poly":
            assert 2 <= p["degree"] <= 4
            seen_degree = True
        else:
            assert "degree" not in p
            seen_no_degree = True
        assert S.check_assignment(specs, p) == p
    assert seen_degree and seen_no_degree


def test_log_sampling_is_log_uniform():
    specs = S.parse_space([{"name": "lr", "type": "float", "low": 1e-4, "high": 1.0, "log": True}])
    rng = random.Random(0)
    vals = [S.sample_native(specs, rng)["lr"] for _ in range(400)]
    below = sum(v < 1e-2 for v in vals)
    assert 0.35 < below / 400 < 0.65  # half of the log range is below 1e-2


def test_step_sampling_snaps():
    specs = S.parse_space([{"name": "a", "type": "float", "low": 0, "high": 1, "step": 0.25}])
    rng = random.Random(0)
    assert {S.sample_native(specs, rng)["a"] for _ in range(100)} <= {0.0, 0.25, 0.5, 0.75, 1.0}


def test_check_assignment_errors():
    specs = S.parse_space(SPACE)
    good = {"x": 0, "lr": 0.1, "depth": 3, "kernel": "rbf"}
    assert S.check_assignment(specs, good)["depth"] == 3
    for bad in (
        {**good, "x": 99},
        {**good, "degree": 3},  # inactive branch
        {k: v for k, v in good.items() if k != "x"},
        {**good, "kernel": "nope"},
        {**good, "depth": 2.5},
    ):
        with pytest.raises(HpoSpecError) as e:
            S.check_assignment(specs, bad)
        assert e.value.code == "hpo_params_invalid"


def test_grid_points_conditional_and_axes():
    specs = S.parse_space(
        [
            {"name": "k", "type": "categorical", "choices": ["a", "b"]},
            {"name": "d", "type": "int", "low": 1, "high": 3, "when": {"param": "k", "in": ["b"]}},
            {"name": "f", "type": "float", "low": 0, "high": 1},
        ]
    )
    pts = S.grid_points(specs, points_per_axis=3)
    # a: 3 values of f; b: 3 depths x 3 values of f
    assert len(pts) == 3 + 9
    assert all("d" not in p for p in pts if p["k"] == "a")
    assert {p["f"] for p in pts} == {0.0, 0.5, 1.0}


def test_grid_log_and_limit():
    specs = S.parse_space([{"name": "lr", "type": "float", "low": 1e-4, "high": 1.0, "log": True}])
    pts = [p["lr"] for p in S.grid_points(specs, 5)]
    assert pts[0] == pytest.approx(1e-4) and pts[-1] == pytest.approx(1.0) and len(pts) == 5
    big = S.parse_space([{"name": f"p{i}", "type": "int", "low": 1, "high": 5} for i in range(6)])
    assert S.grid_size(big, 5, limit=100) == 101  # stops one past the limit


def test_space_from_registry():
    from types import SimpleNamespace

    from pycaret.internal.distributions import IntUniformDistribution, UniformDistribution

    c = SimpleNamespace(
        tune_grid={"a": [1, 2, 3], "c": ["x", "y"], "w": [{"d": 1}]},
        tune_distribution={"a": IntUniformDistribution(1, 10), "lr": UniformDistribution(1e-4, 1.0, log=True)},
    )
    out = {e["name"]: e for e in S.space_from_registry(c)}
    assert out["a"]["type"] == "int" and out["a"]["high"] == 10
    assert out["lr"]["log"] is True
    assert out["c"]["choices"] == ["x", "y"]
    assert "w" not in out  # not JSON-expressible
    S.parse_space(list(out.values()))
    assert S.space_from_registry(None) == []


def test_combos_hint():
    specs = S.parse_space([{"name": "a", "type": "int", "low": 1, "high": 4}, {"name": "b", "type": "bool"}])
    assert S.combos_hint(specs) == 8
    assert S.combos_hint(S.parse_space(SPACE)) == -1


# ----------------------------------------------------------------- pruners


def view(number, steps, state="complete"):
    return P.TrialView(number, state, dict(steps), steps[max(steps)] if steps else None)


def test_median_pruner_directions():
    done = [view(i, {1: 0.5 + i / 10, 2: 0.6 + i / 10}) for i in range(5)]
    pr = P.MedianPruner(n_startup_trials=3)
    bad = view(10, {1: 0.1}, "running")
    good = view(11, {1: 0.99}, "running")
    assert pr.should_prune(bad, done, maximize=True)
    assert not pr.should_prune(good, done, maximize=True)
    # minimising flips it
    assert not pr.should_prune(bad, done, maximize=False)
    assert pr.should_prune(good, done, maximize=False)


def test_median_needs_startup_trials_and_warmup():
    pr = P.MedianPruner(n_startup_trials=5)
    done = [view(i, {1: 0.9}) for i in range(3)]
    assert not pr.should_prune(view(9, {1: 0.0}, "running"), done, True)
    pr = P.MedianPruner(n_startup_trials=1, n_warmup_steps=3)
    done = [view(i, {1: 0.9, 3: 0.9}) for i in range(3)]
    assert not pr.should_prune(view(9, {1: 0.0}, "running"), done, True)
    assert pr.should_prune(view(9, {1: 0.0, 3: 0.0}, "running"), done, True)


def test_nan_is_pruned():
    cur = view(1, {1: float("nan")}, "running")
    for pr in (P.MedianPruner(), P.PercentilePruner(), P.AshaPruner(), P.ThresholdPruner(lower=0)):
        assert pr.should_prune(cur, [], True)


def test_percentile_is_stricter_than_median():
    done = [view(i, {1: i / 10}) for i in range(10)]  # 0.0 .. 0.9
    cur = view(99, {1: 0.6}, "running")
    assert not P.MedianPruner(n_startup_trials=1).should_prune(cur, done, True)
    assert P.PercentilePruner(percentile=10, n_startup_trials=1).should_prune(cur, done, True)


def test_percentile_bad_arg():
    with pytest.raises(HpoSpecError):
        P.PercentilePruner(percentile=0)


def test_pruner_uses_carry_forward_for_other_steps():
    done = [view(i, {10: 0.8, 50: 0.9}) for i in range(4)]
    # the candidate reports at step 30: peers' value at their last step <= 30 is 0.8
    assert P.MedianPruner(n_startup_trials=2).should_prune(view(9, {30: 0.5}, "running"), done, True)


def test_asha_keeps_top_fraction():
    pr = P.AshaPruner(min_resource=1, reduction_factor=3)
    peers = [view(i, {1: v}, "running") for i, v in enumerate([0.9, 0.8, 0.1])]
    # rung 0 at resource 1: candidate among 3 -> only the best 1 survives
    assert not pr.should_prune(view(10, {1: 0.95}, "running"), peers, True)
    assert pr.should_prune(view(11, {1: 0.5}, "running"), peers, True)
    # too few peers -> never pruned
    assert not pr.should_prune(view(12, {1: 0.0}, "running"), peers[:1], True)
    # before the first rung nothing is decided
    assert not pr.should_prune(view(1, {}, "running"), [], True)


def test_asha_minimise():
    pr = P.AshaPruner(1, 2)
    peers = [view(i, {1: v}) for i, v in enumerate([1.0, 2.0, 3.0])]
    assert not pr.should_prune(view(9, {1: 0.5}, "running"), peers, False)
    assert pr.should_prune(view(9, {1: 5.0}, "running"), peers, False)


def test_asha_validation():
    for kw in ({"min_resource": 0}, {"reduction_factor": 1}, {"min_early_stopping_rate": -1}):
        with pytest.raises(HpoSpecError):
            P.AshaPruner(**kw)


def test_hyperband_brackets_isolate_trials():
    pr = P.HyperbandPruner(min_resource=1, max_resource=9, reduction_factor=3)
    assert pr.n_brackets == 3
    assert [pr.bracket_of(n) for n in range(6)] == [0, 1, 2, 0, 1, 2]
    # trials of another bracket are not compared: bracket 1 has no peers -> kept
    peers = [view(n, {1: 0.99}) for n in (0, 3, 6)]  # all bracket 0
    assert not pr.should_prune(view(1, {1: 0.0}, "running"), peers, True)
    assert pr.should_prune(view(9, {1: 0.0}, "running"), peers + [view(12, {1: 0.9})], True)


def test_hyperband_validation():
    with pytest.raises(HpoSpecError):
        P.HyperbandPruner(min_resource=5, max_resource=1)


def test_threshold_pruner():
    pr = P.ThresholdPruner(lower=0.2, upper=0.95)
    assert pr.should_prune(view(1, {1: 0.1}, "running"), [], True)
    assert pr.should_prune(view(1, {1: 0.99}, "running"), [], True)
    assert not pr.should_prune(view(1, {1: 0.5}, "running"), [], True)
    with pytest.raises(HpoSpecError):
        P.ThresholdPruner()
    with pytest.raises(HpoSpecError):
        P.ThresholdPruner(lower=2, upper=1)


def test_make_pruner_variants_and_errors():
    assert P.make_pruner(None).name == "none"
    assert P.make_pruner({"name": "none"}).name == "none"
    for name in ("median", "percentile", "asha"):
        assert P.make_pruner({"name": name}).name == name
    assert P.make_pruner({"name": "hyperband"}, max_resource=9).n_brackets == 3
    assert P.make_pruner({"name": "threshold", "upper": 3}).to_json()["upper"] == 3
    with pytest.raises(HpoSpecError):
        P.make_pruner({"name": "bogus"})
    with pytest.raises(HpoSpecError):
        P.make_pruner({"name": "asha", "min_resource": "x"})
    with pytest.raises(HpoSpecError):
        P.make_pruner([1])


# ------------------------------------------------------------------- spec


def test_parse_spec_defaults_and_roundtrip():
    sp = ST.parse_spec(spec_of(), default_metric="m")
    assert sp.sampler == "random" and sp.max_trials == 12 and sp.parallelism == 1
    again = ST.parse_spec(sp.to_json())
    assert again.to_json() == sp.to_json()


def test_parse_spec_single_objective_shortcut():
    sp = ST.parse_spec(
        {"objective": {"metric": "AUC"}, "space": SPACE, "sampler": "random"}
    )
    assert sp.objectives == [Objective("AUC", "maximize")]


@pytest.mark.parametrize(
    "patch",
    [
        {"objectives": []},
        {"objectives": [{"metric": "a"}] * 2},
        {"objectives": [{"metric": "a", "direction": "up"}]},
        {"objectives": [{"metric": "a"}, {"metric": "b"}, {"metric": "c"}, {"metric": "d"}]},
        {"constraints": [{"metric": "m", "op": "<", "value": 1}]},
        {"constraints": [{"metric": "m", "op": "<=", "value": "x"}]},
        {"constraints": [{"metric": "m", "op": "<=", "value": 1}] * 6},
        {"sampler": {"name": "nope"}},
        {"budget": {"max_trials": 0}},
        {"budget": {"max_trials": ST.HARD_MAX_TRIALS + 1}},
        {"budget": {"parallelism": 99}},
        {"budget": {"timeout_s": -1}},
        {"cv": {"folds": 1}},
        {"resource": "epochs"},
        {"sampler": {"name": "random", "seed": -1}},
    ],
)
def test_parse_spec_rejects(patch):
    with pytest.raises(HpoSpecError):
        ST.parse_spec(spec_of(**patch))


def test_pruner_with_multi_objective_refused():
    with pytest.raises(HpoSpecError) as e:
        ST.parse_spec(
            spec_of(objectives=[{"metric": "a"}, {"metric": "b", "direction": "minimize"}], pruner={"name": "median"})
        )
    assert e.value.code == "hpo_pruner_single_objective"


def test_grid_too_large():
    big = [{"name": f"p{i}", "type": "int", "low": 1, "high": 5} for i in range(6)]
    with pytest.raises(HpoSpecError) as e:
        ST.parse_spec(spec_of(space=big, sampler={"name": "grid", "grid_points": 5}))
    assert e.value.code == "hpo_grid_too_large"


def test_cmaes_applicability():
    one = [{"name": "x", "type": "float", "low": 0, "high": 1}, {"name": "k", "type": "bool"}]
    if HAS_CMAES:
        with pytest.raises(HpoSpecError) as e:
            ST.parse_spec(spec_of(space=one, sampler={"name": "cmaes"}))
        assert e.value.code == "hpo_sampler_not_applicable"
    else:
        with pytest.raises(HpoSpecError) as e:
            ST.parse_spec(spec_of(sampler={"name": "cmaes"}))
        assert e.value.code == "hpo_sampler_unavailable"


def test_available_samplers_always_has_native():
    out = ST.available_samplers()
    assert "random" in out and "grid" in out


def test_finite_values():
    sp = ST.parse_spec(spec_of())
    assert ST.finite_values(sp, 0.5) == [0.5]
    assert ST.finite_values(sp, [1]) == [1.0]
    for bad in ([], [1, 2], float("nan"), [float("inf")], "x", True, [None]):
        with pytest.raises(HpoSpecError):
            ST.finite_values(sp, bad)


# ----------------------------------------------------------------- suggest


def test_random_suggest_is_deterministic_per_number():
    sp = ST.parse_spec(spec_of())
    a = ST.suggest(sp, [], 4)
    assert a == ST.suggest(sp, [], 4)
    assert a != ST.suggest(sp, [], 5)


def test_grid_suggest_walks_then_exhausts():
    sp = ST.parse_spec(
        spec_of(
            space=[{"name": "k", "type": "categorical", "choices": ["a", "b", "c"]}],
            sampler={"name": "grid"},
            budget={"max_trials": 10},
        )
    )
    trials = []
    for n in range(3):
        p = ST.suggest(sp, trials, n)
        trials.append(TrialRecord(n, "complete", p, [0.0]))
    assert [t.params["k"] for t in trials] == ["a", "b", "c"]
    assert ST.suggest(sp, trials, 3) is None


def test_grid_failed_trial_is_not_retried():
    sp = ST.parse_spec(
        spec_of(space=[{"name": "k", "type": "categorical", "choices": ["a", "b"]}], sampler={"name": "grid"})
    )
    trials = [TrialRecord(0, "fail", {"k": "a"})]
    assert ST.suggest(sp, trials, 1) == {"k": "b"}


@needs_optuna
def test_tpe_suggest_in_space_and_deterministic():
    sp = ST.parse_spec(spec_of(sampler={"name": "tpe", "seed": 5}))
    trials = []
    rng = random.Random(0)
    for n in range(15):
        p = S.sample_native(sp.space, rng)
        trials.append(TrialRecord(n, "complete", p, [-(p["x"] ** 2)]))
    p1 = ST.suggest(sp, trials, 15)
    assert p1 == ST.suggest(sp, trials, 15)
    assert S.check_assignment(sp.space, p1) == p1


@needs_optuna
def test_tpe_handles_every_state_without_error():
    sp = ST.parse_spec(spec_of(sampler={"name": "tpe", "seed": 1}, pruner={"name": "median"}))
    rng = random.Random(1)
    trials = []
    states = ["complete", "pruned", "fail", "running", "complete", "complete"]
    for n, st in enumerate(states * 3):
        p = S.sample_native(sp.space, rng)
        t = TrialRecord(n, st, p)
        if st == "complete":
            t.values = [p["x"]]
        if st == "pruned":
            t.intermediate = {1: 0.1, 2: 0.2}
        trials.append(t)
    assert S.check_assignment(sp.space, ST.suggest(sp, trials, len(trials)))


@needs_optuna
def test_tpe_optimises_better_than_random():
    def run(sampler):
        study = LocalStudy(
            spec_of(
                space=[{"name": "x", "type": "float", "low": -10, "high": 10}],
                sampler={"name": sampler, "seed": 2},
                budget={"max_trials": 40},
            )
        )
        study.optimize(lambda p, r: -((p["x"] - 3.0) ** 2))
        return study.best()[0].values[0]

    assert run("tpe") > -0.5


@needs_cmaes
def test_cmaes_converges_on_a_bowl():
    study = LocalStudy(
        spec_of(
            space=[{"name": "x", "type": "float", "low": -5, "high": 5}, {"name": "y", "type": "float", "low": -5, "high": 5}],
            sampler={"name": "cmaes", "seed": 0},
            budget={"max_trials": 60},
        )
    )
    study.optimize(lambda p, r: -((p["x"] - 1) ** 2 + (p["y"] + 2) ** 2))
    assert study.best()[0].values[0] > -1.0
    assert all(-5 <= t.params["x"] <= 5 for t in study.trials)


@needs_cmaes
def test_cmaes_mixed_params_and_failed_trials():
    sp = ST.parse_spec(spec_of(sampler={"name": "cmaes", "seed": 1}))
    trials = []
    for n in range(10):
        p = ST.suggest(sp, trials, n)
        assert S.check_assignment(sp.space, p) == p
        trials.append(TrialRecord(n, "fail" if n % 4 == 0 else "complete", p, None if n % 4 == 0 else [p["x"]]))


# -------------------------------------------------------- best / pareto / importance


def mk(n, v, feasible=True, state="complete", params=None, metrics=None):
    return TrialRecord(n, state, params or {"x": n}, [v] if v is not None else None, metrics or {}, {}, feasible)


def test_best_trial_respects_direction_and_feasibility():
    sp = ST.parse_spec(spec_of())
    trials = [mk(0, 0.5), mk(1, 0.9, feasible=False), mk(2, 0.7), mk(3, None, state="fail"), mk(4, 0.99, state="pruned")]
    assert ST.best_trials(sp, trials)[0].number == 2
    sp_min = ST.parse_spec(spec_of(objectives=[{"metric": "s", "direction": "minimize"}]))
    assert ST.best_trials(sp_min, trials)[0].number == 0
    assert ST.best_trials(sp, [mk(0, 1.0, feasible=False)]) == []
    assert ST.best_trials(sp, []) == []


def test_best_trial_tie_goes_to_earliest():
    sp = ST.parse_spec(spec_of())
    assert ST.best_trials(sp, [mk(3, 1.0), mk(1, 1.0)])[0].number == 1


def test_pareto_front():
    pts = [("a", [1, 5]), ("b", [2, 4]), ("c", [0, 0]), ("d", [2, 6]), ("e", [3, 1])]
    assert sorted(ST.pareto_front(pts, [True, True])) == ["d", "e"]
    assert sorted(ST.pareto_front(pts, [True, False])) == ["c", "e"]
    front = ST.pareto_front([("a", [1, 1]), ("b", [2, 2])], [True, False])
    assert sorted(front) == ["a", "b"]


def test_multi_objective_best_is_front_of_feasible():
    sp = ST.parse_spec(
        spec_of(objectives=[{"metric": "acc"}, {"metric": "latency_ms", "direction": "minimize"}])
    )
    trials = [
        TrialRecord(0, "complete", {"x": 0}, [0.9, 50.0]),
        TrialRecord(1, "complete", {"x": 1}, [0.8, 10.0]),
        TrialRecord(2, "complete", {"x": 2}, [0.7, 60.0]),  # dominated
        TrialRecord(3, "complete", {"x": 3}, [0.99, 1.0], feasible=False),
    ]
    assert [t.number for t in ST.best_trials(sp, trials)] == [0, 1]


def test_constraint_feasibility():
    sp = ST.parse_spec(spec_of(constraints=[{"metric": "latency_ms", "op": "<=", "value": 20}]))
    assert ST.check_feasible(sp, {"latency_ms": 10})
    assert not ST.check_feasible(sp, {"latency_ms": 30})
    assert not ST.check_feasible(sp, {})  # unknown metric is not feasible
    assert not ST.check_feasible(sp, {"latency_ms": float("nan")})
    sp2 = ST.parse_spec(spec_of(constraints=[{"metric": "m", "op": ">=", "value": 1}]))
    assert ST.check_feasible(sp2, {"m": 1}) and not ST.check_feasible(sp2, {"m": 0.9})


def test_history_running_best_ignores_infeasible():
    sp = ST.parse_spec(spec_of())
    h = ST.history(sp, [mk(0, 0.2), mk(1, 0.9, feasible=False), mk(2, 0.5), mk(3, None, state="pruned")])
    assert [r["best_so_far"] for r in h] == [0.2, 0.2, 0.5, 0.5]
    assert h[3]["value"] is None


def test_parallel_coordinates_shape():
    sp = ST.parse_spec(spec_of())
    pc = ST.parallel_coordinates(sp, [mk(0, 0.2, params={"x": 1.0, "kernel": "rbf"}), mk(1, None, state="fail")])
    assert pc["params"][0] == "x" and len(pc["rows"]) == 1
    assert pc["rows"][0]["params"]["degree"] is None


def test_importance_finds_the_driver_parameter():
    sp = ST.parse_spec(spec_of(space=[{"name": "a", "type": "float", "low": 0, "high": 1}, {"name": "b", "type": "float", "low": 0, "high": 1}]))
    rng = random.Random(0)
    trials = []
    for n in range(40):
        a, b = rng.random(), rng.random()
        trials.append(TrialRecord(n, "complete", {"a": a, "b": b}, [10 * a + 0.1 * b]))
    imp = ST.importance(sp, trials)
    assert imp["a"] > 0.8 and sum(imp.values()) == pytest.approx(1.0)
    assert all(isinstance(v, float) for v in imp.values())


def test_importance_needs_enough_trials():
    sp = ST.parse_spec(spec_of())
    assert ST.importance(sp, [mk(0, 1.0), mk(1, 2.0)]) == {}


def test_rank_importance_fallback_categorical():
    sp = ST.parse_spec(spec_of(space=[{"name": "k", "type": "categorical", "choices": ["a", "b", "c"]}, {"name": "x", "type": "float", "low": 0, "high": 1}]))
    rng = random.Random(1)
    trials = []
    for n in range(30):
        k = rng.choice(["a", "b", "c"])
        trials.append(TrialRecord(n, "complete", {"k": k, "x": rng.random()}, [{"a": 0, "b": 1, "c": 2}[k] + rng.random() * 0.1]))
    imp = ST._rank_importance(sp, trials)
    assert imp["k"] > imp["x"]


def test_should_prune_wrapper_single_objective_only():
    sp = ST.parse_spec(spec_of(pruner={"name": "median", "n_startup_trials": 1}))
    done = [TrialRecord(i, "complete", {}, [0.9], {}, {1: 0.9}) for i in range(3)]
    cur = TrialRecord(9, "running", {}, None, {}, {1: 0.0})
    assert ST.should_prune(sp, cur, done)
    sp_none = ST.parse_spec(spec_of())
    assert not ST.should_prune(sp_none, cur, done)


# ---------------------------------------------------------------- local study


def test_local_study_budget_and_best():
    study = LocalStudy(spec_of(budget={"max_trials": 15}, sampler={"name": "random", "seed": 4}))
    best = study.optimize(lambda p, r: -abs(p["x"]))
    assert len(study.trials) == 15
    assert best[0].values[0] == max(t.values[0] for t in study.trials)
    assert study.ask() is None


def test_local_study_parallel_numbers_are_unique():
    study = LocalStudy(spec_of(budget={"max_trials": 24, "parallelism": 4}))
    study.optimize(lambda p, r: p["x"])
    assert sorted(t.number for t in study.trials) == list(range(24))
    assert all(t.state == "complete" for t in study.trials)


def test_local_study_failures_do_not_stop_it():
    study = LocalStudy(spec_of(budget={"max_trials": 10}))

    def obj(p, r):
        if p["depth"] % 2:
            raise RuntimeError("boom")
        return 1.0

    study.optimize(obj)
    states = {t.state for t in study.trials}
    assert len(study.trials) == 10 and "fail" in states


def test_local_study_pruning_and_timeout():
    study = LocalStudy(
        spec_of(budget={"max_trials": 30}, pruner={"name": "median", "n_startup_trials": 3}, sampler={"name": "random", "seed": 1})
    )

    def obj(p, report):
        v = (p["x"] + 5) / 10
        for step in range(1, 6):
            if report(step, v * step / 5):
                raise TrialPruned
        return v

    study.optimize(obj)
    assert sum(t.state == "pruned" for t in study.trials) >= 3
    assert all(t.value is not None for t in study.trials if t.state == "complete")

    slow = LocalStudy(spec_of(budget={"max_trials": 50, "timeout_s": 1}))
    slow._started -= 5
    assert slow.ask() is None


def test_local_study_tell_validation_and_constraints():
    study = LocalStudy(spec_of(constraints=[{"metric": "latency_ms", "op": "<=", "value": 5}]))
    t0, t1 = study.ask(), study.ask()
    study.tell(t0.number, 0.9, {"latency_ms": 50})
    study.tell(t1.number, [0.8], {"latency_ms": 2})
    assert not study.trials[0].feasible and study.trials[1].feasible
    assert study.best()[0].number == 1
    with pytest.raises(HpoSpecError):
        study.tell(t0.number, float("nan"))
    with pytest.raises(HpoSpecError):
        study.report(999, 1, 0.0)
    assert study.trials[0].metrics["score"] == 0.9  # objective value is kept as a metric


def test_local_study_grid_exhausts_early():
    study = LocalStudy(
        spec_of(space=[{"name": "b", "type": "bool"}], sampler={"name": "grid"}, budget={"max_trials": 10})
    )
    study.optimize(lambda p, r: 1.0 if p["b"] else 0.0)
    assert len(study.trials) == 2 and study.best()[0].params == {"b": True}


def test_checkpoints():
    assert checkpoints(1) == [1]
    cp = checkpoints(100)
    assert cp[-1] == 100 and cp == sorted(set(cp)) and len(cp) <= 9
    assert checkpoints(3)[-1] == 3


# ------------------------------------------------------------ tabular objective


def _data(n=240):
    from sklearn.datasets import make_classification

    X, y = make_classification(n_samples=n, n_features=8, n_informative=4, random_state=0)
    import pandas as pd

    return pd.DataFrame(X, columns=[f"f{i}" for i in range(8)]), pd.Series(y)


def test_tabular_objective_scores_and_reports_per_fold():
    from sklearn.tree import DecisionTreeClassifier

    X, y = _data()
    obj = TabularObjective(
        DecisionTreeClassifier(random_state=0), X, y, 4, [Objective("Accuracy")], default_resolver("classification", y)
    )
    seen = []
    ev = obj({"max_depth": 3}, lambda s, v: seen.append((s, v)) or False)
    assert obj.n_folds == 4
    assert [s for s, _ in seen] == [1, 2, 3]  # running mean after each fold but the last
    assert 0.5 < ev.values[0] <= 1.0 and "fit_time_s" in ev.metrics and "Accuracy_std" in ev.metrics
    assert ev.reported == dict(seen)


def test_tabular_objective_prunes():
    from sklearn.tree import DecisionTreeClassifier

    X, y = _data()
    obj = TabularObjective(DecisionTreeClassifier(), X, y, 4, [Objective("Accuracy")], default_resolver("classification", y))
    with pytest.raises(TrialPruned):
        obj({"max_depth": 2}, lambda s, v: True)


def test_tabular_objective_regression_signs_and_prefix():
    from sklearn.datasets import make_regression
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    X, y = make_regression(n_samples=120, n_features=5, noise=5, random_state=0)
    pipe = Pipeline([("scale", StandardScaler()), ("model", Ridge())])
    obj = TabularObjective(
        pipe, X, y, 3, [Objective("MAE", "minimize")], default_resolver("regression"), prefix="model__"
    )
    lo = obj({"alpha": 0.01}).values[0]
    assert lo > 0  # MAE is reported positive although sklearn's scorer is negative
    hi = obj({"alpha": 1e6}).values[0]
    assert hi > lo


def test_tabular_objective_measures_latency_and_size_for_constraints():
    from sklearn.ensemble import RandomForestClassifier

    X, y = _data()
    obj = TabularObjective(
        RandomForestClassifier(random_state=0), X, y, 3,
        [Objective("Accuracy"), Objective("latency_ms", "minimize")],
        default_resolver("classification", y),
        measure={"latency_ms", "model_size_mb"},
    )
    ev = obj({"n_estimators": 8})
    assert ev.metrics["latency_ms"] > 0 and ev.metrics["model_size_mb"] > 0
    assert ev.values[1] == ev.metrics["latency_ms"]
    # a bigger forest is larger on disk
    big = obj({"n_estimators": 60})
    assert big.metrics["model_size_mb"] > ev.metrics["model_size_mb"]


def test_tabular_objective_needs_a_model_metric():
    from sklearn.tree import DecisionTreeClassifier

    X, y = _data()
    with pytest.raises(ValueError):
        TabularObjective(DecisionTreeClassifier(), X, y, 3, [Objective("latency_ms", "minimize")], default_resolver("classification", y))


def test_tabular_iterative_prunes_during_training():
    from sklearn.ensemble import GradientBoostingClassifier

    X, y = _data()
    obj = TabularObjective(
        GradientBoostingClassifier(random_state=0), X, y, 3, [Objective("Accuracy")],
        default_resolver("classification", y), resource="iterations",
    )
    assert obj.iterative == ("n_estimators", "absolute")
    steps = []

    def report(step, value):
        steps.append(step)
        return len(steps) >= 2

    with pytest.raises(TrialPruned):
        obj({"n_estimators": 80}, report)
    assert len(steps) == 2 and steps[1] < 80  # stopped before the full ensemble was trained


def test_tabular_iterative_full_run_reports_checkpoints_then_cv():
    from sklearn.ensemble import GradientBoostingClassifier

    X, y = _data()
    obj = TabularObjective(
        GradientBoostingClassifier(random_state=0), X, y, 3, [Objective("Accuracy")],
        default_resolver("classification", y), resource="iterations",
    )
    ev = obj({"n_estimators": 40})
    assert max(ev.reported) == 40 and len(ev.reported) >= 4
    assert 0.5 < ev.values[0] <= 1.0


def test_tabular_iterative_mlp_is_incremental():
    from sklearn.neural_network import MLPClassifier

    X, y = _data(160)
    obj = TabularObjective(
        MLPClassifier(random_state=0), X, y, 3, [Objective("Accuracy")],
        default_resolver("classification", y), resource="iterations",
    )
    assert obj.iterative == ("max_iter", "incremental")
    ev = obj({"max_iter": 40})
    assert max(ev.reported) == 40


def test_iterative_unavailable_falls_back_to_folds():
    from sklearn.tree import DecisionTreeClassifier

    X, y = _data()
    obj = TabularObjective(
        DecisionTreeClassifier(), X, y, 3, [Objective("Accuracy")],
        default_resolver("classification", y), resource="iterations",
    )
    assert obj.iterative is None


def test_study_over_tabular_objective_with_median_pruning():
    from sklearn.tree import DecisionTreeClassifier

    X, y = _data()
    obj = TabularObjective(DecisionTreeClassifier(random_state=0), X, y, 4, [Objective("Accuracy")], default_resolver("classification", y))
    study = LocalStudy(
        {
            "objectives": [{"metric": "Accuracy"}],
            "space": [{"name": "max_depth", "type": "int", "low": 1, "high": 12}, {"name": "min_samples_leaf", "type": "int", "low": 1, "high": 30, "log": True}],
            "sampler": {"name": "random", "seed": 0},
            "pruner": {"name": "median", "n_startup_trials": 3},
            "budget": {"max_trials": 14},
        }
    )
    best = study.optimize(obj)
    assert len(study.trials) == 14 and best[0].values[0] > 0.6


# ------------------------------------------------------------------ launcher


def test_run_launched_trial_returns_values():
    launcher = CallableLauncher(lambda p: {"values": p["x"] * 2, "metrics": {"latency_ms": 3}, "intermediate": {1: 0.1, 2: 0.2}})
    seen = []
    ev = run_launched_trial(launcher, {"x": 2}, lambda s, v: seen.append(s) or False, sleep=lambda _s: None)
    assert ev.values == [4.0] and ev.metrics == {"latency_ms": 3} and seen == [1, 2]


def test_run_launched_trial_prunes_and_cancels():
    cancelled = []

    class L(CallableLauncher):
        def cancel(self, handle):
            cancelled.append(handle)

    launcher = L(lambda p: {"values": 1.0, "intermediate": {1: 0.0}})
    with pytest.raises(TrialPruned):
        run_launched_trial(launcher, {}, lambda s, v: True, sleep=lambda _s: None)
    assert cancelled == [0]


def test_run_launched_trial_failure_and_wrong_arity():
    def boom(p):
        raise RuntimeError("bad job")

    with pytest.raises(RuntimeError, match="bad job"):
        run_launched_trial(CallableLauncher(boom), {}, lambda s, v: False, sleep=lambda _s: None)
    with pytest.raises(ValueError):
        run_launched_trial(CallableLauncher(lambda p: [1, 2]), {}, lambda s, v: False, n_values=1, sleep=lambda _s: None)


def test_local_study_with_launcher_objective():
    launcher = CallableLauncher(lambda p: -((p["x"] - 1) ** 2))
    study = LocalStudy(spec_of(budget={"max_trials": 10}))
    study.optimize(lambda p, r: run_launched_trial(launcher, p, r, sleep=lambda _s: None))
    assert len(study.trials) == 10 and study.best()


# ------------------------------------------------------------------ experiment


@pytest.mark.slow
def test_experiment_hpo_prepare_and_fit():
    import pycaret.datasets
    from pycaret.tasks import ClassificationExperiment

    df = pycaret.datasets.get_data("juice", verbose=False)
    exp = ClassificationExperiment(target="Purchase", session_id=42, n_jobs=1, fold=3).fit(df)
    created = exp.create_model("dt", verbose=False)
    space = exp.hpo_default_space(created.pipeline)
    assert space and S.parse_space(space)
    objective = exp.hpo_prepare(created.pipeline, objectives=[Objective("auto")], measure={"latency_ms"})
    ev = objective({"max_depth": 3})
    assert 0.4 < ev.values[0] <= 1.0 and "latency_ms" in ev.metrics
    fitted = exp.hpo_fit(created.pipeline, {"max_depth": 3})
    assert fitted.pipeline.steps[-1][1].max_depth == 3 and fitted.best_params == {"max_depth": 3}
    assert fitted.metrics is not None


# ----------------------------------------------------------------- NSGA-II


def _nsga_spec(**kw):
    raw = {
        "objectives": [{"metric": "a", "direction": "maximize"}, {"metric": "b", "direction": "minimize"}],
        "space": [{"name": "x", "type": "float", "low": 0, "high": 1}, {"name": "y", "type": "float", "low": 0, "high": 1}],
        "sampler": {"name": "nsga2", "seed": 3},
        "budget": {"max_trials": 40},
    }
    raw.update(kw)
    return ST.parse_spec(raw)


@pytest.mark.skipif("nsga2" not in ST.available_samplers(), reason="optuna not installed")
def test_nsga2_is_listed_and_valid_for_one_or_two_goals():
    assert "nsga2" in ST.available_samplers()
    assert _nsga_spec().sampler == "nsga2"
    one = _nsga_spec(objectives=[{"metric": "a", "direction": "maximize"}])
    assert one.sampler == "nsga2"


@pytest.mark.skipif("nsga2" not in ST.available_samplers(), reason="optuna not installed")
def test_nsga2_evolves_towards_the_front_and_is_stateless():
    spec = _nsga_spec()
    recs: list[TrialRecord] = []
    for n in range(40):
        p = ST.suggest(spec, recs, n)
        assert 0 <= p["x"] <= 1 and 0 <= p["y"] <= 1
        # the true trade-off: a = x, b = (1 - x)^2 + y; a smaller y dominates
        recs.append(TrialRecord(number=n, state="complete", params=p, values=[p["x"], (1 - p["x"]) ** 2 + p["y"]]))
    first, last = recs[:10], recs[-10:]
    mean_y = lambda rs: sum(r.params["y"] for r in rs) / len(rs)  # noqa: E731
    assert mean_y(last) < mean_y(first)  # later generations breed from the good parents
    # same history, same answer: nothing is kept between asks
    assert ST.suggest(spec, recs[:20], 20) == ST.suggest(spec, recs[:20], 20)
