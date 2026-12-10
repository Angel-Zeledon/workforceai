"""Code-first workflow: project files, packaging, ``mymlflow run`` and friends, ssh-proxy, WebSocket client."""

from __future__ import annotations

import io
import json
import socket
import subprocess
import tarfile
import threading
import zipfile
from pathlib import Path

import httpx
import pytest
import respx

from mlflow_es import _miniyaml, _pack, _wsclient, cli, devx
from mlflow_es.project import (
    ProjectError,
    bind_parameters,
    load_project,
    parse_project,
    render_command,
    resolve_env_spec,
)

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    for k in ("MLFLOW_ES_URL", "MLFLOW_ES_API_KEY", "MLFLOW_ES_TOKEN", "MLFLOW_ES_WORKSPACE_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MLFLOW_ES_CREDENTIALS_FILE", str(tmp_path / "cfg" / "credentials.json"))
    monkeypatch.setenv("MLFLOW_ES_API_KEY", "pck_test")
    monkeypatch.setenv("MLFLOW_ES_URL", BASE)
    monkeypatch.setenv("MLFLOW_ES_WORKSPACE_ID", "w1")


# ----------------------------------------------------------------- mini yaml


def test_yaml_mappings_lists_scalars_and_comments():
    doc = _miniyaml.loads(
        """
# comment
name: churn  # trailing
n: 3
f: 0.5
yes: true
none: ~
quoted: "a # b\\n"
single: 'it''s'
list:
  - a
  - 2
  - {x: 1, y: [1, 2]}
nested:
  k: v
  items:
  - p: 1
    q: two
  - p: 3
flow: [a, "b, c", 3]
"""
    )
    assert doc["name"] == "churn" and doc["n"] == 3 and doc["f"] == 0.5 and doc["yes"] is True
    assert doc["none"] is None and doc["quoted"] == "a # b\n" and doc["single"] == "it's"
    assert doc["list"] == ["a", 2, {"x": 1, "y": [1, 2]}]
    assert doc["nested"]["items"] == [{"p": 1, "q": "two"}, {"p": 3}]
    assert doc["flow"] == ["a", "b, c", 3]


def test_yaml_block_scalars():
    doc = _miniyaml.loads("cmd: |\n  python a.py\n  python b.py\nfolded: >\n  one\n  two\nafter: 1\n")
    assert doc["cmd"] == "python a.py\npython b.py\n"
    assert doc["folded"].strip() == "one two"
    assert doc["after"] == 1


@pytest.mark.parametrize(
    "text",
    ["a: 1\na: 2\n", "a:\n\tb: 1\n", "a: &x 1\n", "a: [1, 2\n", "a: 1\n b: 2\n", "- 1\n- 2\nx: 1\n", "a: 1\n---\nb: 2\n"],
)
def test_yaml_refuses_what_it_does_not_support(text):
    with pytest.raises(_miniyaml.YamlError):
        _miniyaml.loads(text)


def test_yaml_empty_and_document_marker():
    assert _miniyaml.loads("") is None
    assert _miniyaml.loads("---\na: 1\n") == {"a": 1}


# ------------------------------------------------------------------- project


def _write(root: Path, name: str, text: str) -> Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


NATIVE = """
name: churn
command: python train.py --lr {lr} --epochs {epochs} --tag {tag}
parameters:
  lr: {type: float, default: 0.01}
  epochs: 5
  tag: {type: string, default: "a b"}
environment:
  pip: [scikit-learn, pandas]
  python: "3.12"
compute: {cpu: 4, memory_gb: 16, gpu: 1, gpu_type: A100}
inputs:
  - {name: train, dataset: ds1}
env: {SEED: 7}
register: churn-model
timeout_minutes: 90
"""


