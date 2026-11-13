"""Deep-learning MLP estimators (``pycaret.deep``, optional ``deep`` extras).

Three layers of tests:

- **Framework-free** — helpers, the sklearn parameter contract, tuning grids,
  export detection and the availability probes. Always run.
- **Catalogue with the probes mocked** — the containers construct without
  importing torch or keras (every framework import lives in ``fit``), so the
  catalogue behaviour for "extra installed" and "extra missing" can be checked
  on any machine by forcing the probes either way.
- **Real fits** — opt-in: they run only with ``PYCARET_RUN_DEEP_TESTS=1``
  *and* the framework importable, and skip otherwise. CI leaves the deep
  extras out of its ``--all-extras`` syncs.
"""

from __future__ import annotations

import json
import os
import pickle
import sys
import types
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pytest
from pycaret.api import catalogue
from pycaret.core.supervised import SupervisedExperiment
from pycaret.core.tasks import TaskType
from pycaret.deep import _availability
from pycaret.deep._common import (
    ACTIVATIONS,
    ADAMW_DEFAULT_WEIGHT_DECAY,
    OPTIMIZERS,
    as_float32_matrix,
    can_stratify,
    coerce_hidden_layers,
    hidden_layers_spec,
    resolve_weight_decay,
    validate_choice,
    validation_last_order,
)
from pycaret.deep.export import NATIVE_EXPORT_WARNING, export_native_weights, find_native_export
from pycaret.deep.keras_estimators import KerasMLPClassifier, KerasMLPRegressor
from pycaret.deep.torch_estimators import TorchMLPClassifier, TorchMLPRegressor
from pycaret.deep.tuning import DEFAULT_HIDDEN_LAYERS, deep_tune_distributions, deep_tune_grid
from sklearn.base import clone, is_classifier, is_regressor

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

DEEP_IDS = ("torch_mlp", "keras_mlp")
SUPERVISED = (TaskType.CLASSIFICATION, TaskType.REGRESSION)
ESTIMATORS = (TorchMLPClassifier, TorchMLPRegressor, KerasMLPClassifier, KerasMLPRegressor)


def _require_frameworks(*modules: str) -> None:
    """Skip unless real-training tests are opted into and the modules import."""
    if os.environ.get("PYCARET_RUN_DEEP_TESTS") != "1":
        pytest.skip("real deep-learning training is opt-in: set PYCARET_RUN_DEEP_TESTS=1")
    for module in modules:
        pytest.importorskip(module)


# --------------------------------------------------------------------------- fixtures


@pytest.fixture
def fresh_catalogue() -> Iterator[None]:
    """The registry walk is cached per process; drop it on both sides of a test."""
    catalogue.model_containers.cache_clear()
    yield
    catalogue.model_containers.cache_clear()


@pytest.fixture
def frameworks(monkeypatch: pytest.MonkeyPatch, fresh_catalogue: None) -> Callable[[bool], None]:
    """Force both availability probes to a fixed answer.

    The containers import the probe at construction time
    (``from pycaret.deep._availability import torch_available``), so patching
    the module attribute is enough.
    """

    def _set(available: bool) -> None:
        monkeypatch.setattr(_availability, "torch_available", lambda: available)
        monkeypatch.setattr(_availability, "keras_available", lambda: available)

    return _set


@pytest.fixture
def clean_probe_cache() -> Iterator[None]:
    _availability.torch_available.cache_clear()
    _availability.keras_available.cache_clear()
    yield
    _availability.torch_available.cache_clear()
    _availability.keras_available.cache_clear()


# --------------------------------------------------------------------------- helpers


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ((64, 32), (64, 32)),
        ([128], (128,)),
        (64, (64,)),
        (np.int64(16), (16,)),
        ("64,32", (64, 32)),
        (" 128 , 64 ,32 ", (128, 64, 32)),
        ("64", (64,)),
        (64.0, (64,)),
        (None, ()),
        ((), ()),
    ],
)
def test_coerce_hidden_layers_accepts_every_spelling(raw: object, expected: tuple) -> None:
    assert coerce_hidden_layers(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "64,abc",
        "64,-1",
        "64,0",
        "64;32",
        "64,,32",
        "64,",
        "",
        "   ",
        "64.5",
        "1e2",
        (0,),
        (64.7,),
        (True,),
        True,
        "-64",
    ],
)
def test_coerce_hidden_layers_rejects_bad_specs(raw: object) -> None:
    with pytest.raises(ValueError, match="hidden_layers"):
        coerce_hidden_layers(raw)


