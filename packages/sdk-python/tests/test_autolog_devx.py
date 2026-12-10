"""Autologging for statsmodels, raw PyTorch loops, Spark ML and boosted-tree importances.

Libraries are replaced by tiny fake modules in ``sys.modules`` so nothing heavy is imported;
the real ones are exercised too when installed (``importorskip``).
"""

from __future__ import annotations

import json
import sys
import types
import warnings
from types import SimpleNamespace

import pytest
from test_autolog import install, make_lightgbm, make_xgboost, series
from test_tracking_fluent import FakeTracking

import mlflow_es.tracking as tracking
from mlflow_es.tracking import _autolog, _fluent, autolog

BLOCKED = (
    "xgboost", "lightgbm", "catboost", "lightning", "pytorch_lightning", "keras", "tensorflow", "transformers",
    "statsmodels", "torch", "pyspark",
)


class Client(FakeTracking):
    def __init__(self) -> None:
        super().__init__()
        self.dicts: dict[str, dict] = {}
        self.artifact_dirs: list[tuple] = []

    def log_dict(self, run_id, data, artifact_file):
        self.dicts[artifact_file] = json.loads(json.dumps(data))

    def log_artifacts(self, run_id, local_dir, artifact_path=None):
        import os

        self.artifact_dirs.append((artifact_path, sorted(os.listdir(local_dir))))


def _setup(monkeypatch, block: bool):
    monkeypatch.delenv("MLFLOW_ES_PROJECT_ID", raising=False)
    if block:
        for name in BLOCKED:
            monkeypatch.setitem(sys.modules, name, None)
    _fluent.reset()
    _autolog._warned.clear()
    _autolog._callback_classes.clear()
    client = Client()
    tracking.set_client(client)
    tracking.set_experiment("auto", project_id="p1")
    return client


def _teardown():
    autolog(disable=True)
    while tracking.active_run() is not None:
        tracking.active_run().end("cancelled", raise_errors=False)
    _fluent.reset()


@pytest.fixture
def fake(monkeypatch):
    client = _setup(monkeypatch, True)
    yield client
    _teardown()


@pytest.fixture
def real(monkeypatch):
    client = _setup(monkeypatch, False)
    yield client
    _teardown()


# ---------------------------------------------------------------- statsmodels


class Series:
    def __init__(self, d):
        self.d = d

    def to_dict(self):
        return dict(self.d)


def make_statsmodels(monkeypatch):
    sm = types.ModuleType("statsmodels")
    base = types.ModuleType("statsmodels.base.model")
    lin = types.ModuleType("statsmodels.regression.linear_model")

    class Results:
        aic, bic, llf, rsquared, nobs = 10.5, 12.0, -3.0, 0.8, 20
        params = Series({"const": 1.0, "x1": 2.5})
        bse = Series({"const": 0.1, "x1": 0.2})
        pvalues = Series({"const": 0.5, "x1": 0.01})
        tvalues = Series({"const": 10.0, "x1": 12.5})

        def __init__(self, model):
            self.model = model

    class LikelihoodModel:
        def fit(self, **kw):
            return Results(self)

    class OLS(LikelihoodModel):
        nobs = 20
        exog_names = ["const", "x1"]
        exog = [[1, 2]] * 10

        def fit(self, method="pinv", **kw):
            return LikelihoodModel.fit(self, **kw)  # inner fit must not open a second run

    base.LikelihoodModel, lin.OLS = LikelihoodModel, OLS
    install(monkeypatch, statsmodels=sm, statsmodels__base__model=base, statsmodels__regression__linear_model=lin)
    return SimpleNamespace(OLS=OLS, LikelihoodModel=LikelihoodModel)


def test_statsmodels_logs_params_metrics_coefficients_and_model(fake, monkeypatch):
    m = make_statsmodels(monkeypatch)
    original = vars(m.OLS)["fit"]
    assert autolog(["statsmodels"]) == ["statsmodels"]
    res = m.OLS().fit(method="qr", maxiter=5, cov_type="HC1")
    assert res.aic == 10.5
    assert len(fake.runs) == 1 and fake.finished["run0"][0] == "succeeded"
    assert fake.runs[0]["name"] == "OLS"
    p = fake.params["run0"]
    assert p["fit.method"] == "qr" and p["fit.maxiter"] == "5" and p["model.nobs"] == "20"
    assert series(fake, "run0", "aic") == [(0, 10.5)]
    assert series(fake, "run0", "rsquared") == [(0, 0.8)]
    assert series(fake, "run0", "n_coefficients") == [(0, 2.0)]
    assert fake.dicts["coefficients.json"]["params"] == {"const": 1.0, "x1": 2.5}
    assert fake.dicts["coefficients.json"]["pvalues"]["x1"] == 0.01
    assert fake.models[0]["flavor"] == "custom" and fake.models[0]["run_id"] == "run0"
    autolog(["statsmodels"], disable=True)
    assert vars(m.OLS)["fit"] is original
    m.OLS().fit()
    assert len(fake.runs) == 1


