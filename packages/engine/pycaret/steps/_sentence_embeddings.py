"""Sentence-transformer embeddings for the ``sentence_embeddings`` step.

``sentence-transformers`` (and the ``torch`` it pulls in) is an optional
dependency behind ``pip install 'pycaret[text]'``. Nothing here imports it
at module load: availability is checked with ``importlib.util.find_spec``
and the import happens on first use, so the step catalogue stays cheap.

Allowed models
--------------
``model_name`` must be in an allowlist, so a pipeline author cannot make a
shared server download arbitrary (possibly multi-GB) repositories. The
default list is :data:`DEFAULT_ALLOWED_MODELS`. Operators override it with
``PYCARET_TEXT_MODEL_ALLOWLIST`` (comma-separated ids or local paths, each
optionally pinned as ``id@<40-hex commit sha>``; ``*`` allows any model,
e.g. for a single-user notebook).

The allowlist names repositories, so ``revision`` is restricted too: it is
either empty or a full 40-character commit sha. Empty means the commit the
allowlist pins for that model (:data:`DEFAULT_PINNED_REVISIONS` for the
built-in models, ``id@sha`` for operator entries): deterministic, and never
resolved to a branch, so nothing is looked up on the Hub at fit. A Hub
model with no pin needs an explicit sha. Branches, tags and ``refs/pr/*``
refs are refused: they can move, and pull-request refs are written by
third parties. A sha is accepted as given; the Hub serves any commit
reachable in the repository, so an operator who wants to forbid other
commits pins the model and leaves ``revision`` empty in reviewed specs.

Weights are loaded from ``safetensors`` files only, so loading a model never
unpickles anything. An operator who needs an older model that ships only
pickle weights sets ``PYCARET_TEXT_MODEL_ALLOW_PICKLE_WEIGHTS=1``.

Model download caching and offline deployments
----------------------------------------------
Weights are downloaded once into a persistent folder and reused. The folder
is ``PYCARET_TEXT_MODEL_CACHE`` if set, else
``~/.cache/pycaret/sentence-transformers``.

``fit`` records the commit it loaded (``revision_``) and every later
``transform`` (including after unpickling on another host) loads that
commit, so a deployed artifact never drifts when the upstream repository
changes. ``transform`` also checks the output width against the one seen at
fit.

A host that serves or retrains a pipeline using this step therefore needs
either network access to the Hugging Face Hub on first use, or a
``PYCARET_TEXT_MODEL_CACHE`` pre-filled with the pinned model (copy the
folder from the machine that fitted it, then set ``HF_HUB_OFFLINE=1`` for a
fully offline host).

Loaded models are also kept in a per-process cache keyed by
``(model_name, revision, device, cache_folder)``, so fitting a pipeline and
then transforming with it, or running several trials in one worker, loads
the weights once. The model is never stored on the transformer itself:
pickled pipelines stay small.

Each fitted transformer also remembers the vectors of the texts it encoded
(at most :data:`EMBEDDING_CACHE_MAX_TEXTS`, least recently used dropped
first), so scoring the same rows twice -- ``predict`` then
``predict_proba``, or a holdout scored again -- encodes them once. That
cache belongs to one fitted instance: ``fit`` clears it and it is never
pickled.

The allowlist and the cache folder are read from the environment of each
process: the API process (catalogue, validation) and every worker that runs
or serves pipelines must see the same ``PYCARET_TEXT_MODEL_ALLOWLIST``.
"""

from __future__ import annotations

import importlib.util
import os
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.utils.validation import check_is_fitted

from pycaret.steps.base import MissingStepExtraError

#: Small general-purpose English model: ~90 MB, 384 dimensions, fast on CPU.
DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

#: Commit each built-in model loads when ``revision`` is empty. Both ship
#: ``model.safetensors`` at these commits. Bump them deliberately.
DEFAULT_PINNED_REVISIONS: dict[str, str] = {
    DEFAULT_MODEL: "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": (
        "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
    ),
}

#: Models allowed when ``PYCARET_TEXT_MODEL_ALLOWLIST`` is not set: the
#: English default plus a small multilingual model (~470 MB, 384 dimensions).
DEFAULT_ALLOWED_MODELS: tuple[str, ...] = (
    DEFAULT_MODEL,
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
)

#: Environment variable that overrides the download cache folder.
CACHE_ENV_VAR = "PYCARET_TEXT_MODEL_CACHE"

#: Environment variable that overrides the model allowlist.
ALLOWLIST_ENV_VAR = "PYCARET_TEXT_MODEL_ALLOWLIST"

#: Environment variable that lets models load pickle (``.bin``) weights.
ALLOW_PICKLE_WEIGHTS_ENV_VAR = "PYCARET_TEXT_MODEL_ALLOW_PICKLE_WEIGHTS"

