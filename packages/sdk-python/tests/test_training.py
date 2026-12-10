"""Training jobs, environments, model packages, the package writer and job tracking."""

from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest
import respx

from mlflow_es import Client, TrainingJob, TrainingJobFailedError, WaitTimeoutError
from mlflow_es.packages import (
    FORMAT,
    MANIFEST_NAME,
    PackageError,
    infer_signature,
    read_manifest,
    save_package,
    validate_manifest,
)
from mlflow_es.tracking import JobRun, is_main_process

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


def _job(status: str = "queued", **extra) -> dict:
    return {"id": "j1", "workspace_id": "w1", "project_id": "p1", "name": "bert", "status": status, **extra}


# ---------------------------------------------------------------- environments


@respx.mock
def test_environments_list_create_get_archive(client):
    lst = respx.get(f"{API}/workspaces/w1/training-environments").mock(
        return_value=httpx.Response(200, json=[{"id": "e2", "name": "torch", "version": 2, "kind": "pip"}])
    )
    create = respx.post(f"{API}/workspaces/w1/training-environments").mock(
        return_value=httpx.Response(201, json={"id": "e3", "name": "torch", "version": 3, "kind": "pip"})
    )
    respx.get(f"{API}/training-environments/e3").mock(
        return_value=httpx.Response(200, json={"id": "e3", "gpu": True, "spec_hash": "ab"})
    )
    delete = respx.delete(f"{API}/training-environments/e3").mock(return_value=httpx.Response(204))

    (env,) = client.training_environments.list("w1")
    assert env.version == 2 and "include_archived" not in lst.calls.last.request.url.params
    client.training_environments.list("w1", include_archived=True)
    assert lst.calls.last.request.url.params["include_archived"] == "true"

    made = client.training_environments.create(
        "w1", "torch", kind="pip", spec="torch==2.5\n", python_version="3.12", gpu=True
    )
    assert made.version == 3
    assert json.loads(create.calls.last.request.content) == {
        "name": "torch",
        "kind": "pip",
        "spec": "torch==2.5\n",
        "gpu": True,
        "python_version": "3.12",
    }
    assert client.training_environments.get("e3").gpu is True
    assert client.training_environments.archive("e3") is None and delete.called
    with pytest.raises(ValueError):
        client.training_environments.create("w1", "x", kind="docker", spec="img")


# ---------------------------------------------------------------- jobs


@respx.mock
def test_upload_code_zips_folder_without_junk(client, tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "train.py").write_text("print('hi')\n")
    (tmp_path / "src" / "model.py").write_text("X = 1\n")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "x.pyc").write_bytes(b"0")
    route = respx.put(f"{API}/workspaces/w1/training-code").mock(
        return_value=httpx.Response(201, json={"id": "b1", "file_count": 2})
    )
    out = client.training_jobs.upload_code("w1", tmp_path)
    assert out["id"] == "b1"
    req = route.calls.last.request
    assert req.url.params["filename"].endswith(".zip")
    assert req.headers["content-length"] == str(len(req.content))
    names = sorted(zipfile.ZipFile(io.BytesIO(req.content)).namelist())
    assert names == ["src/model.py", "train.py"]


@respx.mock
def test_upload_code_sends_an_archive_as_is_and_refuses_other_files(client, tmp_path):
    archive = tmp_path / "code.tar.gz"
    archive.write_bytes(b"\x1f\x8bfake")
    route = respx.put(f"{API}/workspaces/w1/training-code").mock(
        return_value=httpx.Response(201, json={"id": "b2"})
    )
    client.training_jobs.upload_code("w1", archive)
    assert route.calls.last.request.content == b"\x1f\x8bfake"
    assert route.calls.last.request.url.params["filename"] == "code.tar.gz"
    single = tmp_path / "train.py"
    single.write_text("x")
    with pytest.raises(ValueError):
        client.training_jobs.upload_code("w1", single)


