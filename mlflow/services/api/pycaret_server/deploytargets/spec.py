"""The contract between the orchestration and the target adapters.

The orchestration never calls a cloud SDK. It decides what should exist (:class:`Wanted`: up to
two revisions, each with a share of traffic, plus the autoscaling settings) and asks an adapter to
make the target match it; the adapter answers with what it sees (:class:`Seen`). That keeps every
adapter to four idempotent calls (``check``, ``reconcile``, ``observe``, ``teardown``) and makes
rollback a plain "reconcile to an older spec".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,26}[a-z0-9]$")
IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@+-]{2,300}$")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

#: Autoscaling metrics the platform understands. Each adapter lists the ones it can apply.
METRICS = ("cpu", "rps", "concurrency", "gpu", "none")
#: Where traffic can go at most at once (a revision being rolled out and the one it replaces).
MAX_LIVE_REVISIONS = 2

ENGINES = ("kit", "vllm", "image")


class TargetError(Exception):
    """A failure talking to a target. ``code`` is one of the coded API errors."""

    def __init__(self, code: str, message: str = "", **params: Any) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.params = params


def short(exc: BaseException, limit: int = 280) -> str:
    """One line of an SDK error, without newlines (stored and shown to people)."""
    text = " ".join(str(exc).split())
    return f"{type(exc).__name__}: {text}"[:limit]


def call_failed(exc: BaseException) -> TargetError:
    """The coded error for "the target answered with an error"."""
    return TargetError("deploy_target_call_failed", "the target refused the call", detail=short(exc))


@dataclass
class RevisionSpec:
    """One container revision, in terms every target understands."""

    image: str
    port: int = 8080
    health_path: str = "/health"
    predict_path: str = "/predict"
    env: dict[str, str] = field(default_factory=dict)
    args: list[str] = field(default_factory=list)
    cpu: float = 1.0
    memory_mb: int = 2048
    gpu_count: int = 0
    gpu_type: str | None = None
    instance_type: str | None = None
    node_selector: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "image": self.image,
            "port": self.port,
            "health_path": self.health_path,
            "predict_path": self.predict_path,
            "env": dict(self.env),
            "args": list(self.args),
            "cpu": self.cpu,
            "memory_mb": self.memory_mb,
            "gpu_count": self.gpu_count,
            "gpu_type": self.gpu_type,
            "instance_type": self.instance_type,
            "node_selector": dict(self.node_selector),
            "labels": dict(self.labels),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> RevisionSpec:
        return cls(
            image=data["image"],
            port=int(data.get("port") or 8080),
            health_path=data.get("health_path") or "/health",
            predict_path=data.get("predict_path") or "/predict",
            env=dict(data.get("env") or {}),
            args=list(data.get("args") or []),
            cpu=float(data.get("cpu") or 1.0),
            memory_mb=int(data.get("memory_mb") or 2048),
            gpu_count=int(data.get("gpu_count") or 0),
            gpu_type=data.get("gpu_type"),
            instance_type=data.get("instance_type"),
            node_selector=dict(data.get("node_selector") or {}),
            labels=dict(data.get("labels") or {}),
        )


@dataclass
class SlotWanted:
    slot: str  # ``v<seq>``: the revision's name on the target
    spec: RevisionSpec
    percent: int


@dataclass
class Wanted:
    name: str
    slots: list[SlotWanted]
    autoscale: dict[str, Any]
    engine: str = "kit"


@dataclass
class SlotSeen:
    slot: str
    state: str  # ready | deploying | failed | missing
    percent: int | None = None
    ready_replicas: int | None = None
    desired_replicas: int | None = None
    detail: str | None = None


@dataclass
class Seen:
    state: str  # ready | deploying | failed | missing
    url: str | None = None
    slots: dict[str, SlotSeen] = field(default_factory=dict)
    detail: str | None = None
    remote: dict[str, Any] = field(default_factory=dict)


@dataclass
class CheckResult:
    ok: bool
    detail: str | None = None
    identity: str | None = None


# --------------------------------------------------------------- validation


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_400_BAD_REQUEST, code, message, **params)


def clean_name(value: Any) -> str:
    if not isinstance(value, str) or not NAME_RE.match(value):
        raise _bad(
            "target_deployment_name_invalid",
            "the name must be 3 to 28 lowercase letters, digits or dashes, starting with a letter",
        )
    return value


def clean_image(value: Any) -> str:
    if not isinstance(value, str) or not IMAGE_RE.match(value.strip()) or " " in value.strip():
        raise _bad("target_image_invalid", "the container image reference is not valid")
    return value.strip()


def clean_env(value: Any) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > 40:
        raise _bad("target_env_invalid", "env must be an object of at most 40 variables")
    out: dict[str, str] = {}
    for k, v in value.items():
        if not isinstance(k, str) or not ENV_NAME_RE.match(k) or not isinstance(v, str | int | float | bool):
            raise _bad("target_env_invalid", "env must be an object of at most 40 variables")
        if k.upper().startswith(("AWS_", "AZURE_", "GOOGLE_")) and "KEY" in k.upper():
            # Credentials never travel in a deployment spec.
            raise _bad("target_env_invalid", "env must be an object of at most 40 variables")
        out[k] = str(v)[:2000]
    return out


def clean_autoscale(value: Any, *, max_replicas_cap: int | None = None) -> dict[str, Any]:
    """Validate the platform's autoscaling settings (one shape for every target)."""
    raw = value if isinstance(value, dict) else {}
    metric = raw.get("metric", "none")
    if metric not in METRICS:
        raise _bad(
            "target_autoscale_invalid",
            "autoscale metric must be cpu, rps, concurrency, gpu or none",
            field="metric",
        )

    def num(key: str, default: int, lo: int, hi: int) -> int:
        v = raw.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int | float) or v != int(v) or not lo <= v <= hi:
            raise _bad(
                "target_autoscale_invalid",
                f"{key} must be a whole number from {lo} to {hi}",
                field=key,
            )
        return int(v)

    scale_to_zero = bool(raw.get("scale_to_zero", False))
    min_r = 0 if scale_to_zero else num("min_replicas", 1, 1, 100)
    max_r = num("max_replicas", max(1, min_r), 1, 100)
    if max_r < max(1, min_r):
        raise _bad("target_autoscale_invalid", "max_replicas must be at least min_replicas", field="max_replicas")
    target = raw.get("target")
    if metric != "none":
        if target is None:
            target = {"cpu": 70, "rps": 20, "concurrency": 10, "gpu": 70}[metric]
        if isinstance(target, bool) or not isinstance(target, int | float) or not 1 <= target <= 100_000:
            raise _bad("target_autoscale_invalid", "target must be a number from 1 to 100000", field="target")
        if metric in ("cpu", "gpu") and target > 100:
            raise _bad("target_autoscale_invalid", "a utilisation target is a percentage (1 to 100)", field="target")
        target = float(target) if isinstance(target, float) and target != int(target) else int(target)
    else:
        target = None
    if max_replicas_cap is not None and max_r > max_replicas_cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "target_replicas_limit",
            f"The evaluation allows up to {max_replicas_cap} replica(s) per deployment on a target. "
            "Lower the replicas, or see the Usage page for your evaluation limits.",
            max=max_replicas_cap,
        )
    return {
        "min_replicas": min_r,
        "max_replicas": max_r,
        "metric": metric,
        "target": target,
        "scale_to_zero": scale_to_zero,
    }