#: Environment variable bounding one model download/load, in seconds.
DOWNLOAD_TIMEOUT_ENV_VAR = "PYCARET_TEXT_MODEL_DOWNLOAD_TIMEOUT_S"

#: Default bound on one model download/load, in seconds.
DEFAULT_DOWNLOAD_TIMEOUT_S = 300.0

#: A full Hub commit sha: the only explicit revision accepted.
_COMMIT_SHA = re.compile(r"[0-9a-f]{40}")

#: Texts whose vectors one fitted transformer keeps for reuse.
EMBEDDING_CACHE_MAX_TEXTS = 8192

_ModelKey = tuple[str, str | None, str, str]

_MODEL_CACHE: dict[_ModelKey, Any] = {}
_KEY_LOCKS: dict[_ModelKey, threading.Lock] = {}
_REGISTRY_LOCK = threading.Lock()


def sentence_transformers_installed() -> bool:
    """True if ``sentence_transformers`` is importable, without importing it."""
    try:
        return importlib.util.find_spec("sentence_transformers") is not None
    except (ImportError, ValueError):
        return False


def _allowlist() -> dict[str, str | None] | None:
    """``{model: pinned sha or None}`` from the environment; ``None`` for ``*``."""
    raw = os.environ.get(ALLOWLIST_ENV_VAR)
    if raw is None or not raw.strip():
        return dict(DEFAULT_PINNED_REVISIONS)
    out: dict[str, str | None] = {}
    for item in (m.strip() for m in raw.split(",")):
        if not item:
            continue
        if item == "*":
            return None
        name, _, pin = item.rpartition("@") if "@" in item else (item, "", "")
        name, pin = name.strip(), pin.strip().lower()
        if pin and _COMMIT_SHA.fullmatch(pin) is None:
            # A malformed pin is ignored rather than trusted.
            pin = ""
        out[name] = pin or DEFAULT_PINNED_REVISIONS.get(name)
    return out


def allowed_models() -> tuple[str, ...] | None:
    """The model allowlist, or ``None`` when any model is allowed (``*``)."""
    entries = _allowlist()
    return None if entries is None else tuple(entries)


def pinned_revision(model_name: str) -> str | None:
    """Commit the allowlist pins for ``model_name``, if any."""
    entries = _allowlist()
    if entries is None:
        return None
    return entries.get(model_name)


def _is_local_path(model_name: str) -> bool:
    return Path(model_name).expanduser().exists()


def effective_revision(model_name: str, revision: str | None) -> str | None:
    """The commit ``fit`` loads: ``revision`` if set, else the allowlist pin.

    ``None`` only for a local path, where a revision means nothing.
    """
    return revision or pinned_revision(model_name)


def check_model_allowed(model_name: str) -> str | None:
    """Return an error message if ``model_name`` is not allowed, else ``None``."""
    allowed = allowed_models()
    if allowed is None or model_name in allowed:
        return None
    return (
        f"model {model_name!r} is not in the allowed text models {list(allowed)}; "
        f"an administrator can extend the list with {ALLOWLIST_ENV_VAR}"
    )


def check_revision_allowed(revision: Any, model_name: str = DEFAULT_MODEL) -> str | None:
    """Return an error message unless ``revision`` resolves to a fixed commit.

    Empty is allowed when the allowlist pins ``model_name`` (or it is a
    local path); otherwise only a full 40-character commit sha.
    """
    if revision is None or revision == "":
        if pinned_revision(model_name) is not None or _is_local_path(model_name):
            return None
        return (
            f"model {model_name!r} has no pinned revision in the allowlist, so an empty "
            "revision is not allowed: set revision to a full 40-character commit sha from "
            f"the model's Hub history, or pin it in {ALLOWLIST_ENV_VAR} as "
            f"'{model_name}@<commit sha>'"
        )
    if not isinstance(revision, str):
        return "parameter 'revision' must be a string"
    if _COMMIT_SHA.fullmatch(revision) is None:
        return (
            f"revision {revision[:80]!r} is not allowed: it looks like a branch or tag name, "
            "and those can move (refs/pr/* refs are written by third parties). Pick a full "
            "40-character commit sha (lowercase hex) from the model's Hub history, or leave "
            "it empty to use the revision pinned for this model"
        )
    return None


def _pickle_weights_allowed() -> bool:
    return os.environ.get(ALLOW_PICKLE_WEIGHTS_ENV_VAR, "").strip().lower() in {"1", "true", "yes"}


def default_cache_folder() -> Path:
    """Folder that holds downloaded model weights (see module docstring)."""
    override = os.environ.get(CACHE_ENV_VAR)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".cache" / "pycaret" / "sentence-transformers"


