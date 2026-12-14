"""Autologging: patches are applied and removed, metrics reach a fake tracking client.

Libraries other than scikit-learn are replaced by tiny fake modules injected into
``sys.modules``, so nothing heavy is imported and nothing needs the network.
"""

from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest
from test_tracking_fluent import FakeTracking

import mlflow_es.tracking as tracking
from mlflow_es.tracking import _autolog, _fluent
from mlflow_es.tracking import autolog

ALL = (
    "xgboost", "lightgbm", "catboost", "lightning", "pytorch_lightning", "keras", "tensorflow", "transformers",
    "statsmodels", "torch", "pyspark",
)


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.delenv("MLFLOW_ES_PROJECT_ID", raising=False)
    # Block real installs of the libraries we fake, so only the fakes are patched.
    for name in ALL:
        monkeypatch.setitem(sys.modules, name, None)
    _fluent.reset()
    _autolog._warned.clear()
    _autolog._callback_classes.clear()
    client = FakeTracking()
    tracking.set_client(client)
    tracking.set_experiment("auto", project_id="p1")
    yield client
    autolog(disable=True)
    while tracking.active_run() is not None:
        tracking.active_run().end("cancelled", raise_errors=False)
    _fluent.reset()


def series(fake: FakeTracking, run_id: str, key: str) -> list[tuple[int, float]]:
    return sorted((p["step"], p["value"]) for p in fake.metrics.get(run_id, []) if p["key"] == key)


def install(monkeypatch, **modules: types.ModuleType) -> None:
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name.replace("__", "."), mod)


class Tensor:
    def __init__(self, v: float) -> None:
        self.v = v

    def item(self) -> float:
        return self.v


# ------------------------------------------------------------------- xgboost


def make_xgboost(monkeypatch):
    xgb = types.ModuleType("xgboost")
    cbmod = types.ModuleType("xgboost.callback")

    class TrainingCallback:
        def after_iteration(self, model, epoch, evals_log):
            return False

    cbmod.TrainingCallback = TrainingCallback
    xgb.callback = cbmod

    class Booster:
        best_iteration = 7

    def train(params, dtrain, num_boost_round=10, *, evals=(), callbacks=None, **kw):
        log: dict = {}
        for i in range(3):
            log.setdefault("validation_0", {}).setdefault("rmse", []).append(1.0 / (i + 1))
            for cb in callbacks or []:
                assert cb.after_iteration(None, i, log) is False
        return Booster()

    class XGBModel:
        best_iteration = 1

        def __init__(self, **params):
            self.params = params

        def get_params(self, deep=True):
            return dict(self.params)

        def fit(self, X, y, eval_set=None):
            return self

        def evals_result(self):
            return {"validation_0": {"rmse": [0.5, 0.4]}}

    xgb.train, xgb.XGBModel = train, XGBModel
    install(monkeypatch, xgboost=xgb, xgboost__callback=cbmod)
    return xgb


def test_xgboost_train_logs_params_metrics_model_and_restores(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)
    original_train = xgb.train
    original_fit = vars(xgb.XGBModel)["fit"]
    assert autolog(["xgboost"]) == ["xgboost"]
    assert xgb.train is not original_train and vars(xgb.XGBModel)["fit"] is not original_fit
    assert xgb.train.__mlflow_es_original__ is original_train

    user_calls = []
    user_cb = SimpleNamespace(after_iteration=lambda m, e, log: user_calls.append(e) or False)
    booster = xgb.train({"max_depth": 3, "eta": 0.1}, "dtrain", num_boost_round=3, callbacks=[user_cb])
    assert booster.best_iteration == 7 and user_calls == [0, 1, 2]  # user callbacks still run

    assert len(fake.runs) == 1 and fake.finished["run0"][0] == "succeeded"
    assert fake.params["run0"]["max_depth"] == "3" and fake.params["run0"]["eta"] == "0.1"
    assert "num_boost_round" in fake.params["run0"]
    assert series(fake, "run0", "validation_0-rmse") == [(0, 1.0), (1, 0.5), (2, pytest.approx(1 / 3))]
    assert series(fake, "run0", "best_iteration") == [(0, 7.0)]
    assert fake.models[0]["flavor"] == "xgboost" and fake.models[0]["run_id"] == "run0"

    autolog(["xgboost"], disable=True)
    assert xgb.train is original_train and vars(xgb.XGBModel)["fit"] is original_fit
    xgb.train({}, "d")
    assert len(fake.runs) == 1  # nothing logs any more


