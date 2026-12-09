"""Notebooks resource, credentials file, ``mymlflow`` CLI, lite SDK and its wheel builder."""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import os
import stat
import sys
import zipfile
from pathlib import Path

import httpx
import pytest
import respx

import mlflow_es_lite
from mlflow_es import Client, RunFailedError, WaitTimeoutError
from mlflow_es import cli
from mlflow_es.credentials import credentials_path, read_credentials, write_credentials

BASE = "https://api.test"
API = f"{BASE}/api/v1"
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for k in ("MLFLOW_ES_URL", "MLFLOW_ES_API_KEY", "MLFLOW_ES_TOKEN", "MLFLOW_ES_WORKSPACE_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MLFLOW_ES_CREDENTIALS_FILE", str(tmp_path / "cfg" / "credentials.json"))


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


# ------------------------------------------------------------------ resource


@respx.mock
def test_servers_start_list_stop_open(client):
    start = respx.post(f"{API}/workspaces/w1/notebook-servers").mock(
        return_value=httpx.Response(201, json={"id": "s1", "status": "pending", "size": "small"})
    )
    respx.get(f"{API}/workspaces/w1/notebook-servers").mock(
        return_value=httpx.Response(200, json=[{"id": "s1", "status": "running", "flavor": "code-server"}])
    )
    respx.delete(f"{API}/notebook-servers/s1").mock(
        return_value=httpx.Response(200, json={"id": "s1", "status": "stopping"})
    )
    respx.post(f"{API}/notebook-servers/s1/open").mock(
        return_value=httpx.Response(200, json={"url": "https://nb.test/enter?ticket=t", "expires_in": 60})
    )
    s = client.notebooks.start_server("w1", size="large", flavor="code-server", access="read_only", name="x")
    assert s.id == "s1" and not s.is_running
    assert json.loads(start.calls[0].request.content) == {
        "size": "large", "flavor": "code-server", "access": "read_only", "name": "x"
    }
    (listed,) = client.notebooks.list_servers("w1")
    assert listed.is_running and listed.flavor == "code-server"
    assert client.notebooks.stop_server("s1").status == "stopping"
    assert client.notebooks.open_server("s1")["expires_in"] == 60


@respx.mock
def test_wait_running_polls_then_fails_on_terminal(client):
    respx.get(f"{API}/notebook-servers/s1").mock(
        side_effect=[
            httpx.Response(200, json={"id": "s1", "status": "starting"}),
            httpx.Response(200, json={"id": "s1", "status": "running"}),
        ]
    )
    assert client.notebooks.wait_running("s1").is_running
    respx.get(f"{API}/notebook-servers/s2").mock(
        return_value=httpx.Response(200, json={"id": "s2", "status": "failed", "error": "no docker"})
    )
    with pytest.raises(Exception, match="no docker"):
        client.notebooks.wait_running("s2")


@respx.mock
def test_versions_and_parameters(client):
    respx.get(f"{API}/notebooks/n1/versions").mock(
        return_value=httpx.Response(200, json=[{"notebook_id": "n1", "version": 2, "source": "save"}])
    )
    respx.get(f"{API}/notebooks/n1/versions/1/diff/2").mock(
        return_value=httpx.Response(200, json={"from": 1, "to": 2, "changes": [{"op": "changed"}]})
    )
    restore = respx.post(f"{API}/notebooks/n1/versions/1/restore").mock(
        return_value=httpx.Response(200, json={"restored_from": 1, "version": 3})
    )
    respx.get(f"{API}/notebooks/n1/parameters").mock(
        return_value=httpx.Response(
            200, json={"notebook_id": "n1", "parameters": {"alpha": {"type": "float", "default": 0.1}}}
        )
    )
    assert client.notebooks.versions("n1")[0].version == 2
    assert client.notebooks.diff_versions("n1", 1, 2)["changes"][0]["op"] == "changed"
    assert client.notebooks.restore_version("n1", 1)["version"] == 3 and restore.called
    assert client.notebooks.parameters("n1")["alpha"]["default"] == 0.1


