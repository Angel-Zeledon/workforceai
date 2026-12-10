"""Render a captured environment as an installable lock file."""

from __future__ import annotations

import re
from typing import Any

FORMATS = ("requirements", "conda", "json")

#: Distributions that are the platform itself, not something the user installs from a lock.
_SKIP = frozenset({"pip", "setuptools", "wheel"})
_NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_VER_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+!-]*$")


def _pairs(packages: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for line in packages:
        name, sep, ver = line.partition("==")
        # A package list is data from a worker or an agent: only well-formed pins are rendered.
        if sep and _NAME_OK.match(name) and _VER_OK.match(ver):
            out.append((name, ver))
    return out


def render_requirements(env: dict[str, Any]) -> str:
    """requirements.txt with ``==`` pins, headed by the Python version it was frozen with."""
    lines = [
        f"# python {env.get('python_version')}",
        f"# env_hash {env.get('env_hash')}",
    ]
    if env.get("image_digest"):
        lines.append(f"# image {env['image_digest']}")
    lines += [f"{n}=={v}" for n, v in _pairs(env.get("packages") or []) if n.lower() not in _SKIP]
    return "\n".join(lines) + "\n"


def render_conda(env: dict[str, Any], name: str = "repro") -> str:
    """A conda environment.yml: Python from conda, every package pinned through pip."""
    py = str(env.get("python_version") or "3")
    major_minor = ".".join(py.split(".")[:2])
    safe = re.sub(r"[^A-Za-z0-9_-]", "-", name)[:60] or "repro"
    lines = [
        f"name: {safe}",
        "channels:",
        "  - conda-forge",
        "dependencies:",
        f"  - python={major_minor}",
        "  - pip",
        "  - pip:",
    ]
    lines += [f"      - {n}=={v}" for n, v in _pairs(env.get("packages") or []) if n.lower() not in _SKIP]
    return "\n".join(lines) + "\n"


def render(env: dict[str, Any], fmt: str, *, name: str = "repro") -> tuple[str, str, str]:
    """``(body, media_type, filename)`` for a lock format; ``ValueError`` for an unknown one."""
    if fmt == "requirements":
        return render_requirements(env), "text/plain", "requirements.txt"
    if fmt == "conda":
        return render_conda(env, name), "text/yaml", "environment.yml"
    if fmt == "json":
        import json

        return json.dumps(env, indent=2, sort_keys=True), "application/json", "environment.json"
    raise ValueError(fmt)
