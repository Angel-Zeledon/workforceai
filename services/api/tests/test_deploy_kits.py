# ruff: noqa: F811
"""Deployment kits (Task 42): zip contents, generated app behaviour, Docker build.

Reuses the fitted-iris-trial helpers from ``test_exports`` (rootdir-relative
import; ``tests/`` is not a package).
"""

from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_exports import (  # noqa: F401  (client is a fixture)
    _bootstrap,
    _create_fitted_trial,
    _headers,
    client,
)

TARGETS = (
    "docker",
    "aws-ecs",
    "aws-sagemaker",
    "azure-containerapps",
    "gcp-cloudrun",
    "kubernetes",
)

COMMON = {
    "README.md",
    "BUNDLE_README.md",
    "pipeline.joblib",
    "predict.py",
    "requirements.txt",
    "input_schema.json",
    "app.py",
    "Dockerfile",
    ".dockerignore",
    "serve",
}

TARGET_FILES = {
    "docker": set(),
    "aws-ecs": {"deploy/aws-ecs/task-definition.json"},
    "aws-sagemaker": {"deploy/aws-sagemaker/sample-request.json"},
    "azure-containerapps": {"deploy/azure-containerapps/containerapp.yaml"},
    "gcp-cloudrun": {"deploy/gcp-cloudrun/service.yaml"},
    "kubernetes": {
        "deploy/kubernetes/deployment.yaml",
        "deploy/kubernetes/service.yaml",
        "deploy/kubernetes/hpa.yaml",
        "deploy/kubernetes/ingress.example.yaml",
    },
}


def _kit(client: TestClient, headers: dict, run_id: str, trial_id: str, target: str):
    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/kit",
        params={"target": target},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r, zipfile.ZipFile(io.BytesIO(r.content))


@pytest.fixture
def trial(client: TestClient):
    headers = _headers(_bootstrap(client))
    run_id, trial_id = _create_fitted_trial(client, headers)
    return client, headers, run_id, trial_id


def _load_app(kit_dir: Path, monkeypatch, env: dict[str, str] | None = None):
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("PYCARET_KIT_DIR", str(kit_dir))
    name = f"kit_app_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, kit_dir / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def kit_dir(trial, tmp_path) -> Path:
    client, headers, run_id, trial_id = trial
    _, zf = _kit(client, headers, run_id, trial_id, "aws-sagemaker")
    out = tmp_path / "kit"
    zf.extractall(out)
    return out


def test_kit_contents_per_target(trial) -> None:
    client, headers, run_id, trial_id = trial
    for target in TARGETS:
        r, zf = _kit(client, headers, run_id, trial_id, target)
        assert r.headers["content-disposition"].endswith('_kit.zip"')
        names = set(zf.namelist())
        assert COMMON | TARGET_FILES[target] <= names, (target, names)
        assert not any(n.startswith("deploy/") for n in names - TARGET_FILES[target]), target

        reqs = zf.read("requirements.txt").decode()
        assert "fastapi==" in reqs and "uvicorn==" in reqs and "scikit-learn==" in reqs
        docker = zf.read("Dockerfile").decode()
        assert "EXPOSE 8080" in docker and "HEALTHCHECK" in docker and "USER 10001" in docker
        assert "{{" not in docker
        if target == "aws-sagemaker":
            assert 'ENTRYPOINT ["/app/serve"]' in docker
        else:
            assert "uvicorn" in docker and "0.0.0.0" in docker and "8080" in docker

        readme = zf.read("README.md").decode()
        assert "{{" not in readme
        if target == "docker":
            assert "curl" in readme and "docker build" in readme
        for name in TARGET_FILES[target]:
            body = zf.read(name).decode()
            assert "{{" not in body, name
            if name.endswith(".json"):
                json.loads(body)
            else:
                assert list(yaml.safe_load_all(body)), name

    # Kubernetes manifests carry the probes the brief asks for.
    _, zf = _kit(client, headers, run_id, trial_id, "kubernetes")
    dep = yaml.safe_load(zf.read("deploy/kubernetes/deployment.yaml"))
    c = dep["spec"]["template"]["spec"]["containers"][0]
    assert c["readinessProbe"]["httpGet"]["path"] == "/health"
    assert c["livenessProbe"]["httpGet"]["path"] == "/health"
    assert c["resources"]["limits"]
    _, zf = _kit(client, headers, run_id, trial_id, "aws-ecs")
    td = json.loads(zf.read("deploy/aws-ecs/task-definition.json"))
    assert td["containerDefinitions"][0]["portMappings"][0]["containerPort"] == 8080
    assert "healthCheck" in td["containerDefinitions"][0]