def _import_sentence_transformers() -> Any:
    try:
        import sentence_transformers
    except ImportError as e:
        raise MissingStepExtraError(
            "step type 'sentence_embeddings' needs the optional 'text' extra "
            "(sentence-transformers), which is not installed. Install it with: "
            "pip install 'pycaret[text]'"
        ) from e
    return sentence_transformers


def _key_lock(key: _ModelKey) -> threading.Lock:
    with _REGISTRY_LOCK:
        lock = _KEY_LOCKS.get(key)
        if lock is None:
            lock = _KEY_LOCKS[key] = threading.Lock()
        return lock


def load_sentence_model(
    model_name: str = DEFAULT_MODEL,
    device: str = "cpu",
    cache_folder: str | os.PathLike[str] | None = None,
    revision: str | None = None,
) -> Any:
    """Return a ``SentenceTransformer``, loading it at most once per process.

    A first-time download only blocks other loads of the *same* model.

    Parameters
    ----------
    model_name : str
        Hugging Face model id or local path.
    device : str
        Torch device. CPU by default so no GPU is ever assumed.
    cache_folder : path-like, optional
        Download folder; defaults to :func:`default_cache_folder`.
    revision : str, optional
        Hub commit (see :func:`check_revision_allowed`); ``None`` is the default branch.
    """
    folder = Path(cache_folder) if cache_folder is not None else default_cache_folder()
    key: _ModelKey = (model_name, revision or None, device, str(folder))
    model = _MODEL_CACHE.get(key)
    if model is not None:
        return model
    with _key_lock(key):
        model = _MODEL_CACHE.get(key)
        if model is None:
            st = _import_sentence_transformers()
            folder.mkdir(parents=True, exist_ok=True)
            kwargs: dict[str, Any] = {"device": device, "cache_folder": str(folder)}
            if revision:
                kwargs["revision"] = revision
            if not _pickle_weights_allowed():
                kwargs["model_kwargs"] = {"use_safetensors": True}
            model = _construct_bounded(st, model_name, kwargs)
            _MODEL_CACHE[key] = model
    return model


class ModelDownloadTimeoutError(TimeoutError):
    """Loading a sentence-transformer model exceeded the download timeout."""


def download_timeout_s() -> float:
    """Seconds one model load may take; ``PYCARET_TEXT_MODEL_DOWNLOAD_TIMEOUT_S``.

    A missing, non-numeric or non-positive value falls back to the default.
    """
    raw = os.environ.get(DOWNLOAD_TIMEOUT_ENV_VAR, "").strip()
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_DOWNLOAD_TIMEOUT_S
    return value if value > 0 and value != float("inf") else DEFAULT_DOWNLOAD_TIMEOUT_S


