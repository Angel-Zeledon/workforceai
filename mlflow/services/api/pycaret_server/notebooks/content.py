"""Pure helpers on ``.ipynb`` JSON: parameters (papermill convention), diff, strip, script export.

Own implementation of the parameterised-notebook convention (a cell tagged ``parameters`` holds the
defaults; a run inserts a cell tagged ``injected-parameters`` right after it). No ``nbformat`` /
``papermill`` import here: the API only edits JSON, the compute agent runs it.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import keyword
import re
from typing import Any

PARAMETERS_TAG = "parameters"
INJECTED_TAG = "injected-parameters"
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
MAX_DEPTH = 6
MAX_ITEMS = 2000


class NotebookContentError(ValueError):
    """The notebook or its parameters are not acceptable."""


def source_of(cell: dict[str, Any]) -> str:
    src = cell.get("source", "")
    return "".join(src) if isinstance(src, list) else str(src)


def _tags(cell: dict[str, Any]) -> list[str]:
    md = cell.get("metadata")
    tags = md.get("tags") if isinstance(md, dict) else None
    return [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []


def validate(content: Any) -> dict[str, Any]:
    if not isinstance(content, dict) or "nbformat" not in content or not isinstance(content.get("cells"), list):
        raise NotebookContentError("not an .ipynb (nbformat + cells required)")
    for c in content["cells"]:
        if not isinstance(c, dict) or c.get("cell_type") not in ("code", "markdown", "raw"):
            raise NotebookContentError("a cell is not valid")
    return content


def sha256_of(content: dict[str, Any]) -> tuple[bytes, str]:
    blob = json.dumps(content, ensure_ascii=False).encode("utf-8")
    return blob, hashlib.sha256(blob).hexdigest()


# ------------------------------------------------------------------ parameters


def _literal(value: Any, depth: int = 0, budget: list[int] | None = None) -> str:
    """Python source for a JSON value (no ``repr`` of arbitrary objects, bounded)."""
    budget = budget if budget is not None else [MAX_ITEMS]
    budget[0] -= 1
    if depth > MAX_DEPTH or budget[0] < 0:
        raise NotebookContentError("a parameter value is too deep or too large")
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise NotebookContentError("a parameter value is not a finite number")
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)  # a JSON string is a valid Python literal
    if isinstance(value, list):
        return "[" + ", ".join(_literal(v, depth + 1, budget) for v in value) + "]"
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            if not isinstance(k, str):
                raise NotebookContentError("parameter object keys must be strings")
            parts.append(f"{json.dumps(k, ensure_ascii=True)}: {_literal(v, depth + 1, budget)}")
        return "{" + ", ".join(parts) + "}"
    raise NotebookContentError("a parameter value is not JSON")


def clean_parameters(params: Any, *, max_bytes: int = 64 * 1024) -> dict[str, Any]:
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise NotebookContentError("parameters must be an object")
    for name in params:
        if not isinstance(name, str) or not _IDENT.fullmatch(name) or keyword.iskeyword(name):
            raise NotebookContentError(f"{name!r} is not a valid parameter name")
    try:
        if len(json.dumps(params)) > max_bytes:
            raise NotebookContentError("the parameters are too large")
    except (TypeError, ValueError) as exc:
        raise NotebookContentError("the parameters are not JSON") from exc
    return params


def inject_parameters(content: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``content`` with an ``injected-parameters`` cell after the ``parameters`` cell."""
    params = clean_parameters(params)
    out = json.loads(json.dumps(content))
    cells = [c for c in out["cells"] if INJECTED_TAG not in _tags(c)]
    if not params:
        out["cells"] = cells
        return out
    src = "# Parameters\n" + "\n".join(f"{k} = {_literal(v)}" for k, v in params.items()) + "\n"
    new = {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {"tags": [INJECTED_TAG]},
        "outputs": [],
        "source": src.splitlines(keepends=True),
    }
    at = 0
    for i, c in enumerate(cells):
        if PARAMETERS_TAG in _tags(c):
            at = i + 1
            break
    cells.insert(at, new)
    out["cells"] = cells
    return out


