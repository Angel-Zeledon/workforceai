"""INT17: user ONNX (tracking models, compute-agent ONNX) goes through the sandbox client.

A fake sandbox stands in for the service (call pattern, error mapping, quotas) and, where onnx
is installed, a real sandbox app behind a TestClient runs one model end to end. In every
sandbox case the in-process path (static check, child worker) is made to blow up if it is
touched.
"""

from __future__ import annotations

import hashlib
import time
from types import SimpleNamespace

import pytest
from _project_world import World, client as agent_client, make_world  # noqa: F401
from test_compute_agents import API as AAPI
from test_compute_agents import _claim, _finish, _new_agent, _seed_job, _sess, _upload
from test_tracking import API, T, World as TWorld, _code, _fit_onnx, client, make  # noqa: F401

from pycaret_server.errors import ApiError
from pycaret_server.onnx_sandbox import client as sbx
from pycaret_server.onnx_sandbox.routing import agent_backend, tracking_backend

URL = "http://onnx-sandbox:8030"
TOKEN = "wire-test-token-" + "q" * 24
SIG = {
    "inputs": [
        {"name": "f1", "type": "tensor(float)", "shape": [None, 1]},
        {"name": "f2", "type": "tensor(float)", "shape": [None, 1]},
    ],
    "outputs": [
        {"name": "label", "type": "tensor(int64)", "shape": [None]},
        {"name": "probabilities", "type": "tensor(float)", "shape": [None, 2]},
    ],
}


# ------------------------------------------------------------------- the routing rule
def _s(env="dev", url="", tracking=None, agent=None):
    return SimpleNamespace(
        environment=env, onnx_sandbox_url=url, tracking_onnx_enabled=tracking, agent_onnx_verify=agent
    )


def test_tracking_backend_matrix() -> None:
    assert tracking_backend(_s("dev")) == "local"
    assert tracking_backend(_s("dev", URL)) == "sandbox"
    assert tracking_backend(_s("dev", URL, tracking=False)) == "off"  # explicit off always wins
    assert tracking_backend(_s("prod")) == "off"
    assert tracking_backend(_s("prod", URL)) == "off"  # the URL alone does not turn it on in prod
    assert tracking_backend(_s("prod", "", tracking=True)) == "off"  # never in-process in prod
    assert tracking_backend(_s("prod", URL, tracking=True)) == "sandbox"


def test_agent_backend_matrix() -> None:
    assert agent_backend(_s("dev")) == "local" and agent_backend(_s("dev", URL)) == "sandbox"
    assert agent_backend(_s("dev", URL, agent="off")) == "off"
    assert agent_backend(_s("prod")) == "off" and agent_backend(_s("prod", URL)) == "off"
    assert agent_backend(_s("prod", "", agent="sandbox")) == "off"
    assert agent_backend(_s("prod", "", agent="local")) == "off"
    assert agent_backend(_s("prod", URL, agent="sandbox")) == "sandbox"
    assert agent_backend(_s("prod", URL, agent="local")) == "sandbox"