def test_native_project_parameters_and_command(tmp_path):
    _write(tmp_path, "mymlflow.yaml", NATIVE)
    p = load_project(tmp_path)
    assert p.name == "churn" and p.register == "churn-model" and p.timeout_minutes == 90
    assert p.inputs == [{"name": "train", "kind": "dataset", "id": "ds1"}]
    assert p.env == {"SEED": "7"}
    ep = p.entry_point()
    vals = bind_parameters(ep, {"lr": "0.5"})
    assert vals == {"lr": 0.5, "epochs": 5, "tag": "a b"}
    assert render_command(ep, vals) == "python train.py --lr 0.5 --epochs 5 --tag 'a b'"


def test_parameter_errors(tmp_path):
    _write(tmp_path, "mymlflow.yaml", "command: python t.py {x}\nparameters:\n  x: {type: int}\n")
    ep = load_project(tmp_path).entry_point()
    with pytest.raises(ProjectError, match="no default"):
        bind_parameters(ep, {})
    with pytest.raises(ProjectError, match="unknown parameter"):
        bind_parameters(ep, {"y": 1})
    with pytest.raises(ProjectError, match="must be int"):
        bind_parameters(ep, {"x": "abc"})
    bad = parse_project({"command": "python {nope}"}, root=tmp_path)
    with pytest.raises(ProjectError, match="not a declared parameter"):
        render_command(bad.entry_point(), {})


@pytest.mark.parametrize(
    "text, msg",
    [
        ("name: x\n", "command is required"),
        ("command: a\nbogus: 1\n", "unknown setting"),
        ("command: a\ncompute: {gpus: 1}\n", "unknown keys"),
        ("command: a\nenvironment: {pip: [a], image: b}\n", "only one of"),
        ("command: a\ninputs: [{name: x}]\n", "dataset or data_source"),
    ],
)
def test_project_validation(tmp_path, text, msg):
    _write(tmp_path, "mymlflow.yaml", text)
    with pytest.raises(ProjectError, match=msg):
        load_project(tmp_path)


def test_missing_project_file(tmp_path):
    with pytest.raises(ProjectError, match="no mymlflow.yaml"):
        load_project(tmp_path)


def test_mlproject_style_file(tmp_path):
    _write(
        tmp_path,
        "MLproject",
        "name: demo\nconda_env: conda.yaml\nentry_points:\n  main:\n    parameters:\n"
        "      alpha: {type: float, default: 0.1}\n    command: \"python train.py {alpha}\"\n",
    )
    _write(tmp_path, "conda.yaml", "name: e\ndependencies:\n  - python=3.12\n")
    p = load_project(tmp_path)
    assert p.format == "mlproject" and p.environment.kind == "conda"
    env = resolve_env_spec(p, p.environment)
    assert "python=3.12" in env.spec
    assert render_command(p.entry_point(), bind_parameters(p.entry_point(), {})) == "python train.py 0.1"


def test_mlproject_python_env_and_docker_env(tmp_path):
    _write(tmp_path, "MLproject", "name: d\npython_env: py.yaml\nentry_points:\n  main:\n    command: python a.py\n")
    _write(tmp_path, "py.yaml", "python: \"3.11\"\nbuild_dependencies: [pip]\ndependencies:\n  - numpy==2.0\n")
    p = load_project(tmp_path)
    env = resolve_env_spec(p, p.environment)
    assert env.kind == "pip" and env.spec == "numpy==2.0" and env.python_version == "3.11"
    _write(tmp_path, "MLproject", "name: d\ndocker_env:\n  image: registry/x:1\nentry_points:\n  main:\n    command: a\n")
    assert load_project(tmp_path).environment.spec == "registry/x:1"


def test_env_file_must_stay_inside_project(tmp_path):
    _write(tmp_path / "p", "mymlflow.yaml", "command: a\nenvironment: {requirements: ../outside.txt}\n")
    _write(tmp_path, "outside.txt", "x\n")
    p = load_project(tmp_path / "p")
    with pytest.raises(ProjectError, match="outside"):
        resolve_env_spec(p, p.environment)


# --------------------------------------------------------------------- packing


