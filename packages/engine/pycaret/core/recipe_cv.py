"""Recipes inside cross-validation.

A *recipe* is the preprocessing that goes before a model. Anything a recipe
learns (a target encoding, a scaler's mean, an imputer's median, which
features to keep) must be learned on a fold's training rows only, otherwise
the validation rows leak into it and the score is optimistic. So every verb
that cross-validates works on the **raw** training rows and refits the recipe
in each fold.

Refitting it for every candidate of a search would be slow and pointless (the
recipe does not depend on the model's hyperparameters), so
:class:`CachedRecipe` remembers, in a bounded in-memory :class:`FoldCache`,
what the recipe produced for a given set of rows. The cache only exists while
training: :func:`materialise` takes it out of everything that is returned or
saved.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
import weakref
from collections import OrderedDict
from copy import copy, deepcopy
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin, clone
from sklearn.pipeline import Pipeline

#: Step names of a training-time member pipeline.
RECIPE_STEP = "recipe"
MODEL_STEP = "model"

#: Transformed fold frames kept in memory per experiment.
MAX_CACHE_BYTES = 256 * 1024 * 1024
#: Budget of a cache recreated inside a worker process. With ``n_jobs=-1`` every
#: loky worker holds one, so the sum stays bounded.
WORKER_CACHE_BYTES = 48 * 1024 * 1024


# ------------------------------------------------------------------- cache

_LIVE: weakref.WeakValueDictionary[str, FoldCache] = weakref.WeakValueDictionary()
# Caches recreated in a worker process, kept between its tasks (the most recent one).
_RECREATED: OrderedDict[str, FoldCache] = OrderedDict()
_LOCK = threading.Lock()


def _cache_for(token: str) -> FoldCache:
    with _LOCK:
        cache = _LIVE.get(token)
        if cache is None:
            cache = FoldCache(token=token, max_bytes=WORKER_CACHE_BYTES)
            _RECREATED[token] = cache
            while len(_RECREATED) > 1:
                _RECREATED.popitem(last=False)
        return cache


class FoldCache:
    """Bounded, thread-safe store of recipe results, keyed by rows.

    Copying returns the same object (so ``sklearn.clone`` of an estimator that
    holds it keeps sharing it); pickling only carries its identity, so another
    process starts with an empty one.
    """

    def __init__(self, *, max_bytes: int = MAX_CACHE_BYTES, token: str | None = None) -> None:
        self.max_bytes = max_bytes
        self.token = token or uuid.uuid4().hex
        self._items: OrderedDict[Any, tuple[Any, int]] = OrderedDict()
        self._pinned: dict[Any, Any] = {}
        self._bytes = 0
        self._lock = threading.Lock()
        _LIVE[self.token] = self

    def get(self, key: Any) -> Any:
        with self._lock:
            if key in self._pinned:
                return self._pinned[key]
            hit = self._items.get(key)
            if hit is None:
                return None
            self._items.move_to_end(key)
            return hit[0]

    def put(self, key: Any, value: Any, size: int) -> None:
        if size > self.max_bytes:
            return
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= old[1]
            self._items[key] = (value, size)
            self._bytes += size
            while self._bytes > self.max_bytes and self._items:
                _k, (_v, dropped) = self._items.popitem(last=False)
                self._bytes -= dropped

    def pin(self, key: Any, value: Any) -> None:
        """Keep ``value`` for the cache's whole life (the full training set)."""
        with self._lock:
            self._pinned[key] = value

    def __copy__(self) -> FoldCache:
        return self

    def __deepcopy__(self, memo: Any) -> FoldCache:
        return self

    def __reduce__(self) -> tuple[Any, ...]:
        return (_cache_for, (self.token,))


def rows_key(X: Any) -> Any:  # noqa: N803
    """Identity of a subset of the training rows (``None``: not cacheable).

    Only meaningful for subsets of one frame whose row index is unique, which
    is the only case a cache is handed out for.
    """
    index = getattr(X, "index", None)
    if index is None:
        return None
    hashed = pd.util.hash_pandas_object(pd.Index(index), index=False).to_numpy()
    return (len(index), hashlib.blake2b(hashed.tobytes(), digest_size=16).hexdigest())