def test_statsmodels_array_params_use_exog_names_and_log_models_off(fake, monkeypatch):
    m = make_statsmodels(monkeypatch)
    results_cls = type(m.OLS().fit())
    results_cls.params = [1.0, 2.0]
    results_cls.bse = None
    autolog(["statsmodels"], log_models=False)
    m.OLS().fit()
    assert fake.dicts["coefficients.json"]["params"] == {"const": 1.0, "x1": 2.0}
    assert "bse" not in fake.dicts["coefficients.json"]
    assert fake.models == []


def test_statsmodels_failure_ends_run_failed(fake, monkeypatch):
    m = make_statsmodels(monkeypatch)

    def boom(self, **kw):
        raise ValueError("singular")

    m.LikelihoodModel.fit = boom
    autolog(["statsmodels"])
    with pytest.raises(ValueError, match="singular"):
        m.LikelihoodModel().fit()
    assert fake.finished["run0"][0] == "failed"


def test_statsmodels_real_ols(real):
    sm = pytest.importorskip("statsmodels.api")
    np = pytest.importorskip("numpy")
    assert "statsmodels" in autolog(["statsmodels"])
    rng = np.random.default_rng(0)
    x = rng.normal(size=(60, 2))
    y = x @ np.array([1.0, 2.0]) + rng.normal(scale=0.1, size=60)
    sm.OLS(y, sm.add_constant(x)).fit()
    assert len(real.runs) == 1
    assert series(real, "run0", "rsquared")[0][1] > 0.9
    assert set(real.dicts["coefficients.json"]["params"]) == {"const", "x1", "x2"}


# ---------------------------------------------------------------- raw PyTorch


class T:
    """A scalar tensor stand-in."""

    def __init__(self, v: float, n: int = 1) -> None:
        self.v, self.n = v, n

    def numel(self):
        return self.n

    def detach(self):
        return self

    def item(self):
        return self.v


class Param:
    requires_grad = True

    def __init__(self, n: int, grad: float | None = 3.0) -> None:
        self.n = n
        self.grad = T(grad) if grad is not None else None

    def numel(self):
        return self.n

    def detach(self):
        return self


def make_torch(monkeypatch):
    torch = types.ModuleType("torch")
    optim = types.ModuleType("torch.optim")
    optimizer = types.ModuleType("torch.optim.optimizer")
    autograd = types.ModuleType("torch.autograd")
    linalg = types.ModuleType("torch.linalg")
    hooks: list = []

    class Handle:
        def __init__(self, fn):
            self.fn = fn

        def remove(self):
            hooks.remove(self.fn)

    def register(fn):
        hooks.append(fn)
        return Handle(fn)

    class SGD:
        def __init__(self, params, lr=0.1, momentum=0.9):
            self.param_groups = [{"params": list(params), "lr": lr, "momentum": momentum, "nesterov": False}]

        def step(self):
            for h in list(hooks):
                h(self, (), {})

    def backward(tensors, grad_tensors=None, **kw):
        return None

    def vector_norm(x):
        return T(abs(x.v) if not isinstance(x, list) else sum(abs(i.v) for i in x))

    optimizer.register_optimizer_step_post_hook = register
    optim.optimizer, optim.SGD = optimizer, SGD
    autograd.backward = backward
    linalg.vector_norm = vector_norm
    torch.optim, torch.autograd, torch.linalg = optim, autograd, linalg
    torch.stack = lambda items: list(items)
    install(monkeypatch, torch=torch, torch__optim=optim, torch__optim__optimizer=optimizer,
            torch__autograd=autograd, torch__linalg=linalg)
    return SimpleNamespace(torch=torch, hooks=hooks, SGD=SGD, backward=backward)


def loop(t, opt, losses):
    for loss in losses:
        t.torch.autograd.backward(T(loss))
        opt.step()


