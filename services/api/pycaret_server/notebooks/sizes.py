"""Notebook server sizes (CPU / RAM / GPU), like an instance-type picker.

The catalogue is data: operators may replace or extend it with ``PYCARET_NOTEBOOK_SIZES_JSON``
(``{"name": {"cpu": 2, "memory_mb": 4096, "gpu": 0, "label": "..."}}``). A size is *available* for
a workspace when it fits the plan caps and, if an agent is named, the hardware that agent reported.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

_NAME = re.compile(r"[a-z][a-z0-9-]{0,23}")


@dataclass(frozen=True)
class Size:
    name: str
    cpu: float
    memory_mb: int
    gpu: int = 0
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_SIZES: tuple[Size, ...] = (
    Size("small", 1, 2048, 0, "Small (1 CPU, 2 GB)"),
    Size("medium", 2, 4096, 0, "Medium (2 CPU, 4 GB)"),
    Size("large", 4, 16384, 0, "Large (4 CPU, 16 GB)"),
    Size("xlarge", 8, 32768, 0, "Extra large (8 CPU, 32 GB)"),
    Size("gpu-small", 4, 16384, 1, "GPU (4 CPU, 16 GB, 1 GPU)"),
)


def catalogue(raw_json: str | None = None) -> dict[str, Size]:
    """The size catalogue; a bad override is ignored size by size, never fatal."""
    out = {s.name: s for s in DEFAULT_SIZES}
    if not raw_json:
        return out
    try:
        data = json.loads(raw_json)
    except ValueError:
        return out
    if not isinstance(data, dict):
        return out
    for name, spec in data.items():
        if not isinstance(name, str) or not _NAME.fullmatch(name) or not isinstance(spec, dict):
            continue
        if spec is None:
            continue
        try:
            cpu = float(spec["cpu"])
            mem = int(spec["memory_mb"])
            gpu = int(spec.get("gpu", 0))
        except (KeyError, TypeError, ValueError):
            continue
        if not (0.25 <= cpu <= 256 and 256 <= mem <= 4_194_304 and 0 <= gpu <= 16):
            continue
        out[name] = Size(name, cpu, mem, gpu, str(spec.get("label") or name)[:60])
    return out


def unavailable_reason(
    size: Size,
    *,
    max_cpu: float | None = None,
    max_memory_mb: int | None = None,
    allow_gpu: bool = True,
    agent_info: dict[str, Any] | None = None,
) -> str | None:
    """Why ``size`` cannot be used here, or ``None``. Codes: ``plan_cpu``, ``plan_memory``,
    ``plan_gpu``, ``agent_cpu``, ``agent_memory``, ``agent_gpu``."""
    if max_cpu is not None and size.cpu > max_cpu:
        return "plan_cpu"
    if max_memory_mb is not None and size.memory_mb > max_memory_mb:
        return "plan_memory"
    if size.gpu and not allow_gpu:
        return "plan_gpu"
    if agent_info is not None:
        cpus = agent_info.get("cpu_count")
        ram = agent_info.get("ram_gb")
        gpus = agent_info.get("gpus") or []
        if isinstance(cpus, (int, float)) and cpus and size.cpu > cpus:
            return "agent_cpu"
        if isinstance(ram, (int, float)) and ram and size.memory_mb > ram * 1024:
            return "agent_memory"
        if size.gpu and len(gpus) < size.gpu:
            return "agent_gpu"
    return None
