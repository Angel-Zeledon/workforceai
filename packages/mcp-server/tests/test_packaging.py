"""The internal packages can never be resolved from a package index.

``mlflow-es`` and ``mlflow-es-mcp`` are not published, so a requirement on
either name that reaches pip would install whatever a stranger registers.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INTERNAL = {"mlflow-es", "mlflow-es-mcp"}


def _toml(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf8"))


def _name(requirement: str) -> str:
    return re.split(r"[\s\[<>=!~;@(]", requirement, maxsplit=1)[0].lower().replace("_", "-")


def test_no_package_metadata_requires_an_internal_name():
    manifests = [
        *ROOT.glob("packages/*/pyproject.toml"),
        *ROOT.glob("packages/*/*/pyproject.toml"),
        *ROOT.glob("services/*/pyproject.toml"),
    ]
    assert len(manifests) >= 5
    for path in manifests:
        project = _toml(path).get("project", {})
        wanted = list(project.get("dependencies", []))
        for extra in project.get("optional-dependencies", {}).values():
            wanted += extra
        assert not INTERNAL & {_name(r) for r in wanted}, path


def test_uv_takes_both_from_the_workspace():
    sources = _toml(ROOT / "pyproject.toml")["tool"]["uv"]["sources"]
    assert all(sources[n] == {"workspace": True} for n in INTERNAL)
    locked = {p["name"]: p for p in _toml(ROOT / "uv.lock")["package"] if p["name"] in INTERNAL}
    assert set(locked) == INTERNAL
    for package in locked.values():
        assert "editable" in package["source"] and "registry" not in package["source"]


def test_indexes_refuse_uploads_of_both():
    for folder in ("sdk-python", "mcp-server"):
        project = _toml(ROOT / "packages" / folder / "pyproject.toml")["project"]
        assert "Private :: Do Not Upload" in project["classifiers"]


def test_the_api_image_installs_them_from_the_repository_only():
    dockerfile = (ROOT / "infra" / "docker" / "Dockerfile.api").read_text(encoding="utf8")
    final = dockerfile[dockerfile.index("uv pip install") :]
    command = final[: final.index("ENV ")]
    assert "--no-deps" in command
    for folder in ("sdk-python", "mcp-server"):
        assert f"-e ./packages/{folder}" in command
    deps = dockerfile[: dockerfile.index("Stage 2")]
    assert "--no-install-workspace" in deps and "--no-default-groups" in deps
    assert "--frozen" in deps


def test_docs_for_users_do_not_tell_them_to_install_it():
    readme = (ROOT / "packages" / "mcp-server" / "README.md").read_text(encoding="utf8")
    assert not re.search(r"^\s*(pip install|uvx|pipx)\b", readme, re.MULTILINE)
