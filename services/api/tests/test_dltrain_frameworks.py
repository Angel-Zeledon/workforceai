"""Import an externally trained model per framework, then load and score it the agent's way.

Each case: build a tiny model on CPU, import the file through the API, start serving
it, let a fake agent claim the serving job, fetch the package from the signed URL and
load it with ``agents/package_exec.open_model`` (the code the real agent runs). The
predictions must match the original model's.

Frameworks that are not installed are skipped (torch, TensorFlow, transformers in CI).
"""

from __future__ import annotations

import io
import pickle

import pytest
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture(autouse=True)
def _package_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_AGENT_PACKAGE_CACHE", str(tmp_path / "pkg-cache"))


def _frame():
    import pandas as pd

    return pd.DataFrame({"x1": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], "x2": [1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0]})


TARGET = [0, 0, 0, 0, 1, 1, 1, 1]


def _serve_and_load(w: World, data: bytes, *, flavor: str, filename: str):
    """Import, serve, claim as the agent, load with the agent's loader."""
    from pycaret_server.agents.client import AgentClient
    from pycaret_server.agents.package_exec import open_model

    r = w.client.post(
        f"{API}/workspaces/{w.ws}/model-packages/import?name={flavor}-model&flavor={flavor}&filename={filename}",
        content=data, headers=w.h("admin"),
    )
    assert r.status_code == 201, r.text
    pkg = r.json()
    assert pkg["flavor"] == flavor and pkg["origin"] == "import"
    a = w.client.post(f"{API}/workspaces/{w.ws}/compute-agents", json={"name": "cpu"}, headers=w.h("admin")).json()
    token = {"Authorization": f"Bearer {a['token']}"}
    assert w.client.post(f"{API}/agent/hello", json={"cpu_count": 2, "capabilities": ["pkg_serve"]},
                         headers=token).status_code == 200
    assert w.client.post(f"{API}/model-packages/{pkg['id']}/serve", json={}, headers=w.h("admin")).status_code == 200
    d = w.client.post(f"{API}/agent/claim?wait=0", headers=token).json()
    assert d["kind"] == "pkg_serve"
    return open_model(AgentClient(w.client, a["token"]), d)


def test_sklearn_pickle(world: World) -> None:
    from sklearn.linear_model import LogisticRegression

    x = _frame()
    clf = LogisticRegression().fit(x, TARGET)
    model = _serve_and_load(world, pickle.dumps(clf), flavor="sklearn", filename="model.pkl")
    assert model.predict(x) == clf.predict(x).tolist()


def test_sklearn_joblib(world: World) -> None:
    import joblib
    from sklearn.tree import DecisionTreeClassifier

    x = _frame()
    clf = DecisionTreeClassifier(random_state=0).fit(x, TARGET)
    buf = io.BytesIO()
    joblib.dump(clf, buf)
    model = _serve_and_load(world, buf.getvalue(), flavor="sklearn", filename="model.joblib")
    assert model.predict(x) == clf.predict(x).tolist()


def test_xgboost_booster(world: World, tmp_path) -> None:
    xgb = pytest.importorskip("xgboost")
    x = _frame()
    booster = xgb.train({"objective": "binary:logistic", "max_depth": 2, "nthread": 1},
                        xgb.DMatrix(x, label=TARGET), num_boost_round=3)
    path = tmp_path / "model.json"
    booster.save_model(str(path))
    model = _serve_and_load(world, path.read_bytes(), flavor="xgboost", filename="model.json")
    expected = booster.predict(xgb.DMatrix(x)).tolist()
    assert model.predict(x) == pytest.approx(expected, rel=1e-6)


def test_lightgbm_booster(world: World, tmp_path) -> None:
    lgb = pytest.importorskip("lightgbm")
    x = _frame()
    booster = lgb.train({"objective": "binary", "verbose": -1, "min_data_in_leaf": 1, "num_threads": 1},
                        lgb.Dataset(x, label=TARGET), num_boost_round=3)
    path = tmp_path / "model.txt"
    booster.save_model(str(path))
    model = _serve_and_load(world, path.read_bytes(), flavor="lightgbm", filename="model.txt")
    assert model.predict(x) == pytest.approx(booster.predict(x).tolist(), rel=1e-6)


def test_onnx_graph(world: World) -> None:
    onnx = pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    import numpy as np
    from onnx import TensorProto, helper, numpy_helper

    weights = np.array([[0.5], [-1.0]], dtype=np.float32)
    graph = helper.make_graph(
        [helper.make_node("MatMul", ["input", "w"], ["output"])],
        "tiny",
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, [None, 2])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [None, 1])],
        initializer=[numpy_helper.from_array(weights, name="w")],
    )
    proto = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    proto.ir_version = min(proto.ir_version, 8)
    onnx.checker.check_model(proto)
    x = _frame()
    model = _serve_and_load(world, proto.SerializeToString(), flavor="onnx", filename="model.onnx")
    expected = (x.to_numpy(dtype=np.float32) @ weights).tolist()
    got = np.asarray(model.predict(x), dtype=float).ravel().tolist()
    assert got == pytest.approx(np.asarray(expected).ravel().tolist())


def test_pytorch_torchscript(world: World) -> None:
    torch = pytest.importorskip("torch")
    x = _frame()
    net = torch.nn.Linear(2, 1)
    scripted = torch.jit.script(net)
    buf = io.BytesIO()
    torch.jit.save(scripted, buf)
    model = _serve_and_load(world, buf.getvalue(), flavor="pytorch", filename="model.pt")
    with torch.no_grad():
        expected = net(torch.tensor(x.to_numpy(), dtype=torch.float32)).numpy().tolist()
    assert model.predict(x) == pytest.approx(expected, rel=1e-5)


def test_keras_model(world: World, tmp_path) -> None:
    tf = pytest.importorskip("tensorflow")
    x = _frame()
    net = tf.keras.Sequential([tf.keras.Input(shape=(2,)), tf.keras.layers.Dense(1)])
    path = tmp_path / "model.keras"
    net.save(str(path))
    model = _serve_and_load(world, path.read_bytes(), flavor="tensorflow", filename="model.keras")
    expected = net.predict(x.to_numpy(dtype="float32"), verbose=0).tolist()
    assert model.predict(x) == pytest.approx(expected, rel=1e-5)


def test_transformers_folder(world: World, tmp_path) -> None:
    """A Hugging Face model folder (zipped). Needs a local model: set MLFLOW_TEST_HF_MODEL_DIR."""
    import os
    import zipfile

    pytest.importorskip("transformers")
    src = os.environ.get("MLFLOW_TEST_HF_MODEL_DIR")
    if not src:
        pytest.skip("no local Hugging Face model (MLFLOW_TEST_HF_MODEL_DIR)")
    from pathlib import Path

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for f in Path(src).rglob("*"):
            if f.is_file():
                zf.write(f, f"hf/{f.relative_to(src).as_posix()}")
    import pandas as pd

    model = _serve_and_load(world, buf.getvalue(), flavor="transformers", filename="hf.zip")
    out = model.predict(pd.DataFrame({"text": ["great product", "terrible service"]}))
    assert len(out) == 2