@respx.mock
def test_create_job_body_follows_the_contract(client):
    route = respx.post(f"{API}/workspaces/w1/training-jobs").mock(
        return_value=httpx.Response(201, json=_job())
    )
    job = client.training_jobs.create(
        "w1",
        project_id="p1",
        name="bert",
        command="python train.py",
        bundle_id="b1",
        subdir="src",
        environment_id="e3",
        inputs=[{"name": "train", "kind": "dataset", "id": "d1"}],
        hyperparameters={"lr": 0.001},
        resources={"gpu_count": 2},
        distribution={"kind": "torchrun", "nodes": 2, "processes_per_node": 2, "master_port": 29500},
        max_retries=1,
        timeout_minutes=60,
        register="bert-clf",
    )
    assert isinstance(job, TrainingJob) and job.status == "queued"
    body = json.loads(route.calls.last.request.content)
    assert body == {
        "project_id": "p1",
        "name": "bert",
        "source": {"kind": "upload", "bundle_id": "b1", "subdir": "src"},
        "command": "python train.py",
        "environment_id": "e3",
        "inputs": [{"name": "train", "kind": "dataset", "id": "d1"}],
        "hyperparameters": {"lr": 0.001},
        "resources": {"gpu_count": 2},
        "distribution": {"kind": "torchrun", "nodes": 2, "processes_per_node": 2, "master_port": 29500},
        "max_retries": 1,
        "timeout_minutes": 60,
        "register": {"name": "bert-clf"},
    }
    client.training_jobs.create(
        "w1", project_id="p1", name="g", command="make", repository_id="r1", ref="main"
    )
    assert json.loads(route.calls.last.request.content)["source"] == {
        "kind": "git",
        "repository_id": "r1",
        "ref": "main",
    }
    with pytest.raises(ValueError):
        client.training_jobs.create("w1", project_id="p1", name="n", command="c")


@respx.mock
def test_list_get_cancel_retry(client):
    lst = respx.get(f"{API}/workspaces/w1/training-jobs").mock(
        return_value=httpx.Response(200, json=[_job("running")])
    )
    respx.get(f"{API}/training-jobs/j1").mock(
        return_value=httpx.Response(200, json=_job("running", nodes=[{"rank": 0, "status": "running"}]))
    )
    respx.post(f"{API}/training-jobs/j1/cancel").mock(return_value=httpx.Response(200, json=_job("cancelled")))
    respx.post(f"{API}/training-jobs/j1/retry").mock(
        return_value=httpx.Response(201, json={**_job(), "id": "j2", "retry_of": "j1"})
    )
    (j,) = client.training_jobs.list("w1", project_id="p1", status="running", limit=10)
    params = lst.calls.last.request.url.params
    assert j.status == "running" and params["project_id"] == "p1" and params["limit"] == "10"
    assert client.training_jobs.get("j1").nodes[0]["rank"] == 0
    assert client.training_jobs.cancel("j1").is_terminal
    assert client.training_jobs.retry("j1").retry_of == "j1"


@respx.mock
def test_logs_and_follow_logs_until_done(client):
    route = respx.get(f"{API}/training-jobs/j1/logs").mock(
        side_effect=[
            httpx.Response(200, json={"lines": [{"seq": 1, "text": "a"}], "next": 1, "done": False}),
            httpx.Response(200, json={"lines": [], "next": 1, "done": False}),
            httpx.Response(200, json={"lines": [{"seq": 2, "text": "b"}], "next": 2, "done": True}),
            httpx.Response(200, json={"lines": [], "next": 2, "done": True}),
        ]
    )
    texts = [line["text"] for line in client.training_jobs.follow_logs("j1")]
    assert texts == ["a", "b"]
    afters = [c.request.url.params["after"] for c in route.calls]
    assert afters == ["0", "1", "1", "2"]


@respx.mock
def test_wait_raises_with_the_error_code(client):
    respx.get(f"{API}/training-jobs/j1").mock(
        side_effect=[
            httpx.Response(200, json=_job("running")),
            httpx.Response(200, json=_job("failed", error_code="exit_code", error="exit 1")),
        ]
    )
    with pytest.raises(TrainingJobFailedError) as info:
        client.training_jobs.wait("j1", poll_interval=0)
    assert info.value.job.error_code == "exit_code" and "exit_code" in str(info.value)

    respx.get(f"{API}/training-jobs/j2").mock(return_value=httpx.Response(200, json=_job("running")))
    with pytest.raises(WaitTimeoutError):
        client.training_jobs.wait("j2", timeout=0)


# ---------------------------------------------------------------- packages (REST)