def _construct_bounded(st: Any, model_name: str, kwargs: dict[str, Any]) -> Any:
    """Build the model in a daemon thread; give up after :func:`download_timeout_s`.

    A hung socket cannot be interrupted from Python, so the abandoned thread may
    linger, but the caller (a worker) is freed with a clear, classified error.
    """
    timeout = download_timeout_s()
    box: dict[str, Any] = {}

    def _run() -> None:
        try:
            box["model"] = st.SentenceTransformer(model_name, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
            box["error"] = exc

    worker = threading.Thread(target=_run, name="pycaret-text-model-load", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise ModelDownloadTimeoutError(
            f"Downloading text model '{model_name}' timed out after {timeout:g}s. Check "
            "network access to the Hugging Face Hub, pre-populate "
            f"{CACHE_ENV_VAR}, or raise {DOWNLOAD_TIMEOUT_ENV_VAR}."
        )
    if "error" in box:
        raise box["error"]
    return box["model"]


def clear_model_cache() -> None:
    """Drop every in-process model (the on-disk download cache is kept)."""
    with _REGISTRY_LOCK:
        _MODEL_CACHE.clear()
        _KEY_LOCKS.clear()


def _is_missing(v: Any) -> bool:
    if v is None:
        return True
    try:
        return bool(pd.api.types.is_scalar(v) and pd.isna(v))
    except (TypeError, ValueError):
        return False


def _as_texts(X: Any) -> list[str]:  # noqa: N803
    """Coerce a 1-D iterable of values to strings; missing values become ''."""
    values = X.tolist() if isinstance(X, (pd.Series, np.ndarray, pd.Index)) else list(X)
    return ["" if _is_missing(v) else str(v) for v in values]


class SentenceEmbeddingTransformer(TransformerMixin, BaseEstimator):
    """sklearn transformer: 1-D iterable of texts -> dense embedding matrix.

    Pretrained and frozen, so ``fit`` only loads the model, pins its revision
    and records the output width; nothing is learned from the training data.

    Parameters
    ----------
    model_name : str
        Hugging Face model id or local path; must pass the allowlist.
    batch_size : int
        Texts per encoding batch.
    normalize : bool
        L2-normalise every vector.
    revision : str, optional
        Full 40-character commit sha to load. ``None`` uses the commit the
        allowlist pins for ``model_name``; either way it is recorded at fit.
    device : str
        Torch device; ``"cpu"`` by default.
    cache_folder : str, optional
        Download folder; ``None`` uses :func:`default_cache_folder` at load time.

    Attributes
    ----------
    revision_ : str or None
        Revision pinned at fit and used by every later ``transform``.
    n_features_out_ : int
        Embedding width seen at fit.

    Notes
    -----
    Vectors of already-encoded texts are reused (see the module docstring);
    the cache belongs to the fitted instance, is cleared by ``fit`` and is
    never pickled.
    """

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        batch_size: int = 32,
        normalize: bool = True,
        revision: str | None = None,
        device: str = "cpu",
        cache_folder: str | None = None,
    ) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self.normalize = normalize
        self.revision = revision
        self.device = device
        self.cache_folder = cache_folder

    def _load(self, revision: str | None) -> Any:
        return load_sentence_model(self.model_name, self.device, self.cache_folder, revision)

    def _cache_signature(self) -> tuple[Any, ...]:
        # Anything that changes a text's vector invalidates the cache, e.g.
        # ``set_params(normalize=...)`` on an already fitted instance.
        return (
            self.model_name,
            getattr(self, "revision_", None),
            bool(self.normalize),
            self.device,
            self.n_features_out_,
        )

    def _reset_embedding_cache(self) -> None:
        self._embedding_cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._embedding_cache_lock = threading.Lock()
        self._embedding_cache_sig = self._cache_signature()

    def __getstate__(self) -> dict[str, Any]:
        # A copy: on Python 3.11+ ``object.__getstate__`` returns ``__dict__``
        # itself, and the live instance must keep its cache.
        state = dict(super().__getstate__())
        for name in ("_embedding_cache", "_embedding_cache_lock", "_embedding_cache_sig"):
            state.pop(name, None)
        return state

    def fit(self, X: Any, y: Any = None) -> SentenceEmbeddingTransformer:  # noqa: N803
        error = check_model_allowed(self.model_name) or check_revision_allowed(
            self.revision, self.model_name
        )
        if error is not None:
            raise ValueError(error)
        _import_sentence_transformers()
        pinned = effective_revision(self.model_name, self.revision or None)
        model = self._load(pinned)
        dim_fn = getattr(model, "get_sentence_embedding_dimension", None)
        width = dim_fn() if callable(dim_fn) else None
        if not width:
            width = int(self._encode(model, ["dimension probe"]).shape[1])
        self.revision_ = pinned
        self.n_features_out_ = int(width)
        self._reset_embedding_cache()
        return self

    def transform(self, X: Any) -> np.ndarray:  # noqa: N803
        check_is_fitted(self, "n_features_out_")
        texts = _as_texts(X)
        if not texts:
            return np.empty((0, self.n_features_out_), dtype=np.float64)
        if (
            getattr(self, "_embedding_cache", None) is None
            or self._embedding_cache_sig != self._cache_signature()
        ):
            self._reset_embedding_cache()
        cache = self._embedding_cache
        distinct = list(dict.fromkeys(texts))
        with self._embedding_cache_lock:
            known = {t: cache[t] for t in distinct if t in cache}
            for t in known:
                cache.move_to_end(t)
        todo = [t for t in distinct if t not in known]
        if todo:
            fresh = self._encode(self._load(getattr(self, "revision_", None)), todo)
            if fresh.ndim != 2 or fresh.shape[1] != self.n_features_out_:
                raise ValueError(
                    f"sentence embedding model {self.model_name!r} "
                    f"(revision {getattr(self, 'revision_', None)!r}) returned vectors of width "
                    f"{fresh.shape[-1] if fresh.ndim else 0}, but the pipeline was fitted with "
                    f"width {self.n_features_out_}; refit the pipeline"
                )
            new = dict(zip(todo, fresh, strict=True))
            known.update(new)
            with self._embedding_cache_lock:
                for t in todo[-EMBEDDING_CACHE_MAX_TEXTS:]:
                    cache[t] = new[t]
                while len(cache) > EMBEDDING_CACHE_MAX_TEXTS:
                    cache.popitem(last=False)
        return np.stack([known[t] for t in texts])

    def _encode(self, model: Any, texts: list[str]) -> np.ndarray:
        emb = model.encode(
            texts,
            batch_size=int(self.batch_size),
            normalize_embeddings=bool(self.normalize),
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(emb, dtype=np.float64)

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray:
        """``<column>_emb_<i>``, so two embedded columns never collide."""
        check_is_fitted(self, "n_features_out_")
        prefix = "text"
        if input_features is not None and len(input_features) == 1:
            prefix = str(input_features[0])
        return np.asarray([f"{prefix}_emb_{i}" for i in range(self.n_features_out_)], dtype=object)