def test_kit_requires_valid_target_and_auth(trial) -> None:
    client, headers, run_id, trial_id = trial
    url = f"/api/v1/runs/{run_id}/trials/{trial_id}/export/kit"
    assert client.get(url, headers=headers).status_code == 400
    assert client.get(url, params={"target": "heroku"}, headers=headers).status_code == 400
    assert client.get(url, params={"target": "docker"}).status_code in (401, 403)


def test_as_is_formats_reachable(trial) -> None:
    client, headers, run_id, trial_id = trial
    for fmt in ("joblib", "pickle", "onnx", "bundle"):
        r = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}/export/{fmt}", headers=headers)
        assert r.status_code == 200, (fmt, r.text[:200])
    import pickle

    r = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}/export/pickle", headers=headers)
    assert hasattr(pickle.loads(r.content), "predict")  # noqa: S301


def test_generated_app_serves_predictions(trial, kit_dir, monkeypatch) -> None:
    import joblib

    client, headers, run_id, trial_id = trial
    mod = _load_app(kit_dir, monkeypatch)
    assert mod.MONITOR is None  # off by default
    schema = json.loads((kit_dir / "input_schema.json").read_text())
    pipeline = joblib.load(kit_dir / "pipeline.joblib")

    from test_exports import _iris_feature_frame

    frame = _iris_feature_frame().head(10)
    records = frame.to_dict(orient="records")
    expected = pipeline.predict(frame)

    with TestClient(mod.app) as app:
        assert app.get("/health").json() == {"status": "ok"}
        assert app.get("/ping").status_code == 200
        assert app.get("/schema").json()["columns"] == schema["columns"]

        r = app.post("/predict", json=records)
        assert r.status_code == 200, r.text
        body = r.json()
        assert [str(p) for p in body["predictions"]] == [str(p) for p in expected]
        assert len(body["probabilities"]) == 10 and len(body["probabilities"][0]) == 3
        assert app.post("/predict", json={"records": records[:2]}).status_code == 200

        bad_missing = [{k: v for k, v in list(records[0].items())[1:]}]
        r = app.post("/predict", json=bad_missing)
        assert r.status_code == 422 and "missing" in json.dumps(r.json())
        r = app.post("/predict", json=[{**records[0], "bogus": 1}])
        assert r.status_code == 422 and "unexpected" in json.dumps(r.json())
        assert app.post("/predict", json=[]).status_code == 422
        assert app.post("/predict", content=b"not json").status_code == 422

        mod.MAX_BATCH = 3
        assert app.post("/predict", json=records[:4]).status_code == 413

        # SageMaker contract
        mod.MAX_BATCH = 1000
        r = app.post("/invocations", json=records[:5])
        assert r.status_code == 200
        assert [str(p) for p in r.json()["predictions"]] == [str(p) for p in expected[:5]]
        csv = frame.head(5).to_csv(index=False)
        r = app.post("/invocations", content=csv, headers={"content-type": "text/csv"})
        assert r.status_code == 200
        assert [str(p) for p in r.json()["predictions"]] == [str(p) for p in expected[:5]]