def test_torch_loop_logs_params_loss_lr_and_grad_norm(fake, monkeypatch):
    t = make_torch(monkeypatch)
    original = t.backward
    assert autolog(["torch"], log_every_n_steps=2) == ["torch"]
    assert t.torch.autograd.backward is not original and len(t.hooks) == 1
    with tracking.start_run("loop"):
        opt = t.SGD([Param(10), Param(5)], lr=0.05)
        loop(t, opt, [1.0, 0.9, 0.8, 0.7, 0.6])
    p = fake.params["run0"]
    assert p["optimizer.name"] == "SGD" and p["optimizer.lr"] == "0.05" and p["optimizer.momentum"] == "0.9"
    assert p["model.num_parameters"] == "15" and p["model.trainable_parameters"] == "15"
    assert [s for s, _ in series(fake, "run0", "train_loss")] == [1, 2, 4]
    assert [v for _, v in series(fake, "run0", "train_loss")][0] == 1.0
    assert all(v == 0.05 for _, v in series(fake, "run0", "lr"))
    assert series(fake, "run0", "grad_norm")[0][1] == pytest.approx(6.0)
    assert len(fake.runs) == 1


def test_torch_loop_starts_its_own_run_and_second_optimizer_is_labelled(fake, monkeypatch):
    t = make_torch(monkeypatch)
    autolog(["torch"])
    a, b = t.SGD([Param(2)]), t.SGD([Param(3)], lr=0.2)
    loop(t, a, [1.0])
    b.step()
    assert len(fake.runs) == 1 and fake.runs[0]["name"] == "torch-training"
    assert fake.params["run0"]["optimizer_1.lr"] == "0.2"
    _autolog._torch_end_owned()
    assert fake.finished["run0"][0] == "succeeded"


def test_torch_skips_when_inside_another_autologged_fit_and_without_grads(fake, monkeypatch):
    t = make_torch(monkeypatch)
    autolog(["torch"], log_every_n_steps=1)
    opt = t.SGD([Param(2, grad=None)])
    with _autolog._inside():
        loop(t, opt, [1.0, 2.0])
    assert fake.runs == []
    with tracking.start_run("r"):
        loop(t, opt, [1.0])
    assert series(fake, "run0", "train_loss") == [(1, 1.0)]
    assert series(fake, "run0", "grad_norm") == []


def test_torch_non_scalar_backward_and_logging_errors_never_break_the_loop(fake, monkeypatch):
    t = make_torch(monkeypatch)
    autolog(["torch"], log_every_n_steps=1, silent=True)
    t.torch.autograd.backward([T(0.0, n=4)])  # a non-scalar output is not a loss
    t.torch.autograd.backward(T(2.0))  # a plain call keeps working

    class Broken(Param):
        def numel(self):
            raise RuntimeError("meta tensor")

    opt = t.SGD([Broken(2)])
    with tracking.start_run("r"):
        opt.step()  # the parameter summary fails; the step and the other metrics go on
    assert series(fake, "run0", "train_loss") == [(1, 2.0)]
    assert "model.num_parameters" not in fake.params.get("run0", {})


def test_torch_disable_removes_hook_and_patch(fake, monkeypatch):
    t = make_torch(monkeypatch)
    original = t.torch.autograd.backward
    autolog(["torch"])
    autolog(["torch"], disable=True)
    assert t.hooks == [] and t.torch.autograd.backward is original
    assert _autolog._cfg.enabled is False
    t.SGD([Param(1)]).step()
    assert fake.runs == []


def test_torch_real_training_loop(real):
    torch = pytest.importorskip("torch")
    assert "torch" in autolog(["torch"], log_every_n_steps=2)
    model = torch.nn.Linear(3, 1)
    opt = torch.optim.SGD(model.parameters(), lr=0.1)
    x, y = torch.randn(16, 3), torch.randn(16, 1)
    with tracking.start_run("real"):
        for _ in range(4):
            opt.zero_grad()
            loss = torch.nn.functional.mse_loss(model(x), y)
            loss.backward()
            opt.step()
    assert real.params["run0"]["optimizer.name"] == "SGD"
    assert real.params["run0"]["model.num_parameters"] == "4"
    assert [s for s, _ in series(real, "run0", "train_loss")] == [1, 2, 4]
    assert series(real, "run0", "grad_norm")


# ------------------------------------------------------------------- Spark ML


