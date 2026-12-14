"""vLLM (Apache-2.0) as a serving engine for foundation and fine-tuned LLMs.

The platform never imports vLLM: it only describes the container (image, arguments, GPU) that a
Kubernetes manifest, a serving runtime or a deploy target runs. The container speaks the
OpenAI-compatible API on port 8000, so it plugs into the LLM gateway as a ``vllm`` provider.
Weights come from the Hugging Face hub (or a path the container can read); this module never
downloads them and carries no tokens.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import status

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

PORT = 8000
HEALTH_PATH = "/health"
API_PATH = "/v1/chat/completions"
DTYPES = ("auto", "half", "float16", "bfloat16", "float32")
QUANTIZATIONS = ("awq", "gptq", "fp8", "bitsandbytes")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@:-]{0,199}$")
SERVED_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_400_BAD_REQUEST, code, message, **params)


def default_image() -> str:
    return get_settings().deploy_vllm_image


def clean_config(value: Any, *, gpu_count: int) -> dict[str, Any]:
    """Validate the vLLM settings: ``model`` (required) and a few well-known knobs."""
    raw = value if isinstance(value, dict) else {}
    model = raw.get("model")
    if not isinstance(model, str) or not MODEL_RE.match(model) or ".." in model:
        raise _bad("target_vllm_model_invalid", "the model must be a Hugging Face repo id or a path the container can read")
    out: dict[str, Any] = {"model": model}
    served = raw.get("served_model_name")
    if served is not None:
        if not isinstance(served, str) or not SERVED_RE.match(served):
            raise _bad("target_vllm_model_invalid", "the model must be a Hugging Face repo id or a path the container can read")
        out["served_model_name"] = served
    for key, lo, hi in (("max_model_len", 128, 2_000_000), ("tensor_parallel_size", 1, 16)):
        if raw.get(key) is not None:
            v = raw[key]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                raise _bad("target_vllm_option_invalid", f"{key} is not valid", field=key)
            out[key] = v
    if raw.get("gpu_memory_utilization") is not None:
        v = raw["gpu_memory_utilization"]
        if isinstance(v, bool) or not isinstance(v, int | float) or not 0.1 <= v <= 0.98:
            raise _bad("target_vllm_option_invalid", "gpu_memory_utilization is not valid", field="gpu_memory_utilization")
        out["gpu_memory_utilization"] = float(v)
    if raw.get("dtype") is not None:
        if raw["dtype"] not in DTYPES:
            raise _bad("target_vllm_option_invalid", "dtype is not valid", field="dtype")
        out["dtype"] = raw["dtype"]
    if raw.get("quantization") is not None:
        if raw["quantization"] not in QUANTIZATIONS:
            raise _bad("target_vllm_option_invalid", "quantization is not valid", field="quantization")
        out["quantization"] = raw["quantization"]
    tp = out.get("tensor_parallel_size")
    if tp is not None and tp > max(1, gpu_count):
        raise _bad("target_vllm_option_invalid", "tensor_parallel_size cannot exceed the GPUs requested", field="tensor_parallel_size")
    return out


def container_args(cfg: dict[str, Any], *, served_name: str, gpu_count: int) -> list[str]:
    """Arguments of the ``vllm/vllm-openai`` image (its entrypoint is the API server)."""
    args = [
        "--model",
        cfg["model"],
        "--served-model-name",
        cfg.get("served_model_name") or served_name,
        "--host",
        "0.0.0.0",  # noqa: S104 - the container's own interface
        "--port",
        str(PORT),
        "--tensor-parallel-size",
        str(cfg.get("tensor_parallel_size") or max(1, gpu_count)),
    ]
    for flag, key in (
        ("--max-model-len", "max_model_len"),
        ("--dtype", "dtype"),
        ("--quantization", "quantization"),
        ("--gpu-memory-utilization", "gpu_memory_utilization"),
    ):
        if cfg.get(key) is not None:
            args += [flag, str(cfg[key])]
    return args


def gateway_provider(base_url: str, served_name: str) -> dict[str, Any]:
    """Body to create the matching LLM-gateway provider (the operator pastes the real URL)."""
    return {
        "kind": "vllm",
        "protocol": "openai",
        "base_url": base_url.rstrip("/") + "/v1",
        "model": served_name,
    }
