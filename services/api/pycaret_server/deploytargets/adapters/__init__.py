"""Target adapters: one class per kind, four idempotent calls each.

``check()`` tests the connection, ``reconcile(wanted, remote)`` makes the target match what is
wanted, ``observe(name, remote)`` reports what is there, ``teardown(name, remote)`` removes it.
Every cloud SDK is imported inside the adapter that needs it (optional extras ``deploy-k8s``,
``deploy-aws``, ``deploy-azure``, ``deploy-gcp``; all permissive licenses); a missing SDK is the
coded error ``deploy_target_sdk_missing`` with the ``pip install`` hint, never a 500.

Tests replace an adapter wholesale with :func:`set_adapter_factory` (no SDK, no network).
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Callable
from typing import Any, Protocol

from pycaret_server.config import get_settings
from pycaret_server.deploytargets.spec import CheckResult, Seen, TargetError, Wanted, call_failed, short  # noqa: F401

#: Extra to install for each kind (the hint of ``deploy_target_sdk_missing``).
EXTRAS = {
    "kubernetes": "deploy-k8s",
    "sagemaker": "deploy-aws",
    "azureml": "deploy-azure",
    "vertex": "deploy-gcp",
    "cloudrun": "deploy-gcp",
}
#: Autoscaling metrics each kind can apply (the others are refused, never silently ignored).
METRICS_BY_KIND = {
    "kubernetes": ("cpu", "none"),
    "sagemaker": ("rps", "cpu", "none"),
    "azureml": ("cpu", "none"),
    "vertex": ("cpu", "gpu", "none"),
    "cloudrun": ("concurrency", "none"),
}
#: Kit target whose container matches each kind (``exports.kit.KIT_TARGETS``).
KIT_TARGET = {
    "kubernetes": "kubernetes",
    "sagemaker": "aws-sagemaker",
    "azureml": "docker",
    "vertex": "docker",
    "cloudrun": "gcp-cloudrun",
}


class Adapter(Protocol):
    kind: str

    def check(self) -> CheckResult: ...

    def reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen: ...

    def observe(self, name: str, remote: dict[str, Any]) -> Seen: ...

    def teardown(self, name: str, remote: dict[str, Any]) -> None: ...


_factories: dict[str, Callable[[dict[str, Any], dict[str, Any]], Adapter]] = {}


def set_adapter_factory(kind: str, factory: Callable[[dict[str, Any], dict[str, Any]], Adapter] | None) -> None:
    """Replace (or restore with ``None``) the adapter of ``kind`` (tests, embedders)."""
    if factory is None:
        _factories.pop(kind, None)
    else:
        _factories[kind] = factory


def import_sdk(kind: str, module: str) -> Any:
    """Import an optional SDK or raise the coded ``deploy_target_sdk_missing``."""
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        extra = EXTRAS[kind]
        raise TargetError(
            "deploy_target_sdk_missing",
            f"{module} is not installed",
            extra=extra,
            module=module,
        ) from exc


def require_credentials_source(config: dict[str, Any], secret: dict[str, Any]) -> None:
    """Ambient (server-side) credentials are off unless the operator enabled them."""
    if secret:
        return
    if not get_settings().deploy_target_ambient_credentials:
        raise TargetError(
            "deploy_target_ambient_disabled",
            "this connection has no stored credentials and the server's own credentials are not enabled",
        )


def get_adapter(kind: str, config: dict[str, Any], secret: dict[str, Any]) -> Adapter:
    if kind in _factories:
        return _factories[kind](config, secret)
    if kind == "kubernetes":
        from pycaret_server.deploytargets.adapters.kubernetes import KubernetesAdapter

        return KubernetesAdapter(config, secret)
    if kind == "sagemaker":
        from pycaret_server.deploytargets.adapters.sagemaker import SageMakerAdapter

        return SageMakerAdapter(config, secret)
    if kind == "azureml":
        from pycaret_server.deploytargets.adapters.azureml import AzureMLAdapter

        return AzureMLAdapter(config, secret)
    if kind == "vertex":
        from pycaret_server.deploytargets.adapters.vertex import VertexAdapter

        return VertexAdapter(config, secret)
    if kind == "cloudrun":
        from pycaret_server.deploytargets.adapters.cloudrun import CloudRunAdapter

        return CloudRunAdapter(config, secret)
    raise TargetError("deploy_target_kind_unknown", f"unknown target kind {kind!r}")


def pick(wanted: Wanted, percent_min: int = 1) -> list:
    """Slots that receive traffic (or the newest one when none does)."""
    live = [s for s in wanted.slots if s.percent >= percent_min]
    return live or wanted.slots[-1:]


def dumps(data: Any) -> str:
    return json.dumps(data, sort_keys=True, default=str)
