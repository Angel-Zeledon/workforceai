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


# ----------------------------------------------------------------------------- registry push / pull

REG = {"url": "registry.example.com/team", "username": "bot", "password": "s3cret-pass"}
RDIG = "c" * 64


class RegDocker(FakeDocker):
    """FakeDocker that also understands ``--config <dir>`` verbs, tag, push and pull-by-digest."""

    def __init__(self, *a, push_fail: bool = False, pulled_digest: str = RDIG, **k):
        super().__init__(*a, **k)
        self.logins: list[tuple[list[str], str]] = []
        self.config_dirs: list[str] = []
        self.push_fail, self.pulled_digest = push_fail, pulled_digest

    def __call__(self, argv, log=None, timeout=None):
        argv = list(argv)
        if argv[1] == "--config":
            self.calls.append(argv)
            import os

            assert os.path.isdir(argv[2]), "private DOCKER_CONFIG folder exists during the call"
            self.config_dirs.append(argv[2])
            verb = argv[3]
            if verb == "logout":
                return 0, ""
            if verb == "push":
                if self.push_fail:
                    return 1, "denied"
                if log:
                    log(f"digest: sha256:{RDIG} size: 1234")
                return 0, f"latest: digest: sha256:{RDIG} size: 1234"
            if verb == "pull":
                self.images[argv[4]] = json.dumps([{"Id": "sha256:" + H1, "Size": 5,
                                                    "RepoDigests": [f"x/y@sha256:{self.pulled_digest}"]}])
                return 0, ""
            raise AssertionError(argv)
        if argv[1] == "tag":
            self.calls.append(argv)
            self.images[argv[3]] = self.images.get(argv[2], _inspect(None, H1))
            return 0, ""
        return super().__call__(argv, log, timeout)

    def login(self, argv, text, timeout=None):
        self.logins.append((list(argv), text))
        return 0, ""


def _reg_env(monkeypatch):
    monkeypatch.setenv("MLFLOW_AGENT_DOCKER", "1")


def test_registry_login_never_puts_the_password_in_argv(monkeypatch) -> None:
    _reg_env(monkeypatch)
    fake = RegDocker()
    info = env_image.build_environment_image(ENV, lambda s: None, fake, registry=dict(REG), login_runner=fake.login)
    assert info["source"] == "built"
    assert info["registry_ref"] == "registry.example.com/team/mymlflow-env:0123456789abcdef0123"
    assert info["registry_digest"] == f"sha256:{RDIG}"
    (argv, text), = fake.logins
    assert text == REG["password"] and "--password-stdin" in argv and REG["password"] not in " ".join(argv)
    assert all(REG["password"] not in " ".join(c) for c in fake.calls)
    import os

    assert fake.config_dirs and not any(os.path.exists(d) for d in fake.config_dirs), "temp DOCKER_CONFIG removed"
    assert any(c[1:4] == ["--config", fake.config_dirs[0], "logout"] for c in fake.calls)


def test_push_failure_is_a_warning_and_the_job_still_runs(monkeypatch) -> None:
    _reg_env(monkeypatch)
    fake, lines = RegDocker(push_fail=True), []
    info = env_image.build_environment_image(ENV, lines.append, fake, registry=dict(REG), login_runner=fake.login)
    assert info["source"] == "built" and "registry_digest" not in info
    assert any("could not push" in ln for ln in lines)


def test_push_can_be_turned_off(monkeypatch) -> None:
    _reg_env(monkeypatch)
    monkeypatch.setenv("MLFLOW_AGENT_PUSH_IMAGES", "0")
    fake = RegDocker()
    info = env_image.build_environment_image(ENV, lambda s: None, fake, registry=dict(REG), login_runner=fake.login)
    assert "registry_digest" not in info and not fake.logins


def test_another_agent_pulls_the_known_image_by_digest(monkeypatch) -> None:
    _reg_env(monkeypatch)
    fake = RegDocker()
    reg = {**REG, "known": {"ref": "registry.example.com/team/mymlflow-env:0123456789abcdef0123", "digest": f"sha256:{RDIG}"}}
    info = env_image.build_environment_image(ENV, lambda s: None, fake, registry=reg, login_runner=fake.login)
    assert info["source"] == "pulled" and info["digest"] == f"sha256:{RDIG}"
    assert not [c for c in fake.calls if len(c) > 1 and c[1] == "build"], "nothing was built"
    pull = [c for c in fake.calls if len(c) > 3 and c[3] == "pull"][0]
    assert pull[-1] == f"registry.example.com/team/mymlflow-env@sha256:{RDIG}"