def test_xgboost_sklearn_api_fit(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)
    autolog(["xgboost"], log_models=False)
    est = xgb.XGBModel(max_depth=2).fit([[1]], [1])
    assert isinstance(est, xgb.XGBModel)
    assert fake.params["run0"]["max_depth"] == "2"
    assert series(fake, "run0", "validation_0-rmse") == [(0, 0.5), (1, 0.4)]
    assert series(fake, "run0", "best_iteration") == [(0, 1.0)]
    assert fake.models == []  # log_models=False


def test_autolog_uses_the_active_run_instead_of_starting_one(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)
    autolog(["xgboost"])
    with tracking.start_run("mine"):
        xgb.train({"a": 1}, "d")
        assert tracking.active_run() is not None  # not ended by autolog
    assert len(fake.runs) == 1 and fake.runs[0]["name"] == "mine"
    assert series(fake, "run0", "validation_0-rmse")


def test_failed_training_ends_the_autolog_run_as_failed(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)

    def explode(*a, **k):
        raise RuntimeError("training blew up")

    xgb.train = explode
    autolog(["xgboost"])
    with pytest.raises(RuntimeError, match="blew up"):
        xgb.train({}, "d")
    assert fake.finished["run0"][0] == "failed" and tracking.active_run() is None


def test_logging_failures_never_break_training_and_warn_once(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)
    autolog(["xgboost"])

    def bad(*a, **k):
        raise OSError("server unreachable")

    fake.log_params = bad
    fake.log_model = bad
    with pytest.warns(RuntimeWarning, match="log params failed"):
        assert xgb.train({"a": 1}, "d").best_iteration == 7
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a second identical failure must stay quiet
        assert xgb.train({"a": 1}, "d").best_iteration == 7


def test_run_that_cannot_start_does_not_stop_training(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)
    autolog(["xgboost"], silent=True)

    def no_run(*a, **k):
        raise OSError("down")

    fake.create_run = no_run
    assert xgb.train({}, "d").best_iteration == 7
    assert fake.runs == []


# ------------------------------------------------------------------ lightgbm


def make_lightgbm(monkeypatch):
    lgb = types.ModuleType("lightgbm")

    class Booster:
        best_iteration = 2

    def train(params, train_set, num_boost_round=100, valid_sets=None, callbacks=None):
        for i in range(3):
            env = SimpleNamespace(iteration=i, evaluation_result_list=[("valid_0", "l2", 0.5 / (i + 1), False)])
            for cb in callbacks or []:
                cb(env)
        return Booster()

    class LGBMModel:
        best_iteration_ = 4
        evals_result_ = {"valid_0": {"l2": [0.3, 0.2]}}

        def __init__(self, **p):
            self.p = p

        def get_params(self, deep=True):
            return dict(self.p)

        def fit(self, X, y):
            return self

    lgb.train, lgb.LGBMModel = train, LGBMModel
    install(monkeypatch, lightgbm=lgb)
    return lgb


def test_lightgbm_train_callback_and_fit(fake, monkeypatch):
    lgb = make_lightgbm(monkeypatch)
    original = lgb.train
    autolog(["lightgbm"])
    seen = []
    lgb.train({"num_leaves": 31}, "ds", num_boost_round=3, callbacks=[lambda env: seen.append(env.iteration)])
    assert seen == [0, 1, 2]
    assert fake.params["run0"]["num_leaves"] == "31"
    assert series(fake, "run0", "valid_0-l2") == [(0, 0.5), (1, 0.25), (2, pytest.approx(0.5 / 3))]
    assert series(fake, "run0", "best_iteration") == [(0, 2.0)]
    assert fake.models[0]["flavor"] == "lightgbm"

    lgb.LGBMModel(n_estimators=5).fit([[1]], [1])
    assert fake.params["run1"]["n_estimators"] == "5"
    assert series(fake, "run1", "valid_0-l2") == [(0, 0.3), (1, 0.2)]
    assert series(fake, "run1", "best_iteration") == [(0, 4.0)]

    autolog(["lightgbm"], disable=True)
    assert lgb.train is original


