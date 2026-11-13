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
``PYCARET_TEXT_MODEL_ALLOWLIST`` (comma-separated ids or local paths;
``*`` allows any model, e.g. for a single-user notebook).

Model download caching and offline deployments
----------------------------------------------
Weights are downloaded once into a persistent folder and reused. The folder
is ``PYCARET_TEXT_MODEL_CACHE`` if set, else
``~/.cache/pycaret/sentence-transformers``.

``fit`` pins the model: it records the exact Hub commit it loaded
(``revision_``) and every later ``transform`` (including after unpickling on
another host) loads that commit, so a deployed artifact never drifts when
the upstream repository changes. ``transform`` also checks the output width
against the one seen at fit.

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
"""

from __future__ import annotations

import importlib.util
import os
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.utils.validation import check_is_fitted

from pycaret.steps.base import MissingStepExtraError

#: Small general-purpose English model: ~90 MB, 384 dimensions, fast on CPU.
DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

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


def allowed_models() -> tuple[str, ...] | None:
    """The model allowlist, or ``None`` when any model is allowed (``*``)."""
    raw = os.environ.get(ALLOWLIST_ENV_VAR)
    if raw is None or not raw.strip():
        return DEFAULT_ALLOWED_MODELS
    items = tuple(m.strip() for m in raw.split(",") if m.strip())
    if "*" in items:
        return None
    return items


def check_model_allowed(model_name: str) -> str | None:
    """Return an error message if ``model_name`` is not allowed, else ``None``."""
    allowed = allowed_models()
    if allowed is None or model_name in allowed:
        return None
    return (
        f"model {model_name!r} is not in the allowed text models {list(allowed)}; "
        f"an administrator can extend the list with {ALLOWLIST_ENV_VAR}"
    )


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
        Hub branch, tag or commit; ``None`` is the default branch.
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
            model = st.SentenceTransformer(model_name, **kwargs)
            _MODEL_CACHE[key] = model
    return model


def resolve_revision(model_name: str, revision: str | None) -> str | None:
    """Best-effort commit sha that ``revision`` of a Hub model points to.

    Returns ``revision`` unchanged for a local path, or when the Hub cannot be
    reached (offline host, ``HF_HUB_OFFLINE=1``): then the configured
    revision, possibly ``None``, is what gets pinned.
    """
    if Path(model_name).expanduser().exists():
        return revision
    try:
        from huggingface_hub import HfApi

        sha = HfApi().model_info(model_name, revision=revision).sha
    except Exception:  # noqa: BLE001 - any failure falls back to the configured revision
        return revision
    return sha or revision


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
        Hub branch, tag or commit to load. ``None`` uses the default branch;
        either way the commit actually loaded is pinned at fit.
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

    def fit(self, X: Any, y: Any = None) -> SentenceEmbeddingTransformer:  # noqa: N803
        error = check_model_allowed(self.model_name)
        if error is not None:
            raise ValueError(error)
        _import_sentence_transformers()
        pinned = resolve_revision(self.model_name, self.revision or None)
        model = self._load(pinned)
        dim_fn = getattr(model, "get_sentence_embedding_dimension", None)
        width = dim_fn() if callable(dim_fn) else None
        if not width:
            width = int(self._encode(model, ["dimension probe"]).shape[1])
        self.revision_ = pinned
        self.n_features_out_ = int(width)
        return self

    def transform(self, X: Any) -> np.ndarray:  # noqa: N803
        check_is_fitted(self, "n_features_out_")
        texts = _as_texts(X)
        if not texts:
            return np.empty((0, self.n_features_out_), dtype=np.float64)
        out = self._encode(self._load(getattr(self, "revision_", None)), texts)
        if out.ndim != 2 or out.shape[1] != self.n_features_out_:
            raise ValueError(
                f"sentence embedding model {self.model_name!r} "
                f"(revision {getattr(self, 'revision_', None)!r}) returned vectors of width "
                f"{out.shape[-1] if out.ndim else 0}, but the pipeline was fitted with width "
                f"{self.n_features_out_}; refit the pipeline"
            )
        return out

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