def test_ignore_rules():
    r = _pack.IgnoreRules(["*.log", "data/", "/top.txt", "!keep.log", "a/**/z.txt"])
    assert r.ignored("x.log", False) and not r.ignored("keep.log", False)
    assert r.ignored("data", True) and r.ignored("src/data/f.csv", False)
    assert r.ignored("top.txt", False) and not r.ignored("sub/top.txt", False)
    assert r.ignored("a/b/c/z.txt", False) and r.ignored("a/z.txt", False)


def test_pack_folder_is_deterministic_and_skips_ignored(tmp_path):
    _write(tmp_path, "train.py", "print(1)\n")
    _write(tmp_path, "sub/mod.py", "x=1\n")
    _write(tmp_path, ".env", "SECRET=1\n")
    _write(tmp_path, "data/big.csv", "a,b\n")
    _write(tmp_path, "__pycache__/x.pyc", "z")
    _write(tmp_path, ".mymlflowignore", "data/\n")
    (tmp_path / "link").symlink_to(tmp_path / "train.py")
    a = _pack.pack_folder(tmp_path, max_files=100, max_bytes=10**6)
    b = _pack.pack_folder(tmp_path, max_files=100, max_bytes=10**6)
    try:
        assert sorted(zipfile.ZipFile(a.path).namelist()) == [".mymlflowignore", "sub/mod.py", "train.py"]
        assert a.path.read_bytes() == b.path.read_bytes()
    finally:
        a.cleanup()
        b.cleanup()


def test_pack_folder_caps(tmp_path):
    _write(tmp_path, "a.txt", "x" * 100)
    _write(tmp_path, "b.txt", "y")
    with pytest.raises(_pack.PackError, match="files"):
        _pack.pack_folder(tmp_path, max_files=1, max_bytes=10**6)
    with pytest.raises(_pack.PackError, match="MB"):
        _pack.pack_folder(tmp_path, max_files=10, max_bytes=50)
    empty = tmp_path / "e"
    empty.mkdir()
    with pytest.raises(_pack.PackError, match="no files"):
        _pack.pack_folder(empty, max_files=10, max_bytes=10)


def _git(root: Path, *a: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True
    )


@pytest.fixture
def repo(tmp_path):
    if subprocess.run(["git", "--version"], capture_output=True).returncode != 0:  # pragma: no cover
        pytest.skip("git missing")
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _write(root, "train.py", "v1\n")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "one")
    _git(root, "tag", "v1")
    _write(root, "train.py", "v2 uncommitted\n")
    return root


def test_git_ref_archive_has_committed_content_only(repo):
    info = _pack.git_info(repo)
    assert info["dirty"] is True and len(info["commit"]) == 40
    packed, commit = _pack.pack_git_ref(repo, "v1", max_bytes=10**6)
    try:
        with tarfile.open(packed.path) as tf:
            assert tf.extractfile("train.py").read() == b"v1\n"
        assert commit == info["commit"]
    finally:
        packed.cleanup()


@pytest.mark.parametrize("ref", ["--upload-pack=x", "a..b", "nope-branch"])
def test_git_ref_validation(repo, ref):
    with pytest.raises(_pack.PackError):
        _pack.pack_git_ref(repo, ref, max_bytes=10**6)


def test_git_info_outside_repo(tmp_path):
    assert _pack.git_info(tmp_path)["commit"] is None


# ------------------------------------------------------------------ run flow