def _size_of(frame: Any) -> int:
    if isinstance(frame, pd.DataFrame):
        return int(frame.memory_usage(deep=False).sum())
    return int(getattr(frame, "nbytes", 0))


# ------------------------------------------------------------------ recipe


def unfitted(pre: Any) -> Any:
    """``pre`` ready to be fitted again (a deep copy when it cannot be cloned)."""
    try:
        return clone(pre)
    except Exception:  # noqa: BLE001 - a custom transformer sklearn cannot clone
        return deepcopy(pre)


def signature(obj: Any) -> Any:
    """Hashable description of an unfitted recipe, by content.

    Two recipes with the same signature do the same thing, wherever they came
    from (the running experiment, or a pipeline loaded from storage).
    """
    if isinstance(obj, Pipeline):
        return ("pipeline", tuple((n, signature(s)) for n, s in obj.steps))
    if isinstance(obj, BaseEstimator):
        params = obj.get_params(deep=False)
        return (
            type(obj).__module__,
            type(obj).__qualname__,
            tuple((k, signature(params[k])) for k in sorted(params)),
        )
    if isinstance(obj, dict):
        return (
            "dict",
            tuple(sorted(((repr(k), signature(v)) for k, v in obj.items()), key=repr)),
        )
    if isinstance(obj, (list, tuple)):
        return (type(obj).__name__, tuple(signature(v) for v in obj))
    if isinstance(obj, (set, frozenset)):
        return ("set", tuple(sorted(repr(v) for v in obj)))
    if isinstance(obj, np.ndarray):
        return ("array", obj.shape, str(obj.dtype), obj.tobytes())
    if obj is None or isinstance(obj, (str, bytes, int, float, bool)):
        return (type(obj).__name__, obj)
    if isinstance(obj, type) or callable(obj) and hasattr(obj, "__qualname__"):
        return ("ref", getattr(obj, "__module__", ""), obj.__qualname__)
    state = getattr(obj, "__dict__", None)
    if state is not None:
        return (type(obj).__module__, type(obj).__qualname__, signature(dict(state)))
    return ("repr", repr(obj))


@dataclass
class Recipe:
    """An unfitted preprocessing pipeline and its content key."""

    pre: Any
    key: str

    @classmethod
    def of(cls, pre: Any) -> Recipe:
        template = unfitted(pre)
        digest = hashlib.blake2b(repr(signature(template)).encode(), digest_size=16).hexdigest()
        return cls(template, digest)

    def cached(self, cache: FoldCache | None) -> CachedRecipe:
        return CachedRecipe(self.pre, self.key, cache)

    def member(self, model: Any, cache: FoldCache | None) -> Pipeline:
        """Training-time pipeline: this recipe, then ``model``, on raw rows."""
        return Pipeline([(RECIPE_STEP, self.cached(cache)), (MODEL_STEP, model)])


class CachedRecipe(TransformerMixin, BaseEstimator):
    """A recipe as one transformer that reuses earlier fits on the same rows.

    Training only (see :func:`materialise`). ``fitted_`` is the fitted recipe,
    shared with every other use of the same rows: never refit it.
    """

    def __init__(self, pipeline: Any, key: Any = None, cache: FoldCache | None = None) -> None:
        self.pipeline = pipeline
        self.key = key
        self.cache = cache

    def _key(self, kind: str, *parts: Any) -> Any:
        if self.cache is None or any(p is None for p in parts):
            return None
        return (kind, self.key, *parts)

    def fit(self, X: Any, y: Any = None) -> CachedRecipe:  # noqa: N803
        self.fit_transform(X, y)
        return self

    def fit_transform(self, X: Any, y: Any = None, **_: Any) -> Any:  # noqa: N803
        self.rows_ = rows_key(X) if self.cache is not None else None
        key = self._key("fit", self.rows_)
        hit = self.cache.get(key) if key is not None else None
        if hit is None:
            fitted = unfitted(self.pipeline)
            out = fitted.fit_transform(X, y)
            hit = (fitted, out)
            if key is not None:
                self.cache.put(key, hit, _size_of(out))
        self.fitted_ = hit[0]
        return _own(hit[1])

    def transform(self, X: Any) -> Any:  # noqa: N803
        key = self._key("transform", self.rows_, rows_key(X)) if self.cache is not None else None
        out = self.cache.get(key) if key is not None else None
        if out is None:
            out = self.fitted_.transform(X)
            if key is not None:
                self.cache.put(key, out, _size_of(out))
        return _own(out)

    def pin(self, X: Any, fitted: Any, out: Any) -> None:  # noqa: N803
        """Make ``fitted`` / ``out`` the answer for the rows of ``X``."""
        key = self._key("fit", rows_key(X)) if self.cache is not None else None
        if key is not None:
            self.cache.pin(key, (fitted, out))