def clean_resources(value: Any) -> dict[str, Any]:
    raw = value if isinstance(value, dict) else {}

    def num(key: str, default: float, lo: float, hi: float, *, integer: bool = False) -> Any:
        v = raw.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= v <= hi or (integer and v != int(v)):
            raise _bad(
                "target_resources_invalid",
                f"{key} must be a number from {lo:g} to {hi:g}",
                field=key,
            )
        return int(v) if integer else float(v)

    gpu_type = raw.get("gpu_type")
    if gpu_type is not None and (not isinstance(gpu_type, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,60}", gpu_type)):
        raise _bad("target_resources_invalid", "gpu_type is not valid", field="gpu_type")
    instance_type = raw.get("instance_type")
    if instance_type is not None and (
        not isinstance(instance_type, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,60}", instance_type)
    ):
        raise _bad("target_resources_invalid", "instance_type is not valid", field="instance_type")
    return {
        "cpu": num("cpu", 1.0, 0.1, 96),
        "memory_mb": num("memory_mb", 2048, 128, 1_048_576, integer=True),
        "gpu_count": num("gpu_count", 0, 0, 16, integer=True),
        "gpu_type": gpu_type,
        "instance_type": instance_type,
    }


def split_percent(percent: Any) -> int:
    if isinstance(percent, bool) or not isinstance(percent, int | float) or percent != int(percent) or not 1 <= percent <= 100:
        raise _bad("target_traffic_invalid", "traffic must be whole percentages that add up to 100")
    return int(percent)
