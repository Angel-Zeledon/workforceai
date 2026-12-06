"""Build helpers of the notebooks image (infra/notebooks): pruning and bridge injection."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

INFRA = Path(__file__).resolve().parents[3] / "infra"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, INFRA / "notebooks" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LOCK = {
    "packages": {
        "numpy": {"file_name": "numpy.whl", "depends": []},
        "pandas": {"file_name": "pandas.whl", "depends": ["numpy", "python-dateutil"]},
        "python-dateutil": {"file_name": "dateutil.whl", "depends": ["six"]},
        "six": {"file_name": "six.whl", "depends": []},
        "scipy": {"file_name": "scipy.whl", "depends": ["numpy"]},
        "bokeh": {"file_name": "bokeh.whl", "depends": ["numpy"]},
    }
}


def _site(tmp_path: Path) -> Path:
    (tmp_path / "pyodide-lock.json").write_text(json.dumps(LOCK))
    for pkg in LOCK["packages"].values():
        (tmp_path / pkg["file_name"]).write_bytes(b"x")
    (tmp_path / "pyodide.d.ts").write_text("//")
    (tmp_path / "pyodide.js.map").write_text("{}")
    (tmp_path / "pyodide.asm.wasm").write_bytes(b"\0asm")
    return tmp_path


def test_prune_keeps_requested_packages_and_their_dependencies(tmp_path: Path) -> None:
    prune = _load("prune_pyodide")
    site = _site(tmp_path)
    assert prune.main(["x", str(site), "Pandas"]) == 0
    left = {p.name for p in site.iterdir()}
    assert {"pandas.whl", "numpy.whl", "dateutil.whl", "six.whl", "pyodide.asm.wasm"} <= left
    assert not ({"scipy.whl", "bokeh.whl", "pyodide.d.ts", "pyodide.js.map"} & left)
    lock = json.loads((site / "pyodide-lock.json").read_text())
    assert set(lock["packages"]) == {"numpy", "pandas", "python-dateutil", "six"}


def test_prune_fails_on_an_unknown_package(tmp_path: Path) -> None:
    prune = _load("prune_pyodide")
    with pytest.raises(SystemExit, match="not in pyodide-lock"):
        prune.main(["x", str(_site(tmp_path)), "pandsa"])


def test_inject_adds_the_bridge_once_and_requires_a_head() -> None:
    inject = _load("inject_bridge")
    html = "<html><head><title>x</title></head><body></body></html>"
    out = inject.inject(html)
    assert out.index("/bridge/config.js") < out.index("/bridge/boot.js") < out.index("</head>")
    assert inject.inject(out) == out
    with pytest.raises(SystemExit):
        inject.inject("<html><body></body></html>")


def test_headers_template_pins_the_app_origin_and_the_connect_policy() -> None:
    text = (INFRA / "notebooks" / "security-headers.inc.template").read_text()
    assert "frame-ancestors ${APP_ORIGIN}" in text
    assert "connect-src 'self' data: blob:" in text
    assert "default-src 'none'" in text
    assert "*" not in text.split("frame-ancestors", 1)[1].split(";")[0]


def _run_origin_check(value: str | None) -> int:
    import os
    import shutil
    import subprocess

    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no POSIX sh")
    env = {k: v for k, v in os.environ.items() if k != "APP_ORIGIN"}
    if value is not None:
        env["APP_ORIGIN"] = value
    script = INFRA / "notebooks" / "05-check-app-origin.sh"
    return subprocess.run([sh, str(script)], env=env, capture_output=True).returncode


def test_app_origin_check_accepts_one_origin_and_rejects_the_rest() -> None:
    assert _run_origin_check("https://app.example.com") == 0
    assert _run_origin_check("https://app.example.com:8443") == 0
    for bad in (
        None,
        "",
        "https://app.example.com/path",
        "app.example.com",
        "https://http://app.example.com",
        "*",
    ):
        assert _run_origin_check(bad) != 0, bad


def test_app_origin_check_rejects_a_value_with_a_second_line() -> None:
    assert _run_origin_check("https://a.example.com\nhttps://b.example.com") != 0
    assert _run_origin_check("https://a.example.com\n x") != 0
    assert _run_origin_check("https://a.example.com\r") != 0


def test_ingress_does_not_wait_for_notebooks_to_be_healthy() -> None:
    compose = (INFRA / "docker" / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "      notebooks:\n        condition: service_started" in compose
    assert "notebooks:\n        condition: service_healthy" not in compose


def test_contents_listing_is_a_valid_empty_directory(tmp_path: Path) -> None:
    """JupyterLite's start-up fetch of api/contents/all.json must not 404."""
    mod = _load("write_contents_listing")
    target = mod.write(tmp_path)
    assert target == tmp_path / "api" / "contents" / "all.json"
    model = json.loads(target.read_text(encoding="utf-8"))
    assert model["type"] == "directory"
    assert model["path"] == "" and model["name"] == ""
    assert model["content"] == []
    assert model["writable"] is True
    # A listing the build produced itself is never overwritten.
    target.write_text('{"mine": 1}', encoding="utf-8")
    mod.write(tmp_path)
    assert json.loads(target.read_text(encoding="utf-8")) == {"mine": 1}


def test_dockerfile_writes_the_contents_listing_after_the_build() -> None:
    text = (INFRA / "docker" / "Dockerfile.notebooks").read_text(encoding="utf-8")
    assert "write_contents_listing.py /lite/_output" in text
    assert text.index("jupyter lite build") < text.index("write_contents_listing.py /lite/_output")