def _mock_platform(*, status="succeeded", envs=None):
    respx.get(f"{API}/workspaces/w1/projects").mock(
        return_value=httpx.Response(200, json=[{"id": "p1", "name": "Churn", "workspace_id": "w1"}])
    )
    up = respx.put(f"{API}/workspaces/w1/training-code").mock(
        return_value=httpx.Response(201, json={"id": "b1", "filename": "x.zip", "sha256": "ab"})
    )
    respx.get(f"{API}/workspaces/w1/training-environments").mock(return_value=httpx.Response(200, json=envs or []))
    env = respx.post(f"{API}/workspaces/w1/training-environments").mock(
        return_value=httpx.Response(201, json={"id": "e1", "name": "churn-env", "version": 1, "kind": "pip"})
    )
    job = respx.post(f"{API}/workspaces/w1/training-jobs").mock(
        return_value=httpx.Response(201, json={"id": "j1", "workspace_id": "w1", "project_id": "p1", "status": "queued"})
    )
    respx.get(f"{API}/training-jobs/j1/logs").mock(
        side_effect=[
            httpx.Response(200, json={"lines": [{"seq": 1, "node": 0, "stream": "stdout", "text": "epoch 1"},
                                                 {"seq": 2, "node": 0, "stream": "stderr", "text": "warn"}],
                                      "next": 2, "done": False}),
            httpx.Response(200, json={"lines": [], "next": 2, "done": True}),
        ]
    )
    respx.get(f"{API}/training-jobs/j1").mock(
        return_value=httpx.Response(
            200,
            json={"id": "j1", "workspace_id": "w1", "project_id": "p1", "status": status, "tracking_run_id": "r9",
                  "package_id": "pk1", "registered_model_version": 3, "image": {"digest": "sha256:" + "a" * 64}},
        )
    )
    return up, env, job


@respx.mock
def test_run_packages_submits_streams_and_summarises(tmp_path, monkeypatch):
    _write(tmp_path, "mymlflow.yaml", NATIVE.replace("gpu: 1, gpu_type: A100", "gpu: 1"))
    _write(tmp_path, "train.py", "print(1)\n")
    monkeypatch.setattr("time.sleep", lambda s: None)
    up, env, job = _mock_platform()
    out, err = io.StringIO(), io.StringIO()
    rc = cli.main(["run", str(tmp_path), "-P", "lr=0.3", "--project", "churn"], out=out, err=err)
    assert rc == 0, err.getvalue()
    body = json.loads(job.calls.last.request.content)
    assert body["command"] == "python train.py --lr 0.3 --epochs 5 --tag 'a b'"
    assert body["project_id"] == "p1" and body["source"] == {"kind": "upload", "bundle_id": "b1"}
    assert body["environment_id"] == "e1" and body["register"] == {"name": "churn-model"}
    assert body["hyperparameters"] == {"lr": 0.3, "epochs": 5, "tag": "a b"}
    assert body["resources"]["gpu_count"] == 1 and body["resources"]["cpu"] == 4
    assert body["env"]["SEED"] == "7" and body["timeout_minutes"] == 90
    assert body["inputs"] == [{"name": "train", "kind": "dataset", "id": "ds1"}]
    ebody = json.loads(env.calls.last.request.content)
    assert ebody["kind"] == "pip" and ebody["spec"] == "scikit-learn\npandas" and ebody["gpu"] is True
    assert zipfile.is_zipfile(io.BytesIO(up.calls.last.request.content))
    text = out.getvalue()
    assert "epoch 1" in text and "job j1: succeeded" in text and "tracking run: r9" in text
    assert "registry version 3" in text and "image: sha256:" in text
    assert "warn" in err.getvalue()


@respx.mock
def test_run_failed_job_exit_code_and_existing_environment(tmp_path, monkeypatch):
    _write(tmp_path, "mymlflow.yaml", "command: python a.py\nenvironment: shared\n")
    _write(tmp_path, "a.py", "1\n")
    monkeypatch.setattr("time.sleep", lambda s: None)
    _, env, job = _mock_platform(
        status="failed",
        envs=[{"id": "e7", "name": "shared", "version": 2}, {"id": "e6", "name": "shared", "version": 1}],
    )
    rc = cli.main(["run", str(tmp_path), "--project", "p1"], out=io.StringIO(), err=io.StringIO())
    assert rc == 1
    assert json.loads(job.calls.last.request.content)["environment_id"] == "e7"
    assert not env.called


@respx.mock
def test_submit_returns_at_once_and_detach(tmp_path):
    _write(tmp_path, "mymlflow.yaml", "command: python a.py\n")
    _write(tmp_path, "a.py", "1\n")
    _, _, job = _mock_platform()
    out = io.StringIO()
    assert cli.main(["submit", str(tmp_path), "--project", "p1"], out=out, err=io.StringIO()) == 0
    assert "submitted job j1" in out.getvalue() and "mymlflow logs j1 --follow" in out.getvalue()
    assert "environment_id" not in json.loads(job.calls.last.request.content)


