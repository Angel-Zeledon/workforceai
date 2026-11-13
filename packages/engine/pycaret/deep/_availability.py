"""Cheap, import-free probes for the optional deep-learning backends.

Why not ``pycaret.utils._dependencies._check_soft_dependencies``: that helper
falls back to *importing* the module when distribution metadata does not resolve
it. Importing ``torch`` or ``tensorflow`` costs several seconds and hundreds of
megabytes of RSS, and the model catalogue asks these questions on every
``get_all_model_containers()`` call — including on machines where the extra was
never installed. ``importlib.util.find_spec`` answers the same question without
executing a line of framework code.
"""

from __future__ import annotations

import importlib.util
import os
from functools import lru_cache

__all__ = [
    "KERAS_EXTRA",
    "TORCH_EXTRA",
    "keras_available",
    "keras_missing_message",
    "missing_extra_message",
    "torch_available",
    "torch_missing_message",
]

TORCH_EXTRA = "deep-torch"
KERAS_EXTRA = "deep-keras"


def _module_present(module: str) -> bool:
    """Return True when ``module`` is importable, without importing it.

    ``find_spec`` raises rather than returning ``None`` for a few broken-install
    shapes (a namespace package shadowing a real one, a parent that fails to
    import). Every one of those means "not usable here", so they collapse to
    False.
    """
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError, AttributeError):
        return False


@lru_cache(maxsize=1)
def torch_available() -> bool:
    """True when both ``torch`` and its sklearn bridge ``skorch`` are installed.

    Both are required: ``torch`` alone gives no sklearn estimator contract, and
    the containers exist only to hand the registry something that cross-validates.
    """
    return _module_present("torch") and _module_present("skorch")


@lru_cache(maxsize=1)
def keras_available() -> bool:
    """True when both ``keras`` and its sklearn bridge ``scikeras`` are installed.

    ``keras`` 3 is backend-agnostic, so this checks for whichever backend
    ``KERAS_BACKEND`` names (TensorFlow by default) rather than for TensorFlow
    itself: a user who runs Keras on torch or JAX gets the same estimators.
    """
    if not (_module_present("keras") and _module_present("scikeras")):
        return False
    # Keras 3 imports its backend at import time, so Keras without the backend
    # it is configured for is not usable. The extra installs TensorFlow only
    # where a wheel exists; elsewhere this keeps the models out of the catalogue
    # instead of failing at fit time.
    backend = os.environ.get("KERAS_BACKEND", "tensorflow").strip().lower() or "tensorflow"
    return _module_present(backend)


def torch_missing_message() -> str:
    """Human-readable reason a torch container is inactive."""
    return (
        "PyTorch estimators are unavailable: `torch` and/or `skorch` are not installed. "
        f"Install them with `pip install pycaret[{TORCH_EXTRA}]`."
    )


def keras_missing_message() -> str:
    """Human-readable reason a Keras container is inactive."""
    return (
        "Keras estimators are unavailable: `keras` and/or `scikeras` are not installed. "
        f"Install them with `pip install pycaret[{KERAS_EXTRA}]`."
    )


# Root module of a missing import -> the extra that provides it.
_EXTRA_BY_MODULE: dict[str, str] = {
    "torch": TORCH_EXTRA,
    "skorch": TORCH_EXTRA,
    "keras": KERAS_EXTRA,
    "scikeras": KERAS_EXTRA,
    "tensorflow": KERAS_EXTRA,
}


def missing_extra_message(module_name: str | None) -> str | None:
    """Explain a ``ModuleNotFoundError`` raised while loading a saved deep model.

    Returns ``None`` when ``module_name`` is not one of the deep-learning
    frameworks, so the caller can re-raise the original error untouched.
    """
    root = (module_name or "").split(".", 1)[0]
    extra = _EXTRA_BY_MODULE.get(root)
    if extra is None:
        return None
    return (
        f"This model uses PyCaret's neural-network estimators and needs `{root}` to load. "
        f"Install it with `pip install 'pycaret[{extra}]'`."
    )
