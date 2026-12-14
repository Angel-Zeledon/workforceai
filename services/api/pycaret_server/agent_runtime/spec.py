"""AgentSpec: the one JSON that defines what an agent may do.

Same shape from the UI, the REST API, the SDK and an LLM-drafted payload. ``normalize`` refuses
anything it does not understand (coded ``agent_spec_invalid`` with the offending ``field``) and
fills the defaults, so two specs that mean the same thing hash the same.

Shape::

    {
      "instructions": "...",                       # system prompt, 1..8000 chars
      "model": {"backend": "workspace"},           # the workspace LLM provider (LLMRouter)
      "tools": ["list_runs", "deployment:churn"],  # names from the catalogue
      "limits": {"max_steps": 8, "max_tool_calls": 10, "max_write_calls": 3,
                 "timeout_s": 300, "max_tokens": 60000},
      "approval": {"write": "approve", "destructive": "approve",
                   "overrides": {"comment_on_run": "auto"}},
      "deny": ["rollback_*"],                       # glob patterns, always refused
      "output_schema": {...}                        # optional JSON schema of the final answer
    }

Risk policy: ``read`` tools run on their own; ``write`` tools wait for a human unless the spec
says ``auto`` (an explicit, versioned choice); ``destructive`` tools can never be ``auto``.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
from typing import Any

from pycaret_server.agent_runtime.errors import AgentError
from pycaret_server.config import get_settings

DEFAULT_LIMITS: dict[str, int] = {
    "max_steps": 8,
    "max_tool_calls": 10,
    "max_write_calls": 3,
    "timeout_s": 300,
    "max_tokens": 60_000,
}
_LIMIT_BOUNDS: dict[str, tuple[int, int]] = {
    "max_steps": (1, 500),
    "max_tool_calls": (0, 500),
    "max_write_calls": (0, 100),
    "timeout_s": (10, 86_400),
    "max_tokens": (1000, 5_000_000),
}
APPROVAL_MODES = ("auto", "approve", "deny")
MAX_INSTRUCTIONS = 8000
MAX_TOOLS = 40


def _invalid(field: str, problem: str) -> AgentError:
    return AgentError(
        "agent_spec_invalid",
        f"The agent definition is not valid ({field}: {problem}).",
        field=field,
        problem=problem,
    )


def _limits(raw: Any) -> dict[str, int]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise _invalid("limits", "must be an object")
    unknown = set(raw) - set(DEFAULT_LIMITS)
    if unknown:
        raise _invalid("limits", f"unknown keys {sorted(unknown)}")
    s = get_settings()
    out = dict(DEFAULT_LIMITS)
    for key, value in raw.items():
        if not isinstance(value, int) or isinstance(value, bool):
            raise _invalid(f"limits.{key}", "must be an integer")
        lo, hi = _LIMIT_BOUNDS[key]
        if key == "max_steps":
            hi = min(hi, s.agentrt_max_steps)
        if key == "timeout_s":
            hi = min(hi, s.agentrt_max_timeout_seconds)
        if not lo <= value <= hi:
            raise _invalid(f"limits.{key}", f"must be between {lo} and {hi}")
        out[key] = value
    return out


def _approval(raw: Any, tools: list[str], risks: dict[str, str]) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise _invalid("approval", "must be an object")
    unknown = set(raw) - {"write", "destructive", "overrides"}
    if unknown:
        raise _invalid("approval", f"unknown keys {sorted(unknown)}")
    write = raw.get("write", "approve")
    destructive = raw.get("destructive", "approve")
    if write not in APPROVAL_MODES:
        raise _invalid("approval.write", "must be auto, approve or deny")
    if destructive not in ("approve", "deny"):
        raise _invalid("approval.destructive", "must be approve or deny (never auto)")
    overrides_raw = raw.get("overrides") or {}
    if not isinstance(overrides_raw, dict):
        raise _invalid("approval.overrides", "must be an object")
    overrides: dict[str, str] = {}
    for name, mode in sorted(overrides_raw.items()):
        if name not in tools:
            raise _invalid(f"approval.overrides.{name}", "is not one of the agent's tools")
        if mode not in APPROVAL_MODES:
            raise _invalid(f"approval.overrides.{name}", "must be auto, approve or deny")
        if mode == "auto" and risks.get(name) == "destructive":
            raise _invalid(
                f"approval.overrides.{name}", "a destructive tool can never run without approval"
            )
        overrides[name] = mode
    return {"write": write, "destructive": destructive, "overrides": overrides}


def normalize(raw: Any, known_tools: dict[str, str]) -> dict[str, Any]:
    """Validated, defaulted spec. ``known_tools`` maps tool name -> risk class.

    A ``deployment:<slug>`` tool is accepted when the slug is a plain endpoint name; whether
    the deployment exists is checked when a run calls it (deployments come and go).
    """
    if not isinstance(raw, dict):
        raise _invalid("spec", "must be an object")
    unknown = set(raw) - {
        "instructions",
        "model",
        "tools",
        "limits",
        "approval",
        "deny",
        "output_schema",
    }
    if unknown:
        raise _invalid("spec", f"unknown keys {sorted(unknown)}")
    instructions = raw.get("instructions")
    if not isinstance(instructions, str) or not instructions.strip():
        raise _invalid("instructions", "required")
    if len(instructions) > MAX_INSTRUCTIONS:
        raise _invalid("instructions", f"at most {MAX_INSTRUCTIONS} characters")
    model = raw.get("model") or {"backend": "workspace"}
    if (
        not isinstance(model, dict)
        or model.get("backend", "workspace") != "workspace"
        or set(model) - {"backend"}
    ):
        raise _invalid("model", "only the workspace LLM provider is supported")
    tools_raw = raw.get("tools") or []
    if not isinstance(tools_raw, list) or not all(isinstance(t, str) for t in tools_raw):
        raise _invalid("tools", "must be a list of tool names")
    if len(tools_raw) > MAX_TOOLS:
        raise _invalid("tools", f"at most {MAX_TOOLS} tools")
    tools: list[str] = []
    risks: dict[str, str] = {}
    for name in tools_raw:
        if name in tools:
            continue
        if name.startswith("deployment:"):
            slug = name.split(":", 1)[1]
            if not slug or not all(c.isalnum() or c in "-_" for c in slug) or len(slug) > 100:
                raise _invalid(f"tools.{name}", "not a valid endpoint name")
            risks[name] = "read"
        elif name in known_tools:
            risks[name] = known_tools[name]
        else:
            raise _invalid(f"tools.{name}", "unknown tool")
        tools.append(name)
    deny_raw = raw.get("deny") or []
    if not isinstance(deny_raw, list) or not all(isinstance(d, str) and d for d in deny_raw):
        raise _invalid("deny", "must be a list of patterns")
    output_schema = raw.get("output_schema")
    if output_schema is not None and not isinstance(output_schema, dict):
        raise _invalid("output_schema", "must be a JSON schema object")
    return {
        "instructions": instructions.strip(),
        "model": {"backend": "workspace"},
        "tools": sorted(tools),
        "limits": _limits(raw.get("limits")),
        "approval": _approval(raw.get("approval"), tools, risks),
        "deny": sorted(set(deny_raw)),
        "output_schema": output_schema,
    }


def spec_hash(spec: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def denied(spec: dict[str, Any], tool: str) -> bool:
    return any(fnmatch.fnmatchcase(tool, pat) for pat in spec.get("deny") or [])


def mode_for(spec: dict[str, Any], tool: str, risk: str) -> str:
    """``auto`` | ``approve`` | ``deny`` for one tool call (before caps and schema checks)."""
    if denied(spec, tool):
        return "deny"
    approval = spec.get("approval") or {}
    override = (approval.get("overrides") or {}).get(tool)
    if risk == "read":
        return override if override in ("approve", "deny") else "auto"
    if risk == "destructive":
        mode = override or approval.get("destructive", "approve")
        return "deny" if mode == "deny" else "approve"
    return override or approval.get("write", "approve")