def make_pyspark(monkeypatch):
    base = types.ModuleType("pyspark.ml.base")
    evaluation = types.ModuleType("pyspark.ml.evaluation")
    ml = types.ModuleType("pyspark.ml")
    spark = types.ModuleType("pyspark")

    class Param:
        def __init__(self, name):
            self.name = name

    class Writer:
        def __init__(self, model):
            self.model = model

        def overwrite(self):
            return self

        def save(self, path):
            import os

            os.makedirs(path)
            open(os.path.join(path, "metadata"), "w").write("x")

    class Model:
        def write(self):
            return Writer(self)

    class Estimator:
        def fit(self, dataset, params=None):
            return self._fit(dataset)

        def _fit(self, dataset):
            return Model()

    class LogisticRegression(Estimator):
        def extractParamMap(self):
            return {Param("maxIter"): 10, Param("regParam"): 0.1, Param("weird"): object()}

    class Pipeline(Estimator):
        def extractParamMap(self):
            return {}

        def getStages(self):
            return [LogisticRegression()]

        def _fit(self, dataset):
            LogisticRegression().fit(dataset)  # a nested fit must not open a second run
            return Model()

    class Evaluator:
        def evaluate(self, dataset):
            return 0.91

    class BinaryEvaluator(Evaluator):
        def getMetricName(self):
            return "areaUnderROC"

    base.Estimator, evaluation.Evaluator = Estimator, Evaluator
    install(monkeypatch, pyspark=spark, pyspark__ml=ml, pyspark__ml__base=base, pyspark__ml__evaluation=evaluation)
    return SimpleNamespace(Estimator=Estimator, LR=LogisticRegression, Pipeline=Pipeline, Evaluator=Evaluator,
                           BinaryEvaluator=BinaryEvaluator)


def test_spark_fit_logs_params_model_and_evaluator_metric(fake, monkeypatch):
    s = make_pyspark(monkeypatch)
    original = vars(s.Estimator)["fit"]
    assert autolog(["spark"]) == ["pyspark"]  # alias
    with tracking.start_run("spark-run"):
        s.LR().fit("df")
        assert s.BinaryEvaluator().evaluate("pred") == 0.91
    p = fake.params["run0"]
    assert p["maxIter"] == "10" and p["regParam"] == "0.1" and "weird" not in p
    assert fake.tags["run0"]["estimator"] == "LogisticRegression" and fake.tags["run0"]["model_class"] == "Model"
    assert fake.artifact_dirs == [("spark-model", ["metadata"])]
    assert series(fake, "run0", "eval_areaUnderROC") == [(0, 0.91)]
    autolog(["pyspark"], disable=True)
    assert vars(s.Estimator)["fit"] is original


def test_spark_fit_without_active_run_opens_and_ends_one(fake, monkeypatch):
    s = make_pyspark(monkeypatch)
    autolog(["pyspark"], log_models=False)
    s.Pipeline().fit("df")
    assert len(fake.runs) == 1 and fake.finished["run0"][0] == "succeeded"
    assert fake.params["run0"]["stages"] == "['LogisticRegression']"
    assert fake.artifact_dirs == []
    s.Evaluator().evaluate("x")  # no active run: nothing is created
    assert len(fake.runs) == 1


# ---------------------------------------------------- boosted-tree importances


def test_xgboost_native_and_sklearn_feature_importance(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)
    xgb.XGBModel.feature_importances_ = [0.7, 0.3]
    xgb.XGBModel.feature_names_in_ = ["age", "income"]
    autolog(["xgboost"], log_models=False)
    xgb.XGBModel().fit([[1, 2]], [1])
    assert fake.dicts["feature_importance.json"] == {"importance": {"age": 0.7, "income": 0.3}}

    fake.dicts.clear()
    real_train = xgb.train.__mlflow_es_original__

    def train(*a, **k):
        booster = real_train(*a, **k)
        booster.get_score = lambda importance_type: {"f0": 4.0, "f1": 1.0}
        return booster

    autolog(["xgboost"], disable=True)
    xgb.train = train
    autolog(["xgboost"], log_models=False)
    xgb.train({}, "d")
    assert fake.dicts["feature_importance.json"]["importance"] == {"f0": 4.0, "f1": 1.0}


def test_lightgbm_native_feature_importance_and_missing_ones_are_quiet(fake, monkeypatch):
    lgb = make_lightgbm(monkeypatch)
    real_train = lgb.train

    def train(*a, **k):
        booster = real_train(*a, **k)
        booster.feature_name = lambda: ["a", "b"]
        booster.feature_importance = lambda importance_type: [10.0, 5.0]
        return booster

    lgb.train = train
    autolog(["lightgbm"], log_models=False)
    lgb.train({}, "d")
    assert fake.dicts["feature_importance.json"]["importance"] == {"a": 10.0, "b": 5.0}
    autolog(["lightgbm"], disable=True)

    fake.dicts.clear()
    lgb2 = make_lightgbm(monkeypatch)  # no importance on the booster or the estimator
    autolog(["lightgbm"], log_models=False)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        lgb2.train({}, "d")
        lgb2.LGBMModel().fit([[1]], [1])
    assert fake.dicts == {}


def test_new_libraries_are_registered_and_aliased():
    for name in ("statsmodels", "torch", "pyspark"):
        assert name in _autolog.LIBRARIES and name in _autolog._ENABLERS
    assert _autolog._ALIASES["pytorch"] == "torch" and _autolog._ALIASES["spark"] == "pyspark"
