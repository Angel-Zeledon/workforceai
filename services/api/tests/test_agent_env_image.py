"""Agent side of environment images: Dockerfile, tag, digest parsing, build / pull flow (fake docker)."""

from __future__ import annotations

import json

import pytest
from pycaret_server.agents import env_image
from pycaret_server.agents.train_exec import WorkBeat, prepare_environment

H1 = "a" * 64
H2 = "b" * 64


def _inspect(repo_digest: str | None = None, image_id: str = H1, size: int = 10) -> str:
    return json.dumps([{"Id": f"sha256:{image_id}", "RepoDigests": [f"x/y@sha256:{repo_digest}"] if repo_digest else [],
                        "Size": size}])


class FakeDocker:
    """Records argv lists; ``images`` maps a ref to its inspect JSON once it exists locally."""

    def __init__(self, images: dict[str, str] | None = None, fail_build: bool = False, fail_pull: bool = False):
        self.images = dict(images or {})
        self.calls: list[list[str]] = []
        self.contexts: list[dict[str, str]] = []
        self.fail_build, self.fail_pull = fail_build, fail_pull

    def __call__(self, argv, log=None, timeout=None):
        argv = list(argv)
        self.calls.append(argv)
        assert argv[0] == "docker" and all(isinstance(a, str) for a in argv)
        if argv[1:3] == ["image", "inspect"]:
            return (0, self.images[argv[3]]) if argv[3] in self.images else (1, "")
        if argv[1] == "pull":
            if self.fail_pull:
                return 1, ""
            self.images[argv[2]] = _inspect(H2)
            return 0, ""
        if argv[1] == "build":
            import os

            ctx = argv[-1]
            self.contexts.append({n: open(os.path.join(ctx, n), encoding="utf-8").read() for n in os.listdir(ctx)})
            if log:
                log("Step 1/3 : FROM x")
            if self.fail_build:
                return 2, ""
            self.images[argv[argv.index("-t") + 1]] = _inspect(None, H1, 999)
            return 0, ""
        raise AssertionError(argv)


ENV = {"kind": "pip", "spec": "numpy==2.0\n", "spec_hash": "0123456789abcdef" * 4, "python_version": "3.11", "name": "t",
       "version": 1}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("MLFLOW_AGENT_BUILD_IMAGES", "MLFLOW_AGENT_DOCKER", "MLFLOW_AGENT_BASE_IMAGE",
              "MLFLOW_AGENT_CONDA_BASE_IMAGE", "MLFLOW_AGENT_GPU_BASE_IMAGE", "MLFLOW_AGENT_BUILD_TIMEOUT"):
        monkeypatch.delenv(k, raising=False)


def test_tag_uses_the_first_twenty_hash_characters() -> None:
    assert env_image.env_tag("0123456789abcdef" * 4) == "mymlflow-env:0123456789abcdef0123"
    with pytest.raises(RuntimeError):
        env_image.env_tag("")


def test_dockerfile_for_pip_and_conda() -> None:
    text, name = env_image.dockerfile_for(ENV, "python:3.11-slim")
    assert name == "requirements.txt" and text.startswith("FROM python:3.11-slim\n")
    assert "ARG" not in text and "pip install -r /tmp/requirements.txt" in text
    text, name = env_image.dockerfile_for({"kind": "conda"}, "condaforge/miniforge3:24.9.2-0")
    assert name == "environment.yml" and "conda env update" in text
    with pytest.raises(RuntimeError):
        env_image.dockerfile_for({"kind": "image"}, "x")


def test_base_image_defaults_and_overrides(monkeypatch) -> None:
    assert env_image.base_image(ENV) == "python:3.11-slim"
    assert env_image.base_image({"kind": "pip"}) == "python:3.12-slim"
    assert env_image.base_image({"kind": "pip", "python_version": "x; rm"}) == "python:3.12-slim"
    assert env_image.base_image({"kind": "conda"}) == "condaforge/miniforge3:24.9.2-0"
    assert not env_image.DEFAULT_CONDA_BASE.endswith(":latest")  # pinned to a version tag
    monkeypatch.setenv("MLFLOW_AGENT_CONDA_BASE_IMAGE", "my.reg/forge:1.2")
    assert env_image.base_image({"kind": "conda"}) == "my.reg/forge:1.2"
    monkeypatch.delenv("MLFLOW_AGENT_CONDA_BASE_IMAGE")
    monkeypatch.setenv("MLFLOW_AGENT_BASE_IMAGE", "my.reg/py:3.13")
    assert env_image.base_image(ENV) == "my.reg/py:3.13"
    monkeypatch.setenv("MLFLOW_AGENT_GPU_BASE_IMAGE", "nvidia/cuda:12.4.1-runtime")
    assert env_image.base_image({**ENV, "gpu": True}) == "nvidia/cuda:12.4.1-runtime"
    monkeypatch.setenv("MLFLOW_AGENT_BASE_IMAGE", "bad image")
    with pytest.raises(RuntimeError):
        env_image.base_image(ENV)


