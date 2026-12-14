"""End to end: a real compute agent runs a training job from code, then serves its model.

The API runs on a real local port (uvicorn in a thread) because the job's code is a
separate Python process that logs to it over HTTP with our SDK. The agent is the real
agent loop (``run_agent``) talking HTTP to that port. The flow:

uploaded folder (train.py, no git) -> custom job on the agent (subprocess, CPU)
-> metrics logged with ``mlflow_es.tracking`` -> package written with
``mlflow_es.packages`` -> uploaded, registered (registry version) -> served on the
agent -> a REST prediction relayed through the server to the agent and back.
"""

from __future__ import annotations

import io
import socket
import threading
import time
import zipfile
from pathlib import Path

import pytest
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"
SDK = Path(__file__).resolve().parents[3] / "packages" / "sdk-python"
CSV = "x1,x2,y\n" + "\n".join(f"{i % 9},{(i * 3) % 5},{1 if i % 9 > 4 else 0}" for i in range(60)) + "\n"

TRAIN_PY = '''
import os
import sys

if os.environ.get("SDK_PATH"):
    sys.path.insert(0, os.environ["SDK_PATH"])

import pandas as pd
from sklearn.linear_model import LogisticRegression

from mlflow_es.packages import infer_signature, save_package
from mlflow_es.tracking import JobRun

frame = pd.read_csv(os.path.join(os.environ["MLFLOW_INPUT_DIR"], "train.csv"))
x, y = frame[["x1", "x2"]], frame["y"]
clf = LogisticRegression(C=float(os.environ.get("HP_C", "1.0"))).fit(x, y)
run = JobRun.from_env(strict=True)
for step in range(3):
    run.log_metric("accuracy", float(clf.score(x, y)), step=step)
run.close()
save_package(os.environ["MLFLOW_OUTPUT_DIR"], flavor="sklearn", model=clf,
             signature=infer_signature(x, clf.predict(x)), overwrite=True)
print("trained", clf.score(x, y))
'''


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def live(world: World, tmp_path, monkeypatch):
    """The same app (same database) on a real local port."""
    uvicorn = pytest.importorskip("uvicorn")
    from pycaret_server.app import create_app

    monkeypatch.setenv("MLFLOW_AGENT_ENV_CACHE", str(tmp_path / "env-cache"))
    monkeypatch.setenv("MLFLOW_AGENT_PACKAGE_CACHE", str(tmp_path / "pkg-cache"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started:
        assert time.monotonic() < deadline, "the local API did not start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=15)


def _wait(fn, what: str, seconds: float = 60.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        got = fn()
        if got:
            return got
        time.sleep(0.25)
    raise AssertionError(f"timed out waiting for {what}")


def test_agent_trains_from_code_registers_and_serves(world: World, live: str) -> None:
    pytest.importorskip("sklearn")
    assert (SDK / "mlflow_es" / "tracking" / "_job.py").is_file()
    from pycaret_server.agents.client import run_agent

    w = world
    # The agent and its hello (hardware + capabilities, as the real process sends).
    a = w.client.post(f"{API}/workspaces/{w.ws}/compute-agents", json={"name": "ci-box"}, headers=w.h("admin")).json()
    # Data and code (an uploaded folder, no git).
    ds = w.client.post(
        f"{API}/workspaces/{w.ws}/data-sources/upload", headers=w.h("admin"), data={"name": "train"},
        files={"file": ("train.csv", io.BytesIO(CSV.encode()), "text/csv")},
    )
    assert ds.status_code == 201, ds.text
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("project/train.py", TRAIN_PY)
    code = w.client.put(f"{API}/workspaces/{w.ws}/training-code?filename=project.zip", content=buf.getvalue(),
                        headers=w.h("admin"))
    assert code.status_code == 201, code.text

    stop = threading.Event()
    # First contact: hello only (once=True with nothing queued answers 204 and returns).
    assert run_agent(live, a["token"], once=True, wait_seconds=0, stop=stop) == 0
    job = w.client.post(f"{API}/workspaces/{w.ws}/training-jobs", headers=w.h("admin"), json={
        "project_id": w.project, "name": "ci-logreg",
        "source": {"kind": "upload", "bundle_id": code.json()["id"], "subdir": "project"},
        "command": "python train.py",
        "inputs": [{"name": "train", "kind": "data_source", "id": ds.json()["id"]}],
        "hyperparameters": {"C": 0.5},
        "env": {"SDK_PATH": str(SDK)},
        "register": {"name": "ci-logreg"},
        "timeout_minutes": 10,
    })
    assert job.status_code == 201, job.text
    j = job.json()

    # The agent claims the node, runs train.py in a subprocess, uploads the package.
    try:
        assert run_agent(live, a["token"], once=True, wait_seconds=0, stop=stop) == 0
        done = w.client.get(f"{API}/training-jobs/{j['id']}", headers=w.h("admin")).json()
        logs = w.client.get(f"{API}/training-jobs/{j['id']}/logs?limit=2000", headers=w.h("admin")).json()
        text = "\n".join(ln["text"] for ln in logs["lines"])
        assert done["status"] == "succeeded", (done, text)
        assert "trained" in text
        assert done["package_id"] and done["registered_model_version"] == 1
        metrics = w.client.get(f"{API}/tracking/runs/{j['tracking_run_id']}/metrics", headers=w.h("admin")).json()
        assert "accuracy" in str(metrics)
        pkg = w.client.get(f"{API}/model-packages/{done['package_id']}", headers=w.h("admin")).json()
        assert pkg["flavor"] == "sklearn" and [c["name"] for c in pkg["signature"]["inputs"]] == ["x1", "x2"]

        # Serve it on the same agent and predict through the relay.
        r = w.client.post(f"{API}/model-packages/{pkg['id']}/serve", json={}, headers=w.h("admin"))
        assert r.status_code == 200, r.text
        assert run_agent(live, a["token"], once=True, wait_seconds=0, stop=stop) == 0  # starts the server thread
        _wait(
            lambda: w.client.get(f"{API}/model-packages/{pkg['id']}", headers=w.h("admin")).json()["serving"]["status"]
            == "ready",
            "the model to be served",
        )
        r = w.client.post(f"{API}/model-packages/{pkg['id']}/predict",
                          json={"rows": [{"x1": 8, "x2": 1}, {"x1": 0, "x2": 1}]}, headers=w.h("admin"))
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["agent_id"] == a["id"] and len(out["predictions"]) == 2
        assert out["predictions"][0] in (0, 1)
        stopped = w.client.post(f"{API}/model-packages/{pkg['id']}/stop", headers=w.h("admin")).json()
        assert stopped["serving"]["status"] == "off"
    finally:
        stop.set()
