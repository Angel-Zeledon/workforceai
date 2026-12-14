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

agents-ship adds optional keys (absent = off, so older specs hash the same)::

      "model": {"backend": "endpoint", "alias": "support-llm"},   # gateway alias: budget,
                                                                 # rate limits, guardrails
      "run_as": "agent",                    # tools run with the agent's own key (default
                                            # "initiator": the person or trigger owner)
      "memory": {"thread_messages": 10, "long_term": true, "recall_k": 3,
                 "retention_days": 90},
      "rag": {"pipelines": ["<id>"], "top_k": 4},   # context retrieved for the task input
      "guardrails": {"input": {...}, "output": {...}},  # RagOps guardrail policy shape
      "budget": {"max_cost_usd": 0.5}       # per run

Typed tool families besides the built-ins: ``deployment:<endpoint>``, ``rag:<pipeline id>``,
``ask_data:<data source id>`` (governed question, row security of the source),
``saved_query:<id>`` (analyst saved queries, when installed) and ``agent:<name>`` (another
agent, run as a child with a depth cap).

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
#: Typed tool families: prefix -> risk class.
FAMILIES: dict[str, str] = {
    "deployment:": "read",
    "rag:": "read",
    "ask_data:": "read",
    "saved_query:": "read",
    "agent:": "write",
}
_ID_CHARS = "-_."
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
        "run_as",
        "memory",
        "rag",
        "guardrails",
        "budget",
    }
    if unknown:
        raise _invalid("spec", f"unknown keys {sorted(unknown)}")
    instructions = raw.get("instructions")
    if not isinstance(instructions, str) or not instructions.strip():
        raise _invalid("instructions", "required")
    if len(instructions) > MAX_INSTRUCTIONS:
        raise _invalid("instructions", f"at most {MAX_INSTRUCTIONS} characters")
    model = _model(raw.get("model"))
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
        fam = next((f for f in FAMILIES if name.startswith(f)), None)
        if fam is not None:
            ref = name[len(fam):]
            ok = ref and len(ref) <= 100 and all(c.isalnum() or c in _ID_CHARS or
                                                 (fam == "agent:" and c == " ") for c in ref)
            if not ok:
                raise _invalid(f"tools.{name}", "not a valid name or id")
            risks[name] = FAMILIES[fam]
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
    out: dict[str, Any] = {
        "instructions": instructions.strip(),
        "model": model,
        "tools": sorted(tools),
        "limits": _limits(raw.get("limits")),
        "approval": _approval(raw.get("approval"), tools, risks),
        "deny": sorted(set(deny_raw)),
        "output_schema": output_schema,
    }
    run_as = raw.get("run_as", "initiator")
    if run_as not in ("initiator", "agent"):
        raise _invalid("run_as", "must be initiator or agent")
    if run_as == "agent":
        out["run_as"] = "agent"
    for key, fn in (("memory", _memory), ("rag", _rag), ("guardrails", _guardrails),
                    ("budget", _budget)):  # fmt: skip
        if raw.get(key) is not None:
            value = fn(raw[key])
            if value:
                out[key] = value
    return out


def _model(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {"backend": "workspace"}
    if not isinstance(raw, dict):
        raise _invalid("model", "must be an object")
    backend = raw.get("backend", "workspace")
    if backend == "workspace" and not set(raw) - {"backend"}:
        return {"backend": "workspace"}
    if backend == "endpoint" and not set(raw) - {"backend", "alias"}:
        alias = raw.get("alias")
        if not isinstance(alias, str) or not alias.strip() or len(alias) > 100:
            raise _invalid("model.alias", "the name of an LLM endpoint of the workspace")
        return {"backend": "endpoint", "alias": alias.strip()}
    raise _invalid("model", "backend must be workspace or endpoint (with an alias)")


def _int(raw: dict[str, Any], key: str, field: str, lo: int, hi: int, default: int) -> int:
    v = raw.get(key, default)
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise _invalid(field, f"must be an integer between {lo} and {hi}")
    return v


def _memory(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _invalid("memory", "must be an object")
    unknown = set(raw) - {"thread_messages", "long_term", "recall_k", "retention_days"}
    if unknown:
        raise _invalid("memory", f"unknown keys {sorted(unknown)}")
    long_term = raw.get("long_term", False)
    if not isinstance(long_term, bool):
        raise _invalid("memory.long_term", "must be true or false")
    out: dict[str, Any] = {
        "thread_messages": _int(raw, "thread_messages", "memory.thread_messages", 0, 50, 10),
        "long_term": long_term,
    }
    if long_term:
        out["recall_k"] = _int(raw, "recall_k", "memory.recall_k", 0, 10, 3)
        out["retention_days"] = _int(raw, "retention_days", "memory.retention_days", 1, 3650, 90)
    return out


def _rag(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _invalid("rag", "must be an object")
    unknown = set(raw) - {"pipelines", "top_k"}
    if unknown:
        raise _invalid("rag", f"unknown keys {sorted(unknown)}")
    pipes = raw.get("pipelines") or []
    if (not isinstance(pipes, list) or len(pipes) > 5
            or not all(isinstance(p, str) and 0 < len(p) <= 64 for p in pipes)):  # fmt: skip
        raise _invalid("rag.pipelines", "a list of at most 5 RAG pipeline ids")
    if not pipes:
        return {}
    return {"pipelines": sorted(set(pipes)), "top_k": _int(raw, "top_k", "rag.top_k", 1, 10, 4)}


def _guardrails(raw: Any) -> dict[str, Any]:
    """Same shape as an LLM endpoint's guardrail policy (``ragops.guardrails.normalize``)."""
    if not isinstance(raw, dict):
        raise _invalid("guardrails", "must be an object")
    try:
        from pycaret_server.ragops import guardrails as g

        cfg = g.normalize(raw)
    except AgentError:
        raise
    except Exception as exc:  # noqa: BLE001 - its own coded ApiError
        detail = getattr(exc, "detail", None) or str(exc)
        raise _invalid("guardrails", str(detail)[:200]) from None
    return cfg or {}


def _budget(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) - {"max_cost_usd"}:
        raise _invalid("budget", "only max_cost_usd is supported")
    v = raw.get("max_cost_usd")
    if v is None:
        return {}
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 1000:
        raise _invalid("budget.max_cost_usd", "must be between 0 and 1000 (USD)")
    return {"max_cost_usd": float(v)}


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