def _own(frame: Any) -> Any:
    """A copy the model may change without touching the cached one."""
    return frame.copy() if hasattr(frame, "copy") else frame


# ------------------------------------------------------------- materialise


def _is_member(obj: Any) -> bool:
    return (
        isinstance(obj, Pipeline)
        and len(obj.steps) == 2
        and isinstance(obj.steps[0][1], CachedRecipe)
    )


def recipe_of_member(member: Any) -> Any:
    """The fitted recipe of a fitted training-time member (else ``None``)."""
    return getattr(member.steps[0][1], "fitted_", None) if _is_member(member) else None


def with_model(pre: Any, name: str, model: Any) -> Pipeline:
    """``pre`` followed by ``model``, as one ordinary pipeline."""
    steps = list(pre.steps) if isinstance(pre, Pipeline) else [("preprocess", pre)]
    taken = {n for n, _ in steps}
    while name in taken:
        name = f"{name}_model"
    return Pipeline([*steps, (name, model)])


def _plain_member(member: Any, name: str) -> Any:
    """``member`` as an ordinary pipeline, without the training cache."""
    if not _is_member(member):
        return member
    recipe = member.steps[0][1]
    pre = getattr(recipe, "fitted_", None)
    pre = deepcopy(pre) if pre is not None else unfitted(recipe.pipeline)
    return with_model(pre, name, member.steps[-1][1])


def materialise(meta: Any, names: dict[str, str] | None = None) -> Any:
    """``meta`` (a fitted Voting / Stacking / Calibrated estimator over raw
    rows) with every member as an ordinary pipeline: raw row in, its own
    recipe, its own model. Nothing of the training cache is left.
    """
    names = names or {}
    out = copy(meta)
    if hasattr(out, "estimators"):
        keys = [n for n, _ in out.estimators]
        plain = {n: names.get(n, MODEL_STEP) for n in keys}
        out.estimators = [(n, _plain_member(e, plain[n])) for n, e in out.estimators]
        if hasattr(out, "estimators_"):
            used = [n for n, e in meta.estimators if e not in ("drop",)]
            out.estimators_ = [
                _plain_member(e, plain[n]) for n, e in zip(used, meta.estimators_, strict=True)
            ]
            _refresh_named(out, used)
    if hasattr(out, "estimator"):
        out.estimator = _plain_member(out.estimator, names.get("estimator", MODEL_STEP))
    if hasattr(out, "calibrated_classifiers_"):
        fixed = []
        for cc in out.calibrated_classifiers_:
            cc = copy(cc)
            cc.estimator = _plain_member(cc.estimator, names.get("estimator", MODEL_STEP))
            fixed.append(cc)
        out.calibrated_classifiers_ = fixed
    return out


def flatten_shared(meta: Any) -> Any:
    """``meta`` over *transformed* rows, for members that share one fitted recipe."""
    out = copy(meta)
    used = [n for n, _ in meta.estimators]
    out.estimators = [(n, e.steps[-1][1]) for n, e in meta.estimators]
    out.estimators_ = [e.steps[-1][1] for e in meta.estimators_]
    _refresh_named(out, used)
    if hasattr(out, "feature_names_in_"):
        names = getattr(out.estimators_[0], "feature_names_in_", None)
        if names is None:
            del out.feature_names_in_
        else:
            out.feature_names_in_ = names
    return out


def _refresh_named(meta: Any, used: list[str]) -> None:
    from sklearn.utils import Bunch

    if hasattr(meta, "named_estimators_"):
        meta.named_estimators_ = Bunch(**dict(zip(used, meta.estimators_, strict=True)))


def strip_prefix(params: dict[str, Any], prefix: str) -> dict[str, Any]:
    return {(k[len(prefix) :] if k.startswith(prefix) else k): v for k, v in params.items()}