def test_parse_inspect_prefers_the_repo_digest() -> None:
    assert env_image.parse_inspect(_inspect(H2, H1))["digest"] == f"sha256:{H2}"
    assert env_image.parse_inspect(_inspect(None, H1, 7)) == {"digest": f"sha256:{H1}", "size_bytes": 7}
    assert env_image.parse_inspect("not json") is None
    assert env_image.parse_inspect("[]") is None
    assert env_image.parse_inspect(json.dumps([{"Id": "short"}])) is None


def test_build_needs_docker_enabled() -> None:
    with pytest.raises(RuntimeError, match="MLFLOW_AGENT_DOCKER"):
        env_image.build_environment_image(ENV, lambda s: None, FakeDocker())


def test_build_then_cache_hit(monkeypatch) -> None:
    monkeypatch.setenv("MLFLOW_AGENT_DOCKER", "1")
    fake, lines = FakeDocker(), []
    info = env_image.build_environment_image(ENV, lines.append, fake)
    assert info["source"] == "built" and info["ref"] == "mymlflow-env:0123456789abcdef0123"
    assert info["digest"] == f"sha256:{H1}" and info["base_image"] == "python:3.11-slim" and info["size_bytes"] == 999
    build = [c for c in fake.calls if c[1] == "build"][0]
    assert "--build-arg" not in build and "--pull=false" in build
    assert set(fake.contexts[0]) == {"Dockerfile", "requirements.txt"}, "only the spec in the build context"
    assert fake.contexts[0]["requirements.txt"] == ENV["spec"]
    assert any("Step 1/3" in ln for ln in lines)
    again = env_image.build_environment_image(ENV, lines.append, fake)
    assert again["source"] == "local" and len([c for c in fake.calls if c[1] == "build"]) == 1


def test_build_failure_is_a_clear_error(monkeypatch) -> None:
    monkeypatch.setenv("MLFLOW_AGENT_DOCKER", "1")
    with pytest.raises(RuntimeError, match="build failed"):
        env_image.build_environment_image(ENV, lambda s: None, FakeDocker(fail_build=True))


def test_image_environment_is_pulled_once_then_local(monkeypatch) -> None:
    monkeypatch.setenv("MLFLOW_AGENT_DOCKER", "1")
    fake = FakeDocker()
    first = env_image.resolve_image("reg.example/team/train:1.0", lambda s: None, fake)
    assert first["source"] == "pulled" and first["digest"] == f"sha256:{H2}" and first["base_image"] is None
    second = env_image.resolve_image("reg.example/team/train:1.0", lambda s: None, fake)
    assert second["source"] == "local"
    assert len([c for c in fake.calls if c[1] == "pull"]) == 1
    with pytest.raises(RuntimeError, match="pull"):
        env_image.resolve_image("other/img:2", lambda s: None, FakeDocker(fail_pull=True))
    with pytest.raises(RuntimeError):
        env_image.inspect_image("--privileged", FakeDocker())


def test_prepare_environment_paths(monkeypatch) -> None:
    # Without the opt-in a pip environment stays a virtualenv: no image, no digest.
    monkeypatch.setenv("MLFLOW_AGENT_DOCKER", "1")
    assert prepare_environment(None, lambda s: None)["image_info"] is None
    monkeypatch.setenv("MLFLOW_AGENT_BUILD_IMAGES", "1")
    fake = FakeDocker()
    p = prepare_environment(ENV, lambda s: None, fake)
    assert p["image"] == "mymlflow-env:0123456789abcdef0123" and p["python"] is None
    assert p["image_info"]["source"] == "built"
    img = prepare_environment({"kind": "image", "spec": "ghcr.io/o/i:1"}, lambda s: None, fake)
    assert img["image_info"]["source"] == "pulled" and img["image"] == "ghcr.io/o/i:1"
    with pytest.raises(RuntimeError):
        prepare_environment({"kind": "image", "spec": "bad image ref"}, lambda s: None, fake)
    monkeypatch.delenv("MLFLOW_AGENT_DOCKER")
    with pytest.raises(RuntimeError, match="MLFLOW_AGENT_DOCKER"):
        prepare_environment(ENV, lambda s: None, fake)


def test_heartbeat_body_carries_the_image_once_known() -> None:
    sent: list[dict] = []

    class Resp:
        status_code = 200

        def json(self):
            return {"cancel": False}

    class Client:
        def call(self, method, url, json=None):
            sent.append(json)
            return Resp()

    beat = WorkBeat(Client(), "job1", 5.0)
    beat.beat()
    beat.image = {"ref": "a:b", "digest": f"sha256:{H1}"}
    beat.beat()
    assert "image" not in sent[0] and sent[1]["image"]["digest"] == f"sha256:{H1}"