# ------------------------------------------------------------------------ fake sandbox
class FakeSandbox:
    """Same surface as ``OnnxSandboxClient``; records calls, never parses anything."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.loaded: set[str] = set()
        self.refuse: ApiError | None = None
        self.down = False

    def _check(self) -> None:
        if self.down:
            raise ApiError(503, "onnx_sandbox_unavailable", "down")

    def verify(self, data: bytes):
        self.calls.append(("verify", hashlib.sha256(data).hexdigest()))
        self._check()
        if self.refuse is not None:
            raise self.refuse
        return sbx.Verdict(ok=True, hash=hashlib.sha256(data).hexdigest(), size=len(data), signature=SIG)

    def load(self, data: bytes):
        h = hashlib.sha256(data).hexdigest()
        self.calls.append(("load", h))
        self._check()
        self.loaded.add(h)
        return sbx.Verdict(ok=True, hash=h, size=len(data), signature=SIG, stored=True)

    def predict(self, model_hash: str, *, rows=None, inputs=None):
        self.calls.append(("predict", model_hash))
        self._check()
        if model_hash not in self.loaded:
            raise ApiError(404, "onnx_model_not_loaded", "not loaded")
        n = len(inputs["f1"])
        assert [len(r) for r in inputs["f1"]] == [1] * n  # plain nested lists, one column each
        label = [1 if inputs["f1"][i][0] > 0 else 0 for i in range(n)]
        probs = [[0.1, 0.9] if x else [0.8, 0.2] for x in label]
        return sbx.PredictOutput(
            [
                {"name": "label", "kind": "array", "dtype": "int64", "data": label},
                {"name": "probabilities", "kind": "array", "dtype": "float32", "data": probs},
            ],
            1,
        )


@pytest.fixture
def fake(monkeypatch) -> FakeSandbox:
    f = FakeSandbox()
    monkeypatch.setattr(sbx, "get_client", lambda: f)
    return f


@pytest.fixture
def no_local_onnx(monkeypatch):
    """The in-process path must not be touched while the sandbox is configured."""
    from pycaret_server.tracking import onnx_check, onnx_sandbox

    def boom(*a, **k):
        raise AssertionError("the in-process ONNX path ran in the API process")

    monkeypatch.setattr(onnx_check, "check", boom)
    monkeypatch.setattr(onnx_sandbox, "probe", boom)
    monkeypatch.setattr(onnx_sandbox, "OnnxWorker", boom)


def _sandbox_env(**extra) -> dict[str, str]:
    return {"PYCARET_ONNX_SANDBOX_URL": URL, "PYCARET_ONNX_SANDBOX_TOKEN": TOKEN, **extra}


def _register(w: TWorld, rid: str, name="m", data=b"fake-onnx-bytes", **body):
    w.c.put(f"{T}/runs/{rid}/files/{name}.onnx", content=data, headers=w.admin)
    return w.c.post(
        f"{T}/runs/{rid}/models", json={"file": f"{name}.onnx", "name": name, **body}, headers=w.admin
    )


# ------------------------------------------------------------------------- tracking
def test_register_deploy_predict_go_through_the_sandbox(make, fake, no_local_onnx) -> None:
    w = TWorld(make(**_sandbox_env()))
    rid = w.run()["id"]
    r = _register(w, rid)
    assert r.status_code == 201, r.text
    pipe = r.json()
    # registration only verifies: nothing is kept in the sandbox for a model nobody serves yet
    assert [c[0] for c in fake.calls] == ["verify"]
    d = w.c.post(
        f"{API}/pipelines/{pipe['id']}/deployments",
        json={"endpoint_slug": "wired", "auth_mode": "workspace"},
        headers=w.admin,
    )
    assert d.status_code == 201, d.text
    rows = [{"f1": 2.0, "f2": 1.0}, {"f1": -2.0, "f2": -1.0}]
    p = w.c.post(f"{API}/deployments/wired/predict", json={"rows": rows}, headers=w.admin)
    assert p.status_code == 200, p.text
    preds = p.json()["predictions"]
    assert [int(x["prediction"]) for x in preds] == [1, 0]
    # first predict: the sandbox did not know the model -> load once, predict again
    kinds = [c[0] for c in fake.calls]
    assert kinds[:1] == ["verify"] and kinds.count("load") == 1 and kinds.count("predict") >= 2
    assert kinds.count("load") == 1
    again = w.c.post(f"{API}/deployments/wired/predict", json={"rows": rows}, headers=w.admin)
    assert again.status_code == 200
    assert [c[0] for c in fake.calls].count("load") == 1  # known now: no second load


def test_a_refused_file_is_the_sandboxs_coded_error(make, fake, no_local_onnx) -> None:
    w = TWorld(make(**_sandbox_env()))
    fake.refuse = ApiError(422, "onnx_op_not_allowed", "The operator Loop is not supported.", op="Loop")
    r = _register(w, w.run()["id"])
    assert r.status_code == 422 and _code(r) == "onnx_op_not_allowed", r.text


def test_a_sandbox_that_is_down_is_a_503_and_nothing_is_registered(make, fake, no_local_onnx) -> None:
    w = TWorld(make(**_sandbox_env()))
    fake.down = True
    r = _register(w, w.run()["id"])
    assert r.status_code == 503 and _code(r) == "onnx_sandbox_unavailable", r.text


def test_the_workspace_model_quota_applies(make, fake, no_local_onnx) -> None:
    w = TWorld(make(**_sandbox_env(PYCARET_ONNX_SANDBOX_MAX_MODELS_PER_USER="1")))
    rid = w.run()["id"]
    assert _register(w, rid, "one", b"first-model-bytes").status_code == 201
    r = _register(w, rid, "two", b"second-model-bytes")
    assert r.status_code == 409 and _code(r) == "onnx_model_limit", r.text


def test_a_blank_switch_from_compose_means_unset(make) -> None:
    c = make(PYCARET_TRACKING_ONNX_ENABLED="")
    assert c.get(f"{API}/auth/config").json()["tracking_onnx_enabled"] is True  # dev default


def test_a_real_sandbox_runs_a_real_model_end_to_end(make, monkeypatch, tmp_path, no_local_onnx) -> None:
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    from fastapi.testclient import TestClient

    from pycaret_server.onnx_sandbox.service import SandboxConfig, create_app

    data, _model = _fit_onnx(True)
    app = create_app(SandboxConfig(token=TOKEN, model_dir=tmp_path / "models"))
    real = sbx.OnnxSandboxClient(URL, TOKEN, http=TestClient(app, base_url=URL))
    monkeypatch.setattr(sbx, "get_client", lambda: real)
    w = TWorld(make(**_sandbox_env()))
    rid = w.run()["id"]
    r = _register(w, rid, "real", data)
    assert r.status_code == 201, r.text
    d = w.c.post(
        f"{API}/pipelines/{r.json()['id']}/deployments",
        json={"endpoint_slug": "real-one", "auth_mode": "workspace"},
        headers=w.admin,
    )
    assert d.status_code == 201, d.text
    rows = [{"f1": 2.0, "f2": 1.0}, {"f1": -2.0, "f2": -1.0}]
    p = w.c.post(f"{API}/deployments/real-one/predict", json={"rows": rows}, headers=w.admin)
    assert p.status_code == 200, p.text
    preds = p.json()["predictions"]
    assert [int(x["prediction"]) for x in preds] == [1, 0]
    assert preds[0]["probabilities"]["1"] > 0.5
    # a file the sandbox refuses is a coded 422, not a parse in the API process
    bad = _register(w, rid, "bad", b"definitely not onnx")
    assert bad.status_code == 422 and _code(bad) == "onnx_not_a_model", bad.text


# ------------------------------------------------------------------ compute agents
@pytest.fixture
def world(agent_client) -> World:  # noqa: F811
    return make_world(agent_client)


@pytest.fixture(autouse=True)
def _fresh_onnx_pool():
    yield
    from pycaret_server.agents import service

    service.reset_onnx_pool()


def _agent_env(monkeypatch, **kw) -> None:
    from pycaret_server.config import get_settings

    for k, v in {"onnx_sandbox_url": URL, "onnx_sandbox_token": TOKEN, **kw}.items():
        monkeypatch.setenv(f"PYCARET_{k.upper()}", str(v))
    get_settings.cache_clear()


def test_agent_verdicts_come_from_the_sandbox(monkeypatch, tmp_path, fake, no_local_onnx) -> None:
    from pycaret_server.agents.onnx_check import DETAILS, verify_mode, verify_onnx_file

    _agent_env(monkeypatch)
    assert verify_mode() == "sandbox"
    f = tmp_path / "m.onnx"
    f.write_bytes(b"some-bytes")
    v = verify_onnx_file(str(f))
    assert v.status == "verified" and fake.calls[0][0] == "verify"
    # a refusal (any coded 4xx) is "rejected", fixed words only
    fake.refuse = ApiError(422, "onnx_external_data", "reads other files")
    v = verify_onnx_file(str(f))
    assert v.status == "rejected" and v.detail == DETAILS["rejected"] and "other files" not in v.detail
    # a sandbox that cannot be asked is "unverified", not "rejected"
    fake.refuse = None
    fake.down = True
    assert verify_onnx_file(str(f)).status == "unverified"
    fake.down = False
    fake.refuse = ApiError(503, "onnx_sandbox_busy", "busy")
    assert verify_onnx_file(str(f)).status == "unverified"
    # too big for the sandbox: refused without reading it into memory
    _agent_env(monkeypatch, onnx_sandbox_max_file_bytes=1024)
    f.write_bytes(b"x" * 2048)
    n = len(fake.calls)
    assert verify_onnx_file(str(f)).status == "rejected" and len(fake.calls) == n


def test_agent_onnx_end_to_end_through_the_sandbox(world: World, monkeypatch, fake, no_local_onnx) -> None:
    _agent_env(monkeypatch)
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    job = _claim(world, a["token"]).json()
    blob = b"agent-onnx-bytes"
    up = _upload(world, job["uploads"]["onnx"]["url"], a["token"], blob)
    assert up.status_code == 200, up.text
    r = _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 1},
                artifacts={"onnx": {"artifact_id": up.json()["artifact_id"]}})
    assert r.json()["onnx"] == "pending"
    base = f"{AAPI}/runs/{ids['run']}/trials/{ids['trial']}/agent-artifacts"
    deadline = time.time() + 30
    rows: list = []
    while time.time() < deadline:
        rows = world.client.get(base, headers=world.h("admin")).json()
        if rows and rows[0]["status"] != "pending":
            break
        time.sleep(0.2)
    assert rows[0]["status"] == "verified", rows
    assert fake.calls == [("verify", hashlib.sha256(blob).hexdigest())]
    d = world.client.get(f"{base}/{up.json()['artifact_id']}/download", headers=world.h("admin"))
    assert d.status_code == 200 and d.content == blob


def test_an_explicit_off_wins_over_a_configured_sandbox(world: World, monkeypatch) -> None:
    from pycaret_server.agents.onnx_check import verify_mode

    _agent_env(monkeypatch, agent_onnx_verify="off")
    assert verify_mode() == "off"
    a = _new_agent(world)
    _seed_job(world.experiment, a["id"], world.ws)
    job = _claim(world, a["token"]).json()
    r = _upload(world, job["uploads"]["onnx"]["url"], a["token"], b"x")
    assert r.status_code == 409 and r.json()["code"] == "agent_onnx_not_available"