def test_dry_run_needs_no_network(tmp_path):
    _write(tmp_path, "mymlflow.yaml", NATIVE)
    out = io.StringIO()
    assert cli.main(["run", str(tmp_path), "--dry-run", "--gpus", "2", "--nodes", "2", "-P", "epochs=9"], out=out) == 0
    assert "--epochs 9" in out.getvalue() and "2 nodes (torchrun)" in out.getvalue() and "gpu_count=2" in out.getvalue()


def test_run_reports_project_errors_as_one_line(tmp_path):
    err = io.StringIO()
    assert cli.main(["run", str(tmp_path)], out=io.StringIO(), err=err) == 1
    assert "no mymlflow.yaml" in err.getvalue()


@respx.mock
def test_git_ref_run_uses_tar_upload_and_records_commit(repo):
    _write(repo, "mymlflow.yaml", "command: python train.py\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "project")
    up, _, job = _mock_platform()
    rc = cli.main(["submit", str(repo), "--project", "p1", "--git-ref", "HEAD"], out=io.StringIO(), err=io.StringIO())
    assert rc == 0
    body = json.loads(job.calls.last.request.content)
    assert body["env"]["GIT_DIRTY"] == "false" and len(body["env"]["GIT_COMMIT"]) == 40
    with tarfile.open(fileobj=io.BytesIO(up.calls.last.request.content)) as tf:
        assert "train.py" in tf.getnames()
    assert up.calls.last.request.url.params["filename"].endswith(".tar.gz")


@respx.mock
def test_repository_source_needs_ref_and_skips_upload(tmp_path):
    _write(tmp_path, "mymlflow.yaml", "command: python a.py\n")
    up, _, job = _mock_platform()
    assert cli.main(["submit", str(tmp_path), "--repository", "repo1"], out=io.StringIO(), err=io.StringIO()) == 1
    rc = cli.main(["submit", str(tmp_path), "--project", "p1", "--repository", "repo1", "--ref", "main", "--subdir", "ml"],
                  out=io.StringIO(), err=io.StringIO())
    assert rc == 0 and not up.called
    assert json.loads(job.calls.last.request.content)["source"] == {
        "kind": "git", "repository_id": "repo1", "ref": "main", "subdir": "ml"}


@respx.mock
def test_project_resolution_errors(tmp_path):
    _write(tmp_path, "mymlflow.yaml", "command: python a.py\n")
    _write(tmp_path, "a.py", "1\n")
    respx.get(f"{API}/workspaces/w1/projects").mock(
        return_value=httpx.Response(200, json=[{"id": "p1", "name": "A"}, {"id": "p2", "name": "B"}])
    )
    err = io.StringIO()
    assert cli.main(["submit", str(tmp_path)], out=io.StringIO(), err=err) == 1
    assert "pick a project" in err.getvalue()
    err = io.StringIO()
    assert cli.main(["submit", str(tmp_path), "--project", "zzz"], out=io.StringIO(), err=err) == 1
    assert "not found" in err.getvalue()


# ------------------------------------------------------------ logs / jobs / etc


@respx.mock
def test_logs_tail_and_jobs_commands():
    respx.get(f"{API}/training-jobs/j1").mock(
        return_value=httpx.Response(200, json={"id": "j1", "status": "succeeded", "distribution": {"nodes": 2}})
    )
    respx.get(f"{API}/training-jobs/j1/logs").mock(
        side_effect=[
            httpx.Response(200, json={"lines": [{"seq": i, "node": i % 2, "stream": "stdout", "text": f"l{i}"}
                                                 for i in range(1, 6)], "next": 5, "done": True}),
            httpx.Response(200, json={"lines": [], "next": 5, "done": True}),
        ]
    )
    out = io.StringIO()
    assert cli.main(["logs", "j1", "--tail", "2"], out=out) == 0
    assert out.getvalue().splitlines() == ["[1] l4", "[0] l5"]
    respx.get(f"{API}/workspaces/w1/training-jobs").mock(
        return_value=httpx.Response(200, json=[{"id": "j1", "name": "n", "status": "running"}])
    )
    respx.post(f"{API}/training-jobs/j1/cancel").mock(return_value=httpx.Response(200, json={"id": "j1", "status": "cancelled"}))
    out = io.StringIO()
    assert cli.main(["jobs", "list"], out=out) == 0 and "j1" in out.getvalue()
    out = io.StringIO()
    assert cli.main(["jobs", "cancel", "j1"], out=out) == 0 and "cancelled" in out.getvalue()


@respx.mock
def test_runs_list_get_artifacts_models_envs(tmp_path):
    search = respx.post(f"{API}/tracking/runs/search").mock(
        return_value=httpx.Response(200, json={"runs": [{"id": "r1", "name": "n", "status": "finished"}]})
    )
    out = io.StringIO()
    assert cli.main(["runs", "list", "--project", "p1", "--filter", "metrics.a > 1", "--limit", "5"], out=out) == 0
    assert "r1" in out.getvalue()
    sent = json.loads(search.calls.last.request.content)
    assert sent["project_id"] == "p1" and sent["filter"] == "metrics.a > 1" and sent["max_results"] == 5
    assert cli.main(["runs", "list"], out=io.StringIO(), err=io.StringIO()) == 1
    respx.get(f"{API}/tracking/runs/r1").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "finished", "name": "n",
                                               "params": {"lr": "0.1"}, "metrics": {"acc": {"value": 0.9}}})
    )
    out = io.StringIO()
    assert cli.main(["runs", "get", "r1"], out=out) == 0 and "acc = 0.9" in out.getvalue()
    respx.get(f"{API}/tracking/runs/r1/artifacts").mock(
        return_value=httpx.Response(200, json=[{"name": "m.pkl", "path": "m.pkl", "is_dir": False, "size": 12}])
    )
    out = io.StringIO()
    assert cli.main(["artifacts", "list", "r1"], out=out) == 0 and "m.pkl" in out.getvalue()
    respx.get(f"{API}/workspaces/w1/registered-models").mock(
        return_value=httpx.Response(200, json=[{"id": "m1", "name": "churn", "current_version": 2}])
    )
    respx.get(f"{API}/registered-models/m1/versions").mock(
        return_value=httpx.Response(200, json=[{"version": 2, "status": "staging", "run_id": "r1"}])
    )
    out = io.StringIO()
    assert cli.main(["models", "list"], out=out) == 0 and "churn" in out.getvalue() and "v2" in out.getvalue()
    out = io.StringIO()
    assert cli.main(["models", "versions", "CHURN"], out=out) == 0 and "staging" in out.getvalue()
    respx.get(f"{API}/workspaces/w1/training-environments").mock(
        return_value=httpx.Response(200, json=[{"id": "e1", "name": "torch", "version": 2, "kind": "pip", "gpu": True}])
    )
    out = io.StringIO()
    assert cli.main(["envs"], out=out) == 0 and "torch v2" in out.getvalue()