def test_monitor_hook_is_nonblocking_when_endpoint_is_down(trial, kit_dir, monkeypatch) -> None:
    from test_exports import _iris_feature_frame

    records = _iris_feature_frame().head(5).to_dict(orient="records")
    mod = _load_app(
        kit_dir,
        monkeypatch,
        {
            "PYCARET_MONITOR_URL": "http://127.0.0.1:9/ingest",  # discard port: refused
            "PYCARET_MONITOR_KEY": "k",
            "PYCARET_MONITOR_QUEUE": "3",
            "PYCARET_MONITOR_INTERVAL": "0.1",
        },
    )
    assert mod.MONITOR is not None
    with TestClient(mod.app) as app:
        start = time.perf_counter()
        for _ in range(5):
            assert app.post("/predict", json=records).status_code == 200
        assert time.perf_counter() - start < 5
    assert mod.MONITOR.dropped > 0  # bounded queue overflowed and dropped, never raised


def test_monitor_hook_posts_batches(trial, kit_dir, monkeypatch) -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from test_exports import _iris_feature_frame

    got: list[tuple[dict, str | None]] = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            n = int(self.headers["Content-Length"])
            got.append((json.loads(self.rfile.read(n)), self.headers.get("X-PyCaret-Monitor-Key")))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        mod = _load_app(
            kit_dir,
            monkeypatch,
            {
                "PYCARET_MONITOR_URL": f"http://127.0.0.1:{srv.server_port}/ingest",
                "PYCARET_MONITOR_KEY": "secret-key",
                "PYCARET_MONITOR_INTERVAL": "0.1",
            },
        )
        records = _iris_feature_frame().head(3).to_dict(orient="records")
        with TestClient(mod.app) as app:
            assert app.post("/predict", json=records).status_code == 200
            deadline = time.time() + 5
            while not got and time.time() < deadline:
                time.sleep(0.1)
    finally:
        srv.shutdown()
    assert got, "monitor never flushed"
    body, key = got[0]
    assert key == "secret-key"
    rec = body["records"][0]
    assert {"features", "prediction", "probabilities", "request_id", "timestamp"} <= rec.keys()


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.integration
@pytest.mark.skipif(not _docker_ok(), reason="Docker not available")
def test_docker_kit_builds_and_serves(trial, tmp_path) -> None:
    client, headers, run_id, trial_id = trial
    _, zf = _kit(client, headers, run_id, trial_id, "docker")
    ctx_dir = tmp_path / "kit"
    zf.extractall(ctx_dir)
    tag = f"pycaret-kit-test-{uuid.uuid4().hex[:8]}"
    cname = tag
    try:
        build = subprocess.run(
            ["docker", "build", "-t", tag, str(ctx_dir)],
            capture_output=True,
            text=True,
            timeout=1500,
        )
        assert build.returncode == 0, build.stdout[-3000:] + build.stderr[-3000:]
        run = subprocess.run(
            ["docker", "run", "-d", "--name", cname, "-p", "127.0.0.1::8080", tag],
            capture_output=True,
            text=True,
        )
        assert run.returncode == 0, run.stderr
        port = (
            subprocess.run(["docker", "port", cname, "8080/tcp"], capture_output=True, text=True)
            .stdout.strip()
            .splitlines()[0]
            .rsplit(":", 1)[1]
        )
        base = f"http://127.0.0.1:{port}"
        deadline = time.time() + 90
        while True:
            try:
                urllib.request.urlopen(base + "/health", timeout=3).close()
                break
            except (urllib.error.URLError, OSError, ConnectionError):
                if time.time() > deadline:
                    logs = subprocess.run(["docker", "logs", cname], capture_output=True, text=True)
                    raise AssertionError(
                        "container never became healthy:\n" + logs.stdout + logs.stderr
                    ) from None
                time.sleep(1)
        sample = json.loads((ctx_dir / "input_schema.json").read_text())["sample_row"]
        req = urllib.request.Request(
            base + "/predict",
            data=json.dumps([sample]).encode(),
            headers={"Content-Type": "application/json"},
        )
        out = json.loads(urllib.request.urlopen(req, timeout=10).read())
        print("DOCKER /predict ->", out)
        assert len(out["predictions"]) == 1 and "probabilities" in out
        whoami = subprocess.run(
            ["docker", "exec", cname, "id", "-u"], capture_output=True, text=True
        ).stdout.strip()
        assert whoami == "10001"
    finally:
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True)
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)