@respx.mock
def test_import_package_folder_takes_flavor_from_manifest(client, tmp_path):
    pkg = save_package(
        tmp_path / "pkg", flavor="onnx", model=b"\x08\x07onnx-bytes", signature={"inputs": [], "outputs": []}
    )
    route = respx.post(f"{API}/workspaces/w1/model-packages/import").mock(
        return_value=httpx.Response(201, json={"id": "m1", "flavor": "onnx", "serving": {"status": "off"}})
    )
    out = client.model_packages.import_file(
        "w1", pkg, name="churn", signature={"inputs": [{"name": "x", "type": "double"}]}, gpu=True
    )
    assert out.flavor == "onnx" and out.serving_status == "off"
    req = route.calls.last.request
    params = req.url.params
    assert params["flavor"] == "onnx" and params["name"] == "churn" and params["filename"] == "pkg.zip"
    assert params["register"] == "true" and params["gpu"] == "true"
    assert json.loads(params["signature"]) == {"inputs": [{"name": "x", "type": "double"}]}
    names = set(zipfile.ZipFile(io.BytesIO(req.content)).namelist())
    assert names == {MANIFEST_NAME, "model.onnx"}


@respx.mock
def test_import_single_file_needs_a_flavor(client, tmp_path):
    f = tmp_path / "model.joblib"
    f.write_bytes(b"joblib")
    route = respx.post(f"{API}/workspaces/w1/model-packages/import").mock(
        return_value=httpx.Response(201, json={"id": "m2", "flavor": "sklearn"})
    )
    with pytest.raises(ValueError):
        client.model_packages.import_file("w1", f, name="x")
    client.model_packages.import_file("w1", f, name="x", flavor="sklearn", register=False)
    req = route.calls.last.request
    assert req.content == b"joblib" and req.url.params["register"] == "false"
    assert "signature" not in req.url.params


@respx.mock
def test_environment_id_on_import_and_serve(client, tmp_path):
    f = tmp_path / "model.joblib"
    f.write_bytes(b"joblib")
    imp = respx.post(f"{API}/workspaces/w1/model-packages/import").mock(
        return_value=httpx.Response(201, json={"id": "m3", "flavor": "sklearn"})
    )
    serve = respx.post(f"{API}/model-packages/m3/serve").mock(
        return_value=httpx.Response(200, json={"id": "m3", "serving": {"status": "starting"}})
    )
    client.model_packages.import_file("w1", f, name="x", flavor="sklearn", environment_id="e7")
    assert imp.calls.last.request.url.params["environment_id"] == "e7"
    client.model_packages.import_file("w1", f, name="x", flavor="sklearn")
    assert "environment_id" not in imp.calls.last.request.url.params

    client.model_packages.serve("m3", environment_id="e7", agent_id="a1")
    assert json.loads(serve.calls.last.request.content) == {"environment_id": "e7", "agent_id": "a1"}
    client.model_packages.serve("m3")
    assert json.loads(serve.calls.last.request.content) == {}


@respx.mock
def test_package_delete_and_in_use_refusal(client):
    route = respx.delete(f"{API}/model-packages/m1").mock(return_value=httpx.Response(204))
    assert client.model_packages.delete("m1") is None and route.called
    respx.delete(f"{API}/model-packages/m2").mock(
        return_value=httpx.Response(
            409, json={"detail": {"code": "model_package_in_use", "message": "in use", "reason": "serving"}}
        )
    )
    with pytest.raises(Exception) as exc:
        client.model_packages.delete("m2")
    assert "409" in repr(exc.value) or "in use" in str(exc.value) or "model_package_in_use" in str(exc.value)