def test_init_writes_a_loadable_starter(tmp_path):
    out = io.StringIO()
    assert cli.main(["init", str(tmp_path / "proj")], out=out) == 0
    p = load_project(tmp_path / "proj")
    assert p.entry_point().parameters["lr"].type == "float"
    assert cli.main(["init", str(tmp_path / "proj")], out=io.StringIO(), err=io.StringIO()) == 1
    assert cli.main(["init", str(tmp_path / "proj"), "--force"], out=io.StringIO()) == 0


# -------------------------------------------------------------- servers / ssh


@respx.mock
def test_servers_start_with_ssh_key(tmp_path):
    key = tmp_path / "id.pub"
    key.write_text("ssh-ed25519 AAAAC3Nza me@x\n")
    start = respx.post(f"{API}/workspaces/w1/notebook-servers").mock(
        return_value=httpx.Response(201, json={"id": "s1", "status": "pending"})
    )
    assert cli.main(["servers", "start", "--flavor", "code-server", "--ssh-key", str(key)], out=io.StringIO()) == 0
    body = json.loads(start.calls.last.request.content)
    assert body["ssh_public_keys"] == ["ssh-ed25519 AAAAC3Nza me@x"] and body["flavor"] == "code-server"
    err = io.StringIO()
    assert cli.main(["servers", "start", "--ssh-key", str(tmp_path / "missing.pub")], out=io.StringIO(), err=err) == 1