def test_hidden_layers_spec_round_trips() -> None:
    for spec in deep_tune_grid()["hidden_layers"]:
        assert hidden_layers_spec(coerce_hidden_layers(spec)) == spec


def test_as_float32_matrix_coerces_frames_and_vectors() -> None:
    frame = pd.DataFrame({"a": [1, 2], "b": [0.5, 1.5]})
    out = as_float32_matrix(frame)
    assert out.dtype == np.float32
    assert out.shape == (2, 2)
    assert out.flags["C_CONTIGUOUS"]
    assert as_float32_matrix(np.array([1.0, 2.0, 3.0])).shape == (3, 1)


def test_as_float32_matrix_rejects_missing_values() -> None:
    with pytest.raises(ValueError, match="imputation"):
        as_float32_matrix(pd.DataFrame({"a": [1.0, np.nan]}))


def test_validate_choice_normalises_and_rejects() -> None:
    assert validate_choice("activation", "ReLU", ACTIVATIONS) == "relu"
    with pytest.raises(ValueError, match="optimizer"):
        validate_choice("optimizer", "lbfgs", OPTIMIZERS)


def test_weight_decay_defaults_make_adamw_differ_from_adam() -> None:
    assert resolve_weight_decay("adamw", None) == ADAMW_DEFAULT_WEIGHT_DECAY > 0.0
    for optimizer in ("adam", "sgd", "rmsprop"):
        assert resolve_weight_decay(optimizer, None) == 0.0
    assert resolve_weight_decay("adamw", 0.0) == 0.0
    assert resolve_weight_decay("adam", 1e-4) == 1e-4
    with pytest.raises(ValueError, match="weight_decay"):
        resolve_weight_decay("adam", -1.0)


def test_can_stratify_needs_two_members_per_class_and_room_for_each() -> None:
    balanced = np.array([0] * 10 + [1] * 10)
    assert can_stratify(balanced, 2)
    assert not can_stratify(balanced, 1)  # fewer hold-out rows than classes
    singleton = np.array([0] * 18 + [1] * 1 + [2] * 1)
    assert not can_stratify(singleton, 3)


