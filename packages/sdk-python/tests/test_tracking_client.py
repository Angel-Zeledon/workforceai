"""TrackingClient: every call shape against mocked REST routes (no network)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client, NotFoundError
from mlflow_es.tracking import _models
from mlflow_es.tracking._client import describe_dataset, metric_point

BASE = "https://api.test"
API = f"{BASE}/api/v1/tracking"


class Custom:
    """Module-level so pickle / joblib can serialise it."""

    def __init__(self) -> None:
        self.w = [1, 2, 3]


class FakeFrame:
    """Duck-typed DataFrame: columns, dtypes, head, values."""

    def __init__(self) -> None:
        self.columns = ["age", "city", "ok"]
        self.dtypes = ["int64", "object", "bool"]
        self.values = _Rows([[1, "a", True], [2, "b", False], [3, "c", True]])

    def head(self, n: int) -> FakeFrame:
        return self


class _Rows(list):
    def tolist(self) -> list:
        return list(self)


@pytest.fixture
def tracking():
    c = Client(BASE, api_key="pck_test", max_retries=0)
    yield c.tracking
    c.close()


def _body(route: respx.Route, i: int = -1) -> dict:
    return json.loads(route.calls[i].request.content)


# ------------------------------------------------------------- experiments


@respx.mock
def test_client_exposes_tracking():
    assert Client(BASE, api_key="k").tracking is not None


@respx.mock
def test_experiments_roundtrip(tracking):
    post = respx.post(f"{API}/experiments").mock(
        return_value=httpx.Response(201, json={"id": "e1", "name": "churn", "created": True})
    )
    assert tracking.get_or_create_experiment("p1", "churn")["id"] == "e1"
    assert _body(post) == {"project_id": "p1", "name": "churn"}

    lst = respx.get(f"{API}/experiments").mock(return_value=httpx.Response(200, json=[{"id": "e1"}]))
    assert tracking.list_experiments(project_id="p1", view="all") == [{"id": "e1"}]
    q = lst.calls.last.request.url.params
    assert q["project_id"] == "p1" and q["view"] == "all" and "workspace_id" not in q
    with pytest.raises(ValueError):
        tracking.list_experiments()

    patch = respx.patch(f"{API}/experiments/e1").mock(return_value=httpx.Response(200, json={"id": "e1"}))
    tracking.update_experiment("e1", name="n2", tags={"team": 7})
    assert _body(patch) == {"name": "n2", "tags": {"team": "7"}}

    delete = respx.delete(f"{API}/experiments/e1").mock(return_value=httpx.Response(204))
    assert tracking.delete_experiment("e1") is None and delete.called
    restore = respx.post(f"{API}/experiments/e1/restore").mock(return_value=httpx.Response(200, json={"id": "e1"}))
    tracking.restore_experiment("e1")
    assert restore.called


# -------------------------------------------------------------------- runs


@respx.mock
def test_run_lifecycle(tracking):
    create = respx.post(f"{API}/runs").mock(return_value=httpx.Response(201, json={"id": "r1"}))
    tracking.create_run(
        "e1",
        name="base",
        start_time=5,
        params={"lr": 0.1},
        tags={"a": "b"},
        parent_run_id="r0",
        notes="# hi",
    )
    assert _body(create) == {
        "experiment_id": "e1",
        "name": "base",
        "start_time": 5,
        "params": {"lr": "0.1"},
        "tags": {"a": "b"},
        "parent_run_id": "r0",
        "notes": "# hi",
    }
    respx.get(f"{API}/runs/r1").mock(return_value=httpx.Response(200, json={"id": "r1"}))
    assert tracking.get_run("r1") == {"id": "r1"}
    upd = respx.patch(f"{API}/runs/r1").mock(return_value=httpx.Response(200, json={}))
    tracking.update_run("r1", name="x")
    assert _body(upd) == {"name": "x"}
    tracking.set_notes("r1", "n")
    assert _body(upd) == {"notes": "n"}
    fin = respx.post(f"{API}/runs/r1/finish").mock(return_value=httpx.Response(200, json={}))
    tracking.finish_run("r1", "failed", 99)
    assert _body(fin) == {"status": "failed", "end_time": 99}
    respx.delete(f"{API}/runs/r1").mock(return_value=httpx.Response(204))
    tracking.delete_run("r1")
    respx.post(f"{API}/runs/r1/restore").mock(return_value=httpx.Response(200, json={}))
    tracking.restore_run("r1")
    tag = respx.delete(f"{API}/runs/r1/tags/my%20tag").mock(return_value=httpx.Response(204))
    tracking.delete_tag("r1", "my tag")
    assert tag.called


# ----------------------------------------------------------------- logging


@respx.mock
def test_log_batch_splits_to_server_caps(tracking):
    route = respx.post(f"{API}/runs/r1/log-batch").mock(return_value=httpx.Response(200, json={}))
    metrics = [metric_point("m", i, step=i, timestamp=1) for i in range(2500)]
    tracking.log_batch(
        "r1",
        params={f"p{i}": i for i in range(250)},
        tags={f"t{i}": "x" for i in range(120)},
        metrics=metrics,
    )
    assert route.call_count == 3
    bodies = [json.loads(c.request.content) for c in route.calls]
    assert [len(b["metrics"]) for b in bodies] == [1000, 1000, 500]
    assert [len(b["params"]) for b in bodies] == [100, 100, 50]
    assert [len(b["tags"]) for b in bodies] == [100, 20, 0]
    assert sum(len(b["metrics"]) for b in bodies) == 2500
    assert bodies[0]["params"]["p0"] == "0"


@respx.mock
def test_log_batch_empty_sends_nothing(tracking):
    route = respx.post(f"{API}/runs/r1/log-batch").mock(return_value=httpx.Response(200, json={}))
    tracking.log_batch("r1")
    assert not route.called


@respx.mock
def test_params_and_tags_chunked(tracking):
    p = respx.post(f"{API}/runs/r1/params").mock(return_value=httpx.Response(200, json={}))
    t = respx.post(f"{API}/runs/r1/tags").mock(return_value=httpx.Response(200, json={}))
    tracking.log_params("r1", {f"k{i}": "v" * 7000 for i in range(150)})
    tracking.set_tags("r1", {f"k{i}": i for i in range(101)})
    assert p.call_count == 2 and t.call_count == 2
    first = _body(p, 0)["params"]
    assert len(first) == 100 and len(first["k0"]) == 6000 and first["k0"].endswith("...")


@respx.mock
def test_log_metrics_skips_non_finite_and_sets_step(tracking):
    route = respx.post(f"{API}/runs/r1/log-batch").mock(return_value=httpx.Response(200, json={}))
    tracking.log_metrics("r1", {"a": 1, "b": float("nan"), "c": "x", "d": float("inf")}, step=4, timestamp=10)
    pts = _body(route)["metrics"]
    assert pts == [{"key": "a", "value": 1.0, "step": 4, "timestamp": 10}]


@respx.mock
def test_metric_history(tracking):
    respx.get(f"{API}/runs/r1/metrics").mock(
        return_value=httpx.Response(200, json={"metrics": {"loss": [{"step": 0, "value": 1.0, "timestamp": 1}]}})
    )
    assert tracking.metric_history("r1", "loss")[0]["value"] == 1.0
    assert "loss" in tracking.metric_history("r1")
    assert tracking.metric_history("r1", "nope") == []


# ------------------------------------------------------------------ search


@respx.mock
def test_search_runs_follows_pages_and_caps(tracking):
    pages = [
        {"runs": [{"id": "a"}, {"id": "b"}], "next_page_token": "T1"},
        {"runs": [{"id": "c"}], "next_page_token": None},
    ]
    route = respx.post(f"{API}/runs/search").mock(side_effect=[httpx.Response(200, json=p) for p in pages])
    got = list(
        tracking.search_runs(
            ["e1"], filter="metrics.acc > 0.9", order_by=["metrics.acc DESC"], max_results=None, page_size=2
        )
    )
    assert [r["id"] for r in got] == ["a", "b", "c"]
    first, second = _body(route, 0), _body(route, 1)
    assert first["experiment_ids"] == ["e1"] and first["filter"] == "metrics.acc > 0.9"
    assert first["order_by"] == ["metrics.acc DESC"] and first["max_results"] == 2
    assert "page_token" not in first and second["page_token"] == "T1"


@respx.mock
def test_search_runs_max_results_stops_early_and_project_mode(tracking):
    route = respx.post(f"{API}/runs/search").mock(
        return_value=httpx.Response(200, json={"runs": [{"id": "a"}, {"id": "b"}], "next_page_token": "more"})
    )
    got = list(tracking.search_runs(project_id="p1", max_results=1))
    assert [r["id"] for r in got] == ["a"]
    assert route.call_count == 1
    body = _body(route)
    assert body["project_id"] == "p1" and "experiment_ids" not in body and body["max_results"] == 1
    with pytest.raises(ValueError):
        list(tracking.search_runs())


# ------------------------------------------------------------------ inputs


@respx.mock
def test_log_inputs_dataset_id_and_description(tracking):
    route = respx.post(f"{API}/runs/r1/inputs").mock(return_value=httpx.Response(200, json={}))
    tracking.log_input("r1", dataset_id="d1", context="training")
    assert _body(route)["datasets"][0] == {"dataset_id": "d1", "name": "dataset", "context": "training"}
    with pytest.raises(TypeError):
        describe_dataset([1, 2, 3])


def test_describe_dataset_pandas_and_numpy_digest_is_stable():
    pd = pytest.importorskip("pandas")
    np = pytest.importorskip("numpy")
    df = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    d1, d2 = describe_dataset(df), describe_dataset(df.copy())
    assert d1["digest"] == d2["digest"] and len(d1["digest"]) == 64
    assert d1["profile"] == {"rows": 2, "cols": 2}
    assert [c["name"] for c in d1["schema"]["columns"]] == ["a", "b"]
    arr = describe_dataset(np.zeros((4, 3)))
    assert arr["profile"] == {"rows": 4, "cols": 3} and arr["source_type"] == "numpy"


# --------------------------------------------------------------- artifacts


@respx.mock
def test_log_artifact_puts_raw_bytes(tracking, tmp_path):
    f = tmp_path / "my file.txt"
    f.write_bytes(b"hello")
    route = respx.put(f"{API}/runs/r1/files/out/my%20file.txt").mock(
        return_value=httpx.Response(201, json={"name": "out/my file.txt"})
    )
    tracking.log_artifact("r1", f, "out")
    req = route.calls.last.request
    assert req.content == b"hello" and req.headers["content-type"] == "application/octet-stream"
    assert req.headers["x-api-key"] == "pck_test"
    with pytest.raises(FileNotFoundError):
        tracking.log_artifact("r1", tmp_path / "missing")


@respx.mock
def test_log_artifacts_walks_tree(tracking, tmp_path):
    (tmp_path / "sub" / "deep").mkdir(parents=True)
    (tmp_path / "a.txt").write_text("A")
    (tmp_path / "sub" / "b.txt").write_text("B")
    (tmp_path / "sub" / "deep" / "c.txt").write_text("C")
    seen: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.path.split("/files/", 1)[1]] = request.content
        return httpx.Response(201, json={})

    respx.put(url__regex=rf"{API}/runs/r1/files/.*").mock(side_effect=handler)
    sent = tracking.log_artifacts("r1", tmp_path, "data")
    assert sorted(sent) == ["data/a.txt", "data/sub/b.txt", "data/sub/deep/c.txt"]
    assert seen == {"data/a.txt": b"A", "data/sub/b.txt": b"B", "data/sub/deep/c.txt": b"C"}


def test_artifact_path_rejects_traversal(tracking):
    with pytest.raises(ValueError):
        tracking.log_artifact_bytes("r1", b"x", "../etc/passwd")


@respx.mock
def test_list_artifacts_normalises_shapes(tracking):
    route = respx.get(f"{API}/runs/r1/artifacts").mock(
        return_value=httpx.Response(
            200,
            json={
                "path": "",
                "dirs": [{"path": "plots", "name": "plots"}],
                "files": [{"path": "m.json", "name": "m.json", "size_bytes": 12}],
            },
        )
    )
    entries = tracking.list_artifacts("r1")
    assert {e["name"]: (e["is_dir"], e["size"]) for e in entries} == {"plots": (True, None), "m.json": (False, 12)}
    assert "path" not in route.calls.last.request.url.params
    respx.get(f"{API}/runs/r2/artifacts", params={"path": "plots"}).mock(
        return_value=httpx.Response(200, json=[{"path": "plots/a.png", "is_dir": False}])
    )
    assert tracking.list_artifacts("r2", "plots")[0]["name"] == "a.png"


@respx.mock
def test_download_uses_presigned_url_without_credentials(tracking, tmp_path):
    respx.get(f"{API}/runs/r1/artifacts", params={"path": "m/w.bin"}).mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{API}/runs/r1/files-url/m/w.bin").mock(
        return_value=httpx.Response(200, json={"url": "https://s3.test/bucket/w.bin?sig=1", "expires_in": 60, "direct": True})
    )
    s3 = respx.get("https://s3.test/bucket/w.bin").mock(return_value=httpx.Response(200, content=b"BYTES"))
    out = tracking.download_artifacts("r1", "m/w.bin", tmp_path)
    assert out.read_bytes() == b"BYTES" and out.name == "w.bin"
    sent = s3.calls.last.request
    assert "x-api-key" not in sent.headers and "authorization" not in sent.headers
    assert sent.url.params["sig"] == "1"


@respx.mock
def test_download_falls_back_to_api_when_not_direct(tracking, tmp_path):
    respx.get(f"{API}/runs/r1/artifacts", params={"path": "w.bin"}).mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{API}/runs/r1/files-url/w.bin").mock(
        return_value=httpx.Response(200, json={"url": f"{API}/runs/r1/files/w.bin", "expires_in": 0, "direct": False})
    )
    api = respx.get(f"{API}/runs/r1/files/w.bin").mock(return_value=httpx.Response(200, content=b"API"))
    assert tracking.download_artifacts("r1", "w.bin", tmp_path).read_bytes() == b"API"
    assert api.calls.last.request.headers["x-api-key"] == "pck_test"


@respx.mock
def test_download_falls_back_when_files_url_missing(tracking, tmp_path):
    respx.get(f"{API}/runs/r1/artifacts", params={"path": "w.bin"}).mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{API}/runs/r1/files-url/w.bin").mock(return_value=httpx.Response(404, json={"detail": "x"}))
    respx.get(f"{API}/runs/r1/files/w.bin").mock(return_value=httpx.Response(200, content=b"OLD"))
    assert tracking.download_artifacts("r1", "w.bin", tmp_path).read_bytes() == b"OLD"


@respx.mock
def test_download_folder_recurses(tracking, tmp_path):
    def listing(path: str, entries: list) -> None:
        respx.get(f"{API}/runs/r1/artifacts", params={"path": path}).mock(
            return_value=httpx.Response(200, json=entries)
        )

    listing("out", [{"path": "out/a.txt", "name": "a.txt"}, {"path": "out/sub", "name": "sub", "is_dir": True}])
    listing("out/sub", [{"path": "out/sub/b.txt", "name": "b.txt"}])
    for name, data in (("out/a.txt", b"A"), ("out/sub/b.txt", b"B")):
        respx.get(f"{API}/runs/r1/files-url/{name}").mock(
            return_value=httpx.Response(200, json={"url": "x", "direct": False})
        )
        respx.get(f"{API}/runs/r1/files/{name}").mock(return_value=httpx.Response(200, content=data))
    root = tracking.download_artifacts("r1", "out", tmp_path)
    assert (root / "a.txt").read_bytes() == b"A" and (root / "sub" / "b.txt").read_bytes() == b"B"


@respx.mock
def test_text_dict_and_confusion_matrix(tracking):
    seen: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.path.split("/files/", 1)[1]] = request.content
        return httpx.Response(201, json={})

    respx.put(url__regex=rf"{API}/runs/r1/files/.*").mock(side_effect=handler)
    tracking.log_text("r1", "héllo", "notes/a.txt")
    tracking.log_dict("r1", {"b": float("nan"), "a": 1}, "cfg.json")
    tracking.log_confusion_matrix("r1", ["cat", "dog"], [[5, 1], [2, 7]], "val set")
    assert seen["notes/a.txt"].decode() == "héllo"
    assert json.loads(seen["cfg.json"]) == {"a": 1, "b": None}
    assert json.loads(seen["confusion_matrices/val_set.json"]) == {
        "labels": ["cat", "dog"],
        "matrix": [[5, 1], [2, 7]],
    }
    with pytest.raises(ValueError):
        tracking.log_confusion_matrix("r1", ["a", "b"], [[1, 2, 3]])


@respx.mock
def test_log_figure_saves_png(tracking):
    seen = {}
    respx.put(url__regex=rf"{API}/runs/r1/files/.*").mock(
        side_effect=lambda r: (seen.update(body=r.content, path=r.url.path), httpx.Response(201, json={}))[1]
    )

    class Fig:
        def savefig(self, buf, **kw):
            assert kw["format"] == "png"
            buf.write(b"\x89PNGdata")

    tracking.log_figure("r1", Fig(), "plots/roc.png")
    assert seen["body"].startswith(b"\x89PNG") and seen["path"].endswith("/plots/roc.png")


# ------------------------------------------------------------------ models


@respx.mock
def test_log_model_custom_flavor_uploads_and_finalizes(tracking):
    create = respx.post(f"{API}/models").mock(return_value=httpx.Response(201, json={"id": "m1", "status": "pending"}))
    uploaded: dict[str, bytes] = {}

    def put(request: httpx.Request) -> httpx.Response:
        uploaded[request.url.path.split("/files/", 1)[1]] = request.content
        return httpx.Response(201, json={})

    respx.put(url__regex=rf"{API}/models/m1/files/.*").mock(side_effect=put)
    fin = respx.post(f"{API}/models/m1/finalize").mock(return_value=httpx.Response(200, json={"id": "m1", "status": "ready"}))
    out = tracking.log_model(
        Custom(),
        "mine",
        run_id="r1",
        input_example=FakeFrame(),
        sample_output=None,
        params={"depth": 3},
    )
    assert out["status"] == "ready"
    body = _body(create)
    assert body["flavor"] == "custom" and body["run_id"] == "r1" and body["name"] == "mine"
    assert body["params"] == {"depth": "3"}
    assert body["signature"]["inputs"] == [
        {"name": "age", "type": "int64"},
        {"name": "city", "type": "string"},
        {"name": "ok", "type": "boolean"},
    ]
    assert body["input_example"]["columns"] == ["age", "city", "ok"]
    assert set(uploaded) == {"model.joblib", "model_info.json"} or set(uploaded) == {"model.pkl", "model_info.json"}
    assert json.loads(uploaded["model_info.json"])["flavor"] == "custom"
    assert _body(fin) == {"status": "ready"}


@respx.mock
def test_log_model_marks_failed_when_upload_fails(tracking):
    respx.post(f"{API}/models").mock(return_value=httpx.Response(201, json={"id": "m2"}))
    respx.put(url__regex=rf"{API}/models/m2/files/.*").mock(return_value=httpx.Response(404, json={"detail": "gone"}))
    fin = respx.post(f"{API}/models/m2/finalize").mock(return_value=httpx.Response(200, json={}))
    with pytest.raises(NotFoundError):
        tracking.log_model(Custom(), "x", flavor="custom")
    assert _body(fin) == {"status": "failed"}


@respx.mock
def test_register_get_list_delete_model(tracking):
    reg = respx.post(f"{API}/models/m1/register").mock(return_value=httpx.Response(201, json={"version": 1}))
    assert tracking.register_model("m1", "churn", description="d", tags={"k": 1})["version"] == 1
    assert _body(reg) == {"registered_model_name": "churn", "description": "d", "tags": {"k": "1"}}
    respx.get(f"{API}/models/m1").mock(return_value=httpx.Response(200, json={"id": "m1"}))
    respx.get(f"{API}/experiments/e1/models").mock(return_value=httpx.Response(200, json=[{"id": "m1"}]))
    d = respx.delete(f"{API}/models/m1").mock(return_value=httpx.Response(204))
    assert tracking.get_model("m1")["id"] == "m1" and tracking.list_models("e1")[0]["id"] == "m1"
    tracking.delete_model("m1")
    assert d.called


# ----------------------------------------------------- pure helper behaviour


def test_detect_flavor_prefers_first_known_package_in_mro():
    def make(name: str, module: str, *bases: type) -> type:
        return type(name, bases or (object,), {"__module__": module})

    sk = make("BaseEstimator", "sklearn.base")
    xgb = make("XGBClassifier", "xgboost.sklearn", sk)
    assert _models.detect_flavor(xgb()) == "xgboost"
    assert _models.detect_flavor(sk()) == "sklearn"
    assert _models.detect_flavor(make("M", "pytorch_lightning.core")()) == "torch"
    assert _models.detect_flavor(make("M", "transformers.modeling", make("N", "torch.nn"))()) == "transformers"
    assert _models.detect_flavor(object()) == "custom"
    assert _models.detect_flavor(b"\x08\x01") == "onnx"


def test_input_example_is_truncated_to_64kb():
    class Big:
        columns = ["c"]
        dtypes = ["object"]

        class values:
            @staticmethod
            def tolist():
                return [["x" * 20000]] * 4

        def head(self, n):
            return self

    out = _models.make_input_example(Big())
    assert out is not None
    assert len(json.dumps(out).encode()) <= 64 * 1024 and len(out["data"]) < 4
    with pytest.warns(UserWarning):
        assert _models.make_input_example({"x": "y" * 70000}) is None


def test_signature_for_numpy_tensor():
    np = pytest.importorskip("numpy")
    sig = _models.infer_signature(np.zeros((10, 4), dtype="float32"), np.zeros(10, dtype="int64"))
    assert sig["inputs"] == [{"name": "input", "type": "tensor", "dtype": "float32", "shape": [-1, 4]}]
    assert sig["outputs"] == [{"name": "output", "type": "int64"}]


@respx.mock
def test_create_run_carries_provenance_when_given(tracking):
    create = respx.post(f"{API}/runs").mock(return_value=httpx.Response(201, json={"id": "r1"}))
    tracking.create_run("e1", repro={"git_commit": "a" * 40, "packages": ["x==1"]})
    assert _body(create) == {"experiment_id": "e1", "repro": {"git_commit": "a" * 40, "packages": ["x==1"]}}
    tracking.create_run("e1", repro={})
    assert "repro" not in _body(create)


@respx.mock
def test_dashboards_alerts_tables_and_packaging(tracking):
    post = respx.post(f"{BASE}/api/v1/workspaces/w1/tracking/dashboards").mock(
        return_value=httpx.Response(201, json={"id": "d1"})
    )
    tracking.create_dashboard("w1", "p1", "main", [{"type": "markdown", "text": "hi"}])
    assert _body(post) == {"project_id": "p1", "name": "main", "panels": [{"type": "markdown", "text": "hi"}]}
    put = respx.put(f"{API}/dashboards/d1").mock(return_value=httpx.Response(200, json={"id": "d1"}))
    tracking.save_dashboard("d1", name="x")
    assert _body(put) == {"name": "x"}
    respx.get(f"{API}/dashboards/d1/data").mock(return_value=httpx.Response(200, json={"panels": {}}))
    assert tracking.dashboard_data("d1") == {"panels": {}}
    rule = respx.post(f"{BASE}/api/v1/workspaces/w1/tracking/alert-rules").mock(
        return_value=httpx.Response(201, json={"id": "a1"})
    )
    tracking.create_alert_rule("w1", "n", "loss", "gt", 2, consecutive=3, channels=[{"kind": "email", "config": {"to": ["a@b.co"]}}])
    body = _body(rule)
    assert body["op"] == "gt" and body["consecutive"] == 3 and body["channels"][0]["kind"] == "email"
    ev = respx.get(f"{BASE}/api/v1/workspaces/w1/tracking/alert-events").mock(return_value=httpx.Response(200, json=[]))
    assert tracking.list_alert_events("w1", status="open") == []
    assert ev.calls.last.request.url.params["status"] == "open"
    tb = respx.get(f"{API}/runs/r1/table/t/a%20b.csv").mock(return_value=httpx.Response(200, json={"rows": []}))
    tracking.query_table("r1", "t/a b.csv", where=["x:gt:1"], sort="x", desc=True)
    q = tb.calls.last.request.url.params
    assert q["where"] == "x:gt:1" and q["desc"] == "true" and q["sort"] == "x"
    pk = respx.post(f"{API}/runs/r1/model-package").mock(return_value=httpx.Response(201, json={"id": "pk1"}))
    assert tracking.package_model("r1", "m")["id"] == "pk1"
    assert _body(pk) == {"name": "m", "path": "model"}