@respx.mock
def test_package_serving_predict_batch_and_server_model(client, tmp_path):
    respx.get(f"{API}/workspaces/w1/model-packages").mock(
        return_value=httpx.Response(200, json=[{"id": "m1", "flavor": "pytorch"}])
    )
    serve = respx.post(f"{API}/model-packages/m1/serve").mock(
        return_value=httpx.Response(200, json={"id": "m1", "serving": {"status": "starting"}})
    )
    respx.post(f"{API}/model-packages/m1/stop").mock(
        return_value=httpx.Response(200, json={"id": "m1", "serving": {"status": "off"}})
    )
    predict = respx.post(f"{API}/model-packages/m1/predict").mock(
        return_value=httpx.Response(200, json={"predictions": [1], "agent_id": "a1", "latency_ms": 3})
    )
    batch = respx.post(f"{API}/model-packages/m1/batch").mock(
        return_value=httpx.Response(202, json={"job_id": "bj1", "status": "queued"})
    )
    respx.get(f"{API}/model-packages/m1/batches").mock(
        return_value=httpx.Response(200, json=[{"job_id": "bj1", "status": "succeeded", "rows": 3}])
    )
    respx.get(f"{API}/package-batches/bj1/download").mock(return_value=httpx.Response(200, content=b"p\n1\n"))
    server = respx.post(f"{API}/model-packages/m1/server-model").mock(
        return_value=httpx.Response(201, json={"id": "pl1", "name": "churn"})
    )

    assert client.model_packages.list("w1")[0].flavor == "pytorch"
    assert client.model_packages.serve("m1", gpu=True).serving_status == "starting"
    assert json.loads(serve.calls.last.request.content) == {"gpu": True}
    assert client.model_packages.stop("m1").serving_status == "off"
    pred = client.model_packages.predict("m1", {"x": 1})
    assert pred.values == [1] and pred.raw["agent_id"] == "a1"
    assert json.loads(predict.calls.last.request.content) == {"rows": [{"x": 1}]}
    with pytest.raises(ValueError):
        client.model_packages.predict("m1", [{"x": i} for i in range(1001)])
    assert client.model_packages.batch("m1", "d1")["job_id"] == "bj1"
    assert json.loads(batch.calls.last.request.content) == {"input": {"kind": "dataset", "id": "d1"}}
    assert client.model_packages.batches("m1")[0]["rows"] == 3
    assert client.model_packages.download_batch("bj1") == b"p\n1\n"
    assert client.model_packages.download_batch("bj1", tmp_path / "o.csv").read_bytes() == b"p\n1\n"
    assert client.model_packages.server_model("m1", input_columns=["a"]).pipeline_id == "pl1"
    assert json.loads(server.calls.last.request.content) == {"input_columns": ["a"]}


# ---------------------------------------------------------------- package writer


def test_python_function_package_round_trip(tmp_path):
    code = tmp_path / "my_model.py"
    code.write_text("class Model:\n    pass\n")
    weights = tmp_path / "weights"
    weights.mkdir()
    (weights / "w.bin").write_bytes(b"1")
    pkg = save_package(
        tmp_path / "out",
        flavor="python_function",
        python_function="my_model:Model",
        files=[code, weights],
        input_example=[{"a": 1.5}],
        requirements="numpy>=2\n# comment\n\npandas\n",
        gpu=True,
    )
    manifest = read_manifest(pkg)
    assert manifest["format"] == FORMAT and manifest["python_function"] == "my_model:Model"
    assert manifest["files"] == ["my_model.py", "weights"]
    assert manifest["requirements"] == ["numpy>=2", "pandas"]
    assert manifest["gpu"] is True and manifest["input_example"] == [{"a": 1.5}]
    assert (pkg / "weights" / "w.bin").is_file()
    with pytest.raises(PackageError):  # already a package there
        save_package(pkg, flavor="python_function", python_function="m:C", files=[code])
    save_package(pkg, flavor="python_function", python_function="m:C", files=[code], overwrite=True)


def test_writer_refuses_bad_input(tmp_path):
    with pytest.raises(PackageError):
        save_package(tmp_path / "a", flavor="keras", model=object())
    with pytest.raises(PackageError):
        save_package(tmp_path / "b", flavor="python_function", python_function="no-colon", files=[])
    with pytest.raises(PackageError):
        save_package(tmp_path / "c", flavor="onnx")
    with pytest.raises(PackageError):
        save_package(tmp_path / "d", flavor="onnx", model=b"x", unknown_option=1)
    with pytest.raises(PackageError):
        save_package(tmp_path / "e", flavor="onnx", model=b"x", files={"../escape.txt": tmp_path})
    with pytest.raises(PackageError):
        save_package(
            tmp_path / "f", flavor="onnx", model=b"x", signature={"inputs": [{"name": "a", "type": "int8"}]}
        )


