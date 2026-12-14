"""Automatic logging for common training libraries.

``autolog()`` wraps the libraries' own entry points (``fit`` / ``train``) or injects
a callback into them, using nothing but those libraries' public classes. Every
library is imported only inside its own ``_enable_*`` function, and only when it
is installed. ``autolog(disable=True)`` puts every original back.

Logging must never break training: every logging step is wrapped, and a failure
is reported once (``warnings.warn`` unless ``silent=True``) and then ignored.
"""

from __future__ import annotations

import contextlib
import functools
import importlib
import importlib.util
import logging
import math
import sys
import threading
import warnings
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from mlflow_es.tracking import _fluent as fluent

logger = logging.getLogger("mlflow_es.tracking")

LIBRARIES = ("sklearn", "xgboost", "lightgbm", "catboost", "lightning", "keras", "transformers")
_ALIASES = {"pytorch_lightning": "lightning", "pytorch-lightning": "lightning", "tensorflow": "keras"}
MAX_GRID_CHILDREN = 50
_MAX_SCORE_ROWS = 200_000


@dataclass
class _Config:
    enabled: bool = False
    log_models: bool = True
    log_input_examples: bool = False
    silent: bool = False
    log_every_n_steps: int | None = None


_cfg = _Config()
_tls = threading.local()
_patches: dict[str, list[tuple[Any, str, Any, bool]]] = {}
_warned: set[str] = set()
_callback_classes: dict[tuple[str, int], type] = {}


# ----------------------------------------------------------------- utilities


def _warn(key: str, message: str) -> None:
    if key in _warned:
        return
    _warned.add(key)
    logger.warning("autolog: %s", message)
    if not _cfg.silent:
        warnings.warn(f"mlflow_es autolog: {message}", RuntimeWarning, stacklevel=3)