def test_a_pulled_image_with_the_wrong_digest_falls_back_to_a_build(monkeypatch) -> None:
    _reg_env(monkeypatch)
    fake, lines = RegDocker(pulled_digest="d" * 64), []
    reg = {**REG, "known": {"ref": "registry.example.com/team/mymlflow-env:0123456789abcdef0123", "digest": f"sha256:{RDIG}"}}
    info = env_image.build_environment_image(ENV, lines.append, fake, registry=reg, login_runner=fake.login)
    assert info["source"] == "built"
    assert any("does not match" in ln for ln in lines)


def test_known_image_outside_the_configured_registry_is_ignored(monkeypatch) -> None:
    _reg_env(monkeypatch)
    fake = RegDocker()
    reg = {**REG, "known": {"ref": "evil.example.com/x/mymlflow-env:abc", "digest": f"sha256:{RDIG}"}}
    assert env_image.pull_known("mymlflow-env:abc", reg, lambda s: None, fake, fake.login) is None


def test_login_rejects_odd_user_and_host() -> None:
    for bad in ({"url": "r.example.com", "username": "-x", "password": "p"},
                {"url": "r.example.com bad", "username": "u", "password": "p"}):
        with pytest.raises(RuntimeError):
            with env_image.registry_login(bad, lambda *a, **k: (0, "")):
                pass


def test_scrubbing_masks_the_password_in_log_lines() -> None:
    out: list[str] = []
    log = env_image.scrubbing(out.append, ["s3cret-pass"])
    log("login with s3cret-pass ok")
    assert out == ["login with *** ok"]


# ----------------------------------------------------------------------------- registry retention


def _del_registry(delete):
    return {"url": "registry.example.com/team", "username": "bot", "password": "s3cret-token-wxyz", "delete": delete}


def test_retention_deletes_by_digest_and_reports(monkeypatch) -> None:
    monkeypatch.delenv("MLFLOW_AGENT_PUSH_IMAGES", raising=False)
    d1, d2, d3 = ("sha256:" + c * 64 for c in "abc")
    seen, lines = [], []

    def fake(url, user, password):
        seen.append((url, user))
        return {d1: 202, d2: 405, d3: 404}[url.rsplit("/", 1)[1]]

    items = [{"ref": f"registry.example.com/team/mymlflow-env:t{i}", "digest": d} for i, d in enumerate((d1, d2, d3))]
    out = env_image.apply_retention(_del_registry(items), lines.append, fake)
    assert seen[0] == (f"https://registry.example.com/v2/team/mymlflow-env/manifests/{d1}", "bot")
    assert out["registry_deleted"] == [d1, d3]  # 404 = already gone
    assert out["registry_delete_failed"] == [{"digest": d2, "reason": "delete_disabled"}]
    assert not any("s3cret" in ln for ln in lines) and len(lines) == 3


def test_retention_network_error_never_raises_and_respects_the_off_switch(monkeypatch) -> None:
    d = "sha256:" + "a" * 64
    item = [{"ref": "registry.example.com/team/mymlflow-env:t", "digest": d}]

    def boom(url, user, password):
        raise OSError("down")

    out = env_image.apply_retention(_del_registry(item), lambda s: None, boom)
    assert out == {"registry_deleted": [], "registry_delete_failed": [{"digest": d, "reason": "unreachable"}]}
    monkeypatch.setenv("MLFLOW_AGENT_PUSH_IMAGES", "0")
    assert env_image.apply_retention(_del_registry(item), lambda s: None, boom)["registry_delete_failed"] == []
    assert env_image.apply_retention(None, lambda s: None)["registry_deleted"] == []


def test_retention_ignores_foreign_refs_and_bad_digests(monkeypatch) -> None:
    monkeypatch.delenv("MLFLOW_AGENT_PUSH_IMAGES", raising=False)
    calls = []
    items = [{"ref": "evil.example.com/x:1", "digest": "sha256:" + "a" * 64},
             {"ref": "registry.example.com/team/x:1", "digest": "nope"}]
    env_image.apply_retention(_del_registry(items), lambda s: None, lambda *a: calls.append(a) or 202)
    assert calls == []