def test_onnx_from_path_and_bytes(tmp_path):
    src = tmp_path / "m.onnx"
    src.write_bytes(b"\x08\x07graph")
    pkg = save_package(tmp_path / "p", flavor="onnx", model=src)
    assert (pkg / "model.onnx").read_bytes() == b"\x08\x07graph"
    manifest = read_manifest(pkg)
    assert manifest["options"] == {"model_file": "model.onnx"}
    assert manifest["framework"] == "onnxruntime"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"format": "other/1"}, "format"),
        ({"flavor": "keras"}, "flavor"),
        ({"files": []}, "files"),
        ({"files": ["../x"]}, "relative"),
        ({"files": ["/etc/passwd"]}, "relative"),
        ({"files": ["C:/x"]}, "relative"),
        ({"signature": {"inputs": [{"name": "a", "type": "int"}]}}, "signature type"),
        ({"signature": {"inputs": [{"name": "a", "type": "tensor", "shape": [-2]}]}}, "shape"),
        ({"flavor": "python_function"}, "module:Class"),
        ({"flavor": "pytorch", "options": {"mode": "state_dict"}}, "module"),
        ({"flavor": "pytorch", "options": {"mode": "eager"}}, "mode"),
        ({"requirements": "numpy"}, "requirements"),
    ],
)
def test_manifest_rules_match_the_server(change, message):
    good = {"format": FORMAT, "flavor": "onnx", "files": ["model.onnx"]}
    validate_manifest(good)
    with pytest.raises(PackageError, match=message):
        validate_manifest({**good, **change})


def test_read_manifest_checks_listed_files(tmp_path):
    (tmp_path / MANIFEST_NAME).write_text(
        json.dumps({"format": FORMAT, "flavor": "onnx", "files": ["model.onnx"]})
    )
    with pytest.raises(PackageError, match="missing"):
        read_manifest(tmp_path)
    assert read_manifest(tmp_path, check_files=False)["flavor"] == "onnx"
    (tmp_path / MANIFEST_NAME).write_text("{not json")
    with pytest.raises(PackageError, match="JSON"):
        read_manifest(tmp_path)


def test_infer_signature_from_records_and_lists():
    sig = infer_signature(
        [{"age": 3, "income": 1.5, "member": True, "city": "x", "blob": b"\x00"}], [0.2, 0.8]
    )
    assert sig["inputs"] == [
        {"name": "age", "type": "long"},
        {"name": "income", "type": "double"},
        {"name": "member", "type": "boolean"},
        {"name": "city", "type": "string"},
        {"name": "blob", "type": "binary"},
    ]
    assert sig["outputs"] == [{"name": "prediction", "type": "double"}]
    assert infer_signature([[1, 2, 3]])["inputs"] == [{"name": "input", "type": "tensor", "shape": [-1, 3]}]


def test_infer_signature_from_pandas_and_numpy():
    pd = pytest.importorskip("pandas")
    np = pytest.importorskip("numpy")
    frame = pd.DataFrame(
        {
            "a": np.array([1, 2], dtype="int64"),
            "b": np.array([1, 2], dtype="int32"),
            "c": np.array([0.5, 1.0], dtype="float32"),
            "d": [True, False],
            "e": ["x", None],
            "f": pd.to_datetime(["2026-01-01", "2026-01-02"]),
        }
    )
    sig = infer_signature(frame, np.zeros((2, 3), dtype="float32"))
    assert [i["type"] for i in sig["inputs"]] == ["long", "integer", "float", "boolean", "string", "datetime"]
    assert sig["outputs"] == [{"name": "prediction", "type": "tensor", "shape": [-1, 3]}]
    series = infer_signature(frame, pd.Series([1, 0], name="churn"))
    assert series["outputs"] == [{"name": "churn", "type": "long"}]


def test_sklearn_package_when_available(tmp_path):
    linear = pytest.importorskip("sklearn.linear_model")
    np = pytest.importorskip("numpy")
    x = np.array([[0.0], [1.0], [2.0], [3.0]])
    model = linear.LogisticRegression().fit(x, [0, 0, 1, 1])
    pkg = save_package(tmp_path / "sk", flavor="sklearn", model=model, input_example=x[:2])
    manifest = read_manifest(pkg)
    assert manifest["flavor"] == "sklearn" and manifest["options"]["model_file"] in ("model.joblib", "model.pkl")
    assert manifest["requirements"][0].startswith("scikit-learn==")


def test_pytorch_state_dict_needs_an_importable_class(tmp_path):
    torch = pytest.importorskip("torch")
    net = torch.nn.Linear(2, 1)
    pkg = save_package(tmp_path / "pt", flavor="pytorch", model=net, init_kwargs={"in_features": 2, "out_features": 1})
    options = read_manifest(pkg)["options"]
    assert options["mode"] == "state_dict" and options["module"] == "torch.nn.modules.linear:Linear"
    scripted = save_package(tmp_path / "ts", flavor="pytorch", model=net, torchscript=True)
    assert read_manifest(scripted)["options"]["mode"] == "torchscript"


