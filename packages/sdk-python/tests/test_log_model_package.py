"""``log_model(package=...)``: a raw PyTorch loop's model also lands in the model package format."""

from __future__ import annotations

import json
import sys
import types

import httpx
import pytest
import respx

from mlflow_es import Client
from mlflow_es.errors import ConfigurationError

BASE = "https://api.test"
API = f"{BASE}/api/v1/tracking"


class _Script:  # stands in for torch.jit.ScriptModule
    pass


def _fake_torch() -> types.ModuleType:
    mod = types.ModuleType("torch")
    mod.__version__ = "2.5.0"
    mod.jit = types.SimpleNamespace(ScriptModule=_Script, script=lambda m: m, save=lambda m, p: open(p, "wb").write(b"ts"))
    mod.save = lambda obj, path: open(path, "wb").write(b"STATE")
    return mod


class Net:
    __module__ = "torch.nn.modules.module"

    def state_dict(self):
        return {"w": 1}


@pytest.fixture
def tracking(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", _fake_torch())
    c = Client(BASE, api_key="pck_test", max_retries=0)
    yield c.tracking
    c.close()


def _mock():
    uploaded: dict[str, bytes] = {}
    respx.post(f"{API}/models").mock(return_value=httpx.Response(201, json={"id": "m1"}))

    def put(request: httpx.Request) -> httpx.Response:
        uploaded[request.url.path.split("/files/", 1)[1]] = request.content
        return httpx.Response(201, json={})

    respx.put(url__regex=rf"{API}/models/m1/files/.*").mock(side_effect=put)
    respx.post(f"{API}/models/m1/finalize").mock(return_value=httpx.Response(200, json={"id": "m1", "status": "ready"}))
    return uploaded


@respx.mock
def test_state_dict_and_package_are_both_uploaded(tracking):
    up = _mock()
    tracking.log_model(Net(), "net", run_id="r1", package={"module": "mynet.model:Net", "init_kwargs": {"width": 8}})
    assert "state_dict.pt" in up and "model_info.json" in up
    manifest = json.loads(up["package/mymlflow-package.json"])
    assert manifest["flavor"] == "pytorch" and manifest["options"]["mode"] == "state_dict"
    assert manifest["options"]["module"] == "mynet.model:Net" and manifest["options"]["init_kwargs"] == {"width": 8}
    assert up["package/state_dict.pt"] == b"STATE"


@respx.mock
def test_package_needs_a_module_for_a_plain_module(tracking):
    _mock()
    with pytest.raises(ConfigurationError, match="module"):
        tracking.log_model(Net(), "net", run_id="r1", package=True)


@respx.mock
def test_torchscript_package(tracking):
    up = _mock()
    tracking.log_model(Net(), "net", run_id="r1", package={"torchscript": True})
    assert json.loads(up["package/mymlflow-package.json"])["options"]["mode"] == "torchscript"


@respx.mock
def test_package_is_refused_for_custom_flavor(tracking):
    _mock()

    class Plain:
        pass

    with pytest.raises(ConfigurationError, match="not available"):
        tracking.log_model(Plain(), "x", run_id="r1", package=True)
