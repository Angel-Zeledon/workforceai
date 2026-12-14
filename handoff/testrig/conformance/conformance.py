"""Black-box protocol conformance check: the official MLflow client (2.x or 3.x) against OUR server.

Written from scratch from the public client documentation; no code of any MLflow package is copied. It runs
in a throwaway Docker image that pip-installs the client at build time (see ../Dockerfile) and is never part
of the product, ``pyproject.toml`` or ``uv.lock``.

  CONF_URL      base URL of our server (default http://server:8020)
  CONF_TARGETS  comma separated check-name prefixes to run (default: all)

Every check is independent; the script prints ``PASS``/``FAIL``/``SKIP`` per check and exits 1 on any FAIL.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path

URL = os.environ.get("CONF_URL", "http://server:8020").rstrip("/")
ONLY = [t for t in os.environ.get("CONF_TARGETS", "").split(",") if t]
RUN = uuid.uuid4().hex[:6]


# ------------------------------------------------------------------ plain HTTP bootstrap (no client involved)
def _http(method: str, path: str, body: dict | None = None, token: str | None = None) -> dict:
    req = urllib.request.Request(
        URL + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})},
    )
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310
        raw = r.read()
    return json.loads(raw) if raw else {}


def bootstrap() -> str:
    boot = _http(
        "POST",
        "/api/v1/setup/bootstrap",
        {"email": "admin@example.com", "password": "supersecret-pass", "workspace_name": "conf"},
    )
    admin = boot["access_token"]
    ws = _http("GET", "/api/v1/workspaces", token=admin)[0]["id"]
    key = _http(
        "POST",
        "/api/v1/auth/api-keys",
        {"name": "conformance", "scopes": ["write"], "workspace_id": ws},
        token=admin,
    )
    return key["token"]


TOKEN = bootstrap()
os.environ["MLFLOW_TRACKING_URI"] = URL
os.environ["MLFLOW_TRACKING_TOKEN"] = TOKEN
os.environ["MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR"] = "false"

import mlflow  # noqa: E402
from mlflow import MlflowClient  # noqa: E402

MAJOR = int(mlflow.__version__.split(".")[0])
client = MlflowClient()
tmp = Path(tempfile.mkdtemp())

results: list[tuple[str, str, str]] = []
CHECKS: list[tuple[str, Callable[[], None]]] = []


class Skip(Exception):
    pass


def check(name: str):
    def deco(fn: Callable[[], None]):
        CHECKS.append((name, fn))
        return fn

    return deco


def must(cond: object, what: str) -> None:
    if not cond:
        raise AssertionError(what)


def name(prefix: str) -> str:
    return f"{prefix}-{RUN}-{uuid.uuid4().hex[:4]}"


# ------------------------------------------------------------------ experiments
@check("experiments.crud")
def _exp_crud() -> None:
    n = name("exp")
    eid = client.create_experiment(n, tags={"team": "ml"})
    e = client.get_experiment(eid)
    must(e.name == n and e.lifecycle_stage == "active", "get_experiment")
    must(client.get_experiment_by_name(n).experiment_id == eid, "get_experiment_by_name")
    must(client.get_experiment_by_name(name("missing")) is None, "missing name is None")
    must(e.tags.get("team") == "ml", "experiment tags")
    client.set_experiment_tag(eid, "owner", "me")
    must(client.get_experiment(eid).tags.get("owner") == "me", "set_experiment_tag")
    client.rename_experiment(eid, n + "-renamed")
    must(client.get_experiment(eid).name == n + "-renamed", "rename")
    client.delete_experiment(eid)
    must(client.get_experiment(eid).lifecycle_stage == "deleted", "delete")
    client.restore_experiment(eid)
    must(client.get_experiment(eid).lifecycle_stage == "active", "restore")
    try:
        client.create_experiment(n + "-renamed")
        raise AssertionError("duplicate name accepted")
    except mlflow.exceptions.MlflowException as exc:
        must(exc.error_code == "RESOURCE_ALREADY_EXISTS", f"duplicate error code {exc.error_code}")


@check("experiments.search")
def _exp_search() -> None:
    base = name("srch")
    ids = [client.create_experiment(f"{base}-{i}") for i in range(3)]
    got = client.search_experiments(filter_string=f"name LIKE '{base}%'", max_results=10)
    must({e.experiment_id for e in got} == set(ids), "search by name LIKE")
    page = client.search_experiments(filter_string=f"name LIKE '{base}%'", max_results=2)
    must(len(page) == 2 and page.token, "pagination token")
    rest = client.search_experiments(
        filter_string=f"name LIKE '{base}%'", max_results=2, page_token=page.token
    )
    must(len(rest) == 1, "second page")
    must(
        [e.name for e in client.search_experiments(filter_string=f"name LIKE '{base}%'", order_by=["name DESC"])]
        == sorted([f"{base}-{i}" for i in range(3)], reverse=True),
        "order by name desc",
    )


@check("experiments.fluent")
def _exp_fluent() -> None:
    n = name("fluent")
    exp = mlflow.set_experiment(n)
    must(exp.name == n, "set_experiment creates")
    must(mlflow.set_experiment(n).experiment_id == exp.experiment_id, "set_experiment reuses")


# ------------------------------------------------------------------ runs, params, metrics, tags
@check("runs.log_and_get")
def _runs_log() -> None:
    mlflow.set_experiment(name("runs"))
    with mlflow.start_run(run_name="first") as run:
        mlflow.log_param("lr", 0.1)
        mlflow.log_params({"epochs": 5, "opt": "adam"})
        mlflow.log_metric("loss", 0.9, step=0)
        mlflow.log_metric("loss", 0.5, step=1)
        mlflow.log_metrics({"acc": 0.8, "f1": 0.7}, step=1)
        mlflow.set_tag("stage", "dev")
        mlflow.set_tags({"a": "1", "b": "2"})
        rid = run.info.run_id
    got = client.get_run(rid)
    must(got.info.status == "FINISHED", f"status {got.info.status}")
    must(got.info.run_name == "first", "run name")
    must(got.data.params == {"lr": "0.1", "epochs": "5", "opt": "adam"}, f"params {got.data.params}")
    must(got.data.metrics["loss"] == 0.5 and got.data.metrics["acc"] == 0.8, f"metrics {got.data.metrics}")
    must(got.data.tags.get("stage") == "dev" and got.data.tags.get("b") == "2", "tags")
    hist = client.get_metric_history(rid, "loss")
    must([(m.step, m.value) for m in hist] == [(0, 0.9), (1, 0.5)], f"history {[(m.step, m.value) for m in hist]}")
    try:
        client.log_param(rid, "lr", "0.2")
        raise AssertionError("param overwrite accepted")
    except mlflow.exceptions.MlflowException:
        pass


@check("runs.status_and_delete")
def _runs_status() -> None:
    eid = mlflow.set_experiment(name("status")).experiment_id
    for terminal, expect in (("FINISHED", "FINISHED"), ("FAILED", "FAILED"), ("KILLED", "KILLED")):
        r = client.create_run(eid)
        must(r.info.status == "RUNNING", "new run is RUNNING")
        client.set_terminated(r.info.run_id, terminal)
        must(client.get_run(r.info.run_id).info.status == expect, f"terminate {terminal}")
    try:
        with mlflow.start_run():
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    r = client.create_run(eid)
    client.delete_run(r.info.run_id)
    must(client.get_run(r.info.run_id).info.lifecycle_stage == "deleted", "delete_run")
    client.restore_run(r.info.run_id)
    must(client.get_run(r.info.run_id).info.lifecycle_stage == "active", "restore_run")
    client.delete_tag(r.info.run_id, "nope") if False else None


@check("runs.nested")
def _runs_nested() -> None:
    mlflow.set_experiment(name("nested"))
    with mlflow.start_run(run_name="parent") as p:
        with mlflow.start_run(run_name="child", nested=True) as c:
            mlflow.log_metric("x", 1)
    child = client.get_run(c.info.run_id)
    must(child.data.tags.get("mlflow.parentRunId") == p.info.run_id, "parentRunId tag")


@check("runs.search")
def _runs_search() -> None:
    eid = mlflow.set_experiment(name("rsearch")).experiment_id
    for i in range(5):
        with mlflow.start_run(run_name=f"r{i}"):
            mlflow.log_param("depth", i)
            mlflow.log_metric("score", i / 10)
            mlflow.set_tag("grp", "even" if i % 2 == 0 else "odd")
    runs = mlflow.search_runs([eid], filter_string="metrics.score >= 0.2 and tags.grp = 'even'", output_format="list")
    must(sorted(r.data.params["depth"] for r in runs) == ["2", "4"], f"filter: {[r.data.params for r in runs]}")
    top = client.search_runs([eid], order_by=["metrics.score DESC"], max_results=2)
    must([r.info.run_name for r in top] == ["r4", "r3"], f"order {[r.info.run_name for r in top]}")
    pg = client.search_runs([eid], max_results=2, order_by=["attributes.start_time ASC"])
    must(len(pg) == 2 and pg.token, "run page token")
    rest = client.search_runs([eid], max_results=10, page_token=pg.token, order_by=["attributes.start_time ASC"])
    must(len(rest) == 3, f"rest {len(rest)}")
    df = mlflow.search_runs([eid])
    must(len(df) == 5 and "metrics.score" in df.columns and "params.depth" in df.columns, "dataframe columns")
    named = client.search_runs([eid], filter_string="attributes.run_name = 'r3'")
    must(len(named) == 1, "attribute filter")
    must(len(client.search_runs([eid], filter_string="params.depth = '3'")) == 1, "param filter")


@check("runs.batch_and_bulk")
def _runs_batch() -> None:
    eid = mlflow.set_experiment(name("batch")).experiment_id
    r = client.create_run(eid)
    from mlflow.entities import Metric, Param, RunTag

    now = int(time.time() * 1000)
    client.log_batch(
        r.info.run_id,
        metrics=[Metric("m", float(i), now + i, i) for i in range(200)],
        params=[Param("p1", "v")],
        tags=[RunTag("t1", "v")],
    )
    must(len(client.get_metric_history(r.info.run_id, "m")) == 200, "200 points")
    try:
        from mlflow.tracking._tracking_service.utils import _get_store  # noqa: F401

        bulk = client._tracking_client.store.get_metric_history_bulk_interval  # 3.x only; optional
        must(bulk is not None, "bulk")
    except AttributeError:
        pass
    client.set_terminated(r.info.run_id)


@check("runs.inputs_datasets")
def _runs_inputs() -> None:
    import pandas as pd

    mlflow.set_experiment(name("datasets"))
    ds = mlflow.data.from_pandas(pd.DataFrame({"a": [1, 2], "b": [3, 4]}), name="tiny")
    with mlflow.start_run() as run:
        mlflow.log_input(ds, context="training")
    got = client.get_run(run.info.run_id)
    must(any(i.dataset.name == "tiny" for i in got.inputs.dataset_inputs), "dataset input recorded")


# ------------------------------------------------------------------ artifacts
@check("artifacts.log_list_download")
def _artifacts() -> None:
    mlflow.set_experiment(name("art"))
    f = tmp / "hello.txt"
    f.write_text("hello")
    with mlflow.start_run() as run:
        mlflow.log_artifact(str(f))
        mlflow.log_artifact(str(f), "sub/dir")
        mlflow.log_text("plain text", "notes/a.txt")
        mlflow.log_dict({"k": [1, 2]}, "cfg/c.json")
        d = tmp / "tree"
        (d / "x").mkdir(parents=True, exist_ok=True)
        (d / "x" / "one.bin").write_bytes(b"\x00\x01\x02")
        (d / "two.txt").write_text("2")
        mlflow.log_artifacts(str(d), "tree")
        rid = run.info.run_id
    top = {a.path: a.is_dir for a in client.list_artifacts(rid)}
    must(top.get("hello.txt") is False and top.get("sub") is True and top.get("tree") is True, f"top level {top}")
    sub = [a.path for a in client.list_artifacts(rid, "sub/dir")]
    must(sub == ["sub/dir/hello.txt"], f"sub listing {sub}")
    sizes = {a.path: a.file_size for a in client.list_artifacts(rid, "tree/x")}
    must(sizes == {"tree/x/one.bin": 3}, f"sizes {sizes}")
    out = Path(mlflow.artifacts.download_artifacts(run_id=rid, artifact_path="hello.txt", dst_path=str(tmp / "dl")))
    must(out.read_text() == "hello", "download file")
    folder = Path(mlflow.artifacts.download_artifacts(run_id=rid, artifact_path="tree", dst_path=str(tmp / "dl2")))
    must((folder / "x" / "one.bin").read_bytes() == b"\x00\x01\x02", "download folder")
    must(mlflow.artifacts.load_text(f"runs:/{rid}/notes/a.txt") == "plain text", "load_text")
    must(mlflow.artifacts.load_dict(f"runs:/{rid}/cfg/c.json") == {"k": [1, 2]}, "load_dict")


@check("artifacts.image_table_html")
def _artifacts_media() -> None:
    import pandas as pd
    from PIL import Image

    mlflow.set_experiment(name("media"))
    with mlflow.start_run() as run:
        mlflow.log_image(Image.new("RGB", (8, 8), "red"), "img/red.png")
        mlflow.log_table(pd.DataFrame({"q": ["a", "b"], "n": [1, 2]}), "tables/t.json")
        mlflow.log_text("<h1>hi</h1>", "report.html")
        rid = run.info.run_id
    names = {a.path for a in client.list_artifacts(rid)}
    must({"img", "tables", "report.html"} <= names, f"names {names}")
    tbl = mlflow.load_table("tables/t.json", run_ids=[rid])
    must(len(tbl) == 2, "load_table")


@check("artifacts.large_file")
def _artifacts_large() -> None:
    mlflow.set_experiment(name("large"))
    big = tmp / "big.bin"
    big.write_bytes(os.urandom(6 * 1024 * 1024))
    with mlflow.start_run() as run:
        mlflow.log_artifact(str(big))
    out = Path(mlflow.artifacts.download_artifacts(run_id=run.info.run_id, artifact_path="big.bin", dst_path=str(tmp / "dlbig")))
    must(out.read_bytes() == big.read_bytes(), "6 MB round trip")


MPU_SCRIPT = """
import os, sys, mlflow
mlflow.set_experiment(sys.argv[1])
with mlflow.start_run() as run:
    mlflow.log_artifact(sys.argv[2], "mp")