# ------------------------------------------------------------------ catboost


def make_catboost(monkeypatch):
    cb = types.ModuleType("catboost")

    class CatBoost:
        def __init__(self, **p):
            self.p = p

        def get_params(self, deep=True):
            return dict(self.p)

        def fit(self, X, y=None):
            return self

        def get_evals_result(self):
            return {"learn": {"Logloss": [0.7, 0.5, 0.4]}, "validation": {"Logloss": [0.8, 0.6, 0.55]}}

        def get_best_iteration(self):
            return 2

    class CatBoostClassifier(CatBoost):
        def fit(self, X, y=None):
            return CatBoost.fit(self, X, y)  # inner fit must not open a second run

    cb.CatBoost, cb.CatBoostClassifier = CatBoost, CatBoostClassifier
    install(monkeypatch, catboost=cb)
    return cb


def test_catboost_fit_logs_evals_once_even_when_fit_calls_fit(fake, monkeypatch):
    cb = make_catboost(monkeypatch)
    originals = (vars(cb.CatBoost)["fit"], vars(cb.CatBoostClassifier)["fit"])
    autolog(["catboost"])
    cb.CatBoostClassifier(depth=6).fit([[1]], [1])
    assert len(fake.runs) == 1
    assert fake.params["run0"]["depth"] == "6"
    assert series(fake, "run0", "learn-Logloss") == [(0, 0.7), (1, 0.5), (2, 0.4)]
    assert series(fake, "run0", "validation-Logloss")[2] == (2, 0.55)
    assert series(fake, "run0", "best_iteration") == [(0, 2.0)]
    assert fake.models[0]["flavor"] == "catboost"
    autolog(["catboost"], disable=True)
    assert (vars(cb.CatBoost)["fit"], vars(cb.CatBoostClassifier)["fit"]) == originals


# ----------------------------------------------------------------- lightning


def make_lightning(monkeypatch):
    pkg, pt = types.ModuleType("lightning"), types.ModuleType("lightning.pytorch")
    pkg.pytorch = pt

    class Callback:
        def on_fit_start(self, trainer, module): ...
        def on_train_epoch_end(self, trainer, module): ...
        def on_validation_epoch_end(self, trainer, module): ...

    class Trainer:
        def __init__(self, *, callbacks=None, max_epochs=2):
            self.callbacks = list(callbacks or [])
            self.max_epochs = max_epochs
            self.current_epoch = 0
            self.callback_metrics = {}
            self.sanity_checking = False

        def fit(self, model):
            for cb in self.callbacks:
                cb.on_fit_start(self, model)
            for epoch in range(self.max_epochs):
                self.current_epoch = epoch
                self.callback_metrics = {"train_loss": Tensor(0.5 / (epoch + 1)), "val_acc": Tensor(0.6 + epoch / 10)}
                for cb in self.callbacks:
                    cb.on_validation_epoch_end(self, model)
                for cb in self.callbacks:
                    cb.on_train_epoch_end(self, model)

    pt.Callback, pt.Trainer = Callback, Trainer
    install(monkeypatch, lightning=pkg, lightning__pytorch=pt)
    return pt


def test_lightning_callback_injected_and_metrics_logged_once_per_epoch(fake, monkeypatch):
    pt = make_lightning(monkeypatch)
    init, fit = vars(pt.Trainer)["__init__"], vars(pt.Trainer)["fit"]
    assert autolog(["lightning"]) == ["lightning"]

    class Mine(pt.Callback):
        called = 0

        def on_train_epoch_end(self, trainer, module):
            Mine.called += 1

    trainer = pt.Trainer(callbacks=[Mine()], max_epochs=3)
    assert any(isinstance(c, Mine) for c in trainer.callbacks)
    ours = [c for c in trainer.callbacks if type(c).__name__ == "MlflowEsLightningCallback"]
    assert len(ours) == 1 and isinstance(ours[0], pt.Callback)
    module = SimpleNamespace(hparams={"lr": 0.01, "layers": {"n": 2}})
    trainer.fit(module)
    assert Mine.called == 3
    assert fake.finished["run0"][0] == "succeeded" and len(fake.runs) == 1
    assert fake.params["run0"]["lr"] == "0.01" and fake.params["run0"]["layers.n"] == "2"
    assert fake.params["run0"]["max_epochs"] == "3"
    assert series(fake, "run0", "train_loss") == [(0, 0.5), (1, 0.25), (2, pytest.approx(0.5 / 3))]
    assert [s for s, _ in series(fake, "run0", "val_acc")] == [0, 1, 2]  # not duplicated by the two hooks
    assert fake.models[0]["flavor"] == "torch"

    autolog(["lightning"], disable=True)
    assert vars(pt.Trainer)["__init__"] is init and vars(pt.Trainer)["fit"] is fit
    assert pt.Trainer().callbacks == []


