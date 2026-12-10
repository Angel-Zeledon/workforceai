"""Validation of a fine-tuning request and the command a compute agent runs for it."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

MODES = ("classification", "ner", "llm_lora", "llm_qlora", "hosted")
LOCAL_MODES = ("classification", "ner", "llm_lora", "llm_qlora")
LORA_TARGETS = frozenset(
    {"q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj", "query", "value", "key",
     "dense", "c_attn", "c_proj", "qkv_proj", "all-linear"}
)
MODE_KIND = {"classification": ("classifier",), "ner": ("classifier", "ner"),
             "llm_lora": ("llm",), "llm_qlora": ("llm",)}
_COL = re.compile(r"^.{1,256}$", re.S)

#: name -> (default, min, max, integer)
HYPER: dict[str, tuple[float, float, float, bool]] = {
    "epochs": (3, 1, 10, True),
    "learning_rate": (2e-5, 1e-7, 1e-2, False),
    "batch_size": (16, 1, 128, True),
    "max_length": (256, 16, 4096, True),
    "grad_accum": (1, 1, 64, True),
    "warmup_ratio": (0.05, 0.0, 0.5, False),
    "weight_decay": (0.01, 0.0, 0.5, False),
    "eval_fraction": (0.15, 0.05, 0.5, False),
    "seed": (42, 0, 2**31 - 1, True),
    "lora_r": (16, 1, 64, True),
    "lora_alpha": (32, 1, 256, True),
    "lora_dropout": (0.05, 0.0, 0.5, False),
}
LLM_DEFAULTS = {"learning_rate": 2e-4, "batch_size": 4, "max_length": 512, "grad_accum": 4, "epochs": 2}


def _param_error(name: str, lo: float, hi: float, message: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "finetune_param_invalid",
        message,
        name=name,
        min=lo,
        max=hi,
    )


def _num(raw: dict[str, Any], name: str, defaults: dict[str, float] | None = None) -> float | int:
    default, lo, hi, is_int = HYPER[name]
    if defaults and name in defaults:
        default = defaults[name]
    v = raw.get(name, default)
    if v is None:
        v = default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise _param_error(name, lo, hi, f"{name} must be a number")
    if v < lo or v > hi:
        raise _param_error(name, lo, hi, f"{name} must be between {lo} and {hi}")
    return int(v) if is_int else float(v)


def _col(columns: list[str], raw: Any, field: str) -> str:
    if not isinstance(raw, str) or not _COL.match(raw):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_column_required",
            f"pick the {field} column",
            field=field,
        )
    if raw not in columns:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_column_not_found",
            f"column {raw!r} is not in the data",
            column=raw[:80],
        )
    return raw


number = _num
column = _col


def normalize(mode: str, raw: dict[str, Any], columns: list[str]) -> dict[str, Any]:
    """The clean config of a local job, or a coded 422. ``raw`` never reaches a shell."""
    if mode not in LOCAL_MODES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_mode_invalid",
            "unknown fine-tuning mode",
            mode=str(mode)[:30],
        )
    llm = mode.startswith("llm")
    defaults = LLM_DEFAULTS if llm else None
    out: dict[str, Any] = {name: _num(raw, name, defaults) for name in HYPER}
    if mode in ("classification", "ner"):
        for k in ("lora_r", "lora_alpha", "lora_dropout"):
            out.pop(k)
    if mode == "classification":
        out["text_column"] = _col(columns, raw.get("text_column"), "text")
        out["label_column"] = _col(columns, raw.get("label_column"), "label")
    elif mode == "ner":
        out["tokens_column"] = _col(columns, raw.get("tokens_column"), "tokens")
        out["tags_column"] = _col(columns, raw.get("tags_column"), "tags")
    else:
        out["prompt_column"] = _col(columns, raw.get("prompt_column"), "prompt")
        out["response_column"] = _col(columns, raw.get("response_column"), "response")
        sp = raw.get("system_prompt")
        if sp is not None:
            if not isinstance(sp, str) or len(sp) > 2000:
                raise _param_error("system_prompt", 0, 2000, "system_prompt is too long")
            out["system_prompt"] = sp
        targets = raw.get("target_modules") or ["all-linear"]
        if (
            not isinstance(targets, list)
            or not targets
            or len(targets) > 12
            or any(t not in LORA_TARGETS for t in targets)
        ):
            raise _param_error("target_modules", 1, 12, "unknown LoRA target module")
        out["target_modules"] = list(dict.fromkeys(targets))
        if out["lora_alpha"] > 8 * out["lora_r"]:
            raise _param_error("lora_alpha", 1, 8 * out["lora_r"], "lora_alpha is too large for this rank")
    return out


@dataclass
class AgentJob:
    """What :class:`~pycaret_server.finetune.submit.JobSubmitter` receives."""

    command: list[str]
    env: dict[str, str]
    inputs: dict[str, Any]
    resources: dict[str, Any]


def hub_ref(hub_id: str, revision: str | None) -> str:
    return f"{hub_id}@{revision}" if revision else hub_id


def vram_needed(model: Any, mode: str) -> float | None:
    key = {"llm_lora": "lora", "llm_qlora": "qlora"}.get(mode, "full")
    return (model.vram_finetune_gb or {}).get(key) if model is not None else None


def build_agent_job(job_id: str, mode: str, base_model: str, config: dict[str, Any], *, vram_gb: float | None,
                    data_source_id: str) -> AgentJob:
    """The command + env for one training job. Everything dynamic travels as JSON in one argument."""
    payload = {"job_id": job_id, "mode": mode, "base_model": base_model, "config": config,
               "data_file": "data/train.csv", "output_dir": "out"}
    command = ["python", "-I", "-m", "pycaret_server.finetune.train_script", "--spec", json.dumps(payload,
               separators=(",", ":"))]
    env = {"HF_HUB_DISABLE_TELEMETRY": "1", "TOKENIZERS_PARALLELISM": "false", "FT_JOB_ID": job_id}
    res: dict[str, Any] = {"gpu": 1, "min_vram_gb": vram_gb, "timeout_seconds": 6 * 3600,
                           "kind": "finetune"}
    inputs = {"data": [{"data_source_id": data_source_id, "path": "data/train.csv", "format": "csv"}],
              "outputs": ["out/result.json", "out/adapter", "out/model"]}
    return AgentJob(command, env, inputs, res)


def shell_preview(job: AgentJob) -> str:
    """The command as a user would type it (display only; never executed through a shell)."""
    return " ".join(shlex.quote(p) for p in job.command)