# ---------------------------------------------------------------- job tracking

ENV = {
    "MLFLOW_TRACKING_URL": BASE,
    "MLFLOW_RUN_ID": "r1",
    "MLFLOW_TRACKING_TOKEN": "pck_job",
}


def test_rank_gating():
    assert is_main_process({}) and is_main_process({"RANK": "0", "NODE_RANK": "0"})
    assert not is_main_process({"RANK": "3"}) and not is_main_process({"NODE_RANK": "1"})
    other = JobRun.from_env({**ENV, "RANK": "1"})
    assert not other.enabled
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(f"{API}/tracking/runs/r1/log-batch")
        other.log_metric("loss", 1.0, step=1)
        other.log_params({"a": 1})
        other.close()
        assert not route.called
    assert JobRun.from_env({**ENV, "RANK": "1"}, all_ranks=True).enabled


def test_from_env_outside_a_job_is_a_clear_error():
    from mlflow_es import ConfigurationError

    with pytest.raises(ConfigurationError):
        JobRun.from_env({})
    assert not JobRun.from_env({"RANK": "2"}).enabled  # other ranks never need the variables


@respx.mock
def test_metrics_are_batched_with_params_and_tags():
    route = respx.post(f"{API}/tracking/runs/r1/log-batch").mock(
        return_value=httpx.Response(200, json={"metrics": 0})
    )
    run = JobRun.from_env(ENV, flush_every=3, flush_interval=3600)
    run.log_params({"lr": 0.1})
    run.set_tag("stage", "fit")
    run.log_metric("loss", 1.0, step=0)
    run.log_metric("loss", float("nan"), step=1)  # skipped, never sent
    run.log_metric("loss", 0.5, step=2)
    assert not route.called
    run.log_metrics({"acc": 0.7, "f1": 0.6}, step=2)
    assert route.call_count == 1
    first = json.loads(route.calls.last.request.content)
    assert first["params"] == {"lr": 0.1} and first["tags"] == {"stage": "fit"}
    assert [(m["key"], m["value"], m["step"]) for m in first["metrics"]] == [
        ("loss", 1.0, 0),
        ("loss", 0.5, 2),
        ("acc", 0.7, 2),
    ]
    assert all(isinstance(m["timestamp"], int) for m in first["metrics"])
    assert route.calls.last.request.headers["x-api-key"] == "pck_job"
    run.close()
    second = json.loads(route.calls.last.request.content)
    assert second == {"params": {}, "tags": {}, "metrics": [second["metrics"][0]]}
    assert second["metrics"][0]["key"] == "f1"
    run.close()
    assert route.call_count == 2


@respx.mock
def test_flush_splits_at_the_server_cap_and_survives_refusals():
    route = respx.post(f"{BASE}/custom/api/v1/tracking/runs/r1/log-batch").mock(
        side_effect=[httpx.Response(200, json={}), httpx.Response(422, json={"detail": "no"})]
    )
    run = JobRun(f"{BASE}/custom/api/v1", "r1", "pck_job", flush_every=1000, flush_interval=3600)
    for i in range(1500):
        run.log_metric("loss", 1.0 / (i + 1), step=i)
    run.flush()  # 1000 already went when the buffer filled; 500 refused and dropped
    sizes = [len(json.loads(c.request.content)["metrics"]) for c in route.calls]
    assert sizes == [1000, 500]
    strict = JobRun(f"{BASE}/custom/api/v1", "r1", "pck_job", strict=True, flush_interval=3600)
    route.side_effect = [httpx.Response(422, json={"detail": "no"})]
    strict.log_metric("x", 1.0)
    with pytest.raises(Exception, match="422"):
        strict.flush()


@respx.mock
def test_log_file_uploads_raw_body_under_the_folder(tmp_path):
    f = tmp_path / "confusion.png"
    f.write_bytes(b"PNGDATA")
    route = respx.put(f"{API}/tracking/runs/r1/files/plots/confusion.png").mock(
        return_value=httpx.Response(201, json={"name": "plots/confusion.png", "size_bytes": 7})
    )
    run = JobRun.from_env(ENV)
    assert run.log_file(f, "plots")["size_bytes"] == 7
    assert route.calls.last.request.content == b"PNGDATA"
    with pytest.raises(ValueError):
        run.log_file(f, "../up")
    run.close()
