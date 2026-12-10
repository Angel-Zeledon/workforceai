"""Which neural-network estimators this server can train, without importing torch or keras.

The engine ships a PyTorch and a Keras MLP behind the ``deep-torch`` / ``deep-keras`` extras. The
standard server image leaves the extras out; the GPU image (``infra/docker/Dockerfile.gpu-neural``)
adds them and sets ``PYCARET_NEURAL_GPU=1``. When nothing is installed the feature is hidden: the
status says ``available: false`` and a run that asks for it gets a coded 409.
"""

from __future__ import annotations

import os
from typing import Any

TASKS = ("classification", "regression")
TORCH_ID = "torch_mlp"
KERAS_ID = "keras_mlp"


def _flags() -> tuple[bool, bool]:
    try:
        from pycaret.deep._availability import keras_available, torch_available

        return bool(torch_available()), bool(keras_available())
    except Exception:  # noqa: BLE001 - an engine without the module has no neural models
        return False, False


def model_ids(task: str) -> list[str]:
    """Neural model ids a run of ``task`` can include."""
    if task not in TASKS:
        return []
    torch_ok, keras_ok = _flags()
    return ([TORCH_ID] if torch_ok else []) + ([KERAS_ID] if keras_ok else [])


def gpu_image() -> bool:
    return os.environ.get("PYCARET_NEURAL_GPU", "").strip().lower() in ("1", "true", "yes")


def status() -> dict[str, Any]:
    torch_ok, keras_ok = _flags()
    return {
        "available": torch_ok or keras_ok,
        "torch": torch_ok,
        "keras": keras_ok,
        "gpu_image": gpu_image(),
        "models": {t: model_ids(t) for t in TASKS},
        "install_hint": None if (torch_ok or keras_ok) else "pip install 'pycaret[deep-torch]'",
    }
