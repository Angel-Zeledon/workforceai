"""Engine-free unit tests for Blend / Stack request validation (Task 31).

Uses transient ORM rows (never added to a session) and an injected
soft-voting set, so nothing is fitted and no DB is touched.
"""

from __future__ import annotations

import pytest

from pycaret_server.db import Run, Trial
from pycaret_server.runs.ensembles import (
    MAX_MEMBERS,
    EnsembleRequestError,
    ensemble_cv_kwargs,
    ensemble_options,
    resolve_ensemble,
    trial_ineligibility,
    unreproducible_plan_params,
)

PROBA = frozenset({"lr", "rf", "nb"})


def _run(
    task: str = "classification", status: str = "succeeded", plan_params: dict | None = None
) -> Run:
    snapshot = {"task": task, "plan_params": plan_params or {}}
    return Run(id="r1", experiment_id="e1", status=status, snapshot=snapshot)


def _trial(tid: str, model_id: str | None = None, **over) -> Trial:
    fields = {
        "id": tid,
        "run_id": "r1",
        "workspace_id": "w1",
        "model_id": model_id or tid,
        "name": model_id or tid,
        "kind": "compare",
        "status": "succeeded",
        "stored_path": f"file:///a/{tid}.pkl",
    }
    fields.update(over)
    return Trial(**fields)


def _resolve(run: Run, trials: list[Trial], **kw):
    args = {
        "kind": "blend",
        "trial_ids": [t.id for t in trials],
        "method": None,
        "meta_learner": None,
        "proba_ids": PROBA,
    }
    args.update(kw)
    return resolve_ensemble(run=run, trials_by_id={t.id: t for t in trials}, **args)


def test_blend_defaults_to_soft_when_all_members_have_proba() -> None:
    r = _resolve(_run(), [_trial("lr"), _trial("rf"), _trial("nb")])
    assert r.method == "soft"
    assert r.trial_kind == "blended"
    assert r.name == "Blend (3 models, soft voting)"
    assert r.member_ids == ["lr", "rf", "nb"]


def test_blend_defaults_to_hard_and_rejects_soft_without_proba() -> None:
    members = [_trial("lr"), _trial("ridge")]
    assert _resolve(_run(), members).method == "hard"
    with pytest.raises(EnsembleRequestError, match="Soft voting needs class probabilities.*ridge"):
        _resolve(_run(), members, method="soft")


def test_regression_blend_is_averaging_only() -> None:
    run = _run("regression")
    r = _resolve(run, [_trial("lr"), _trial("rf")])
    assert r.method == "average"
    assert r.name == "Blend (2 models, averaging)"
    with pytest.raises(EnsembleRequestError, match="not valid for regression"):
        _resolve(run, [_trial("lr"), _trial("rf")], method="soft")


def test_stack_meta_learner_default_and_allow_list() -> None:
    r = _resolve(_run(), [_trial("lr"), _trial("rf")], kind="stack")
    assert (r.meta_learner, r.method, r.trial_kind) == ("lr", None, "stacked")
    assert r.name == "Stack (2 models, meta: Logistic Regression)"
    r2 = _resolve(
        _run("regression"), [_trial("lr"), _trial("rf")], kind="stack", meta_learner="ridge"
    )
    assert r2.name == "Stack (2 models, meta: Ridge Regression)"
    with pytest.raises(EnsembleRequestError, match="Meta-learner 'xgboost' is not offered"):
        _resolve(_run(), [_trial("lr"), _trial("rf")], kind="stack", meta_learner="xgboost")


@pytest.mark.parametrize(
    ("n", "message"),
    [(1, "at least 2"), (MAX_MEMBERS + 1, f"at most {MAX_MEMBERS}")],
)
def test_member_count_bounds(n: int, message: str) -> None:
    members = [_trial(f"m{i}", "lr") for i in range(n)]
    with pytest.raises(EnsembleRequestError, match=message):
        _resolve(_run(), members)


def test_duplicate_ids_count_once() -> None:
    a = _trial("lr")
    with pytest.raises(EnsembleRequestError, match="at least 2"):
        _resolve(_run(), [a], trial_ids=["lr", "lr"])


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"status": "failed"}, "trained successfully"),
        ({"stored_path": None}, "no saved pipeline"),
        ({"run_id": "other"}, "different run"),
        ({"kind": "blended"}, "can't be nested"),
    ],
)
def test_ineligible_members_are_rejected(over: dict, message: str) -> None:
    bad = _trial("bad", "rf", **over)
    with pytest.raises(EnsembleRequestError, match=message):
        _resolve(_run(), [_trial("lr"), bad])