def test_lightning_callback_is_not_added_twice(fake, monkeypatch):
    pt = make_lightning(monkeypatch)
    autolog(["lightning"])
    first = pt.Trainer()
    again = pt.Trainer(callbacks=first.callbacks)
    assert len([c for c in again.callbacks if type(c).__name__ == "MlflowEsLightningCallback"]) == 1


# --------------------------------------------------------------------- keras


def make_keras(monkeypatch):
    keras = types.ModuleType("keras")
    keras.callbacks = types.ModuleType("keras.callbacks")

    class Callback:
        model = None
        params = None

        def on_train_begin(self, logs=None): ...
        def on_epoch_end(self, epoch, logs=None): ...
        def on_train_batch_end(self, batch, logs=None): ...

    keras.callbacks.Callback = Callback

    class Optimizer:
        def get_config(self):
            return {"name": "adam", "learning_rate": 0.001, "weights": [1, 2]}

    class Trainer:  # ``fit`` lives on a base class, as in keras 3
        def fit(self, x=None, y=None, epochs=1, callbacks=None):
            for cb in callbacks or []:
                cb.model, cb.params = self, {"epochs": epochs, "verbose": 1, "steps": None}
                cb.on_train_begin()
            for e in range(epochs):
                for cb in callbacks or []:
                    cb.on_train_batch_end(0, {"loss": 9.0})
                    cb.on_train_batch_end(1, {"loss": 8.0})
                    cb.on_epoch_end(e, {"loss": Tensor(1.0 / (e + 1)), "accuracy": 0.5 + e / 10})
            return "history"

    class Model(Trainer):
        optimizer = Optimizer()

        def count_params(self):
            return 42

    keras.Model = Model
    install(monkeypatch, keras=keras, keras__callbacks=keras.callbacks)
    return keras


def test_keras_fit_patched_through_base_class_and_restored(fake, monkeypatch):
    keras = make_keras(monkeypatch)
    assert "fit" not in vars(keras.Model)
    assert autolog(["keras"]) == ["keras"]
    assert "fit" in vars(keras.Model)

    assert keras.Model().fit(epochs=2) == "history"
    assert fake.finished["run0"][0] == "succeeded"
    p = fake.params["run0"]
    assert p["model.params_count"] == "42" and p["optimizer.name"] == "adam"
    assert p["optimizer.learning_rate"] == "0.001" and p["fit.epochs"] == "2"
    assert not any(k.startswith("optimizer.weights") for k in p)
    assert series(fake, "run0", "loss") == [(0, 1.0), (1, 0.5)]
    assert series(fake, "run0", "accuracy") == [(0, 0.5), (1, 0.6)]
    assert series(fake, "run0", "batch_loss") == []  # off by default
    assert fake.models[0]["flavor"] == "keras"

    autolog(["keras"], disable=True)
    assert "fit" not in vars(keras.Model)


def test_keras_batch_metrics_when_requested(fake, monkeypatch):
    keras = make_keras(monkeypatch)
    autolog(["keras"], log_every_n_steps=2, log_models=False)
    keras.Model().fit(epochs=1)
    assert series(fake, "run0", "batch_loss") == [(2, 8.0)]


# -------------------------------------------------------------- transformers