def parameter_schema(content: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """``{name: {type, default}}`` from simple ``name = literal`` lines of the ``parameters`` cell."""
    schema: dict[str, dict[str, Any]] = {}
    for c in content.get("cells", []):
        if c.get("cell_type") != "code" or PARAMETERS_TAG not in _tags(c):
            continue
        try:
            tree = ast.parse(source_of(c))
        except SyntaxError:
            return {}
        for node in tree.body:
            target: ast.expr | None = None
            value: ast.expr | None = None
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                target, value = node.target, node.value
            if not isinstance(target, ast.Name) or value is None:
                continue
            try:
                default = ast.literal_eval(value)
            except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
                continue
            kind = (
                "boolean" if isinstance(default, bool)
                else "integer" if isinstance(default, int)
                else "number" if isinstance(default, float)
                else "string" if isinstance(default, str)
                else "array" if isinstance(default, (list, tuple))
                else "object" if isinstance(default, dict)
                else "null" if default is None else "unknown"
            )
            try:
                json.dumps(default)
            except (TypeError, ValueError):
                default = repr(default)
            schema[target.id] = {"type": kind, "default": default}
        break
    return schema


# ------------------------------------------------------------------ outputs, errors, export


def strip_outputs(content: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(content))
    for c in out.get("cells", []):
        if c.get("cell_type") == "code":
            c["outputs"] = []
            c["execution_count"] = None
    return out


def count_error_cells(content: dict[str, Any]) -> int:
    n = 0
    for c in content.get("cells", []):
        if c.get("cell_type") == "code" and any(
            isinstance(o, dict) and o.get("output_type") == "error" for o in c.get("outputs", []) or []
        ):
            n += 1
    return n


def to_script(content: dict[str, Any]) -> str:
    """A plain ``.py`` of the code cells (markdown as comments; IPython magics commented out)."""
    lines: list[str] = ["# Exported from a notebook. Magics are commented out.\n"]
    for c in content.get("cells", []):
        if INJECTED_TAG in _tags(c):
            continue
        src = source_of(c)
        if c.get("cell_type") == "markdown":
            lines.extend("# " + ln + "\n" for ln in src.splitlines())
        elif c.get("cell_type") == "code":
            for ln in src.splitlines():
                lines.append(("# " + ln if ln.lstrip().startswith(("%", "!")) else ln) + "\n")
        lines.append("\n")
    return "".join(lines)


# ------------------------------------------------------------------ diff


def diff(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    """Cell-level changes from ``a`` to ``b``: ``added``, ``removed``, ``changed`` (with a unified text diff)."""
    sa = [(c.get("cell_type", "code"), source_of(c)) for c in a.get("cells", [])]
    sb = [(c.get("cell_type", "code"), source_of(c)) for c in b.get("cells", [])]
    out: list[dict[str, Any]] = []
    sm = difflib.SequenceMatcher(a=sa, b=sb, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        if op == "delete":
            out.extend({"op": "removed", "index": i, "cell_type": sa[i][0]} for i in range(i1, i2))
        elif op == "insert":
            out.extend({"op": "added", "index": j, "cell_type": sb[j][0]} for j in range(j1, j2))
        else:
            for k in range(max(i2 - i1, j2 - j1)):
                i, j = i1 + k, j1 + k
                if i < i2 and j < j2:
                    text = "".join(
                        difflib.unified_diff(
                            sa[i][1].splitlines(keepends=True), sb[j][1].splitlines(keepends=True),
                            "before", "after", n=1,
                        )
                    )
                    out.append({"op": "changed", "index": j, "cell_type": sb[j][0], "diff": text[:4000]})
                elif i < i2:
                    out.append({"op": "removed", "index": i, "cell_type": sa[i][0]})
                else:
                    out.append({"op": "added", "index": j, "cell_type": sb[j][0]})
    return out