CONNECT = {
    "status": "running",
    "vscode": {"available": True},
    "ssh": {"enabled": True, "user": "jovyan", "host_alias": "mymlflow-s1abcdef"},
}


@respx.mock
def test_ssh_builds_the_ssh_command_and_config():
    respx.get(f"{API}/notebook-servers/s1abcdefgh/connect").mock(return_value=httpx.Response(200, json=CONNECT))
    seen: list[list[str]] = []
    from mlflow_es import cli_devx

    args = cli.build_parser().parse_args(["ssh", "s1abcdefgh", "-i", "/k", "--", "ls"])
    args.ssh_args = [a for a in args.ssh_args if a != "--"]
    rc = cli_devx.cmd_ssh(args, io.StringIO(), None, runner=lambda argv: seen.append(argv) or 0)
    assert rc == 0
    argv = seen[0]
    assert argv[0] == "ssh" and "jovyan@mymlflow-s1abcdef" in argv and argv[-1] == "ls" and "-i" in argv
    assert any(a.startswith("ProxyCommand=") and "ssh-proxy s1abcdefgh" in a for a in argv)
    out = io.StringIO()
    assert cli.main(["ssh-config", "s1abcdefgh"], out=out) == 0
    assert "Host mymlflow-s1abcdef" in out.getvalue() and "ProxyCommand" in out.getvalue()


@respx.mock
def test_ssh_refused_when_not_enabled():
    respx.get(f"{API}/notebook-servers/s2/connect").mock(
        return_value=httpx.Response(200, json={"status": "running", "ssh": {"enabled": False}})
    )
    err = io.StringIO()
    assert cli.main(["ssh-config", "s2"], out=io.StringIO(), err=err) == 1
    assert "--ssh" in err.getvalue()


@respx.mock
def test_code_opens_browser_only_for_code_server():
    respx.get(f"{API}/notebook-servers/s1/connect").mock(return_value=httpx.Response(200, json=CONNECT))
    respx.post(f"{API}/notebook-servers/s1/open").mock(return_value=httpx.Response(200, json={"url": "https://nb/e?t=1"}))
    opened: list[str] = []
    out = io.StringIO()
    assert cli.main(["code", "s1"], out=out, opener=opened.append) == 0
    assert opened == ["https://nb/e?t=1"] and "https://nb/e?t=1" in out.getvalue()
    respx.get(f"{API}/notebook-servers/s3/connect").mock(
        return_value=httpx.Response(200, json={"vscode": {"available": False}, "ssh": {}})
    )
    assert cli.main(["code", "s3"], out=io.StringIO(), err=io.StringIO(), opener=opened.append) == 1


# ---------------------------------------------------------------- websocket


def _server(handler):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run():
        conn, _ = srv.accept()
        try:
            ws, info = _wsclient.accept(conn)
            handler(ws, info)
        finally:
            conn.close()
            srv.close()

    th = threading.Thread(target=run, daemon=True)
    th.start()
    return srv.getsockname()[1], th


def test_websocket_roundtrip_sizes_ping_and_close():
    big = bytes(range(256)) * 600  # > 65535, exercises the 8-byte length

    def handler(ws, info):
        assert info["path"] == "/p?ticket=t" and info["headers"]["x-extra"] == "1"
        ws.send(b"hello")
        ws.send(b"\x09", 0x9)  # a ping the client must answer before the next message
        assert ws.recv() == b"x" * 200
        assert ws.recv() == big
        ws.send(big)
        ws.close()

    port, th = _server(handler)
    ws = _wsclient.WebSocket.connect(f"ws://127.0.0.1:{port}/p?ticket=t", headers={"X-Extra": "1"})
    assert ws.recv() == b"hello"
    ws.send(b"x" * 200)
    ws.send(big)
    assert ws.recv() == big
    assert ws.recv() is None
    ws.close()
    th.join(2)