def make_transformers(monkeypatch):
    tf = types.ModuleType("transformers")

    class TrainerCallback: ...

    class Args:
        def to_dict(self):
            return {"learning_rate": 5e-5, "num_train_epochs": 3, "output_dir": "out", "nested": {"a": 1}}

    class Model:
        def num_parameters(self):
            return 1000

    class Trainer:
        def __init__(self, model=None, args=None):
            self.model, self.args, self.callbacks = model, args, []

        def add_callback(self, cb):
            self.callbacks.append(cb)

        def train(self):
            state = SimpleNamespace(global_step=0, max_steps=20)
            for cb in self.callbacks:
                cb.on_train_begin(self.args, state, None, model=self.model)
            for step in (10, 20):
                state.global_step = step
                for cb in self.callbacks:
                    cb.on_log(self.args, state, None, logs={"loss": 1.0 / step, "learning_rate": 1e-5, "note": "x"})
            return "out"

    tf.TrainerCallback, tf.Trainer, tf.Args, tf.Model = TrainerCallback, Trainer, Args, Model
    install(monkeypatch, transformers=tf)
    return tf


def test_transformers_trainer_callback_and_run_scope(fake, monkeypatch):
    tf = make_transformers(monkeypatch)
    init, train = vars(tf.Trainer)["__init__"], vars(tf.Trainer)["train"]
    assert autolog(["transformers"]) == ["transformers"]
    trainer = tf.Trainer(model=tf.Model(), args=tf.Args())
    assert [type(c).__name__ for c in trainer.callbacks] == ["MlflowEsTrainerCallback"]
    assert trainer.train() == "out"
    assert fake.finished["run0"][0] == "succeeded"
    p = fake.params["run0"]
    assert p["learning_rate"] == "5e-05" and p["num_train_epochs"] == "3" and p["output_dir"] == "out"
    assert p["max_steps"] == "20" and p["model.num_parameters"] == "1000" and "nested" not in p
    assert series(fake, "run0", "loss") == [(10, 0.1), (20, 0.05)]
    assert series(fake, "run0", "note") == []  # non-numeric logs are ignored
    assert fake.models[0]["flavor"] == "transformers"
    autolog(["transformers"], disable=True)
    assert vars(tf.Trainer)["__init__"] is init and vars(tf.Trainer)["train"] is train


# ------------------------------------------------------------- general rules


def test_unknown_library_is_rejected(fake):
    with pytest.raises(ValueError, match="unknown libraries"):
        autolog(["nope"])


def test_missing_libraries_are_skipped_silently(fake, recwarn):
    # every fakeable library is blocked by the fixture (sys.modules[name] is None)
    assert autolog(["xgboost", "lightgbm", "catboost", "lightning", "keras", "transformers"]) == []
    assert not [w for w in recwarn if issubclass(w.category, RuntimeWarning)]


def test_library_that_fails_to_patch_warns_and_is_left_alone(fake, monkeypatch):
    install(monkeypatch, xgboost=types.ModuleType("xgboost"))  # no ``train`` attribute
    with pytest.warns(RuntimeWarning, match="could not enable xgboost"):
        assert autolog(["xgboost"]) == []


def test_enabling_twice_does_not_stack_wrappers(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)
    original = xgb.train
    autolog(["xgboost"])
    autolog(["xgboost"], log_models=False)
    assert xgb.train.__mlflow_es_original__ is original
    xgb.train({}, "d")
    assert len(fake.runs) == 1 and fake.models == []  # the newer options apply
    autolog(["xgboost"], disable=True)
    assert xgb.train is original


def test_disable_everything_stops_logging(fake, monkeypatch):
    xgb = make_xgboost(monkeypatch)
    lgb = make_lightgbm(monkeypatch)
    assert autolog(["xgboost", "lightgbm"]) == ["xgboost", "lightgbm"]
    assert autolog(disable=True) == []
    assert _autolog._cfg.enabled is False
    xgb.train({}, "d")
    lgb.train({}, "d")
    assert fake.runs == []


# ------------------------------------------------------------------- sklearn


@pytest.fixture
def sk(fake):
    pytest.importorskip("sklearn")
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(0)
    X = rng.normal(size=(40, 3))
    y_class = (X[:, 0] > 0).astype(int)
    y_reg = X @ np.array([1.0, 2.0, 3.0])
    return SimpleNamespace(X=X, yc=y_class, yr=y_reg)


def all_fits():
    from sklearn.base import BaseEstimator
    from sklearn.utils import all_estimators

    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        classes = [c for _, c in all_estimators()]
    return {c: vars(c)["fit"] for c in classes if issubclass(c, BaseEstimator) and "fit" in vars(c)}


