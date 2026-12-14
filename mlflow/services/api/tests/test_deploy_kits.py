"""Deployment kits (Task 42): zip contents, generated app behaviour, Docker build.

One fitted iris trial and all six kits are built once per module; helpers come
from ``test_exports`` (rootdir-relative import; ``tests/`` is not a package).
"""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from _timeouts import scaled
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from test_exports import (
    _bootstrap,
    _create_fitted_trial,
    _headers,
    _iris_feature_frame,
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
    "sample.json",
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

DNS1123 = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    """App + one fitted trial + every kit, built once for the module."""
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("kit_env")
    db_file = tmp / "test.db"
    mp.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    mp.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    mp.setenv("PYCARET_ARTIFACT_DIR", str(tmp / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()
    try:
        with TestClient(create_app()) as client:
            headers = _headers(_bootstrap(client))
            run_id, trial_id = _create_fitted_trial(client, headers)
            base = f"/api/v1/runs/{run_id}/trials/{trial_id}/export"
            kits = {}
            for target in TARGETS:
                r = client.get(f"{base}/kit", params={"target": target}, headers=headers)
                assert r.status_code == 200, r.text
                kits[target] = SimpleNamespace(
                    response=r, zip=zipfile.ZipFile(io.BytesIO(r.content))
                )
            # A second user who is not a member of the first user's workspace.
            from pycaret_server.auth.passwords import hash_password
            from pycaret_server.db import User, get_session

            s = get_session()
            try:
                s.add(
                    User(
                        email="alice@example.com",
                        display_name="Alice",
                        password_hash=hash_password("alicepassword"),
                        is_active=True,
                    )
                )
                s.commit()
            finally:
                s.close()
            tok = client.post(
                "/api/v1/auth/login",
                json={"email": "alice@example.com", "password": "alicepassword"},
            ).json()
            yield SimpleNamespace(
                client=client,
                headers=headers,
                alice=_headers(tok),
                run_id=run_id,
                trial_id=trial_id,
                base=base,
                kits=kits,
            )
    finally:
        reset_orchestrator()
        event_broker.clear()
        mp.undo()


@pytest.fixture(scope="module")
def kit_dir(env, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("kit_dir")
    env.kits["aws-sagemaker"].zip.extractall(out)
    return out


def _load_app(kit_dir: Path, monkeypatch, env_vars: dict[str, str] | None = None):
    for k, v in (env_vars or {}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("MLFLOW_KIT_DIR", str(kit_dir))
    name = f"kit_app_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, kit_dir / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_kit_contents_per_target(env) -> None:
    for target in TARGETS:
        kit = env.kits[target]
        assert kit.response.headers["content-disposition"].endswith('_kit.zip"')
        names = set(kit.zip.namelist())
        assert COMMON | TARGET_FILES[target] <= names, (target, names)
        assert not any(n.startswith("deploy/") for n in names - TARGET_FILES[target]), target

        reqs = kit.zip.read("requirements.txt").decode()
        assert "fastapi" in reqs and "uvicorn" in reqs and "scikit-learn==" in reqs
        docker = kit.zip.read("Dockerfile").decode()
        assert "EXPOSE 8080" in docker and "HEALTHCHECK" in docker and "USER 10001" in docker
        assert "{{" not in docker
        if target == "aws-sagemaker":
            assert 'ENTRYPOINT ["/app/serve"]' in docker
        else:
            assert 'CMD ["/app/serve"]' in docker
        assert "${PORT:-8080}" in kit.zip.read("serve").decode()
        assert ":latest" not in docker

        readme = kit.zip.read("README.md").decode()
        assert "{{" not in readme and "## Security" in readme
        assert "no authentication" in readme.lower() and "trust" in readme.lower()
        assert ":latest" not in readme
        if target == "docker":
            assert "curl" in readme and "docker build" in readme and "-d @sample.json" in readme
        for name in TARGET_FILES[target]:
            body = kit.zip.read(name).decode()
            assert "{{" not in body and ":latest" not in body, name
            if name.endswith(".json"):
                json.loads(body)
            else:
                assert list(yaml.safe_load_all(body)), name
        ast.parse(kit.zip.read("app.py"))

    k8s = env.kits["kubernetes"].zip
    docs = list(yaml.safe_load_all(k8s.read("deploy/kubernetes/deployment.yaml")))
    pod = docs[0]["spec"]["template"]["spec"]
    c = pod["containers"][0]
    assert c["readinessProbe"]["httpGet"]["path"] == "/health"
    assert c["livenessProbe"]["httpGet"]["path"] == "/health"
    assert c["resources"]["limits"]
    sc = c["securityContext"]
    assert sc["allowPrivilegeEscalation"] is False and sc["readOnlyRootFilesystem"] is True
    assert sc["capabilities"]["drop"] == ["ALL"]
    assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    assert c["imagePullPolicy"] == "IfNotPresent" and pod["volumes"][0]["emptyDir"] == {}
    svc = yaml.safe_load(k8s.read("deploy/kubernetes/service.yaml"))
    assert svc["spec"]["type"] == "ClusterIP"
    assert "envsubst" in env.kits["kubernetes"].zip.read("README.md").decode()
    assert "sed -i" not in env.kits["kubernetes"].zip.read("README.md").decode()

    td = json.loads(env.kits["aws-ecs"].zip.read("deploy/aws-ecs/task-definition.json"))
    assert td["containerDefinitions"][0]["portMappings"][0]["containerPort"] == 8080
    assert "healthCheck" in td["containerDefinitions"][0]
    ecs_readme = env.kits["aws-ecs"].zip.read("README.md").decode()
    assert "assignPublicIp=DISABLED" in ecs_readme and "--load-balancers" in ecs_readme


def test_azure_readme_and_yaml_are_consistent(env) -> None:
    z = env.kits["azure-containerapps"].zip
    readme = z.read("README.md").decode()
    app = yaml.safe_load(z.read("deploy/azure-containerapps/containerapp.yaml"))
    cfg = app["properties"]["configuration"]
    assert cfg["ingress"]["external"] is False and "--ingress internal" in readme
    reg = cfg["registries"][0]
    assert reg["username"] and reg["passwordSecretRef"] == cfg["secrets"][0]["name"]
    assert "--registry-username" in readme and "--registry-password" in readme
    assert re.search(r"az containerapp create --name \S+ --resource-group \$RG --yaml", readme)
    assert "identity" not in cfg["registries"][0]


def test_kit_requires_valid_target_and_auth(env) -> None:
    url = f"{env.base}/kit"
    assert env.client.get(url, headers=env.headers).status_code == 400
    assert env.client.get(url, params={"target": "heroku"}, headers=env.headers).status_code == 400
    assert env.client.get(url, params={"target": "docker"}).status_code in (401, 403)


def test_kit_denied_to_non_members(env) -> None:
    r = env.client.get(f"{env.base}/kit", params={"target": "docker"}, headers=env.alice)
    # Same project-access check as every run route: a caller with no access
    # gets the 404 of a missing run, so run ids cannot be probed.
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == "run not found"  # coded errors also carry code/params
    assert r.headers["content-type"].startswith("application/json")


def test_as_is_formats_reachable(env) -> None:
    import pickle

    for fmt in ("joblib", "pickle", "onnx", "bundle"):
        r = env.client.get(f"{env.base}/{fmt}", headers=env.headers)
        assert r.status_code == 200, (fmt, r.text[:200])
        if fmt == "pickle":
            assert hasattr(pickle.loads(r.content), "predict")  # noqa: S301


def test_resource_names_are_sanitized(env, kit_dir) -> None:
    import joblib

    from pycaret_server.exports import kit
    from pycaret_server.exports.common import ExportContext

    assert kit.image_name("My_Model.v2") == "my-model-v2"
    assert len(kit.image_name("x" * 60)) <= 28
    assert kit.image_name("___") == "model"
    schema = json.loads((kit_dir / "input_schema.json").read_text())
    pipeline = joblib.load(kit_dir / "pipeline.joblib")
    for model_id in ("My_Model.v2", 'a"""b\\c' + "z" * 60, "x" * 60):
        ctx = ExportContext(
            run_id="r",
            trial_id="Trial_ABC-123",
            model_id=model_id,
            task="classification",
            target="target",
            metrics={},
            params={},
            pipeline=pipeline,
            columns=schema["columns"],
            sample_row=schema["sample_row"],
        )
        z = zipfile.ZipFile(io.BytesIO(kit.render(ctx, "kubernetes")))
        ast.parse(z.read("app.py"))  # title/docstring survive hostile ids
        dep = yaml.safe_load(
            z.read("deploy/kubernetes/deployment.yaml").decode().replace("${IMAGE}", "r/i:t")
        )
        name = dep["metadata"]["name"]
        assert DNS1123.match(name) and len(name) <= 28, name
        assert len(name + "-env") <= 32
        first_line = z.read("README.md").decode().splitlines()[0]
        assert "\n" not in first_line and '"""' not in first_line


def test_generated_app_serves_predictions(env, kit_dir, monkeypatch) -> None:
    import joblib

    mod = _load_app(kit_dir, monkeypatch)
    assert mod.MONITOR is None  # off by default
    schema = json.loads((kit_dir / "input_schema.json").read_text())
    pipeline = joblib.load(kit_dir / "pipeline.joblib")
    frame = _iris_feature_frame().head(10)
    records = frame.to_dict(orient="records")
    expected = pipeline.predict(frame)

    with TestClient(mod.app) as app:
        assert app.get("/health").json() == {"status": "ok"}
        assert app.get("/ping").status_code == 200

        served = app.get("/schema").json()
        assert served == {"columns": schema["columns"]}  # no sample_row, ever
        assert "sample_row" not in json.dumps(served)

        r = app.post("/predict", json=records)
        assert r.status_code == 200, r.text
        body = r.json()
        assert [str(p) for p in body["predictions"]] == [str(p) for p in expected]
        assert len(body["probabilities"]) == 10 and len(body["probabilities"][0]) == 3
        assert app.post("/predict", json={"records": records[:2]}).status_code == 200

        r = app.post("/predict", json=[dict(list(records[0].items())[1:])])
        assert r.status_code == 422 and "missing" in json.dumps(r.json())
        r = app.post("/predict", json=[{**records[0], "bogus": 1}])
        assert r.status_code == 422 and "unexpected" in json.dumps(r.json())
        assert app.post("/predict", json=[]).status_code == 422
        assert app.post("/predict", content=b"not json").status_code == 422

        monkeypatch.setattr(mod, "MAX_BATCH", 3)
        assert app.post("/predict", json=records[:4]).status_code == 413
        monkeypatch.setattr(mod, "MAX_BATCH", 1000)

        # SageMaker contract
        r = app.post("/invocations", json=records[:5])
        assert r.status_code == 200
        assert [str(p) for p in r.json()["predictions"]] == [str(p) for p in expected[:5]]
        csv = frame.head(5).to_csv(index=False)
        r = app.post("/invocations", content=csv, headers={"content-type": "text/csv"})
        assert r.status_code == 200
        assert [str(p) for p in r.json()["predictions"]] == [str(p) for p in expected[:5]]


def test_body_size_limit(env, kit_dir, monkeypatch) -> None:
    mod = _load_app(kit_dir, monkeypatch)
    records = _iris_feature_frame().head(3).to_dict(orient="records")
    monkeypatch.setattr(mod, "MAX_BODY_BYTES", 200)
    csv = _iris_feature_frame().head(30).to_csv(index=False)
    assert len(csv) > 200
    with TestClient(mod.app) as app:
        # Declared Content-Length over the cap.
        assert app.post("/predict", json=records * 50).status_code == 413
        assert (
            app.post("/invocations", content=csv, headers={"content-type": "text/csv"}).status_code
            == 413
        )
        assert app.post("/invocations", json=records * 50).status_code == 413

        # Chunked upload (no Content-Length): the streamed read is capped too.
        def chunks():
            for _ in range(20):
                yield b" " * 100

        assert app.post("/predict", content=chunks()).status_code == 413
        assert app.post("/invocations", content=chunks()).status_code == 413
        # Under the cap still works.
        monkeypatch.setattr(mod, "MAX_BODY_BYTES", 5 * 1024 * 1024)
        assert app.post("/predict", json=records).status_code == 200
    assert mod.MAX_BODY_BYTES == 5 * 1024 * 1024
    assert "5 * 1024 * 1024" in (kit_dir / "app.py").read_text()  # documented default


def test_errors_do_not_leak_exception_text(env, kit_dir, monkeypatch) -> None:
    mod = _load_app(kit_dir, monkeypatch)
    records = _iris_feature_frame().head(2).to_dict(orient="records")

    class Boom:
        def predict(self, X):
            raise RuntimeError("SECRET /srv/internal/path")

    monkeypatch.setattr(mod, "PIPELINE", Boom())
    with TestClient(mod.app) as app:
        r = app.post("/predict", json=records)
        assert r.status_code == 500
        assert "SECRET" not in r.text and "/srv" not in r.text
        assert "server logs" in r.text
        r = app.post("/invocations", content=b"a,b\n\x00\xff", headers={"content-type": "text/csv"})
        assert r.status_code == 422 and "invalid CSV" in r.text
        bad = [{**records[0], "sepal length (cm)": "abc"}]
        r = app.post("/predict", json=bad)
        assert r.status_code == 422 and "must be numeric" in r.text


def test_monitor_url_must_be_http(env, kit_dir, monkeypatch) -> None:
    mod = _load_app(
        kit_dir,
        monkeypatch,
        {"PYCARET_MONITOR_URL": "file:///etc/passwd", "PYCARET_MONITOR_KEY": "k"},
    )
    assert mod.MONITOR is None


def test_monitor_hook_is_nonblocking_when_endpoint_is_down(env, kit_dir, monkeypatch) -> None:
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


def test_monitor_hook_posts_batches(env, kit_dir, monkeypatch) -> None:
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
                "MLFLOW_MONITOR_URL": f"http://127.0.0.1:{srv.server_port}/ingest",
                "MLFLOW_MONITOR_KEY": "secret-key",
                "MLFLOW_MONITOR_INTERVAL": "0.1",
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
def test_docker_kit_builds_and_serves(env, tmp_path) -> None:
    ctx_dir = tmp_path / "kit"
    env.kits["docker"].zip.extractall(ctx_dir)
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
        deadline = time.time() + scaled(90)
        while True:
            try:
                urllib.request.urlopen(base + "/health", timeout=3).close()
                break
            except (urllib.error.URLError, OSError, ConnectionError):
                if time.time() > deadline:
                    logs = subprocess.run(["docker", "logs", cname], capture_output=True, text=True)
                    raise AssertionError("never healthy:\n" + logs.stdout + logs.stderr) from None
                time.sleep(1)
        sample = json.loads((ctx_dir / "sample.json").read_text())
        req = urllib.request.Request(
            base + "/predict",
            data=json.dumps(sample).encode(),
            headers={"Content-Type": "application/json"},
        )
        out = json.loads(urllib.request.urlopen(req, timeout=10).read())
        print("DOCKER /predict ->", out)
        assert len(out["predictions"]) == 1 and "probabilities" in out
        schema = json.loads(urllib.request.urlopen(base + "/schema", timeout=10).read())
        assert list(schema) == ["columns"]
        whoami = subprocess.run(
            ["docker", "exec", cname, "id", "-u"], capture_output=True, text=True
        ).stdout.strip()
        assert whoami == "10001"
    finally:
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True)
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)
