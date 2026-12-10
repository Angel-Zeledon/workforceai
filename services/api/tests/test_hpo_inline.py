"""The Algorithms-step search on the study engine (``tuning.method == "hpo"``)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException


def _validate(tuning: dict) -> None:
    from pycaret_server.api.model_selection import validate_model_selection

    validate_model_selection("classification", {"models": [{"id": "rf", "mode": "auto", "params": {}, "tuning": tuning}]})


def test_hpo_method_accepts_an_edited_space_sampler_and_pruner() -> None:
    _validate(
        {
            "method": "hpo", "n_trials": 12, "folds": 3, "sampler": "random",
            "pruner": {"name": "median"},
            "space": [{"name": "n_estimators", "type": "int", "low": 20, "high": 200}],
        }
    )
    _validate({"method": "hpo"})  # defaults: the registry's space, TPE


@pytest.mark.parametrize(
    ("tuning", "code"),
    [
        ({"method": "hpo", "sampler": "bogus"}, "hpo_sampler_invalid"),
        ({"method": "hpo", "pruner": "bogus"}, "hpo_pruner_invalid"),
        ({"method": "hpo", "space": [{"name": "a", "type": "float", "low": 3, "high": 1}]}, "hpo_space_invalid"),
        ({"method": "hpo", "n_trials": 0}, "tuning_n_trials_range"),
    ],
)
def test_hpo_method_rejects_bad_settings(tuning, code) -> None:
    with pytest.raises(HTTPException) as exc:
        _validate(tuning)
    assert exc.value.status_code == 422
    assert exc.value.detail["code"] == code


def test_normalise_keeps_the_hpo_keys() -> None:
    from pycaret_server.api.model_selection import normalise_tuning

    out = normalise_tuning({"method": "hpo", "sampler": "cmaes", "space": [{"name": "x"}], "folds": 4, "junk": 1})
    assert out["method"] == "hpo" and out["sampler"] == "cmaes" and out["folds"] == 4 and "junk" not in out
    assert out["n_trials"] >= 1 and out["space"] == [{"name": "x"}]


def test_to_spec_fills_budget_pruner_resources_and_fixed_params() -> None:
    from pycaret_server.hpo import inline

    default = [{"name": "a", "type": "int", "low": 1, "high": 5}, {"name": "b", "type": "float", "low": 0, "high": 1}]
    spec = inline.to_spec(
        {"n_trials": 7, "timeout": 30, "folds": 4, "pruner": "hyperband", "fixed_params": ["b"], "sampler": "random"},
        task="classification", metric="AUC", direction="maximize", default_space=default,
    )
    assert [p.name for p in spec.space] == ["a"] and spec.max_trials == 7 and spec.timeout_s == 30
    assert spec.folds == 4 and spec.pruner["name"] == "hyperband" and spec.pruner["max_resource"] == 4


@pytest.mark.slow
def test_tune_runs_the_study_and_returns_the_fitted_best() -> None:
    import pycaret.datasets
    from pycaret.tasks import ClassificationExperiment

    from pycaret_server.hpo import inline

    df = pycaret.datasets.get_data("juice", verbose=False)
    exp = ClassificationExperiment(target="Purchase", session_id=1, n_jobs=1, fold=3).fit(df)
    model = exp.create_model("dt", verbose=False).pipeline
    tuned, info, metrics = inline.apply(
        exp, model,
        {"method": "hpo", "n_trials": 4, "folds": 3, "sampler": "random", "space": [{"name": "max_depth", "type": "int", "low": 2, "high": 6}]},
        optimize=None, task="classification",
    )
    assert info["method"] == "hpo" and info["trials_run"] == 4 and 2 <= info["best_params"]["max_depth"] <= 6
    assert tuned.steps[-1][1].max_depth == info["best_params"]["max_depth"]
    assert metrics and "Accuracy" in metrics