@respx.mock
def test_submit_run_wait_output_and_failure(client):
    sub = respx.post(f"{API}/notebooks/n1/runs").mock(
        return_value=httpx.Response(201, json={"id": "r1", "status": "queued"})
    )
    respx.get(f"{API}/notebook-runs/r1").mock(
        side_effect=[
            httpx.Response(200, json={"id": "r1", "status": "running"}),
            httpx.Response(200, json={"id": "r1", "status": "succeeded", "has_output": True}),
        ]
    )
    respx.get(f"{API}/notebook-runs/r1/output").mock(return_value=httpx.Response(200, content=b'{"cells": []}'))
    run = client.notebooks.submit_run("n1", parameters={"alpha": 0.5}, version=2, agent_id="a1", wait=True)
    assert run.succeeded
    assert json.loads(sub.calls[0].request.content) == {"parameters": {"alpha": 0.5}, "version": 2, "agent_id": "a1"}
    assert client.notebooks.run_output("r1") == b'{"cells": []}'
    respx.get(f"{API}/notebook-runs/r2").mock(
        return_value=httpx.Response(200, json={"id": "r2", "status": "failed", "error": "boom"})
    )
    with pytest.raises(RunFailedError):
        client.notebooks.wait_run("r2")
    assert client.notebooks.wait_run("r2", raise_on_failure=False).status == "failed"


@respx.mock
def test_wait_run_times_out(client):
    respx.get(f"{API}/notebook-runs/r3").mock(return_value=httpx.Response(200, json={"id": "r3", "status": "running"}))
    with pytest.raises(WaitTimeoutError):
        client.notebooks.wait_run("r3", timeout=0.0)


@respx.mock
def test_schedule_uses_the_schedules_api_and_validates(client):
    route = respx.post(f"{API}/workspaces/w1/schedules").mock(
        return_value=httpx.Response(201, json={"id": "j1", "kind": "notebook_run"})
    )
    client.notebooks.schedule("w1", "n1", cron="0 6 * * *", parameters={"a": 1}, version=3)
    assert json.loads(route.calls[0].request.content) == {
        "kind": "notebook_run",
        "target_id": "n1",
        "schedule": {"cron": "0 6 * * *"},
        "spec": {"parameters": {"a": 1}, "version": 3},
        "enabled": True,
    }
    with pytest.raises(ValueError):
        client.notebooks.schedule("w1", "n1")
    with pytest.raises(ValueError):
        client.notebooks.schedule("w1", "n1", cron="* * * * *", interval_seconds=60)


@respx.mock
def test_git_and_pipeline_step(client):
    push = respx.post(f"{API}/notebooks/n1/git/push").mock(
        return_value=httpx.Response(200, json={"path": "a.ipynb", "sha": "x", "outputs_stripped": True})
    )
    respx.post(f"{API}/notebooks/n1/git/pull").mock(
        return_value=httpx.Response(200, json={"path": "a.ipynb", "changed": True, "version": 4})
    )
    respx.get(f"{API}/notebooks/n1/pipeline-step").mock(return_value=httpx.Response(200, json={"kind": "notebook"}))
    assert client.notebooks.git_push("n1", message="m")["outputs_stripped"] is True
    assert json.loads(push.calls[0].request.content) == {"strip_outputs": True, "message": "m"}
    assert client.notebooks.git_pull("n1")["version"] == 4
    assert client.notebooks.pipeline_step("n1")["kind"] == "notebook"


# ------------------------------------------------------------------ credentials file


def test_credentials_file_is_owner_only_and_atomic(tmp_path):
    path = write_credentials({"api_key": "pck_a", "url": "https://x.test"})
    assert path == credentials_path() and read_credentials()["api_key"] == "pck_a"
    assert not [p for p in path.parent.iterdir() if p.name.startswith(".cred-")]
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_client_resolution_order_env_then_file(monkeypatch):
    write_credentials({"api_key": "pck_file", "url": "https://file.test", "workspace_id": "wf"})
    c = Client()
    assert c.base_url == "https://file.test" and c.workspace_id == "wf"
    assert c._http.headers["X-API-Key"] == "pck_file"
    monkeypatch.setenv("MLFLOW_ES_API_KEY", "pck_env")
    monkeypatch.setenv("MLFLOW_ES_URL", "https://env.test")
    c = Client.from_environment()
    assert c.base_url == "https://env.test" and c._http.headers["X-API-Key"] == "pck_env"


