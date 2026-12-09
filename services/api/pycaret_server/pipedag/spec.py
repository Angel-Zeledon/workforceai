"""Pipeline definitions: normalize, validate, hash, order, YAML.

A definition is a JSON object ``{name, description?, params?, steps[]}`` (see
``design-pipedag.md``). :func:`validate_spec` never raises for a user mistake:
it returns every error found (``code``, ``message``, ``step_id``, ``params``)
so the editor can mark all of them at once. A normalized spec is idempotent
(``normalize(normalize(x)) == normalize(x)``), which makes ``spec_hash`` a
reliable "did anything change" test for ``apply``.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.pipedag import expr as ex
from pycaret_server.pipedag.catalog import PARAM_TYPES, STEP_TYPES

MAX_SPEC_BYTES = 256 * 1024
HARD_MAX_STEPS = 200
MAX_NAME = 128
MAX_TIMEOUT_SECONDS = 7 * 24 * 3600
MAX_ATTEMPTS = 10
STEP_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
PARAM_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
#: Params whose value names another step of the pipeline.
REF_PARAMS = ("from", "run_from", "register_from", "approval_from")


@dataclass
class ValidationResult:
    spec: dict[str, Any] | None
    errors: list[dict[str, Any]] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors and self.spec is not None


def _perr(
    errors: list[dict[str, Any]], code: str, message: str, step_id: str | None = None, **params: Any
) -> None:
    errors.append({"code": code, "message": message, "step_id": step_id, "params": params})


def canonical_json(spec: Any) -> str:
    return json.dumps(spec, sort_keys=True, separators=(",", ":"), default=str)


def spec_hash(spec: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(spec).encode("utf8")).hexdigest()


def _infer_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return "string"


def type_ok(value: Any, type_: str) -> bool:
    if type_ == "any" or value is None:
        return True
    if type_ == "string":
        return isinstance(value, str)
    if type_ == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_ == "boolean":
        return isinstance(value, bool)
    if type_ == "list":
        return isinstance(value, list)
    if type_ == "object":
        return isinstance(value, dict)
    return False


def _is_template(value: Any) -> bool:
    return isinstance(value, str) and "{{" in value


def _normalize_params_decl(raw: Any, errors: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if raw in (None, {}, []):
        return out
    if not isinstance(raw, dict):
        _perr(errors, "pipeline_invalid_spec", "params must be an object", detail="params")
        return out
    for name, decl in raw.items():
        if not isinstance(name, str) or not PARAM_NAME.match(name):
            _perr(errors, "pipeline_bad_param", f"bad parameter name {name!r}", param=str(name))
            continue
        if isinstance(decl, dict) and set(decl) & {"type", "default", "required", "description"}:
            d = dict(decl)
        else:
            d = {"default": decl}
        t = d.get("type") or _infer_type(d.get("default"))
        if t not in PARAM_TYPES:
            _perr(errors, "pipeline_bad_param", f"unknown type {t!r} for parameter {name}", param=name)
            continue
        default = d.get("default")
        if default is not None and not type_ok(default, t):
            _perr(errors, "pipeline_bad_param", f"default of {name} is not a {t}", param=name)
            continue
        out[name] = {
            "type": t,
            "required": bool(d.get("required", False)),
            "default": default,
            "description": str(d.get("description") or "")[:300],
        }
    return out


def _int_in(value: Any, lo: int, hi: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    iv = int(value)
    return iv if lo <= iv <= hi and iv == value else None


def _normalize_step(raw: Any, errors: list[dict[str, Any]], index: int) -> dict[str, Any] | None:  # noqa: C901, PLR0912
    if not isinstance(raw, dict):
        _perr(errors, "pipeline_invalid_spec", f"step {index + 1} must be an object", detail=str(index + 1))
        return None
    sid = raw.get("id")
    if not isinstance(sid, str) or not STEP_ID.match(sid):
        _perr(
            errors,
            "pipeline_invalid_spec",
            f"step {index + 1}: id must match [a-z][a-z0-9_]{{0,39}}",
            detail=f"step {index + 1} id",
        )
        return None
    typ = raw.get("type")
    if typ not in STEP_TYPES:
        _perr(errors, "pipeline_unknown_step_type", f"unknown step type {typ!r}", sid, type=str(typ))
        return None
    needs = raw.get("needs") or []
    if isinstance(needs, str):
        needs = [needs]
    if not isinstance(needs, list) or not all(isinstance(n, str) for n in needs):
        _perr(errors, "pipeline_invalid_spec", "needs must be a list of step ids", sid, detail="needs")
        needs = []
    params = raw.get("params") or {}
    if not isinstance(params, dict):
        _perr(errors, "pipeline_invalid_spec", "params must be an object", sid, detail="params")
        params = {}

    retry_raw = raw.get("retry") or {}
    retry = {"max_attempts": 1, "backoff_seconds": 0, "backoff_factor": 2, "max_backoff_seconds": 300}
    if not isinstance(retry_raw, dict):
        _perr(errors, "pipeline_invalid_spec", "retry must be an object", sid, detail="retry")
    else:
        for key, lo, hi in (
            ("max_attempts", 1, MAX_ATTEMPTS),
            ("backoff_seconds", 0, 3600),
            ("backoff_factor", 1, 10),
            ("max_backoff_seconds", 0, 3600),
        ):
            if key in retry_raw:
                iv = _int_in(retry_raw[key], lo, hi)
                if iv is None:
                    _perr(errors, "pipeline_invalid_spec", f"retry.{key} must be {lo}-{hi}", sid, detail=f"retry.{key}")
                else:
                    retry[key] = iv
    timeout = raw.get("timeout_seconds")
    if timeout is not None:
        timeout = _int_in(timeout, 1, MAX_TIMEOUT_SECONDS)
        if timeout is None:
            _perr(errors, "pipeline_invalid_spec", "timeout_seconds out of range", sid, detail="timeout_seconds")
    cache_raw = raw.get("cache")
    cache: dict[str, Any] = {"enabled": False}
    if isinstance(cache_raw, bool):
        cache_raw = {"enabled": cache_raw}
    if isinstance(cache_raw, dict):
        cache["enabled"] = bool(cache_raw.get("enabled", True))
        if cache_raw.get("ttl_seconds") is not None:
            ttl = _int_in(cache_raw["ttl_seconds"], 1, 366 * 24 * 3600)
            if ttl is None:
                _perr(errors, "pipeline_invalid_spec", "cache.ttl_seconds out of range", sid, detail="cache.ttl_seconds")
            else:
                cache["ttl_seconds"] = ttl
    elif cache_raw is not None:
        _perr(errors, "pipeline_invalid_spec", "cache must be an object", sid, detail="cache")
    if cache["enabled"] and not STEP_TYPES[typ]["cacheable"]:
        _perr(errors, "pipeline_cache_not_allowed", f"{typ} steps have side effects and cannot be cached", sid, type=typ)

    on_failure = raw.get("on_failure", "fail")
    if on_failure not in ("fail", "continue"):
        _perr(errors, "pipeline_invalid_spec", "on_failure must be fail or continue", sid, detail="on_failure")
        on_failure = "fail"
    when = raw.get("when")
    if when is not None and not isinstance(when, (str, bool)):
        _perr(errors, "pipeline_invalid_spec", "when must be an expression", sid, detail="when")
        when = None
    if isinstance(when, str):
        when = when.strip()
        # ``when: "{{ expr }}"`` and ``when: "expr"`` mean the same.
        m = re.fullmatch(r"\{\{(.*)\}\}", when, flags=re.DOTALL)
        if m:
            when = m.group(1).strip()
    foreach = raw.get("foreach")
    if foreach is not None and not isinstance(foreach, (str, list)):
        _perr(errors, "pipeline_invalid_spec", "foreach must be an expression or a list", sid, detail="foreach")
        foreach = None
    if isinstance(foreach, str):
        foreach = foreach.strip()
        m = re.fullmatch(r"\{\{(.*)\}\}", foreach, flags=re.DOTALL)
        if m:
            foreach = m.group(1).strip()
    max_parallel = raw.get("max_parallel")
    if max_parallel is not None:
        max_parallel = _int_in(max_parallel, 1, 16)
        if max_parallel is None:
            _perr(errors, "pipeline_invalid_spec", "max_parallel must be 1-16", sid, detail="max_parallel")
    return {
        "id": sid,
        "name": str(raw.get("name") or sid)[:80],
        "type": typ,
        "needs": list(dict.fromkeys(needs)),
        "params": params,
        "when": when,
        "foreach": foreach,
        "max_parallel": max_parallel,
        "retry": retry,
        "timeout_seconds": timeout,
        "cache": cache,
        "on_failure": on_failure,
    }


def _check_step_params(step: dict[str, Any], errors: list[dict[str, Any]]) -> None:
    info = STEP_TYPES[step["type"]]
    known = {p["name"]: p for p in info["params"]}
    sid = step["id"]
    for key, value in step["params"].items():
        decl = known.get(key)
        if decl is None:
            _perr(errors, "pipeline_bad_param", f"{step['type']} has no parameter {key!r}", sid, param=key)
            continue
        if _is_template(value) or value is None:
            continue
        if not type_ok(value, decl["type"]):
            _perr(errors, "pipeline_bad_param", f"parameter {key} must be a {decl['type']}", sid, param=key)
        elif decl.get("enum") and value not in decl["enum"]:
            _perr(errors, "pipeline_bad_param", f"parameter {key} must be one of {decl['enum']}", sid, param=key)
    for key, decl in known.items():
        if decl.get("required") and step["params"].get(key) in (None, ""):
            if step["type"] == "evaluate" and key in ("run_from", "run_id"):
                continue
            _perr(errors, "pipeline_param_missing", f"{step['type']} needs {key}", sid, param=key)
    if step["type"] == "evaluate" and not (step["params"].get("run_from") or step["params"].get("run_id")):
        _perr(errors, "pipeline_param_missing", "evaluate needs run_from or run_id", sid, param="run_from")
    if step["type"] == "train" and step["params"].get("mode", "automl") == "automl":
        if not step["params"].get("pipeline_spec_id"):
            _perr(errors, "pipeline_param_missing", "automl training needs pipeline_spec_id", sid, param="pipeline_spec_id")
    if step["type"] == "train" and step["params"].get("mode") == "custom":
        for req in ("repo_id", "entrypoint"):
            if not step["params"].get(req):
                _perr(errors, "pipeline_param_missing", f"custom training needs {req}", sid, param=req)


def _ancestors(steps: dict[str, dict[str, Any]]) -> dict[str, set[str]]:
    memo: dict[str, set[str]] = {}

    def walk(sid: str, stack: tuple[str, ...]) -> set[str]:
        if sid in memo:
            return memo[sid]
        out: set[str] = set()
        for n in steps[sid]["needs"]:
            if n in steps and n not in stack:
                out.add(n)
                out |= walk(n, (*stack, sid))
        memo[sid] = out
        return out

    for s in steps:
        walk(s, ())
    return memo


def find_cycle(steps: dict[str, dict[str, Any]]) -> list[str] | None:
    """One cycle (as a list of step ids) or ``None`` (Kahn's algorithm)."""
    indeg = {s: sum(1 for n in v["needs"] if n in steps) for s, v in steps.items()}
    ready = [s for s, d in indeg.items() if d == 0]
    seen = 0
    kids: dict[str, list[str]] = {s: [] for s in steps}
    for s, v in steps.items():
        for n in v["needs"]:
            if n in steps:
                kids[n].append(s)
    while ready:
        cur = ready.pop()
        seen += 1
        for k in kids[cur]:
            indeg[k] -= 1
            if indeg[k] == 0:
                ready.append(k)
    if seen == len(steps):
        return None
    return sorted(s for s, d in indeg.items() if d > 0)


def layers(spec: dict[str, Any]) -> list[list[str]]:
    """Topological layers (steps of one layer do not depend on each other)."""
    steps = {s["id"]: s for s in spec["steps"]}
    level: dict[str, int] = {}

    def depth(sid: str) -> int:
        if sid not in level:
            level[sid] = 0  # cycle guard (validated specs have none)
            level[sid] = 1 + max((depth(n) for n in steps[sid]["needs"] if n in steps), default=-1)
        return level[sid]

    for s in steps:
        depth(s)
    out: list[list[str]] = [[] for _ in range((max(level.values()) + 1) if level else 0)]
    for s in spec["steps"]:
        out[level[s["id"]]].append(s["id"])
    return out


def descendants(spec: dict[str, Any], roots: set[str]) -> set[str]:
    kids: dict[str, list[str]] = {s["id"]: [] for s in spec["steps"]}
    for s in spec["steps"]:
        for n in s["needs"]:
            if n in kids:
                kids[n].append(s["id"])
    out: set[str] = set()
    stack = list(roots)
    while stack:
        cur = stack.pop()
        for k in kids.get(cur, []):
            if k not in out:
                out.add(k)
                stack.append(k)
    return out


def ancestors_of(spec: dict[str, Any], sid: str) -> set[str]:
    return _ancestors({s["id"]: s for s in spec["steps"]}).get(sid, set())


def _check_expressions(  # noqa: C901, PLR0912
    steps: dict[str, dict[str, Any]],
    ancestors: dict[str, set[str]],
    decl: dict[str, dict[str, Any]],
    errors: list[dict[str, Any]],
) -> None:
    for sid, step in steps.items():
        exprs: list[tuple[str, str]] = []
        if isinstance(step["when"], str):
            exprs.append(("when", step["when"]))
        if isinstance(step["foreach"], str):
            exprs.append(("foreach", step["foreach"]))
        exprs.extend(("params", e) for e in ex.template_expressions(step["params"]))
        if step["type"] == "condition":
            cond = step["params"].get("expression")
            if isinstance(cond, str) and "{{" not in cond:
                exprs.append(("params", cond))
        for where, text in exprs:
            try:
                refs = ex.step_references(text)
                if where == "when" and (ex.uses_name(text, "item") or ex.uses_name(text, "index")):
                    raise ex.ExpressionError("item / index can only be used in params of a foreach step")
                if where != "when" and not step["foreach"] and (
                    ex.uses_name(text, "item") or ex.uses_name(text, "index")
                ):
                    raise ex.ExpressionError("item / index need a foreach on this step")
            except ex.ExpressionError as exc:
                _perr(errors, "pipeline_bad_expression", f"{exc}: {text}", sid, detail=str(exc))
                continue
            for ref in refs:
                if ref not in steps:
                    _perr(errors, "pipeline_unknown_need", f"{text!r} reads unknown step {ref!r}", sid, detail=ref)
                elif ref not in ancestors.get(sid, set()):
                    _perr(
                        errors,
                        "pipeline_bad_expression",
                        f"{text!r} reads step {ref!r}, which is not upstream of {sid!r}",
                        sid,
                        detail=f"{ref} is not upstream",
                    )
            for pname in _param_refs(text):
                if pname not in decl:
                    _perr(errors, "pipeline_bad_param", f"params.{pname} is not declared", sid, param=pname)
        for key in REF_PARAMS:
            ref = step["params"].get(key)
            if isinstance(ref, str) and ref and not _is_template(ref):
                if ref not in steps:
                    _perr(errors, "pipeline_unknown_need", f"{key} names unknown step {ref!r}", sid, detail=ref)
                elif ref not in ancestors.get(sid, set()):
                    _perr(
                        errors,
                        "pipeline_bad_expression",
                        f"{key} names step {ref!r}, which is not upstream of {sid!r}",
                        sid,
                        detail=f"{ref} is not upstream",
                    )


def _param_refs(text: str) -> set[str]:
    import ast

    found: set[str] = set()
    for node in ast.walk(ex.parse(text)):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "params":
            found.add(node.attr)
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id == "params"
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            found.add(node.slice.value)
    return found


def validate_spec(raw: Any, *, max_steps: int | None = None) -> ValidationResult:  # noqa: C901
    """Normalize ``raw`` and report every problem (no exception for user mistakes)."""
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        _perr(errors, "pipeline_invalid_spec", "a pipeline is an object with name and steps", detail="root")
        return ValidationResult(None, errors)
    try:
        size = len(canonical_json(raw).encode("utf8"))
    except (TypeError, ValueError):
        _perr(errors, "pipeline_invalid_spec", "the definition is not plain JSON", detail="root")
        return ValidationResult(None, errors)
    if size > MAX_SPEC_BYTES:
        _perr(errors, "pipeline_spec_too_large", "definition is too large", limit=MAX_SPEC_BYTES)
        return ValidationResult(None, errors)
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME:
        _perr(errors, "pipeline_invalid_spec", "name is required (1-128 characters)", detail="name")
        name = str(name or "")[:MAX_NAME]
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        _perr(errors, "pipeline_invalid_spec", "a pipeline needs at least one step", detail="steps")
        raw_steps = []
    cap = min(max_steps, HARD_MAX_STEPS) if max_steps else HARD_MAX_STEPS
    if len(raw_steps) > cap:
        _perr(errors, "pipeline_too_many_steps", f"at most {cap} steps", limit=cap)
        raw_steps = raw_steps[:cap]
    decl = _normalize_params_decl(raw.get("params"), errors)
    steps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, rs in enumerate(raw_steps):
        step = _normalize_step(rs, errors, i)
        if step is None:
            continue
        if step["id"] in seen:
            _perr(errors, "pipeline_duplicate_step", f"step id {step['id']!r} is used twice", step["id"])
            continue
        seen.add(step["id"])
        steps.append(step)
    by_id = {s["id"]: s for s in steps}
    for s in steps:
        for n in s["needs"]:
            if n == s["id"]:
                _perr(errors, "pipeline_cycle", f"step {n!r} needs itself", s["id"], steps=[n])
            elif n not in by_id:
                _perr(errors, "pipeline_unknown_need", f"{s['id']!r} needs unknown step {n!r}", s["id"], detail=n)
        _check_step_params(s, errors)
    cyc = find_cycle(by_id)
    if cyc:
        _perr(errors, "pipeline_cycle", "the steps depend on each other in a loop", cyc[0], steps=cyc)
    else:
        _check_expressions(by_id, _ancestors(by_id), decl, errors)
    spec = {
        "name": str(name).strip(),
        "description": str(raw.get("description") or "")[:1000],
        "params": decl,
        "steps": steps,
    }
    return ValidationResult(spec, errors)


def resolve_run_params(spec: dict[str, Any], given: dict[str, Any] | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run parameters = declared defaults overridden by ``given``; errors for missing / mistyped."""
    errors: list[dict[str, Any]] = []
    given = dict(given or {})
    out: dict[str, Any] = {}
    for name, decl in spec.get("params", {}).items():
        if name in given:
            val = given.pop(name)
        else:
            val = decl.get("default")
        if val is None and decl.get("required"):
            _perr(errors, "pipeline_param_missing", f"run parameter {name} is required", param=name)
            continue
        if val is not None and not type_ok(val, decl["type"]):
            _perr(errors, "pipeline_bad_param", f"run parameter {name} must be a {decl['type']}", param=name)
            continue
        out[name] = val
    # Extra values (git sha, trigger payload) ride along under their own names.
    for k, v in given.items():
        if isinstance(k, str) and PARAM_NAME.match(k):
            out[k] = v
        else:
            _perr(errors, "pipeline_bad_param", f"bad parameter name {k!r}", param=str(k))
    return out, errors


# ---------------------------------------------------------------------- YAML


def load_yaml(text: str) -> Any:
    """Parse YAML text safely (no python tags); raises ``ValueError`` with a short reason."""
    import yaml

    if len(text.encode("utf8")) > MAX_SPEC_BYTES:
        raise ValueError("yaml is too large")
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark is not None else ""
        raise ValueError(f"{getattr(exc, 'problem', None) or 'invalid YAML'}{where}") from None


def dump_yaml(spec: dict[str, Any]) -> str:
    """Canonical YAML of a normalized spec, keys in a readable fixed order."""
    import yaml

    class _Dumper(yaml.SafeDumper):
        def ignore_aliases(self, data: Any) -> bool:  # noqa: ARG002
            return True

    def clean(step: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"id": step["id"]}
        if step.get("name") and step["name"] != step["id"]:
            out["name"] = step["name"]
        out["type"] = step["type"]
        if step["needs"]:
            out["needs"] = step["needs"]
        if step["params"]:
            out["params"] = step["params"]
        if step.get("when") is not None:
            out["when"] = step["when"]
        if step.get("foreach") is not None:
            out["foreach"] = step["foreach"]
        if step.get("max_parallel"):
            out["max_parallel"] = step["max_parallel"]
        if step["retry"]["max_attempts"] > 1 or step["retry"]["backoff_seconds"]:
            out["retry"] = step["retry"]
        if step.get("timeout_seconds"):
            out["timeout_seconds"] = step["timeout_seconds"]
        if step["cache"].get("enabled"):
            out["cache"] = step["cache"]
        if step.get("on_failure", "fail") != "fail":
            out["on_failure"] = step["on_failure"]
        return out

    doc: dict[str, Any] = {"name": spec["name"]}
    if spec.get("description"):
        doc["description"] = spec["description"]
    if spec.get("params"):
        doc["params"] = {
            k: {
                kk: vv
                for kk, vv in v.items()
                if kk == "type"
                or (kk == "required" and vv is True)
                or (kk == "default" and vv is not None)
                or (kk == "description" and vv)
            }
            for k, v in spec["params"].items()
        }
    doc["steps"] = [clean(s) for s in spec["steps"]]
    return yaml.dump(doc, Dumper=_Dumper, sort_keys=False, default_flow_style=False, allow_unicode=True)