def _safe(label: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Call ``fn``; a failure is reported once and swallowed (returns ``None``)."""
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - never break the user's training
        _warn(label, f"{label} failed and was skipped ({type(exc).__name__}: {exc})")
        return None


def _num(value: Any) -> float | None:
    try:
        if hasattr(value, "item"):
            value = value.item()
        number = float(value)
    except Exception:  # noqa: BLE001
        return None
    return number if math.isfinite(number) else None


def _flat(params: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    """Flatten nested dicts to ``a.b`` keys and stringify values (the client truncates)."""
    out: dict[str, str] = {}
    for k, v in params.items():
        key = f"{prefix}{k}"
        if isinstance(v, Mapping):
            out.update(_flat(v, f"{key}."))
        else:
            out[key[:250]] = str(v)
    return out


def _log_params(run: Any, params: Mapping[str, Any], prefix: str = "") -> None:
    flat = _flat(params, prefix)
    if flat:
        run.log_params(flat)


def _log_metrics(run: Any, metrics: Mapping[str, Any], step: int = 0) -> None:
    clean = {k: n for k, v in metrics.items() if (n := _num(v)) is not None}
    if clean:
        run.log_metrics(clean, step=step)


def _log_series(run: Any, series: Mapping[str, Any], key_fmt: str = "{set}-{metric}") -> None:
    """``{set: {metric: [v0, v1, ...]}}`` -> one point per iteration."""
    for dataset, metrics in series.items():
        for metric, values in metrics.items():
            key = key_fmt.format(set=dataset, metric=metric)
            for step, v in enumerate(values):
                if isinstance(v, (tuple, list)) and v:
                    v = v[0]
                n = _num(v)
                if n is not None:
                    run.log_metric(key, n, step=step)


def _head(x: Any, rows: int = 5) -> Any:
    if x is None:
        return None
    if hasattr(x, "head") and hasattr(x, "columns"):
        return x.head(rows)
    if hasattr(x, "shape") and hasattr(x, "dtype"):
        return x[:rows]
    return None


def _log_model(run: Any, model: Any, flavor: str | None = None, sample: Any = None) -> None:
    if not _cfg.log_models:
        return
    head = _head(sample)
    kwargs: dict[str, Any] = {}
    if head is not None:
        kwargs["input_example" if _cfg.log_input_examples else "sample_input"] = head
    run.client.log_model(
        model, "model", run_id=run.id, experiment_id=run.experiment_id, flavor=flavor, **kwargs
    )


def _status_for(exc: BaseException) -> str:
    return "failed" if isinstance(exc, Exception) else "cancelled"


@contextlib.contextmanager
def _inside() -> Iterator[None]:
    """Re-entrancy guard: a fit that calls other fits creates one run, not many."""
    _tls.depth = getattr(_tls, "depth", 0) + 1
    try:
        yield
    finally:
        _tls.depth -= 1


def _busy() -> bool:
    return getattr(_tls, "depth", 0) > 0 or not _cfg.enabled


@contextlib.contextmanager
def _run_scope(name: str | None = None) -> Iterator[Any]:
    """Yield the active run, or start one and end it afterwards (``None`` if it cannot start)."""
    run = fluent.active_run()
    owned = False
    if run is None:
        try:
            run = fluent.start_run(run_name=name)
            owned = True
        except Exception as exc:  # noqa: BLE001
            _warn("start_run", f"could not start a run, training continues unlogged ({exc})")
            run = None
    try:
        yield run
    except BaseException as exc:
        if owned:
            _safe("end_run", run.end, _status_for(exc), raise_errors=False)
        raise
    else:
        if owned:
            _safe("end_run", run.end, "succeeded")


# ------------------------------------------------------------------- patching


def _patch(lib: str, owner: Any, name: str, factory: Callable[[Any], Callable[..., Any]]) -> None:
    original = getattr(owner, name)
    had_own = name in vars(owner)
    raw = vars(owner)[name] if had_own else original  # put back exactly what was there
    wrapper = factory(original)
    wrapper.__mlflow_es_original__ = original  # type: ignore[attr-defined]
    setattr(owner, name, wrapper)
    _patches.setdefault(lib, []).append((owner, name, raw, had_own))


def _unpatch(lib: str) -> None:
    for owner, name, original, had_own in reversed(_patches.pop(lib, [])):
        try:
            if had_own:
                setattr(owner, name, original)
            else:
                delattr(owner, name)
        except (AttributeError, TypeError):  # pragma: no cover
            pass


def is_patched(lib: str) -> bool:
    return bool(_patches.get(lib))


def _available(name: str) -> bool:
    if name in sys.modules:
        return sys.modules[name] is not None  # ``None`` marks a blocked import
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _fit_wrapper(
    before: Callable[[Any, Any, tuple, dict], None],
    after: Callable[[Any, Any, Any, tuple, dict], None],
    name_of: Callable[[Any], str | None] = lambda self: type(self).__name__,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Factory of wrappers for ``fit``-like methods: run scope + before/after hooks."""

    def factory(original: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(original)
        def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
            if _busy():
                return original(self, *args, **kwargs)
            with _inside(), _run_scope(name_of(self)) as run:
                if run is None:
                    return original(self, *args, **kwargs)
                _safe("log params", before, run, self, args, kwargs)
                result = original(self, *args, **kwargs)
                _safe("log results", after, run, self, result, args, kwargs)
                return result

        return wrapped

    return factory


# -------------------------------------------------------------------- sklearn


def _arg(args: tuple, kwargs: dict, pos: int, name: str) -> Any:
    return args[pos] if len(args) > pos else kwargs.get(name)


def _sk_before(run: Any, est: Any, args: tuple, kwargs: dict) -> None:
    run.set_tag("estimator", type(est).__name__)
    _log_params(run, est.get_params(deep=False))


def _sk_train_metrics(est: Any, x: Any, y: Any) -> dict[str, float]:
    from sklearn import metrics as skm
    from sklearn.base import is_classifier, is_regressor

    if x is None or y is None:
        return {}
    try:
        if len(x) > _MAX_SCORE_ROWS:
            x, y = x[:_MAX_SCORE_ROWS], y[:_MAX_SCORE_ROWS]
    except TypeError:
        pass
    pred = est.predict(x)
    if is_classifier(est):
        return {
            "training_accuracy_score": skm.accuracy_score(y, pred),
            "training_precision_score": skm.precision_score(y, pred, average="weighted", zero_division=0),
            "training_recall_score": skm.recall_score(y, pred, average="weighted", zero_division=0),
            "training_f1_score": skm.f1_score(y, pred, average="weighted", zero_division=0),
        }
    if is_regressor(est):
        mse = skm.mean_squared_error(y, pred)
        return {
            "training_mse": mse,
            "training_rmse": math.sqrt(mse),
            "training_mae": skm.mean_absolute_error(y, pred),
            "training_r2_score": skm.r2_score(y, pred),
        }
    return {}


def _sk_search_children(run: Any, est: Any) -> None:
    res = est.cv_results_
    n = min(len(res["params"]), MAX_GRID_CHILDREN)
    for i in range(n):
        child = fluent.start_run(
            run_name=f"candidate-{i}",
            nested=True,
            params=_flat(res["params"][i]),
            tags={"autolog": "search-candidate", "candidate_rank": res["rank_test_score"][i]},
        )
        try:
            _log_metrics(
                child,
                {
                    "mean_test_score": res["mean_test_score"][i],
                    "std_test_score": res["std_test_score"][i],
                },
            )
        finally:
            _safe("end child run", child.end)


def _sk_after(run: Any, est: Any, result: Any, args: tuple, kwargs: dict) -> None:
    x, y = _arg(args, kwargs, 0, "X"), _arg(args, kwargs, 1, "y")
    _safe("training metrics", lambda: _log_metrics(run, _sk_train_metrics(est, x, y)))
    if hasattr(est, "cv_results_") and hasattr(est, "best_params_"):
        _log_params(run, est.best_params_, "best_")
        _log_metrics(run, {"best_score": getattr(est, "best_score_", None)})
        _safe("search candidates", _sk_search_children, run, est)
    _safe("log model", _log_model, run, est, "sklearn", x)


def _enable_sklearn() -> None:
    from sklearn.base import BaseEstimator
    from sklearn.model_selection import GridSearchCV, RandomizedSearchCV
    from sklearn.pipeline import Pipeline
    from sklearn.utils import all_estimators

    classes: list[type] = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        classes.extend(cls for _, cls in all_estimators())
    for extra in (Pipeline, GridSearchCV, RandomizedSearchCV):
        # Newer scikit-learn defines ``fit`` on a base class (``BaseSearchCV``), not on
        # the public class; patch the class that owns it or the folds each log a run.
        owner = next((c for c in extra.__mro__ if "fit" in vars(c)), extra)
        if owner not in classes:
            classes.append(owner)
    factory = _fit_wrapper(_sk_before, _sk_after)
    for cls in classes:
        if isinstance(cls, type) and issubclass(cls, BaseEstimator) and "fit" in vars(cls):
            _patch("sklearn", cls, "fit", factory)


# -------------------------------------------------------------------- xgboost


def _xgb_callback(run: Any) -> Any:
    from xgboost.callback import TrainingCallback

    class MlflowEsCallback(TrainingCallback):
        def after_iteration(self, model: Any, epoch: int, evals_log: Mapping[str, Any]) -> bool:
            def log() -> None:
                for data, metrics in evals_log.items():
                    for metric, values in metrics.items():
                        v = values[-1]
                        v = v[0] if isinstance(v, (tuple, list)) else v
                        n = _num(v)
                        if n is not None:
                            run.log_metric(f"{data}-{metric}", n, step=epoch)

            _safe("xgboost metrics", log)
            return False

    return MlflowEsCallback()


def _xgb_train_factory(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def train(*args: Any, **kwargs: Any) -> Any:
        if _busy():
            return original(*args, **kwargs)
        with _inside(), _run_scope() as run:
            if run is None:
                return original(*args, **kwargs)
            params = _arg(args, kwargs, 0, "params") or {}
            _safe("log params", _log_params, run, params)
            rounds = _arg(args, kwargs, 2, "num_boost_round")
            if rounds is not None:
                _safe("log params", run.log_param, "num_boost_round", rounds)
            if len(args) <= 11:
                cb = _safe("xgboost callback", _xgb_callback, run)
                if cb is not None:
                    kwargs["callbacks"] = [*(kwargs.get("callbacks") or []), cb]
            booster = original(*args, **kwargs)
            best = getattr(booster, "best_iteration", None)
            _safe("log results", _log_metrics, run, {"best_iteration": best})
            _safe("log model", _log_model, run, booster, "xgboost")
            return booster

    return train


def _estimator_after(series_attr: str, best_attr: str, flavor: str) -> Callable[..., None]:
    def value(est: Any, attr: str) -> Any:
        try:
            v = getattr(est, attr, None)
            return v() if callable(v) else v
        except Exception:  # noqa: BLE001 - e.g. no eval set was given
            return None

    def after(run: Any, est: Any, result: Any, args: tuple, kwargs: dict) -> None:
        raw = value(est, series_attr)
        if raw:
            _safe("log history", _log_series, run, raw)
        _safe("log results", _log_metrics, run, {"best_iteration": value(est, best_attr)})
        _safe("log model", _log_model, run, est, flavor, _arg(args, kwargs, 0, "X"))

    return after


def _params_before(run: Any, est: Any, args: tuple, kwargs: dict) -> None:
    _log_params(run, est.get_params())


def _enable_xgboost() -> None:
    import xgboost

    _patch("xgboost", xgboost, "train", _xgb_train_factory)
    factory = _fit_wrapper(_params_before, _estimator_after("evals_result", "best_iteration", "xgboost"))
    for name in ("XGBModel", "XGBClassifier", "XGBRegressor", "XGBRanker", "XGBRFClassifier", "XGBRFRegressor"):
        cls = getattr(xgboost, name, None)
        if cls is not None and "fit" in vars(cls):
            _patch("xgboost", cls, "fit", factory)


# ------------------------------------------------------------------- lightgbm


def _lgb_train_factory(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def train(*args: Any, **kwargs: Any) -> Any:
        if _busy():
            return original(*args, **kwargs)
        with _inside(), _run_scope() as run:
            if run is None:
                return original(*args, **kwargs)
            _safe("log params", _log_params, run, _arg(args, kwargs, 0, "params") or {})
            rounds = _arg(args, kwargs, 2, "num_boost_round")
            if rounds is not None:
                _safe("log params", run.log_param, "num_boost_round", rounds)

            def callback(env: Any) -> None:
                def log() -> None:
                    for item in env.evaluation_result_list or []:
                        n = _num(item[2])
                        if n is not None:
                            run.log_metric(f"{item[0]}-{item[1]}", n, step=env.iteration)

                _safe("lightgbm metrics", log)

            callback.order = 30  # type: ignore[attr-defined]
            kwargs["callbacks"] = [*(kwargs.get("callbacks") or []), callback]
            booster = original(*args, **kwargs)
            best = getattr(booster, "best_iteration", None)
            _safe("log results", _log_metrics, run, {"best_iteration": best} if best else {})
            _safe("log model", _log_model, run, booster, "lightgbm")
            return booster

    return train


def _enable_lightgbm() -> None:
    import lightgbm

    _patch("lightgbm", lightgbm, "train", _lgb_train_factory)
    factory = _fit_wrapper(_params_before, _estimator_after("evals_result_", "best_iteration_", "lightgbm"))
    for name in ("LGBMModel", "LGBMClassifier", "LGBMRegressor", "LGBMRanker"):
        cls = getattr(lightgbm, name, None)
        if cls is not None and "fit" in vars(cls):
            _patch("lightgbm", cls, "fit", factory)


# ------------------------------------------------------------------- catboost


def _enable_catboost() -> None:
    import catboost

    factory = _fit_wrapper(
        _params_before, _estimator_after("get_evals_result", "get_best_iteration", "catboost")
    )
    for name in ("CatBoost", "CatBoostClassifier", "CatBoostRegressor", "CatBoostRanker"):
        cls = getattr(catboost, name, None)
        if cls is not None and "fit" in vars(cls):
            _patch("catboost", cls, "fit", factory)


# ------------------------------------------------------------------ lightning


def _make_lightning_callback(base: type) -> type:
    key = ("lightning", id(base))
    if key in _callback_classes:
        return _callback_classes[key]

    class MlflowEsLightningCallback(base):  # type: ignore[misc, valid-type]
        def __init__(self) -> None:
            super().__init__()
            self._seen: dict[str, tuple[int, float]] = {}

        def on_fit_start(self, trainer: Any, pl_module: Any) -> None:
            def log() -> None:
                run = fluent.active_run()
                if run is None:
                    return
                hp = getattr(pl_module, "hparams", None)
                if hp:
                    _log_params(run, dict(hp))
                extra = {
                    k: getattr(trainer, k, None) for k in ("max_epochs", "max_steps", "accumulate_grad_batches")
                }
                _log_params(run, {k: v for k, v in extra.items() if v is not None})

            _safe("lightning params", log)

        def _log(self, trainer: Any) -> None:
            run = fluent.active_run()
            if run is None:
                return
            step = int(getattr(trainer, "current_epoch", 0))
            fresh = {}
            for k, v in dict(getattr(trainer, "callback_metrics", {})).items():
                n = _num(v)
                if n is not None and self._seen.get(k) != (step, n):
                    self._seen[k] = (step, n)
                    fresh[k] = n
            if fresh:
                run.log_metrics(fresh, step=step)

        def on_validation_epoch_end(self, trainer: Any, pl_module: Any) -> None:
            if not getattr(trainer, "sanity_checking", False):
                _safe("lightning metrics", self._log, trainer)

        def on_train_epoch_end(self, trainer: Any, pl_module: Any) -> None:
            _safe("lightning metrics", self._log, trainer)

    _callback_classes[key] = MlflowEsLightningCallback
    return MlflowEsLightningCallback


def _enable_lightning() -> None:
    found = False
    for modname in ("lightning.pytorch", "pytorch_lightning"):
        if not _available(modname.split(".")[0]):
            continue
        try:
            mod = importlib.import_module(modname)
        except ImportError:
            continue
        found = True
        callback_cls = _make_lightning_callback(mod.Callback)

        def init_factory(original: Callable[..., Any], callback_cls: type = callback_cls) -> Callable[..., Any]:
            @functools.wraps(original)
            def __init__(self: Any, *args: Any, **kwargs: Any) -> None:  # noqa: N807
                if _cfg.enabled:
                    cbs = kwargs.get("callbacks")
                    cbs = [] if cbs is None else list(cbs) if isinstance(cbs, (list, tuple)) else [cbs]
                    if not any(isinstance(c, callback_cls) for c in cbs):
                        cbs.append(callback_cls())
                    kwargs["callbacks"] = cbs
                original(self, *args, **kwargs)

            return __init__

        def fit_factory(original: Callable[..., Any]) -> Callable[..., Any]:
            @functools.wraps(original)
            def fit(self: Any, model: Any, *args: Any, **kwargs: Any) -> Any:
                if _busy():
                    return original(self, model, *args, **kwargs)
                with _inside(), _run_scope() as run:
                    result = original(self, model, *args, **kwargs)
                    if run is not None:
                        _safe("log model", _log_model, run, model, "torch")
                    return result

            return fit

        _patch("lightning", mod.Trainer, "__init__", init_factory)
        _patch("lightning", mod.Trainer, "fit", fit_factory)
    if not found:
        raise ImportError("lightning / pytorch_lightning could not be imported")


# ---------------------------------------------------------------------- keras


def _make_keras_callback(base: type) -> type:
    key = ("keras", id(base))
    if key in _callback_classes:
        return _callback_classes[key]

    class MlflowEsKerasCallback(base):  # type: ignore[misc, valid-type]
        def __init__(self) -> None:
            super().__init__()
            self._batches = 0

        def on_train_begin(self, logs: Any = None) -> None:
            def log() -> None:
                run = fluent.active_run()
                if run is None:
                    return
                model = self.model
                info: dict[str, Any] = {}
                try:
                    info["model.params_count"] = model.count_params()
                except Exception:  # noqa: BLE001 - not built yet
                    pass
                for k, v in dict(getattr(self, "params", None) or {}).items():
                    if isinstance(v, (int, float, str, bool)):
                        info[f"fit.{k}"] = v
                opt = getattr(model, "optimizer", None)
                if opt is not None:
                    info["optimizer.name"] = type(opt).__name__
                    for k, v in dict(opt.get_config()).items():
                        if isinstance(v, (int, float, str, bool)):
                            info[f"optimizer.{k}"] = v
                _log_params(run, info)

            _safe("keras params", log)

        def on_epoch_end(self, epoch: int, logs: Any = None) -> None:
            run = fluent.active_run()
            if run is not None and logs:
                _safe("keras metrics", _log_metrics, run, logs, int(epoch))

        def on_train_batch_end(self, batch: int, logs: Any = None) -> None:
            every = _cfg.log_every_n_steps
            self._batches += 1
            if every and self._batches % every == 0 and logs:
                run = fluent.active_run()
                if run is not None:
                    _safe(
                        "keras batch metrics",
                        _log_metrics,
                        run,
                        {f"batch_{k}": v for k, v in logs.items()},
                        self._batches,
                    )

    _callback_classes[key] = MlflowEsKerasCallback
    return MlflowEsKerasCallback


def _keras_targets() -> list[tuple[type, type]]:
    """``(Model class, Callback base)`` of keras 3 and, when loaded, legacy tf.keras."""
    out: list[tuple[type, type]] = []
    if _available("keras"):
        keras = importlib.import_module("keras")
        out.append((keras.Model, keras.callbacks.Callback))
    tf = sys.modules.get("tensorflow")  # never import TensorFlow just to patch it
    tfk = getattr(tf, "keras", None)
    model = getattr(tfk, "Model", None)
    if model is not None and all(model is not m for m, _ in out):
        out.append((model, tfk.callbacks.Callback))
    if not out:
        raise ImportError("keras is not installed")
    return out


def _enable_keras() -> None:
    for model_cls, base in _keras_targets():
        callback_cls = _make_keras_callback(base)

        def fit_factory(original: Callable[..., Any], callback_cls: type = callback_cls) -> Callable[..., Any]:
            @functools.wraps(original)
            def fit(self: Any, *args: Any, **kwargs: Any) -> Any:
                if _busy():
                    return original(self, *args, **kwargs)
                with _inside(), _run_scope() as run:
                    if run is None:
                        return original(self, *args, **kwargs)
                    cbs = kwargs.get("callbacks")
                    if len(args) <= 5 and (cbs is None or isinstance(cbs, (list, tuple))):
                        cb = _safe("keras callback", callback_cls)
                        if cb is not None:
                            kwargs["callbacks"] = [*(cbs or []), cb]
                    history = original(self, *args, **kwargs)
                    _safe("log model", _log_model, run, self, "keras")
                    return history

            return fit

        _patch("keras", model_cls, "fit", fit_factory)


# --------------------------------------------------------------- transformers


def _make_hf_callback(base: type) -> type:
    key = ("transformers", id(base))
    if key in _callback_classes:
        return _callback_classes[key]

    class MlflowEsTrainerCallback(base):  # type: ignore[misc, valid-type]
        def on_train_begin(self, args: Any, state: Any, control: Any, **kwargs: Any) -> None:
            def log() -> None:
                run = fluent.active_run()
                if run is None:
                    return
                info = {
                    k: v for k, v in args.to_dict().items() if isinstance(v, (int, float, str, bool))
                }
                info["max_steps"] = getattr(state, "max_steps", None)
                model = kwargs.get("model")
                if model is not None and hasattr(model, "num_parameters"):
                    info["model.num_parameters"] = model.num_parameters()
                _log_params(run, {k: v for k, v in info.items() if v is not None}, "")

            _safe("transformers params", log)

        def on_log(self, args: Any, state: Any, control: Any, logs: Any = None, **kwargs: Any) -> None:
            run = fluent.active_run()
            if run is not None and logs:
                _safe("transformers metrics", _log_metrics, run, logs, int(state.global_step))

    _callback_classes[key] = MlflowEsTrainerCallback
    return MlflowEsTrainerCallback


def _enable_transformers() -> None:
    import transformers

    callback_cls = _make_hf_callback(transformers.TrainerCallback)

    def init_factory(original: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(original)
        def __init__(self: Any, *args: Any, **kwargs: Any) -> None:  # noqa: N807
            original(self, *args, **kwargs)
            if _cfg.enabled:
                _safe("transformers callback", self.add_callback, callback_cls())

        return __init__

    def train_factory(original: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(original)
        def train(self: Any, *args: Any, **kwargs: Any) -> Any:
            if _busy():
                return original(self, *args, **kwargs)
            with _inside(), _run_scope() as run:
                result = original(self, *args, **kwargs)
                if run is not None:
                    _safe("log model", _log_model, run, getattr(self, "model", None), "transformers")
                return result

        return train

    _patch("transformers", transformers.Trainer, "__init__", init_factory)
    _patch("transformers", transformers.Trainer, "train", train_factory)


# ------------------------------------------------------------------ public API

_ENABLERS: dict[str, tuple[Callable[[], None], Callable[[], bool]]] = {
    "sklearn": (_enable_sklearn, lambda: _available("sklearn")),
    "xgboost": (_enable_xgboost, lambda: _available("xgboost")),
    "lightgbm": (_enable_lightgbm, lambda: _available("lightgbm")),
    "catboost": (_enable_catboost, lambda: _available("catboost")),
    "lightning": (
        _enable_lightning,
        lambda: _available("lightning") or _available("pytorch_lightning"),
    ),
    "keras": (_enable_keras, lambda: _available("keras") or _available("tensorflow")),
    "transformers": (_enable_transformers, lambda: _available("transformers")),
}


def autolog(
    libraries: list[str] | tuple[str, ...] | None = None,
    *,
    log_models: bool = True,
    log_input_examples: bool = False,
    silent: bool = False,
    disable: bool = False,
    log_every_n_steps: int | None = None,
) -> list[str]:
    """Log params, metrics and models of supported libraries without code changes.

    Parameters
    ----------
    libraries
        Subset of ``sklearn xgboost lightgbm catboost lightning keras transformers``;
        default every one that is installed. Libraries are imported only if installed
        (TensorFlow's ``tf.keras`` is patched only if you already imported it).
    log_models
        Store the trained model as a logged model.
    log_input_examples
        Also store the first rows of the training data as the model's input example.
    silent
        No ``warnings.warn`` when a logging step fails (it is still logged).
    disable
        Restore every original function and stop logging.
    log_every_n_steps
        Keras only: also log batch-level metrics every N batches.

    Returns
    -------
    list of str
        Libraries that are patched after the call.
    """
    names = [_ALIASES.get(x, x) for x in (libraries or LIBRARIES)]
    unknown = [n for n in names if n not in _ENABLERS]
    if unknown:
        raise ValueError(f"unknown libraries {unknown}; choose from {list(LIBRARIES)}")
    if disable:
        for name in names:
            _unpatch(name)
        if not any(_patches.values()):
            _cfg.enabled = False
        return [n for n in LIBRARIES if is_patched(n)]
    _cfg.enabled = True
    _cfg.log_models = log_models
    _cfg.log_input_examples = log_input_examples
    _cfg.silent = silent
    _cfg.log_every_n_steps = log_every_n_steps
    for name in names:
        enable, available = _ENABLERS[name]
        if is_patched(name) or not available():
            continue
        try:
            enable()
        except Exception as exc:  # noqa: BLE001 - a broken install must not break import of user code
            _unpatch(name)
            _warn(f"enable {name}", f"could not enable {name} ({type(exc).__name__}: {exc})")
    return [n for n in LIBRARIES if is_patched(n)]