print(run.info.run_id)
"""


@check("artifacts.multipart_upload")
def _artifacts_mpu() -> None:
    big = tmp / "mpu.bin"
    big.write_bytes(os.urandom(9 * 1024 * 1024))
    env = {
        **os.environ,
        "MLFLOW_ENABLE_MULTIPART_UPLOAD": "true",
        "MLFLOW_MULTIPART_UPLOAD_MINIMUM_FILE_SIZE": str(1024 * 1024),
        "MLFLOW_MULTIPART_UPLOAD_CHUNK_SIZE": str(5 * 1024 * 1024),
    }
    p = subprocess.run(
        [sys.executable, "-c", MPU_SCRIPT, name("mpu"), str(big)], env=env, capture_output=True, text=True, timeout=300
    )
    must(p.returncode == 0, f"multipart upload failed: {p.stderr[-600:]}")
    rid = p.stdout.strip().splitlines()[-1]
    out = Path(mlflow.artifacts.download_artifacts(run_id=rid, artifact_path="mp/mpu.bin", dst_path=str(tmp / "dlmpu")))
    must(out.read_bytes() == big.read_bytes(), "multipart round trip")


# ------------------------------------------------------------------ models and registry
def _fit_and_log(extra: dict | None = None) -> str:
    from sklearn.linear_model import LogisticRegression

    X = [[0.0], [1.0], [2.0], [3.0]]
    y = [0, 0, 1, 1]
    model = LogisticRegression().fit(X, y)
    mlflow.set_experiment(name("model"))
    with mlflow.start_run() as run:
        importlib.import_module("mlflow.sklearn")
        mlflow.sklearn.log_model(model, "model", **(extra or {}))
        return run.info.run_id


@check("models.log_and_load")
def _models() -> None:
    rid = _fit_and_log()
    loaded = mlflow.pyfunc.load_model(f"runs:/{rid}/model")
    preds = loaded.predict([[0.0], [3.0]])
    must(list(preds) == [0, 1], f"predict {list(preds)}")
    names = {a.path for a in client.list_artifacts(rid, "model")} if MAJOR < 3 else None
    if names is not None:
        must("model/MLmodel" in names, f"MLmodel file in {names}")


@check("registry.models_and_versions")
def _registry() -> None:
    n = name("regmodel")
    rm = client.create_registered_model(n, tags={"owner": "ml"}, description="d1")
    must(rm.name == n, "create_registered_model")
    must(client.get_registered_model(n).description == "d1", "get_registered_model")
    client.update_registered_model(n, description="d2")
    must(client.get_registered_model(n).description == "d2", "update_registered_model")
    client.set_registered_model_tag(n, "k", "v")
    must(client.get_registered_model(n).tags.get("k") == "v", "registered model tag")
    rid = _fit_and_log()
    mv = client.create_model_version(n, f"runs:/{rid}/model", run_id=rid)
    must(mv.version == "1", f"version {mv.version}")
    for _ in range(30):
        if client.get_model_version(n, "1").status == "READY":
            break
        time.sleep(0.5)
    must(client.get_model_version(n, "1").status == "READY", "version READY")
    client.update_model_version(n, "1", description="first")
    client.set_model_version_tag(n, "1", "qa", "ok")
    got = client.get_model_version(n, "1")
    must(got.description == "first" and got.tags.get("qa") == "ok", "model version fields")
    client.set_registered_model_alias(n, "champion", "1")
    must(client.get_model_version_by_alias(n, "champion").version == "1", "alias lookup")
    must(client.get_registered_model(n).aliases.get("champion") == "1", "aliases on model")
    loaded = mlflow.pyfunc.load_model(f"models:/{n}@champion")
    must(list(loaded.predict([[3.0]])) == [1], "load by alias")
    loaded = mlflow.pyfunc.load_model(f"models:/{n}/1")
    must(list(loaded.predict([[0.0]])) == [0], "load by version")
    found = client.search_registered_models(filter_string=f"name = '{n}'")
    must(len(found) == 1, "search_registered_models")
    must(len(client.search_model_versions(f"name = '{n}'")) == 1, "search_model_versions")
    must(
        client.get_model_version_download_uri(n, "1").startswith(("mlflow-artifacts:", "runs:", "http")),
        "download uri",
    )
    client.delete_registered_model_alias(n, "champion")
    client.delete_model_version_tag(n, "1", "qa")
    client.rename_registered_model(n, n + "-b")
    must(client.get_registered_model(n + "-b").name == n + "-b", "rename")
    client.delete_model_version(n + "-b", "1")
    client.delete_registered_model(n + "-b")
    must(len(client.search_registered_models(filter_string=f"name = '{n}-b'")) == 0, "deleted")


@check("registry.stages")
def _registry_stages() -> None:
    if MAJOR >= 3:
        raise Skip("stages are deprecated in 3.x clients")
    n = name("stagemodel")
    rid = _fit_and_log()
    client.create_registered_model(n)
    client.create_model_version(n, f"runs:/{rid}/model", run_id=rid)
    mv = client.transition_model_version_stage(n, "1", "Staging")
    must(mv.current_stage == "Staging", "transition")
    latest = client.get_latest_versions(n, stages=["Staging"])
    must(len(latest) == 1 and latest[0].version == "1", "get_latest_versions")


@check("registry.register_model_fluent")
def _registry_fluent() -> None:
    rid = _fit_and_log()
    n = name("fluentreg")
    mv = mlflow.register_model(f"runs:/{rid}/model", n)
    must(mv.version == "1" and mv.name == n, "register_model")
    mv2 = mlflow.register_model(f"runs:/{rid}/model", n)
    must(mv2.version == "2", "second version")


# ------------------------------------------------------------------ autolog
@check("autolog.sklearn")
def _autolog() -> None:
    from sklearn.ensemble import RandomForestClassifier

    mlflow.set_experiment(name("autolog"))
    mlflow.sklearn.autolog(log_models=True, silent=True)
    try:
        with mlflow.start_run() as run:
            RandomForestClassifier(n_estimators=5, random_state=0).fit([[0], [1], [2], [3]], [0, 0, 1, 1])
        got = client.get_run(run.info.run_id)
        must(got.data.params.get("n_estimators") == "5", f"autolog params {got.data.params}")
        must("training_score" in str(got.data.metrics) or "training_accuracy_score" in got.data.metrics, f"metrics {got.data.metrics}")
    finally:
        mlflow.sklearn.autolog(disable=True)


# ------------------------------------------------------------------ GenAI (3.x)
@check("genai.traces")
def _traces() -> None:
    if MAJOR < 3:
        raise Skip("traces over the tracking server need a 3.x client")
    eid = mlflow.set_experiment(name("traces")).experiment_id

    @mlflow.trace
    def work(x: int) -> int:
        return helper(x) + 1

    @mlflow.trace(name="helper_span")
    def helper(x: int) -> int:
        return x * 2

    must(work(2) == 5, "traced function runs")
    try:
        mlflow.flush_trace_async_logging()
    except Exception:  # noqa: BLE001
        pass
    traces = mlflow.search_traces(experiment_ids=[eid], return_type="list")
    must(len(traces) == 1, f"search_traces found {len(traces)}")
    t = mlflow.get_trace(traces[0].info.trace_id)
    must(t is not None and len(t.data.spans) == 2, "trace has both spans")
    names = sorted(s.name for s in t.data.spans)
    must(names == ["helper_span", "work"], f"span names {names}")


@check("genai.prompts")
def _prompts() -> None:
    if MAJOR < 3:
        raise Skip("prompt registry needs a 3.x client")
    n = name("prompt")
    p = mlflow.genai.register_prompt(name=n, template="Hello {{name}}, welcome to {{place}}", commit_message="v1")
    must(p.version == 1, f"version {p.version}")
    p2 = mlflow.genai.register_prompt(name=n, template="Hi {{name}}!", commit_message="v2")
    must(p2.version == 2, "second version")
    loaded = mlflow.genai.load_prompt(f"prompts:/{n}/1")
    must(loaded.format(name="Ana", place="Madrid") == "Hello Ana, welcome to Madrid", "format")
    mlflow.genai.set_prompt_alias(n, alias="production", version=1)
    must(mlflow.genai.load_prompt(f"prompts:/{n}@production").version == 1, "alias load")
    must(mlflow.genai.load_prompt(f"prompts:/{n}/2").template == "Hi {{name}}!", "latest template")
    found = mlflow.genai.search_prompts(filter_string=f"name = '{n}'")
    must(len(found) == 1, "search_prompts")


@check("genai.traces_manage")
def _traces_manage() -> None:
    if MAJOR < 3:
        raise Skip("needs a 3.x client")
    eid = mlflow.set_experiment(name("tracemanage")).experiment_id

    @mlflow.trace
    def work(x: int) -> int:
        return x + 1

    for i in range(3):
        work(i)
    try:
        mlflow.flush_trace_async_logging()
    except Exception:  # noqa: BLE001
        pass
    found = client.search_traces(experiment_ids=[eid], max_results=10)
    must(len(found) == 3, f"found {len(found)}")
    tid = found[0].info.trace_id
    client.set_trace_tag(tid, "team", "alpha")
    got = client.get_trace(tid)
    must(got.info.tags.get("team") == "alpha", f"tags {got.info.tags}")
    must(len(client.search_traces(experiment_ids=[eid], filter_string="tags.team = 'alpha'")) == 1, "filter by tag")
    must(len(client.search_traces(experiment_ids=[eid], filter_string="trace.status = 'OK'")) == 3, "filter by status")
    client.delete_trace_tag(tid, "team")
    must("team" not in client.get_trace(tid).info.tags, "tag removed")
    page = client.search_traces(experiment_ids=[eid], max_results=2)
    must(len(page) == 2 and getattr(page, "token", None), "first page has a token")
    mlflow.log_feedback(trace_id=tid, name="quality", value=0.8, rationale="ok")
    mlflow.log_expectation(trace_id=tid, name="answer", value="4")
    names = sorted(a.name for a in client.get_trace(tid).info.assessments)
    must(names == ["answer", "quality"], f"assessments {names}")
    n = client.delete_traces(experiment_id=eid, trace_ids=[tid])
    must(n == 1, f"deleted {n}")
    must(len(client.search_traces(experiment_ids=[eid])) == 2, "two left")


@check("genai.prompts_manage")
def _prompts_manage() -> None:
    if MAJOR < 3:
        raise Skip("needs a 3.x client")
    n = name("pm")
    mlflow.genai.register_prompt(
        name=n,
        template=[{"role": "system", "content": "You are {{role}}"}, {"role": "user", "content": "{{q}}"}],
        commit_message="chat v1",
        tags={"team": "a"},
    )
    p = mlflow.genai.load_prompt(f"prompts:/{n}/1")
    must(isinstance(p.template, list) and p.template[0]["role"] == "system", "chat template")
    must(p.variables == {"role", "q"}, f"variables {p.variables}")
    mlflow.genai.set_prompt_version_tag(n, 1, "stage", "draft")
    must(mlflow.genai.load_prompt(f"prompts:/{n}/1").tags.get("stage") == "draft", "version tag")
    mlflow.genai.register_prompt(name=n, template="v2 {{x}}", commit_message="v2")
    mlflow.genai.set_prompt_alias(n, "staging", 2)
    must(mlflow.genai.load_prompt(f"prompts:/{n}@staging").version == 2, "alias moves")
    mlflow.genai.delete_prompt_alias(n, "staging")
    client.delete_prompt_version(n, 2)
    must(mlflow.genai.load_prompt(f"prompts:/{n}/1").version == 1, "v1 remains")
    client.delete_prompt(n)
    must(not mlflow.genai.search_prompts(filter_string=f"name = '{n}'"), "deleted")


@check("genai.otlp")
def _otlp() -> None:
    import urllib.error

    eid = mlflow.set_experiment(name("otlp")).experiment_id if MAJOR >= 3 else None
    now = int(time.time() * 1e9)
    tid, sid = uuid.uuid4().hex, uuid.uuid4().hex[:16]
    body = {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "conf-app"}}]},
        "scopeSpans": [{"spans": [{"traceId": tid, "spanId": sid, "name": "chat gpt", "kind": 3,
            "startTimeUnixNano": str(now), "endTimeUnixNano": str(now + 5_000_000),
            "attributes": [{"key": "gen_ai.operation.name", "value": {"stringValue": "chat"}},
                           {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-x"}},
                           {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "11"}},
                           {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "7"}}]}]}]}]}
    req = urllib.request.Request(URL + "/v1/traces", data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}", **({"x-mlflow-experiment-id": eid} if eid else {})})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310
        must(r.status == 200, f"status {r.status}")
    if eid:
        found = client.search_traces(experiment_ids=[eid])
        must(len(found) == 1, f"otlp trace visible through the protocol: {len(found)}")
        must(found[0].info.trace_id == f"tr-{tid}", f"id {found[0].info.trace_id}")


# ------------------------------------------------------------------ runner
def main() -> int:
    ok = bad = skipped = 0
    for cname, fn in CHECKS:
        if ONLY and not any(cname.startswith(p) for p in ONLY):
            continue
        try:
            fn()
            ok += 1
            print(f"PASS {cname}", flush=True)
        except Skip as exc:
            skipped += 1
            print(f"SKIP {cname}: {exc}", flush=True)
        except BaseException as exc:  # noqa: BLE001
            bad += 1
            tb = traceback.format_exc().strip().splitlines()
            print(f"FAIL {cname}: {type(exc).__name__}: {str(exc)[:500]}", flush=True)
            print("     " + "\n     ".join(tb[-6:]), flush=True)
        finally:
            try:
                mlflow.end_run()
            except Exception:  # noqa: BLE001
                pass
    print(f"\nclient mlflow {mlflow.__version__}: {ok} passed, {bad} failed, {skipped} skipped")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