@pytest.mark.parametrize("n", [20, 37, 90])
def test_validation_last_order_matches_keras_tail(n: int) -> None:
    y = np.array(["a", "b", "c"] * (n // 3) + ["a"] * (n % 3))
    order = validation_last_order(y, 0.2, stratify=True, random_state=0)
    assert sorted(order.tolist()) == list(range(n))
    # Keras holds out the last n - floor(n * (1 - fraction)) rows.
    n_valid = n - int(np.floor(n * 0.8))
    tail = y[order][-n_valid:]
    assert set(tail) == {"a", "b", "c"}  # stratified: every class is represented
    # Shuffled, not the original tail.
    assert order[-n_valid:].tolist() != list(range(n - n_valid, n))
    np.testing.assert_array_equal(
        order, validation_last_order(y, 0.2, stratify=True, random_state=0)
    )


def test_validation_last_order_falls_back_when_a_class_is_a_singleton() -> None:
    y = np.array([0] * 18 + [1] + [2])
    order = validation_last_order(y, 0.2, stratify=True, random_state=0)
    assert sorted(order.tolist()) == list(range(20))


# --------------------------------------------------------------------------- tuning grids


def test_tuning_grid_is_shared_and_json_safe() -> None:
    grid = deep_tune_grid()
    assert DEFAULT_HIDDEN_LAYERS in grid["hidden_layers"]
    assert set(grid["activation"]) <= set(ACTIVATIONS)
    assert set(grid["optimizer"]) <= set(OPTIMIZERS)
    assert "weight_decay" in grid and "weight_decay" in deep_tune_distributions()
    # JSON scalars only, so the catalogue keeps every choice.
    json.dumps(grid)
    # Every searched name is a constructor argument of both backends.
    for cls in ESTIMATORS:
        assert set(grid) <= set(cls().get_params())


def test_deep_models_are_excluded_from_turbo_compare() -> None:
    assert {"torch_mlp", "keras_mlp"} <= SupervisedExperiment._TURBO_EXCLUDE


# --------------------------------------------------------------------------- sklearn contract


@pytest.mark.parametrize("cls", ESTIMATORS)
def test_estimators_follow_the_sklearn_parameter_contract(cls: type) -> None:
    frameworks_loaded = {m for m in ("torch", "keras", "tensorflow") if m in sys.modules}
    est = cls(hidden_layers="128,64", dropout=0.2, random_state=7)
    # Constructing must not import a framework: the catalogue builds these.
    assert {m for m in ("torch", "keras", "tensorflow") if m in sys.modules} == frameworks_loaded
    params = est.get_params()
    assert params["hidden_layers"] == "128,64"
    assert params["dropout"] == 0.2
    twin = clone(est)
    assert twin.get_params() == params
    twin.set_params(learning_rate=0.01)
    assert twin.learning_rate == 0.01
    assert est.learning_rate != 0.01
    assert not est.__sklearn_is_fitted__()


def test_torch_estimator_defaults_to_the_cpu() -> None:
    assert TorchMLPClassifier().device == "cpu"
    assert TorchMLPRegressor().device == "cpu"


# --------------------------------------------------------------------------- estimator type

CLASSIFIERS = (TorchMLPClassifier, KerasMLPClassifier)
REGRESSORS = (TorchMLPRegressor, KerasMLPRegressor)


@pytest.mark.parametrize("cls", ESTIMATORS)
def test_estimator_type_is_reported_to_sklearn(cls: type) -> None:
    """sklearn reads the type from the tags: the mixin must precede the base.

    With ``BaseEstimator`` ahead of the mixin, ``is_classifier`` is False and an
    AUC-optimised tune scores every candidate 0 (``error_score=0.0``).
    """
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    est = cls()
    pipe = Pipeline([("scale", StandardScaler()), ("model", cls())])
    if cls in CLASSIFIERS:
        assert is_classifier(est) and not is_regressor(est)
        assert is_classifier(pipe)
    else:
        assert is_regressor(est) and not is_classifier(est)
        assert is_regressor(pipe)


class _StubProbaNet:
    """A fitted-net stand-in returning fixed two-class probabilities."""

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        p = 1.0 / (1.0 + np.exp(-X[:, 0]))
        return np.column_stack([1.0 - p, p])


@pytest.mark.parametrize("cls", CLASSIFIERS)
def test_roc_auc_scorer_accepts_a_fitted_classifier(cls: type) -> None:
    from sklearn.metrics import get_scorer

    X = pd.DataFrame({"a": np.linspace(-2, 2, 40), "b": np.zeros(40)})
    y = np.where(X["a"] > 0, "pos", "neg")
    est = cls()
    est.net_ = _StubProbaNet()
    est.classes_ = np.array(["neg", "pos"])
    est.n_features_in_ = 2
    assert get_scorer("roc_auc")(est, X, y) == pytest.approx(1.0)


def test_keras_fit_restores_the_recorded_best_weights(monkeypatch: pytest.MonkeyPatch) -> None:
    """The post-fit restore uses the callback instance handed to the wrapper."""
    restored: list[object] = []

    class _Callback:
        best_weights = None

    class _Model:
        def set_weights(self, weights: object) -> None:
            restored.append(weights)

    class _Wrapper:
        def __init__(self, *, callbacks: list[_Callback], **kwargs: object) -> None:
            self.callbacks = callbacks
            self.model_ = _Model()

        def fit(self, X: np.ndarray, y: np.ndarray, **kwargs: object) -> None:
            for callback in self.callbacks:
                callback.best_weights = ["best"]

    callback = _Callback()
    monkeypatch.setattr(KerasMLPRegressor, "_callbacks", lambda self: [callback])
    est = KerasMLPRegressor(early_stopping=False)
    X = np.zeros((10, 2), dtype=np.float32)
    y = np.zeros(10, dtype=np.float32)
    est._fit_wrapper(_Wrapper, X, y, {}, stratify=False)
    assert restored == [["best"]]
    assert callback.best_weights is None


# --------------------------------------------------------------------------- persistence


class _FakeNet:
    """Stands in for a fitted skorch / SciKeras object."""

    def __init__(self, value: int) -> None:
        self.value = value


def test_fitted_state_round_trips_without_mutating_the_estimator() -> None:
    est = TorchMLPClassifier(hidden_layers="16")
    est.net_ = _FakeNet(3)
    est.classes_ = np.array(["a", "b"])
    restored = pickle.loads(pickle.dumps(est))
    assert restored.net_.value == 3
    assert list(restored.classes_) == ["a", "b"]
    assert restored.get_params() == est.get_params()
    # Pickling must not strip the live estimator's net.
    assert isinstance(est.net_, _FakeNet)
    assert "_net_pickle_" not in est.__dict__


def _fake_framework_class(monkeypatch: pytest.MonkeyPatch, module_name: str) -> type:
    """A class pickled by reference to ``module_name``, importable until removed."""
    fake = types.ModuleType(module_name)

    class Net:
        pass

    Net.__module__ = module_name
    Net.__qualname__ = "Net"
    fake.Net = Net
    parent = module_name.split(".", 1)[0]
    if "." in module_name and parent not in sys.modules:
        monkeypatch.setitem(sys.modules, parent, types.ModuleType(parent))
    monkeypatch.setitem(sys.modules, module_name, fake)
    return Net


def _forget_fake_modules(monkeypatch: pytest.MonkeyPatch, module_name: str) -> None:
    monkeypatch.delitem(sys.modules, module_name)
    parent = module_name.split(".", 1)[0]
    module = sys.modules.get(parent)
    if module is not None and getattr(module, "__file__", None) is None:
        monkeypatch.delitem(sys.modules, parent)


@pytest.mark.parametrize(
    ("cls", "framework", "extra"),
    [
        (TorchMLPClassifier, "skorch", "deep-torch"),
        (KerasMLPRegressor, "scikeras", "deep-keras"),
    ],
)
def test_loading_without_the_extra_names_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cls: type,
    framework: str,
    extra: str,
) -> None:
    """A saved model whose framework is missing fails with the install command."""
    import joblib

    module_name = f"{framework}._pycaret_missing_extra_probe"
    net_cls = _fake_framework_class(monkeypatch, module_name)
    est = cls()
    est.net_ = net_cls()
    path = tmp_path / "model.pkl"
    joblib.dump(est, path)

    _forget_fake_modules(monkeypatch, module_name)
    with pytest.raises(ModuleNotFoundError, match=rf"pip install 'pycaret\[{extra}\]'"):
        joblib.load(path)


def test_loading_reraises_unrelated_missing_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    module_name = "_pycaret_unrelated_probe_module"
    net_cls = _fake_framework_class(monkeypatch, module_name)
    est = TorchMLPRegressor()
    est.net_ = net_cls()
    payload = pickle.dumps(est)
    monkeypatch.delitem(sys.modules, module_name)
    with pytest.raises(ModuleNotFoundError) as info:
        pickle.loads(payload)
    assert "pycaret[" not in str(info.value)


# --------------------------------------------------------------------------- export


def test_native_export_ignores_classical_and_unfitted_models(tmp_path: Path) -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    classical = Pipeline([("scale", StandardScaler()), ("lr", LogisticRegression())])
    assert find_native_export(classical) is None
    assert find_native_export(TorchMLPClassifier()) is None
    assert export_native_weights(classical, tmp_path) is None
    assert export_native_weights(KerasMLPRegressor(), tmp_path) is None
    assert list(tmp_path.iterdir()) == []
    assert "not sufficient" in NATIVE_EXPORT_WARNING


# --------------------------------------------------------------------------- availability


def test_probes_answer_without_importing(
    monkeypatch: pytest.MonkeyPatch, clean_probe_cache: None
) -> None:
    present: set[str] = set()
    monkeypatch.setattr(
        _availability.importlib.util,
        "find_spec",
        lambda name: object() if name in present else None,
    )
    assert not _availability.torch_available()
    assert not _availability.keras_available()

    _availability.torch_available.cache_clear()
    _availability.keras_available.cache_clear()
    present.update({"torch"})  # the framework without its sklearn bridge is not enough
    assert not _availability.torch_available()

    _availability.torch_available.cache_clear()
    present.update({"skorch", "keras", "scikeras"})
    assert _availability.torch_available()
    # Keras 3 cannot import without its backend.
    assert not _availability.keras_available()

    _availability.keras_available.cache_clear()
    present.add("tensorflow")
    assert _availability.keras_available()


def test_keras_probe_follows_the_configured_backend(
    monkeypatch: pytest.MonkeyPatch, clean_probe_cache: None
) -> None:
    present = {"keras", "scikeras", "jax"}
    monkeypatch.setattr(
        _availability.importlib.util,
        "find_spec",
        lambda name: object() if name in present else None,
    )
    monkeypatch.setenv("KERAS_BACKEND", "jax")
    assert _availability.keras_available()


def test_probe_treats_broken_installs_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def _broken(name: str) -> None:
        raise ValueError(f"{name}.__spec__ is None")

    monkeypatch.setattr(_availability.importlib.util, "find_spec", _broken)
    assert _availability._module_present("torch") is False


def test_missing_messages_name_the_extra() -> None:
    assert "pycaret[deep-torch]" in _availability.torch_missing_message()
    assert "pycaret[deep-keras]" in _availability.keras_missing_message()
    assert "pycaret[deep-torch]" in _availability.missing_extra_message("torch.nn")
    assert "pycaret[deep-keras]" in _availability.missing_extra_message("tensorflow")
    assert _availability.missing_extra_message("xgboost") is None
    assert _availability.missing_extra_message(None) is None


# --------------------------------------------------------------------------- catalogue


@pytest.mark.parametrize("task", SUPERVISED)
def test_catalogue_omits_deep_models_without_the_extra(
    task: TaskType, frameworks: Callable[[bool], None]
) -> None:
    frameworks(False)
    ids = {c.id for c in catalogue.model_cards(task)}
    assert ids.isdisjoint(DEEP_IDS)
    for model_id in DEEP_IDS:
        assert catalogue.model_card(task, model_id) is None
        assert catalogue.tuning_space(task, model_id) is None
    # The rest of the catalogue is untouched, sklearn's MLP included.
    assert {"lr", "rf", "mlp"} <= ids


@pytest.mark.parametrize("task", SUPERVISED)
def test_catalogue_lists_deep_models_when_the_extra_is_importable(
    task: TaskType, frameworks: Callable[[bool], None]
) -> None:
    frameworks(True)
    cards = {c.id: c for c in catalogue.model_cards(task)}
    assert set(DEEP_IDS) <= set(cards)
    assert cards["torch_mlp"].library == "torch"
    assert cards["keras_mlp"].library == "keras"
    for model_id in DEEP_IDS:
        card = cards[model_id]
        assert card.family == "Neural networks"
        assert card.is_turbo is False
        assert card.gpu_enabled is False
        assert "neural" in card.tags
        assert card.description.startswith("Multi-layer perceptron")
    # sklearn's MLP shares the family; nothing else moved into it.
    assert cards["mlp"].family == "Neural networks"
    assert cards["rf"].family == "Trees & ensembles"


@pytest.mark.parametrize("task", SUPERVISED)
@pytest.mark.parametrize("model_id", DEEP_IDS)
def test_deep_hyperparameter_cards(
    task: TaskType, model_id: str, frameworks: Callable[[bool], None]
) -> None:
    frameworks(True)
    card = catalogue.model_card(task, model_id)
    assert card is not None
    json.dumps(card.to_dict())
    params = {p.name: p for p in card.hyperparameters}

    hidden = params["hidden_layers"]
    assert hidden.kind == "enum"
    assert hidden.default == DEFAULT_HIDDEN_LAYERS
    assert DEFAULT_HIDDEN_LAYERS in (hidden.choices or [])
    assert hidden.effect is not None and hidden.effect["kind"] == "note"

    # The family-level "learning_rate" note describes sklearn's schedule enum;
    # here it is the step size and must say so.
    lr = params["learning_rate"]
    assert lr.kind == "float"
    assert lr.effect is not None and lr.effect["kind"] == "numeric"

    activation = params["activation"]
    assert activation.kind == "enum"
    assert set(activation.choices or []) <= set(ACTIVATIONS)
    assert set(activation.effect["options"]) == set(activation.choices or [])

    optimizer = params["optimizer"]
    assert optimizer.kind == "enum"
    assert set(optimizer.effect["options"]) == set(OPTIMIZERS)

    assert params["early_stopping"].kind == "bool"
    assert params["early_stopping"].effect["kind"] == "toggle"
    epochs = params["epochs"]
    assert (epochs.kind, epochs.minimum, epochs.maximum) == ("int", 5.0, 100.0)
    assert params["dropout"].kind == "float"
    assert params["validation_fraction"].effect["condition"] == "early_stopping is on"
    # Shared vocabulary: weight decay on both backends, unset by default.
    assert params["weight_decay"].kind == "float"
    assert params["weight_decay"].default is None
    assert "0.01" in optimizer.effect["options"]["adamw"]
    # Only torch picks a device, and a default run trains on the CPU.
    assert ("device" in params) == (model_id == "torch_mlp")
    if model_id == "torch_mlp":
        assert params["device"].default == "cpu"

    # Every searched knob is explained, and no plumbing leaks into the form.
    searched = [p for p in card.hyperparameters if p.group == "Search space"]
    assert searched and all(p.description for p in searched)
    assert "random_state" not in params and "verbose" not in params


@pytest.mark.parametrize("task", SUPERVISED)
@pytest.mark.parametrize(
    ("gpu_param", "device"), [(False, "cpu"), (True, "auto"), ("force", "cuda")]
)
def test_torch_container_honours_the_experiment_gpu_setting(
    task: TaskType, gpu_param: object, device: str, frameworks: Callable[[bool], None]
) -> None:
    frameworks(True)
    context = catalogue._CatalogueContext()
    context.gpu_param = gpu_param
    module = catalogue._registry_module(task)
    container = module.get_all_model_containers(context, False)["torch_mlp"]
    assert container.args["device"] == device
    assert container.is_gpu_enabled is bool(gpu_param)


@pytest.mark.parametrize("task", SUPERVISED)
def test_tuning_space_covers_the_shared_grid(
    task: TaskType, frameworks: Callable[[bool], None]
) -> None:
    frameworks(True)
    space = catalogue.tuning_space(task, "keras_mlp", fixed=["epochs"])
    assert space is not None
    assert "epochs" not in space["params"]
    assert {"hidden_layers", "learning_rate", "dropout", "optimizer"} <= set(space["params"])
    assert space["grid_sizes"]["hidden_layers"] == 5


# --------------------------------------------------------------------------- real fits


def _classification_data() -> tuple[pd.DataFrame, np.ndarray]:
    rng = np.random.default_rng(0)
    X = pd.DataFrame(rng.normal(size=(90, 4)), columns=list("abcd"))
    y = np.where(X["a"] + X["b"] > 0, "yes", np.where(X["c"] > 0.5, "maybe", "no"))
    return X, y


def _regression_data() -> tuple[pd.DataFrame, np.ndarray]:
    rng = np.random.default_rng(1)
    X = pd.DataFrame(rng.normal(size=(80, 3)), columns=list("abc"))
    y = 2.0 * X["a"].to_numpy() - X["b"].to_numpy() + rng.normal(scale=0.1, size=80)
    return X, y


_FAST = {"hidden_layers": "16", "epochs": 3, "batch_size": 16, "random_state": 0}


@pytest.mark.parametrize(
    ("module", "bridge", "clf_cls", "reg_cls", "suffix"),
    [
        ("torch", "skorch", TorchMLPClassifier, TorchMLPRegressor, ".pth"),
        ("keras", "scikeras", KerasMLPClassifier, KerasMLPRegressor, ".keras"),
    ],
)
def test_real_fit_predict_and_export(
    module: str,
    bridge: str,
    clf_cls: type,
    reg_cls: type,
    suffix: str,
    tmp_path: Path,
) -> None:
    _require_frameworks(module, bridge)
    import joblib

    X, y = _classification_data()
    clf = clf_cls(**_FAST).fit(X, y)
    labels = clf.predict(X)
    assert set(labels) <= set(y)
    proba = clf.predict_proba(X)
    assert proba.shape == (len(X), 3)
    np.testing.assert_allclose(proba.sum(axis=1), 1.0, rtol=1e-4)
    assert list(clf.classes_) == sorted(set(y))

    reloaded = joblib.load(joblib.dump(clf, tmp_path / "clf.joblib")[0])
    np.testing.assert_array_equal(reloaded.predict(X), labels)

    written = export_native_weights(clf, tmp_path / "native")
    assert written is not None and written.suffix == suffix and written.exists()

    Xr, yr = _regression_data()
    reg = reg_cls(**_FAST, early_stopping=False).fit(Xr, yr)
    assert reg.predict(Xr).shape == (len(Xr),)


@pytest.mark.parametrize(
    ("module", "bridge", "clf_cls"),
    [("torch", "skorch", TorchMLPClassifier), ("keras", "scikeras", KerasMLPClassifier)],
)
def test_real_fit_binary_classification(module: str, bridge: str, clf_cls: type) -> None:
    """Two classes: softmax over 2 units (keras) and the label round trip."""
    _require_frameworks(module, bridge)
    X, _ = _classification_data()
    y = np.where(X["a"] > 0, "pos", "neg")
    # adamw with its default decay, early stopping on a stratified hold-out.
    clf = clf_cls(**_FAST, optimizer="adamw", early_stopping_patience=1).fit(X, y)
    proba = clf.predict_proba(X)
    assert proba.shape == (len(X), 2)
    np.testing.assert_allclose(proba.sum(axis=1), 1.0, rtol=1e-4)
    assert list(clf.classes_) == ["neg", "pos"]
    assert set(clf.predict(X)) <= {"neg", "pos"}


@pytest.mark.parametrize(
    ("module", "bridge", "clf_cls"),
    [("torch", "skorch", TorchMLPClassifier), ("keras", "scikeras", KerasMLPClassifier)],
)
def test_real_fit_survives_a_singleton_class(module: str, bridge: str, clf_cls: type) -> None:
    """The stratified hold-out falls back instead of failing the trial."""
    _require_frameworks(module, bridge)
    X, _ = _classification_data()
    y = np.array(["a"] * 45 + ["b"] * 44 + ["c"])
    clf = clf_cls(**_FAST).fit(X, y)
    assert clf.predict_proba(X).shape == (len(X), 3)


def test_real_keras_fit_ends_on_the_best_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    """SciKeras uses our EarlyStopping instance, and its best weights are restored.

    Patience is larger than ``epochs`` so early stopping never fires: that is
    the case where some Keras versions would keep the last epoch.
    """
    _require_frameworks("keras", "scikeras")
    import keras

    holder: list[list[object]] = []
    original = KerasMLPRegressor._callbacks

    def _spy(self: KerasMLPRegressor) -> list[object]:
        callbacks = original(self)
        holder.append(callbacks)
        return callbacks

    set_calls: list[list[np.ndarray]] = []
    original_set = keras.Model.set_weights

    def _record(self: object, weights: list[np.ndarray]) -> None:
        set_calls.append([np.array(w) for w in weights])
        original_set(self, weights)

    monkeypatch.setattr(KerasMLPRegressor, "_callbacks", _spy)
    monkeypatch.setattr(keras.Model, "set_weights", _record)

    Xr, yr = _regression_data()
    reg = KerasMLPRegressor(
        hidden_layers="16",
        epochs=6,
        batch_size=16,
        learning_rate=0.05,
        early_stopping_patience=50,
        random_state=0,
    ).fit(Xr, yr)

    (callback,) = holder[0]
    # Keras attached our instance to the trained model: SciKeras did not copy it.
    assert callback.model is reg.net_.model_
    # Our restore ran (it clears the copy afterwards) and the model ends on it.
    assert callback.best_weights is None
    assert set_calls, "best weights were never restored"
    for final, best in zip(reg.net_.model_.get_weights(), set_calls[-1], strict=True):
        np.testing.assert_array_equal(final, best)


@pytest.mark.slow
def test_create_model_with_torch_mlp_end_to_end() -> None:
    _require_frameworks("torch", "skorch")
    from pycaret.tasks import ClassificationExperiment

    X, y = _classification_data()
    df = X.assign(target=y)
    exp = ClassificationExperiment(target="target", session_id=0, n_jobs=1, fold=2).fit(df)
    result = exp.create_model("torch_mlp", epochs=3, hidden_layers="16")
    name, step = result.pipeline.steps[-1]
    assert name == "torch_mlp"
    assert isinstance(step, TorchMLPClassifier)
    assert step.hidden_layers == "16"