def test_corrupt_or_missing_credentials_file_is_ignored(tmp_path):
    assert read_credentials() == {}
    p = credentials_path()
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    assert read_credentials() == {}
    p.write_text(json.dumps({"api_key": 5, "url": "https://x.test"}))
    assert read_credentials() == {"url": "https://x.test"}


# ------------------------------------------------------------------ CLI


def _device_server(token_responses, seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/auth/device/code"):
            return httpx.Response(
                200,
                json={
                    "device_code": "dc", "user_code": "ABCD-1234", "verification_uri": f"{BASE}/device",
                    "expires_in": 600, "interval": 1,
                },
            )
        if request.url.path.endswith("/auth/device/token"):
            assert json.loads(request.content) == {"device_code": "dc"}
            return token_responses.pop(0)
        if request.url.path.endswith("/auth/me"):
            assert request.headers["x-api-key"] == "pck_new"
            return httpx.Response(200, json={"id": "u1", "email": "me@test"})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_login_polls_through_pending_and_slow_down_then_saves_key():
    seen, sleeps, opened = [], [], []
    ok = httpx.Response(
        200, json={"api_key": "pck_new", "expires_at": "2027-01-01", "scopes": ["write"], "user": {"email": "me@test"}}
    )
    http = _device_server(
        [
            httpx.Response(400, json={"code": "device_authorization_pending"}),
            httpx.Response(429, json={"code": "device_slow_down"}),
            ok,
        ],
        seen,
    )
    out = io.StringIO()
    rc = cli.main(["--url", BASE, "login"], out=out, http=http, sleep=sleeps.append, opener=opened.append)
    assert rc == 0 and opened == [f"{BASE}/device"]
    assert "ABCD-1234" in out.getvalue() and "me@test" in out.getvalue()
    assert sleeps == [1, 1, 6]  # slow_down adds 5 s to the interval
    assert read_credentials() == {"api_key": "pck_new", "url": BASE}
    assert seen.count("/api/v1/auth/device/token") == 3


@pytest.mark.parametrize(
    ("status", "code", "message"),
    [(403, "device_access_denied", "denied"), (410, "device_code_expired", "expired")],
)
def test_login_failures_do_not_write_credentials(status, code, message, capsys):
    http = _device_server([httpx.Response(status, json={"code": code})], [])
    rc = cli.main(["--url", BASE, "login", "--no-browser"], out=io.StringIO(), http=http, sleep=lambda s: None)
    assert rc == 1 and message in capsys.readouterr().err
    assert read_credentials() == {}


def test_whoami_logout_and_missing_login(capsys):
    assert cli.main(["--url", BASE, "whoami"], out=io.StringIO()) == 1
    assert "mymlflow login" in capsys.readouterr().err
    write_credentials({"api_key": "pck_new", "url": BASE})
    http = _device_server([], [])
    out = io.StringIO()
    assert cli.main(["whoami"], out=out, http=http) == 0 and "me@test" in out.getvalue()
    assert cli.main(["logout"], out=out) == 0 and read_credentials() == {}


@respx.mock
def test_runs_submit_parses_parameters_and_saves_output(tmp_path):
    write_credentials({"api_key": "pck_x", "url": BASE})
    sub = respx.post(f"{API}/notebooks/n1/runs").mock(
        return_value=httpx.Response(201, json={"id": "r1", "status": "succeeded"})
    )
    respx.get(f"{API}/notebook-runs/r1").mock(return_value=httpx.Response(200, json={"id": "r1", "status": "succeeded"}))
    respx.get(f"{API}/notebook-runs/r1/output").mock(return_value=httpx.Response(200, content=b"NB"))
    dest = tmp_path / "out.ipynb"
    out = io.StringIO()
    rc = cli.main(
        ["runs", "submit", "n1", "-p", "alpha=0.5", "-p", "name=churn", "-p", "on=true", "--wait", "-o", str(dest)],
        out=out,
    )
    assert rc == 0 and dest.read_bytes() == b"NB"
    assert json.loads(sub.calls[0].request.content)["parameters"] == {"alpha": 0.5, "name": "churn", "on": True}
    assert cli.main(["runs", "submit", "n1", "-p", "oops"], out=out) == 1


def test_ide_devcontainer_and_vscode(tmp_path):
    out = io.StringIO()
    assert cli.main(["ide", "devcontainer", "--dir", str(tmp_path)], out=out) == 0
    dc = json.loads((tmp_path / ".devcontainer" / "devcontainer.json").read_text())
    assert dc["postCreateCommand"] == "pip install mlflow-es"
    env = (tmp_path / ".env.example").read_text()
    assert "MLFLOW_ES_API_KEY=" in env and "pck_" not in env
    assert cli.main(["ide", "devcontainer", "--dir", str(tmp_path)], out=out) == 1  # no silent overwrite
    assert cli.main(["ide", "vscode"], out=out) == 0 and "python.envFile" in out.getvalue()


# ------------------------------------------------------------------ lite SDK + wheel builder


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_lite_sdk", ROOT / "infra" / "notebooks" / "build_lite_sdk.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_lite_sdk"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_lite_wheel_is_deterministic_and_complete(tmp_path):
    b = _load_builder()
    src = Path(mlflow_es_lite.__file__).parent
    w1 = b.build(tmp_path / "a", src)
    w2 = b.build(tmp_path / "b", src)
    assert w1.name == w2.name == f"mlflow_es_lite-{mlflow_es_lite.__version__}-py3-none-any.whl"
    assert w1.read_bytes() == w2.read_bytes()
    with zipfile.ZipFile(w1) as zf:
        names = zf.namelist()
        assert names == sorted(names) and "mlflow_es_lite/__init__.py" in names
        assert f"mlflow_es_lite-{mlflow_es_lite.__version__}.dist-info/RECORD" in names
        assert zf.testzip() is None
    assert b.main([str(tmp_path / "c")]) == 0 and any((tmp_path / "c").glob("*.whl"))
    assert b.main([]) == 2


def test_lite_without_pyodide_says_so():
    c = mlflow_es_lite.connect(api_key="pck", base_url="https://api.test", workspace_id="w")
    with pytest.raises(mlflow_es_lite.LiteError, match="Pyodide"):
        asyncio.run(c.datasets.list())


def test_lite_connect_requires_key_and_url():
    with pytest.raises(mlflow_es_lite.LiteError):
        mlflow_es_lite.connect()


class _Resp:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def json(self):
        return self._body

    async def string(self):
        return json.dumps(self._body)


def test_lite_blocked_by_csp_gives_actionable_error():
    async def blocked(url, **kw):
        raise OSError("Failed to fetch")

    c = mlflow_es_lite.connect("pck", "https://api.test", "w", fetch=blocked)
    with pytest.raises(mlflow_es_lite.BlockedByBrowserError, match="NOTEBOOK_API_ORIGIN=https://api.test"):
        asyncio.run(c.datasets.list())


def test_lite_requests_use_real_routes_and_headers():
    calls = []

    async def fetch(url, **kw):
        calls.append((kw["method"], url, kw["headers"], kw.get("body")))
        return _Resp(200, {"ok": True})

    c = mlflow_es_lite.connect("pck", "https://api.test/", "w1", fetch=fetch)

    async def go():
        await c.datasets.list()
        await c.tracking.log_metric("r1", "auc", 0.9, step=2)
        await c.tracking.finish("r1")

    asyncio.run(go())
    assert calls[0][:2] == ("GET", "https://api.test/api/v1/workspaces/w1/data-sources")
    assert calls[0][2]["X-API-Key"] == "pck"
    assert calls[1][1] == "https://api.test/api/v1/tracking/runs/r1/metrics"
    assert json.loads(calls[1][3]) == {"metrics": [{"key": "auc", "value": 0.9, "step": 2}]}
    assert calls[2][1].endswith("/tracking/runs/r1/finish")


def test_lite_api_error_carries_status_and_detail():
    async def fetch(url, **kw):
        return _Resp(403, {"detail": "nope"})

    c = mlflow_es_lite.connect("pck", "https://api.test", "w", fetch=fetch)
    with pytest.raises(mlflow_es_lite.LiteError) as ei:
        asyncio.run(c.datasets.list())
    assert ei.value.status == 403 and ei.value.detail == "nope"