def test_baseline_member_is_rejected_when_flag_exists() -> None:
    bad = _trial("dummy")
    bad.is_baseline = True  # type: ignore[attr-defined]  # Task 20 column may not exist yet
    assert "Baseline" in (trial_ineligibility(bad, "r1") or "")


def test_unknown_trial_and_unsupported_tasks_and_unfinished_runs() -> None:
    with pytest.raises(EnsembleRequestError, match="not found in this run"):
        _resolve(_run(), [_trial("lr")], trial_ids=["lr", "ghost"])
    for task in ("clustering", "anomaly", "time_series"):
        with pytest.raises(EnsembleRequestError, match="only available for classification"):
            _resolve(_run(task), [_trial("a"), _trial("b")])
    with pytest.raises(EnsembleRequestError, match="The run is running"):
        _resolve(_run(status="running"), [_trial("lr"), _trial("rf")])


def test_options_payload() -> None:
    trials = [_trial("lr"), _trial("ridge"), _trial("x", "rf", status="failed")]
    opts = ensemble_options(_run(), trials, PROBA)
    assert opts["supported"] is True
    assert [m["id"] for m in opts["blend_methods"]] == ["soft", "hard"]
    assert [m["id"] for m in opts["meta_learners"]] == ["lr", "rf", "dt"]
    rows = {t["id"]: t for t in opts["trials"]}
    assert rows["lr"] == {
        "id": "lr",
        "eligible": True,
        "reason": None,
        "reason_code": None,
        "reason_params": {},
        "supports_proba": True,
    }
    assert rows["ridge"]["supports_proba"] is False
    assert rows["x"]["eligible"] is False and "successfully" in rows["x"]["reason"]
    assert rows["x"]["reason_code"] == "ensemble_trial_not_succeeded"

    unsupported = ensemble_options(_run("clustering"), [_trial("km")], frozenset())
    assert unsupported["supported"] is False
    assert unsupported["meta_learners"] == []
    assert unsupported["trials"][0]["eligible"] is False
    assert unsupported["trials"][0]["supports_proba"] is None
    assert unsupported["reason_code"] == "ensemble_task_unsupported"
    assert unsupported["reason_params"] == {"task": "clustering"}
    assert unsupported["trials"][0]["reason_code"] == "ensemble_task_unsupported"


def test_reasons_carry_codes_and_params() -> None:
    with pytest.raises(EnsembleRequestError) as e:
        _resolve(_run(status="running"), [_trial("lr"), _trial("rf")])
    assert (e.value.code, e.value.params) == ("ensemble_run_not_succeeded", {"status": "running"})
    with pytest.raises(EnsembleRequestError) as e:
        _resolve(_run(plan_params={"cross_validation": False}), [_trial("lr"), _trial("rf")])
    assert e.value.code == "ensemble_holdout_only"
    with pytest.raises(EnsembleRequestError) as e:
        _resolve(_run(), [_trial("lr"), _trial("rf", kind="blended")])
    assert e.value.code == "ensemble_member_ineligible"
    assert e.value.params == {"model": "rf", "member_code": "ensemble_trial_nested"}


@pytest.mark.parametrize(
    ("plan_params", "message"),
    [
        ({"cross_validation": False}, "cross-validation turned off"),
        ({"probability_threshold": 0.3}, "custom probability threshold"),
    ],
)
def test_runs_scored_in_ways_ensembles_cant_reproduce_are_rejected(
    plan_params: dict, message: str
) -> None:
    run = _run(plan_params=plan_params)
    with pytest.raises(EnsembleRequestError, match=message):
        _resolve(run, [_trial("lr"), _trial("rf")])
    opts = ensemble_options(run, [_trial("lr")], PROBA)
    assert opts["supported"] is False and "can't reproduce" in opts["reason"]


def test_fold_round_and_fit_kwargs_are_forwarded() -> None:
    pp = {
        "fold": 3,
        "round": 2,
        "fit_kwargs": {"sample_weight": None},
        "verbose": False,
        "include_models": ["lr"],
    }
    assert ensemble_cv_kwargs(pp) == {"fold": 3, "round": 2, "fit_kwargs": {"sample_weight": None}}
    assert ensemble_cv_kwargs({"round": True, "fit_kwargs": "x"}) == {}
    # Per-call group labels are re-applied (the engine's blend / stack accept
    # groups=), so a grouped run can still be combined.
    assert ensemble_cv_kwargs({"groups": "store_id"}) == {"groups": "store_id"}
    assert unreproducible_plan_params({"groups": "store_id"}) is None
    assert ensemble_cv_kwargs(None) == {}
