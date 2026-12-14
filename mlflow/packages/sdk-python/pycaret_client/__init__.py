"""Deprecated: ``pycaret_client`` is now ``mlflow_es``.

This shim keeps ``from pycaret_client import ControlPlane`` importable for one
release. ``ControlPlane`` is :class:`mlflow_es.Client`; methods return typed
models instead of dicts (``.to_dict()`` gives the old shape back).
"""

from __future__ import annotations

import warnings
from typing import Any

from mlflow_es import APIError as ControlPlaneError
from mlflow_es import Client
from mlflow_es._version import __version__

warnings.warn(
    "pycaret_client is deprecated; install `mlflow-es` and `from mlflow_es import Client`",
    DeprecationWarning,
    stacklevel=2,
)


class ControlPlane(Client):
    """Deprecated alias of :class:`mlflow_es.Client`."""

    @classmethod
    def connect(cls, base_url: str, *, email: str, password: str, **kwargs: Any) -> ControlPlane:
        """Old interactive bootstrap; prefer ``Client.login`` or an API key."""
        return cls.login(email, password, base_url=base_url, **kwargs)  # type: ignore[return-value]


__all__ = ["ControlPlane", "ControlPlaneError", "__version__"]
