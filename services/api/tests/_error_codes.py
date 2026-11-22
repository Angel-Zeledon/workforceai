"""Scan the API source for every machine error ``code`` it can raise.

Shared by ``test_error_codes.py`` and the catalogue generator
(``python services/api/tests/_error_codes.py > ...``). A code is the second
argument of ``ApiError(status, code, message, **params)`` or the first of the
status helpers that wrap it. The English text is recovered from the message
argument: a plain string, or an f-string whose placeholders are matched to the
keyword params (``{x!r}`` becomes ``'{{x}}'``). Dynamic messages (``str(exc)``)
have no template: the web shows a generic text for them.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "pycaret_server"
#: Wrappers whose first argument is the code and second the message.
HELPERS = {
    "_unprocessable",
    "_bad",
    "_too_large",
    "_forbidden",
    "_auth_error",
    "AnalysisProcedureError",
    "NormalizeError",
}
#: Codes raised through constants / subclasses the scan cannot see literally.
NON_LITERAL = {"UNVERIFIED_CODE": "email_unverified"}
EXTRA = {"plan_limit": None}  # PlanLimitExceeded builds its own message.


def _name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    return getattr(func, "attr", None)


def _template(msg: ast.expr, kw: dict[str, str]) -> str | None:
    if isinstance(msg, ast.Constant) and isinstance(msg.value, str):
        return msg.value
    if isinstance(msg, ast.JoinedStr):
        by_src = {src: k for k, src in kw.items()}
        out = ""
        for part in msg.values:
            if isinstance(part, ast.Constant):
                out += str(part.value)
                continue
            key = by_src.get(ast.unparse(part.value))
            if key is None:
                return None
            q = "'" if part.conversion == 114 else ""
            out += f"{q}{{{{{key}}}}}{q}"
        return out
    return None


def scan() -> dict[str, dict]:
    """``{code: {"template": str | None, "params": [..], "files": [..]}}``."""
    found: dict[str, dict] = {
        c: {"template": t, "params": [], "files": []} for c, t in EXTRA.items()
    }
    for path in sorted(PKG.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _name(node.func)
            if name == "ApiError" and len(node.args) >= 3:
                code_node, msg = node.args[1], node.args[2]
            elif name in HELPERS and len(node.args) >= 2:
                code_node, msg = node.args[0], node.args[1]
            else:
                continue
            if isinstance(code_node, ast.Name) and code_node.id == "code":
                continue  # a helper's own pass-through
            if isinstance(code_node, ast.Constant) and isinstance(code_node.value, str):
                code = code_node.value
            elif isinstance(code_node, ast.Name) and code_node.id in NON_LITERAL:
                code = NON_LITERAL[code_node.id]
            else:
                code = f"<non-literal {path.name}:{node.lineno}>"
            kw = {k.arg: ast.unparse(k.value) for k in node.keywords if k.arg}
            kw.pop("headers", None)
            tpl = _template(msg, kw)
            entry = found.setdefault(code, {"template": tpl, "params": sorted(kw), "files": []})
            if entry["template"] is None and tpl is not None:
                entry["template"] = tpl
            entry["params"] = sorted(set(entry["params"]) | set(kw))
            entry["files"].append(f"{path.relative_to(PKG).as_posix()}:{node.lineno}")
    return found


def placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{\{(\w+)\}\}", text))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump(scan(), sys.stdout, indent=1, ensure_ascii=False)