def test_sklearn_patches_applied_and_fully_removed(sk):
    before = all_fits()
    assert len(before) > 20
    assert autolog(["sklearn"]) == ["sklearn"]
    during = all_fits()
    assert all(during[c] is not before[c] for c in before)
    from sklearn.linear_model import LogisticRegression

    assert LogisticRegression.fit.__mlflow_es_original__ is before[LogisticRegression]
    autolog(["sklearn"], disable=True)
    assert all(all_fits()[c] is before[c] for c in before)


def test_sklearn_classifier_params_metrics_and_model(sk, fake):
    from sklearn.linear_model import LogisticRegression

    autolog(["sklearn"])
    LogisticRegression(C=0.5).fit(sk.X, sk.yc)
    assert len(fake.runs) == 1 and fake.finished["run0"][0] == "succeeded"
    assert fake.params["run0"]["C"] == "0.5"
    for key in (
        "training_accuracy_score",
        "training_precision_score",
        "training_recall_score",
        "training_f1_score",
    ):
        (_, value), = series(fake, "run0", key)
        assert 0.0 <= value <= 1.0
    assert fake.tags["run0"]["estimator"] == "LogisticRegression"
    model = fake.models[0]
    assert model["flavor"] == "sklearn" and model["name"] == "model" and "sample_input" in model
    assert len(model["sample_input"]) == 5


def test_sklearn_input_example_option(sk, fake):
    from sklearn.linear_model import LogisticRegression

    autolog(["sklearn"], log_input_examples=True)
    LogisticRegression().fit(sk.X, sk.yc)
    assert "input_example" in fake.models[0] and "sample_input" not in fake.models[0]


def test_sklearn_regressor_metrics(sk, fake):
    from sklearn.linear_model import LinearRegression

    autolog(["sklearn"])
    LinearRegression().fit(sk.X, sk.yr)
    keys = {p["key"] for p in fake.metrics["run0"]}
    assert {"training_mse", "training_rmse", "training_mae", "training_r2_score"} <= keys
    assert series(fake, "run0", "training_r2_score")[0][1] == pytest.approx(1.0)


def test_sklearn_pipeline_creates_a_single_run(sk, fake):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    autolog(["sklearn"])
    Pipeline([("s", StandardScaler()), ("m", LogisticRegression())]).fit(sk.X, sk.yc)
    assert len(fake.runs) == 1
    assert fake.tags["run0"]["estimator"] == "Pipeline"
    assert len(fake.models) == 1


def test_sklearn_grid_search_logs_best_params_and_candidate_children(sk, fake):
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import GridSearchCV

    autolog(["sklearn"])
    GridSearchCV(LogisticRegression(), {"C": [0.1, 1.0, 10.0]}, cv=2).fit(sk.X, sk.yc)
    assert len(fake.runs) == 4
    parent, children = fake.runs[0], fake.runs[1:]
    assert parent["parent_run_id"] is None
    assert {c["parent_run_id"] for c in children} == {"run0"}
    assert sorted(c["name"] for c in children) == ["candidate-0", "candidate-1", "candidate-2"]
    assert {c["params"]["C"] for c in children} == {"0.1", "1.0", "10.0"}
    assert "best_C" in fake.params["run0"]
    assert len(series(fake, "run0", "best_score")) == 1
    for rid in ("run1", "run2", "run3"):
        assert series(fake, rid, "mean_test_score")
        assert fake.finished[rid][0] == "succeeded"
    assert fake.finished["run0"][0] == "succeeded"


def test_sklearn_grid_search_children_are_capped(sk, fake):
    from sklearn.linear_model import Ridge
    from sklearn.model_selection import GridSearchCV

    autolog(["sklearn"], log_models=False)
    grid = {"alpha": [0.001 * (i + 1) for i in range(60)]}
    GridSearchCV(Ridge(), grid, cv=2).fit(sk.X, sk.yr)
    assert len(fake.runs) == 1 + _autolog.MAX_GRID_CHILDREN


def test_sklearn_fit_error_ends_run_failed_and_propagates(sk, fake):
    from sklearn.linear_model import LogisticRegression

    autolog(["sklearn"])
    with pytest.raises(ValueError):
        LogisticRegression().fit(sk.X, sk.yc[:5])  # inconsistent lengths
    assert fake.finished["run0"][0] == "failed" and tracking.active_run() is None
