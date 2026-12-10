"""Model breadth (wave 14): safe metric expressions, bias mitigation maths, vision catalogue, neural status."""

from __future__ import annotations

import numpy as np
import pytest

from pycaret_server.fairness import mitigation as mit
from pycaret_server.modelmetrics import expr
from pycaret_server.visionft import catalog, service as vision


def _ev(text, y, p, s=None):
    return expr.evaluate(expr.parse(text), np.array(y, float), np.array(p, float), None if s is None else np.array(s, float))


def test_expression_counts_and_reducers():
    y, p = [1, 1, 0, 0, 1], [1, 0, 1, 0, 1]
    assert _ev("fp() * 5 + fn()", y, p) == 6.0
    assert _ev("mean(abs(y_true - y_pred))", y, p) == pytest.approx(0.4)
    assert _ev("tp() / (tp() + fp())", y, p) == pytest.approx(2 / 3)


def test_expression_undefined_is_none():
    assert _ev("tp() / (tp() + fp())", [0, 0], [0, 0]) is None


@pytest.mark.parametrize(
    "text, code",
    [
        ("", "model_metric_expression_empty"),
        ("__import__('os')", "model_metric_expression_not_allowed"),
        ("y_true.__class__", "model_metric_expression_not_allowed"),
        ("open('x')", "model_metric_expression_unknown_function"),
        ("zzz + 1", "model_metric_expression_unknown_name"),
        ("1 +", "model_metric_expression_syntax"),
        ("1+" * 200 + "1", "model_metric_expression_too_long"),
    ],
)
def test_expression_rejects_unsafe_input(text, code):
    with pytest.raises(expr.MetricExprError) as e:
        expr.parse(text)
    assert e.value.code == code


def test_make_score_func_probabilities():
    f = expr.make_score_func("tp() - fp()", probabilities=True)
    assert f(np.array([1, 0, 1]), np.array([[0.2, 0.8], [0.7, 0.3], [0.6, 0.4]])) == 1.0


def test_reweighing_makes_group_and_label_independent():
    g = np.array(["a"] * 60 + ["b"] * 40)
    y = np.array([1] * 40 + [0] * 20 + [1] * 10 + [0] * 30)
    w = mit.reweighing_weights(g, y)
    rate = {k: (w[(g == k) & (y == 1)].sum() / w[g == k].sum()) for k in "ab"}
    assert rate["a"] == pytest.approx(rate["b"])
    assert w.sum() == pytest.approx(len(y))


def test_threshold_optimizer_narrows_selection_gap():
    rng = np.random.default_rng(0)
    g = np.array(["a"] * 400 + ["b"] * 400)
    y = rng.random(800) < 0.4
    s = np.clip(0.5 * y + rng.normal(0.25, 0.15, 800) + np.where(g == "b", -0.15, 0), 0, 1)
    res = mit.optimize_thresholds(g, y, s, criterion="demographic_parity")
    assert res["feasible"] and set(res["thresholds"]) == {"a", "b"}
    before = mit.disparity(mit.group_table(g, y, s >= 0.5), "selection_rate", 30)
    after = mit.disparity(mit.group_table(g, y, mit.apply_thresholds(g, s, res["thresholds"], 0.5)), "selection_rate", 30)
    assert after < before


def test_threshold_optimizer_needs_two_groups():
    res = mit.optimize_thresholds(np.array(["a"] * 50), np.ones(50, bool), np.full(50, 0.6), criterion="demographic_parity")
    assert res["feasible"] is False


def test_vision_catalog_licences_are_checked():
    assert {m.task for m in catalog.CATALOG} == {"classification", "detection"}
    for m in catalog.CATALOG:
        assert m.license and m.license_url
        if m.source == "hf":
            assert m.license == "apache-2.0" and not m.requires_ack
        if m.source == "torchvision":
            assert m.weights == "scratch" and m.commercial_use == "yes"  # no pretrained torchvision weights


def test_vision_config_bounds():
    ok = vision.clean_config("classification", {"epochs": 3})
    assert ok["epochs"] == 3 and ok["batch_size"] == 16
    with pytest.raises(vision.ApiError) as e:
        vision.clean_config("classification", {"epochs": 0})
    assert e.value.code == "vision_ft_param_invalid"


def test_neural_status_without_extras_is_hidden(monkeypatch):
    from pycaret_server.neural import status

    monkeypatch.setattr(status, "_flags", lambda: (False, False))
    s = status.status()
    assert s["available"] is False and status.model_ids("classification") == []
    monkeypatch.setattr(status, "_flags", lambda: (True, False))
    assert status.status()["available"] is True and len(status.model_ids("regression")) == 1


def test_breadth_prepare_splits_plan_params_and_rejects_unavailable_neural(monkeypatch):
    from pycaret_server import breadth
    from pycaret_server.errors import ApiError
    from pycaret_server.neural import status

    clean, opts = breadth.split_params({"neural": True, "sort": "AUC", "custom_metrics": ["x"]})
    assert clean == {"sort": "AUC"} and set(opts) == {"neural", "custom_metrics"}
    assert breadth.prepare(None, "ws", "classification", "compare", {"sort": "AUC"}, on_agent=False) == ({"sort": "AUC"}, [], {})

    monkeypatch.setattr(status, "_flags", lambda: (False, False))
    with pytest.raises(ApiError) as e:
        breadth.prepare(None, "ws", "classification", "compare", {"neural": True}, on_agent=False)
    assert e.value.code == "neural_unavailable"
    with pytest.raises(ApiError) as e:
        breadth.prepare(None, "ws", "clustering", "compare", {"neural": True}, on_agent=False)
    assert e.value.code == "neural_task_unsupported"
    monkeypatch.setattr(status, "_flags", lambda: (True, False))
    _, extra, snap = breadth.prepare(None, "ws", "classification", "compare", {"neural": True}, on_agent=False)
    assert extra and snap["neural"]["models"] == extra


def test_threshold_pipeline_applies_group_cutoffs():
    import pandas as pd

    class Base:
        classes_ = np.array([0, 1])

        def predict_proba(self, X):  # noqa: N803
            p = X["s"].to_numpy()
            return np.column_stack([1 - p, p])

    pipe = mit.ThresholdOptimizerPipeline(Base(), "g", None, {"a": 0.3, "b": 0.8}, 0.5, 1, [0, 1])
    X = pd.DataFrame({"g": ["a", "b"], "s": [0.4, 0.4]})  # noqa: N806
    assert np.asarray(pipe.predict(X)).tolist() == [1, 0]