def test_websocket_refused_handshake():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run():
        c, _ = srv.accept()
        c.recv(4096)
        c.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
        c.close()

    threading.Thread(target=run, daemon=True).start()
    with pytest.raises(_wsclient.WebSocketError, match="403"):
        _wsclient.WebSocket.connect(f"ws://127.0.0.1:{srv.getsockname()[1]}/x")
    srv.close()
    with pytest.raises(_wsclient.WebSocketError):
        _wsclient.WebSocket.connect("http://nope")


@respx.mock
def test_ssh_proxy_relays_both_ways():
    respx.post(f"{API}/notebook-servers/s1/ssh-ticket").mock(
        return_value=httpx.Response(200, json={"ticket": "tk", "expires_in": 60, "path": "/api/v1/notebook-servers/s1/ssh"})
    )
    got: list[bytes] = []

    def handler(ws, info):
        assert info["path"] == "/api/v1/notebook-servers/s1/ssh?ticket=tk"
        ws.send(b"SSH-2.0-OpenSSH\r\n")
        got.append(ws.recv())
        ws.close()

    port, th = _server(handler)
    from mlflow_es import cli_devx

    class Out(io.BytesIO):
        def flush(self):  # noqa: D401
            pass

    out = Out()
    args = cli.build_parser().parse_args(["ssh-proxy", "s1"])
    rc = cli_devx.cmd_ssh_proxy(
        args, None, stdin=io.BytesIO(b"client-bytes"), stdout=out,
        connect=lambda url: _wsclient.WebSocket.connect(url.replace("wss://api.test", f"ws://127.0.0.1:{port}")
                                                         .replace("https://api.test", f"ws://127.0.0.1:{port}")),
    )
    th.join(3)
    assert rc == 0 and out.getvalue() == b"SSH-2.0-OpenSSH\r\n" and got == [b"client-bytes"]


def test_secret_files_left_out_unless_included(tmp_path):
    _write(tmp_path, "train.py", "1\n")
    _write(tmp_path, ".env", "K=1\n")
    _write(tmp_path, "keys/server.pem", "pem\n")
    a = _pack.pack_folder(tmp_path, max_files=100, max_bytes=10**6)
    b = _pack.pack_folder(tmp_path, max_files=100, max_bytes=10**6, include_secrets=True)
    try:
        assert zipfile.ZipFile(a.path).namelist() == ["train.py"]
        assert sorted(a.secrets_skipped) == [".env", "keys/server.pem"]
        assert sorted(zipfile.ZipFile(b.path).namelist()) == [".env", "keys/server.pem", "train.py"]
        assert b.secrets_skipped == ()
    finally:
        a.cleanup()
        b.cleanup()


@respx.mock
def test_run_says_what_it_left_out_and_warns_with_flag(tmp_path):
    _write(tmp_path, "mymlflow.yaml", "command: python a.py\n")
    _write(tmp_path, "a.py", "1\n")
    _write(tmp_path, ".env", "K=1\n")
    up, _, _ = _mock_platform()
    err = io.StringIO()
    assert cli.main(["submit", str(tmp_path), "--project", "p1"], out=io.StringIO(), err=err) == 0
    assert "left out 1 file" in err.getvalue() and ".env" in err.getvalue()
    assert ".env" not in zipfile.ZipFile(io.BytesIO(up.calls.last.request.content)).namelist()
    err = io.StringIO()
    assert cli.main(["submit", str(tmp_path), "--project", "p1", "--include-secrets-files"], out=io.StringIO(), err=err) == 0
    assert "WARNING" in err.getvalue()
    assert ".env" in zipfile.ZipFile(io.BytesIO(up.calls.last.request.content)).namelist()
