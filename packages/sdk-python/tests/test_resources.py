"""Endpoint mapping, typed models, pagination and wait helpers (mocked HTTP)."""

from __future__ import annotations

import json
import warnings

import httpx
import pytest
import respx

from mlflow_es import Client, Dataset, RunFailedError, WaitTimeoutError

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_projects_and_unknown_fields_survive(client):
    respx.get(f"{API}/workspaces/w1/projects").mock(
        return_value=httpx.Response(
            200, json=[{"id": "p1", "workspace_id": "w1", "name": "Churn", "brand_new": 1}]
        )
    )
    (p,) = client.projects.list("w1")
    assert p.name == "Churn" and p.raw["brand_new"] == 1 and p.to_dict()["id"] == "p1"


@respx.mock
def test_pagination_follows_cursor_and_next_url(client):
    route = respx.get(f"{API}/workspaces/w1/data-sources").mock(
        side_effect=[
            httpx.Response(200, json={"items": [{"id": "d1"}], "next_cursor": "c2"}),
            httpx.Response(200, json={"items": [{"id": "d2"}], "next": f"{API}/page3"}),
        ]
    )
    respx.get(f"{API}/page3").mock(return_value=httpx.Response(200, json={"items": [{"id": "d3"}]}))
    ids = [d.id for d in client.datasets.iter("w1", page_size=1)]
    assert ids == ["d1", "d2", "d3"]
    assert route.calls[0].request.url.params["limit"] == "1"
    assert route.calls[1].request.url.params["cursor"] == "c2"


@respx.mock
def test_upload_csv_path_multipart(client, tmp_path):
    f = tmp_path / "churn.csv"
    f.write_bytes(b"a,b\n1,2\n")
    route = respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
        return_value=httpx.Response(
            201,
            json={"id": "d1", "name": "churn", "kind": "csv_upload", "config": {"rows": 1}},
        )
    )
    ds = client.datasets.upload("w1", f)
    assert isinstance(ds, Dataset) and ds.rows == 1
    body = route.calls.last.request.content
    assert b'name="name"\r\n\r\nchurn' in body
    assert b'filename="churn.csv"' in body and b"a,b\n1,2" in body
    assert b"Content-Type: text/csv" in body


@respx.mock
def test_upload_parquet_routes_by_extension(client, tmp_path):
    f = tmp_path / "x.parquet"
    f.write_bytes(b"PAR1")
    route = respx.post(f"{API}/workspaces/w1/data-sources/upload-parquet").mock(
        return_value=httpx.Response(201, json={"id": "d2", "kind": "parquet_upload"})
    )
    assert client.datasets.upload("w1", f, name="x").kind == "parquet_upload"
    assert route.called


@respx.mock
def test_upload_dataframe_like(client):
    class FakeFrame:
        def to_csv(self, index: bool) -> str:
            assert index is False
            return "x\n1\n"

    route = respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
        return_value=httpx.Response(201, json={"id": "d3"})
    )
    client.datasets.upload("w1", FakeFrame(), name="frame")
    assert b'filename="dataframe.csv"' in route.calls.last.request.content


@respx.mock
def test_upload_from_url_uses_fetcher_without_credentials(client):
    seen = {}

    def fetch(url, max_bytes, timeout):
        seen["url"] = url
        return b"a\n1\n", "remote.csv"

    respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
        return_value=httpx.Response(201, json={"id": "d4", "name": "remote"})
    )
    assert client.datasets.upload_from_url("w1", "https://x/remote.csv", fetch=fetch).id == "d4"
    assert seen["url"] == "https://x/remote.csv"


@respx.mock
def test_profile_passes_target(client):
    route = respx.get(f"{API}/data-sources/d1/profile").mock(
        return_value=httpx.Response(200, json={"shape": {"rows": 3}, "suggested_task": "x"})
    )
    prof = client.datasets.profile("d1", target_column="y")
    assert prof.shape == {"rows": 3}
    assert route.calls.last.request.url.params["target_column"] == "y"
    assert "sample_rows" not in route.calls.last.request.url.params


@respx.mock
def test_doctor_passes_target_and_task(client):
    route = respx.get(f"{API}/data-sources/d1/doctor").mock(
        return_value=httpx.Response(
            200, json={"rows": 3, "counts": {"blocker": 0}, "findings": [], "target": "y"}
        )
    )
    rep = client.datasets.doctor("d1", target_column="y", task="classification")
    assert rep.rows == 3 and rep.findings == []
    params = route.calls.last.request.url.params
    assert params["target_column"] == "y" and params["task"] == "classification"


@respx.mock
def test_train_creates_experiment_with_fold_strategy_then_run(client):
    exp = respx.post(f"{API}/projects/p1/experiments").mock(
        return_value=httpx.Response(201, json={"id": "e1", "task": "classification"})
    )
    run = respx.post(f"{API}/experiments/e1/runs").mock(
        return_value=httpx.Response(202, json={"id": "r1", "status": "queued"})
    )
    r = client.train(
        "p1", "d1", "churned", fold_strategy="stratifiedkfold", fold=3, models=["lr", "rf"]
    )
    assert r.id == "r1" and r.status == "queued"
    exp_body = json.loads(exp.calls.last.request.content)
    assert exp_body["setup_params"] == {"fold_strategy": "stratifiedkfold", "fold": 3}
    assert exp_body["data_source_id"] == "d1" and exp_body["target"] == "churned"
    run_body = json.loads(run.calls.last.request.content)
    assert run_body["plan"] == "compare"
    assert run_body["plan_params"] == {"include": ["lr", "rf"]}
    assert run_body["data_source_id"] == "d1"


def test_bad_fold_strategy_rejected_locally(client):
    with pytest.raises(ValueError):
        client.experiments.create("p", "n", task="classification", fold_strategy="loo")


@respx.mock
def test_wait_backs_off_until_terminal(client):
    sleeps: list[float] = []
    client._http.sleep = sleeps.append
    respx.get(f"{API}/runs/r1").mock(
        side_effect=[
            httpx.Response(200, json={"id": "r1", "status": "queued"}),
            httpx.Response(200, json={"id": "r1", "status": "running"}),
            httpx.Response(200, json={"id": "r1", "status": "succeeded"}),
        ]
    )
    run = client.runs.wait("r1", poll_interval=1.0, backoff=2.0)
    assert run.succeeded and sleeps == [1.0, 2.0]


@respx.mock
def test_wait_raises_on_failure_and_timeout(client):
    respx.get(f"{API}/runs/bad").mock(
        return_value=httpx.Response(200, json={"id": "bad", "status": "failed", "error": "boom"})
    )
    with pytest.raises(RunFailedError) as info:
        client.runs.wait("bad")
    assert info.value.run.error == "boom"
    assert client.runs.wait("bad", raise_on_failure=False).status == "failed"

    respx.get(f"{API}/runs/slow").mock(
        return_value=httpx.Response(200, json={"id": "slow", "status": "running"})
    )
    with pytest.raises(WaitTimeoutError):
        client.runs.wait("slow", timeout=0)


@respx.mock
def test_leaderboard_and_best_trial(client):
    respx.get(f"{API}/runs/r1/trials").mock(
        return_value=httpx.Response(
            200,
            json={
                "run_id": "r1",
                "items": [
                    {"id": "t0", "model_id": "dummy", "status": "succeeded", "is_baseline": True},
                    {"id": "t2", "model_id": "rf", "rank": 2, "status": "succeeded"},
                    {
                        "id": "t1",
                        "model_id": "lr",
                        "rank": 1,
                        "status": "succeeded",
                        "is_best": True,
                    },
                    {"id": "t3", "model_id": "svm", "status": "failed"},
                ],
            },
        )
    )
    board = client.runs.leaderboard("r1")
    assert [t.id for t in board] == ["t1", "t2"]
    assert client.runs.best_trial("r1").model_id == "lr"


@respx.mock
def test_register_deploy_predict_and_drift(client):
    reg = respx.post(f"{API}/runs/r1/trials/t1/promote").mock(
        return_value=httpx.Response(
            201, json={"id": "pipe1", "name": "churn", "version": 1, "registered_model_id": "m1"}
        )
    )
    model = client.models.register("r1", "t1", "churn", notes="first")
    assert model.pipeline_id == "pipe1" and model.version == 1
    assert json.loads(reg.calls.last.request.content)["notes"] == "first"

    respx.post(f"{API}/pipelines/pipe1/deployments").mock(
        return_value=httpx.Response(
            201, json={"id": "dep1", "endpoint_slug": "churn-v1", "status": "active"}
        )
    )
    dep = client.deployments.create(model.pipeline_id, "churn-v1")
    assert dep.status == "active"

    pred = respx.post(f"{API}/deployments/churn-v1/predict").mock(
        return_value=httpx.Response(200, json={"predictions": [1], "latency_ms": 3.2})
    )
    assert client.deployments.predict("churn-v1", {"x": 1}).predictions == [1]
    assert json.loads(pred.calls.last.request.content) == {"rows": [{"x": 1}]}
    client.deployments.predict("churn-v1", [{"x": 1}, {"x": 2}])
    assert len(json.loads(pred.calls.last.request.content)["rows"]) == 2
    with pytest.raises(ValueError):
        client.deployments.predict("churn-v1", [])

    respx.get(f"{API}/deployments/dep1/drift-reports").mock(
        return_value=httpx.Response(
            200, json=[{"id": "dr1", "deployment_id": "dep1", "drift_score": 0.3}]
        )
    )
    latest = client.drift.latest("dep1")
    assert latest is not None and latest.drift_score == 0.3


@respx.mock
def test_batch_predict_and_wait(client, tmp_path):
    f = tmp_path / "rows.csv"
    f.write_text("x\n1\n")
    route = respx.post(f"{API}/deployments/churn-v1/batch").mock(
        return_value=httpx.Response(202, json={"id": "b1", "status": "queued"})
    )
    job = client.deployments.batch_predict("churn-v1", f, ignore_extra_columns=True)
    assert job.id == "b1"
    assert route.calls.last.request.url.params["ignore_extra_columns"] == "true"
    respx.get(f"{API}/batch-jobs/b1").mock(
        side_effect=[
            httpx.Response(200, json={"id": "b1", "status": "running"}),
            httpx.Response(
                200, json={"id": "b1", "status": "succeeded", "ignored_columns": ["extra"]}
            ),
        ]
    )
    done = client.deployments.wait_batch("b1")
    assert done.status == "succeeded"
    assert done.ignored_columns == ["extra"]
    assert job.ignored_columns == []
    respx.get(f"{API}/batch-jobs/b1/download").mock(
        return_value=httpx.Response(200, content=b"x,prediction\n1,0\n")
    )
    assert client.deployments.download_batch("b1").startswith(b"x,prediction")


@respx.mock
def test_batch_predict_extra_columns_parameter(client, tmp_path):
    f = tmp_path / "rows.csv"
    f.write_text("x\n1\n")
    route = respx.post(f"{API}/deployments/churn-v1/batch").mock(
        return_value=httpx.Response(202, json={"id": "b1", "status": "queued"})
    )
    client.deployments.batch_predict("churn-v1", f)
    assert "ignore_extra_columns" not in route.calls.last.request.url.params
    client.deployments.batch_predict("churn-v1", f, ignore_extra_columns=False)
    assert route.calls.last.request.url.params["ignore_extra_columns"] == "false"


def test_pycaret_client_shim_warns_and_aliases():
    import importlib
    import sys

    sys.modules.pop("pycaret_client", None)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        mod = importlib.import_module("pycaret_client")
    assert any(issubclass(w.category, DeprecationWarning) for w in caught)
    assert issubclass(mod.ControlPlane, Client)


@respx.mock
def test_upload_from_url_spooled_file_is_uploaded_then_deleted(client, tmp_path):
    spooled = tmp_path / "spool.download"
    spooled.write_bytes(b"a\n1\n")

    def fetch(url, max_bytes, timeout):
        return spooled, "remote.csv"

    route = respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
        return_value=httpx.Response(201, json={"id": "d5"})
    )
    client.datasets.upload_from_url("w1", "https://x/remote.csv", fetch=fetch)
    body = route.calls.last.request.content
    assert b'filename="remote.csv"' in body and b"a\n1\n" in body
    assert not spooled.exists()


@respx.mock
def test_fetch_url_checks_content_length_and_spools(tmp_path):
    from mlflow_es.resources import fetch_url

    respx.get("https://files.test/big.csv").mock(
        return_value=httpx.Response(200, headers={"Content-Length": "500"}, content=b"x" * 500)
    )
    with pytest.raises(ValueError, match="exceeds"):
        fetch_url("https://files.test/big.csv", 100, 5.0)
    respx.get("https://files.test/ok.csv").mock(return_value=httpx.Response(200, content=b"a\n"))
    path, name = fetch_url("https://files.test/ok.csv", 100, 5.0)
    assert name == "ok.csv" and path.read_bytes() == b"a\n"
    path.unlink()


@respx.mock
def test_download_trial_streams_to_disk_and_cleans_up_on_error(client, tmp_path):
    respx.get(f"{API}/runs/r/trials/t/download").mock(
        return_value=httpx.Response(200, content=b"P" * 300_000)
    )
    out = client.runs.download_trial("r", "t", tmp_path / "m.pkl")
    assert out.stat().st_size == 300_000

    from mlflow_es import NotFoundError

    respx.get(f"{API}/runs/r/trials/gone/download").mock(
        return_value=httpx.Response(404, json={"detail": "trial not found"})
    )
    with pytest.raises(NotFoundError):
        client.runs.download_trial("r", "gone", tmp_path / "gone.pkl")
    assert not (tmp_path / "gone.pkl").exists()


def test_prediction_values_flatten_row_objects():
    from mlflow_es import Prediction

    p = Prediction.from_dict(
        {
            "predictions": [
                {"index": 0, "prediction": "yes", "probabilities": {"yes": 0.9}},
                {"index": 1, "prediction": "no"},
            ]
        }
    )
    assert p.values == ["yes", "no"]
    assert Prediction.from_dict({"predictions": [1, 0]}).values == [1, 0]


@respx.mock
def test_predict_with_explain_and_prediction_ids(client):
    route = respx.post(f"{API}/deployments/churn-v1/predict").mock(
        return_value=httpx.Response(
            200, json={"predictions": [{"index": 0, "prediction": "yes", "explanation": {"base_value": 0.3}}]}
        )
    )
    pred = client.deployments.predict(
        "churn-v1", {"x": 1}, explain=True, explain_class="yes", prediction_ids=["order-7"]
    )
    assert json.loads(route.calls.last.request.content) == {
        "rows": [{"x": 1}],
        "explain": True,
        "explain_class": "yes",
        "prediction_ids": ["order-7"],
    }
    assert pred.raw["predictions"][0]["explanation"]["base_value"] == 0.3
    client.deployments.predict("churn-v1", {"x": 1})
    assert json.loads(route.calls.last.request.content) == {"rows": [{"x": 1}]}


@respx.mock
def test_model_monitor_settings_runs_windows_and_alerts(client):
    base = f"{API}/deployments/d1/model-monitor"
    respx.get(base).mock(return_value=httpx.Response(200, json={"configured": False}))
    put = respx.put(base).mock(return_value=httpx.Response(200, json={"configured": True}))
    run = respx.post(f"{base}/run").mock(return_value=httpx.Response(200, json={"status": "ok"}))
    wins = respx.get(f"{base}/windows").mock(return_value=httpx.Response(200, json={"windows": []}))
    alerts = respx.get(f"{base}/alerts").mock(return_value=httpx.Response(200, json={"alerts": []}))
    ack = respx.post(f"{API}/monitor-alerts/a1/acknowledge").mock(
        return_value=httpx.Response(200, json={"id": "a1", "status": "acknowledged"})
    )
    formula = respx.post(f"{base}/validate-formula").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    d = client.deployments
    assert d.model_monitor("d1") == {"configured": False}
    assert d.update_model_monitor("d1", {"enabled": True})["configured"] is True
    assert json.loads(put.calls.last.request.content) == {"enabled": True}
    d.run_model_monitor("d1")
    assert "rebuild_baseline" not in run.calls.last.request.url.params
    d.run_model_monitor("d1", rebuild_baseline=True)
    assert run.calls.last.request.url.params["rebuild_baseline"] == "true"
    d.monitor_windows("d1")
    params = wins.calls.last.request.url.params
    assert params["limit"] == "60" and params["details"] == "true" and "granularity" not in params
    d.monitor_windows("d1", granularity="week", limit=5, details=False)
    params = wins.calls.last.request.url.params
    assert params["granularity"] == "week" and params["details"] == "false"
    d.monitor_alerts("d1", status="open")
    assert alerts.calls.last.request.url.params["status"] == "open"
    assert d.acknowledge_monitor_alert("a1")["status"] == "acknowledged"
    assert d.validate_monitor_formula("d1", "accuracy - 0.9")["ok"] is True
    assert json.loads(formula.calls.last.request.content) == {"formula": "accuracy - 0.9"}


@respx.mock
def test_send_ground_truth_chunks_and_sums(client):
    route = respx.post(f"{API}/deployments/d1/ground-truth").mock(
        side_effect=lambda request: httpx.Response(
            200,
            json={
                "accepted": len(json.loads(request.content)["items"]),
                "created": 0,
                "updated": 0,
                "rejected": 0,
            },
        )
    )
    items = [{"prediction_id": f"r:{i}", "value": "yes"} for i in range(12_001)]
    out = client.deployments.send_ground_truth("d1", items)
    sizes = [len(json.loads(c.request.content)["items"]) for c in route.calls]
    assert sizes == [5000, 5000, 2001]
    assert out["accepted"] == 12_001 and len(out["responses"]) == 3
    with pytest.raises(ValueError):
        client.deployments.send_ground_truth("d1", [])


@respx.mock
def test_ground_truth_summary_explanations_and_explain(client):
    respx.get(f"{API}/deployments/d1/ground-truth/summary").mock(
        return_value=httpx.Response(200, json={"total": 3})
    )
    exp = respx.get(f"{API}/deployments/d1/explanations").mock(
        return_value=httpx.Response(200, json={"items": [], "mean_abs": []})
    )
    explain = respx.post(f"{API}/deployments/d1/explain").mock(
        return_value=httpx.Response(200, json={"explanations": [], "features": ["x"]})
    )
    assert client.deployments.ground_truth_summary("d1") == {"total": 3}
    client.deployments.explanations("d1", limit=10)
    assert exp.calls.last.request.url.params["limit"] == "10"
    client.deployments.explain("d1", {"x": 1}, cls="yes", top=5)
    assert json.loads(explain.calls.last.request.content) == {
        "rows": [{"x": 1}],
        "method": "auto",
        "class": "yes",
        "top": 5,
    }


@respx.mock
def test_rai_methods_map_to_routes(client):
    base = f"{API}/runs/r1/trials/t1/rai"
    respx.get(base).mock(return_value=httpx.Response(200, json={"task": "classification"}))
    ex = respx.post(f"{base}/explain").mock(return_value=httpx.Response(200, json={"explanations": []}))
    pdp = respx.post(f"{base}/pdp").mock(return_value=httpx.Response(200, json={"grid": []}))
    imp = respx.get(f"{base}/importance").mock(return_value=httpx.Response(200, json={"items": []}))
    err = respx.post(f"{base}/error-analysis").mock(return_value=httpx.Response(200, json={"cohorts": []}))
    cf = respx.post(f"{base}/counterfactuals").mock(return_value=httpx.Response(200, json={"examples": []}))
    sc = respx.get(f"{base}/scorecard.json").mock(return_value=httpx.Response(200, json={"schema": "x"}))
    pdf = respx.get(f"{base}/scorecard.pdf").mock(
        return_value=httpx.Response(200, content=b"%PDF-1.4 test")
    )
    r = client.runs
    assert r.rai_overview("r1", "t1")["task"] == "classification"
    r.rai_explain("r1", "t1", sample_indexes=[0, 1], cls="yes")
    assert json.loads(ex.calls.last.request.content) == {
        "method": "auto",
        "sample_indexes": [0, 1],
        "class": "yes",
    }
    with pytest.raises(ValueError):
        r.rai_explain("r1", "t1")
    r.rai_pdp("r1", "t1", "age", ice_rows=10)
    assert json.loads(pdp.calls.last.request.content) == {"feature": "age", "ice_rows": 10}
    r.rai_importance("r1", "t1", cls="yes")
    assert imp.calls.last.request.url.params["class"] == "yes"
    r.rai_error_analysis("r1", "t1", max_depth=2)
    assert json.loads(err.calls.last.request.content) == {"max_depth": 2}
    r.rai_counterfactuals(
        "r1", "t1", {"age": 30}, {"class": "no"}, immutable=["sex"], ranges={"age": {"min": 20, "max": 40}}
    )
    assert json.loads(cf.calls.last.request.content) == {
        "row": {"age": 30},
        "goal": {"class": "no"},
        "immutable": ["sex"],
        "ranges": {"age": {"min": 20, "max": 40}},
    }
    assert r.rai_scorecard("r1", "t1") == {"schema": "x"}
    assert r.rai_scorecard_pdf("r1", "t1", "es") == b"%PDF-1.4 test"
    assert pdf.calls.last.request.url.params["lang"] == "es"


# ------------------------------------------------------------ optimization


def _trial(n, params=None, state="running"):
    return {"id": f"t{n}", "study_id": "s1", "number": n, "state": state, "params": params or {"x": n}}


@respx.mock
def test_optimization_create_builds_the_spec(client):
    route = respx.post(f"{API}/projects/p1/optimization-studies").mock(
        return_value=httpx.Response(201, json={"id": "s1", "status": "queued", "counts": {"total": 0}})
    )
    s = client.optimization.create(
        "p1", source_trial_id="tr", sampler="tpe", pruner={"name": "asha"}, max_trials=30, parallelism=3, folds=4,
        space=[{"name": "C", "type": "float", "low": 0.01, "high": 10, "log": True}],
    )
    assert s.id == "s1" and not s.finished
    body = json.loads(route.calls[0].request.content)
    assert body["source_trial_id"] == "tr" and body["start"] is True
    assert body["spec"]["budget"] == {"max_trials": 30, "parallelism": 3}
    assert body["spec"]["cv"] == {"folds": 4} and body["spec"]["sampler"] == "tpe"
    assert body["spec"]["space"][0]["log"] is True


@respx.mock
def test_optimization_optimize_loop_asks_runs_and_tells(client):
    from mlflow_es import TrialPruned

    respx.post(f"{API}/optimization-studies/s1/ask").mock(
        side_effect=[
            httpx.Response(200, json={"trial": _trial(0), "stop_reason": None}),
            httpx.Response(200, json={"trial": _trial(1), "stop_reason": None}),
            httpx.Response(200, json={"trial": _trial(2), "stop_reason": None}),
            httpx.Response(200, json={"trial": None, "stop_reason": "max_trials"}),
        ]
    )
    reports = respx.post(f"{API}/optimization-trials/t1/report").mock(
        return_value=httpx.Response(200, json={"should_prune": True})
    )
    tells = {
        i: respx.post(f"{API}/optimization-trials/t{i}/tell").mock(
            return_value=httpx.Response(200, json=_trial(i, state="complete"))
        )
        for i in range(3)
    }

    def fn(params, report):
        if params["x"] == 1:
            if report(1, 0.1):
                raise TrialPruned
        if params["x"] == 2:
            raise ValueError("boom")
        return (0.5, {"latency_ms": 3.0})

    assert client.optimization.optimize("s1", fn) == 3
    assert json.loads(tells[0].calls[0].request.content) == {"state": "complete", "values": 0.5, "metrics": {"latency_ms": 3.0}}
    assert json.loads(reports.calls[0].request.content) == {"step": 1, "value": 0.1}
    assert json.loads(tells[1].calls[0].request.content) == {"state": "pruned"}
    failed = json.loads(tells[2].calls[0].request.content)
    assert failed["state"] == "fail" and "ValueError: boom" in failed["error"]


@respx.mock
def test_optimization_ask_none_and_trials_list(client):
    respx.post(f"{API}/optimization-studies/s1/ask").mock(
        return_value=httpx.Response(200, json={"trial": None, "stop_reason": "cancelled"})
    )
    assert client.optimization.ask("s1") is None
    respx.get(f"{API}/optimization-studies/s1/trials").mock(
        return_value=httpx.Response(200, json={"items": [_trial(0, state="complete")]})
    )
    (t,) = client.optimization.trials("s1")
    assert t.number == 0 and t.state == "complete"
    respx.post(f"{API}/optimization-studies/s1/train-best").mock(
        return_value=httpx.Response(202, json={"action": "hpo_fit"})
    )
    assert client.optimization.train_best("s1")["action"] == "hpo_fit"


@respx.mock
def test_data_quality_endpoints(client):
    respx.post(f"{API}/data-sources/d1/validation/suites").mock(
        return_value=httpx.Response(201, json={"id": "s1", "name": "q"})
    )
    respx.post(f"{API}/validation/suites/s1/run").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "warn", "results": []})
    )
    diff = respx.get(f"{API}/data-sources/d1/versions/diff").mock(
        return_value=httpx.Response(200, json={"identical": False})
    )
    impact = respx.get(f"{API}/workspaces/w1/lineage/impact").mock(
        return_value=httpx.Response(200, json={"summary": {"models": 1}})
    )
    dq = client.data_quality
    made = dq.create_suite("d1", "q", [{"type": "not_null", "column": "a"}], policy={"train": "block"})
    assert made["id"] == "s1"
    sent = json.loads(respx.calls[0].request.content)
    assert sent["policy"] == {"train": "block"} and sent["rules"][0]["type"] == "not_null"
    assert dq.run("s1")["status"] == "warn"
    assert dq.diff_versions("d1", "v1", "v2", key=["id", "day"]) == {"identical": False}
    q = diff.calls.last.request.url.params
    assert (q["from"], q["to"], q["key"]) == ("v1", "v2", "id,day")
    assert dq.impact("w1", "data_source", "d1")["summary"]["models"] == 1
    assert impact.calls.last.request.url.params["node_kind"] == "data_source"


@respx.mock
def test_labeling_create_progress_and_export(client):
    create = respx.post(f"{API}/workspaces/w1/labeling/projects").mock(
        return_value=httpx.Response(201, json={"id": "p1", "name": "mood", "item_count": 5, "task": "classification"})
    )
    p = client.labeling.create_project(
        "w1", name="mood", dataset_id="d1", modality="text", task="classification",
        labels=["pos", {"name": "neg", "key": "n"}], text_column="text", annotators_per_item=2,
    )
    assert p.id == "p1" and p.item_count == 5
    import json as _json

    sent = _json.loads(create.calls.last.request.content)
    assert sent["schema"]["labels"][1]["key"] == "n" and sent["data_source_id"] == "d1"
    assert "max_items" not in sent and sent["annotators_per_item"] == 2
    respx.get(f"{API}/labeling/projects/p1/progress").mock(
        return_value=httpx.Response(200, json={"total": 5, "labeled": 2, "percent_done": 40.0, "agreement": {"band": "fair"}})
    )
    prog = client.labeling.progress("p1")
    assert prog.labeled == 2 and prog.agreement["band"] == "fair"
    ex = respx.post(f"{API}/labeling/projects/p1/export").mock(
        return_value=httpx.Response(200, json={"version": 2, "rows": 2})
    )
    assert client.labeling.export("p1", column="mood")["version"] == 2
    assert _json.loads(ex.calls.last.request.content) == {"column": "mood", "only_labeled": True}
    pre = respx.put(f"{API}/labeling/projects/p1/prelabels").mock(return_value=httpx.Response(200, json={"applied": 1}))
    client.labeling.prelabel("p1", rows=[{"ordinal": 0, "label": "pos", "confidence": 0.9}])
    assert _json.loads(pre.calls.last.request.content)["kind"] == "import"
    client.labeling.prelabel("p1", deployment_id="dep")
    assert _json.loads(pre.calls.last.request.content) == {"kind": "model", "deployment_id": "dep"}


@respx.mock
def test_foundation_models_and_finetuning_map_to_routes(client):
    cat = respx.get(f"{API}/workspaces/w1/foundation-models").mock(
        return_value=httpx.Response(200, json={"items": [{"slug": "m1", "commercial_use": "yes"}]})
    )
    assert client.foundation_models.list("w1", kind="llm", commercial_only=True)[0]["slug"] == "m1"
    params = cat.calls.last.request.url.params
    assert params["kind"] == "llm" and params["commercial_only"] == "true"

    imp = respx.post(f"{API}/workspaces/w1/foundation-models/import").mock(
        return_value=httpx.Response(201, json={"version": 1})
    )
    client.foundation_models.import_model("w1", "command-r7b", acknowledge_license=True)
    assert json.loads(imp.calls.last.request.content)["acknowledge_license"] is True

    create = respx.post(f"{API}/workspaces/w1/finetune/jobs").mock(
        return_value=httpx.Response(201, json={"id": "j1", "status": "queued"})
    )
    job = client.finetuning.create(
        "w1", mode="classification", base_model="distilbert-base-uncased", data_source_id="d1",
        config={"text_column": "t", "label_column": "y"}, agent_id="a1",
    )
    assert job["id"] == "j1"
    body = json.loads(create.calls.last.request.content)
    assert body["mode"] == "classification" and body["agent_id"] == "a1"

    respx.get(f"{API}/finetune/jobs/j1/compare").mock(
        return_value=httpx.Response(200, json={"verdict": "better"})
    )
    assert client.finetuning.compare("j1")["verdict"] == "better"


@respx.mock
def test_finetune_wait_polls_until_done_or_times_out(client, monkeypatch):
    monkeypatch.setattr("mlflow_es.resources.time.sleep", lambda s: None)
    respx.post(f"{API}/finetune/jobs/j1/refresh").mock(
        side_effect=[
            httpx.Response(200, json={"status": "running"}),
            httpx.Response(200, json={"status": "succeeded"}),
        ]
    )
    assert client.finetuning.wait("j1", poll=0)["status"] == "succeeded"
    respx.post(f"{API}/finetune/jobs/j2/refresh").mock(
        return_value=httpx.Response(200, json={"status": "running"})
    )
    with pytest.raises(WaitTimeoutError):
        client.finetuning.wait("j2", timeout=0, poll=0)


@respx.mock
def test_scale_resource_maps_routes_and_bodies(client):
    src = respx.get(f"{API}/data-sources/d1/scale").mock(
        return_value=httpx.Response(200, json={"kind": "postgres", "active": None})
    )
    mat = respx.post(f"{API}/data-sources/d1/scale/materialize").mock(
        return_value=httpx.Response(202, json={"id": "s1", "status": "queued"})
    )
    batch = respx.post(f"{API}/deployments/dep1/batch/partitioned").mock(
        return_value=httpx.Response(202, json={"id": "b1"})
    )
    resume = respx.post(f"{API}/batch-jobs/b1/resume").mock(
        return_value=httpx.Response(202, json={"requeued": 2})
    )
    assert client.scale.source("d1")["kind"] == "postgres" and src.called
    out = client.scale.materialize(
        "d1", columns=["a"], filters=[{"column": "a", "op": "gt", "value": 1}], on_cap="truncate"
    )
    assert out["status"] == "queued"
    body = json.loads(mat.calls.last.request.content)
    assert body["on_cap"] == "truncate" and body["columns"] == ["a"]
    client.scale.batch("dep1", scale_dataset_id="s1", partition_rows=5000)
    assert json.loads(batch.calls.last.request.content)["scale_dataset_id"] == "s1"
    assert client.scale.resume("b1")["requeued"] == 2 and resume.called


@respx.mock
def test_automl_reads_and_challenger(client):
    lim = respx.get(f"{API}/automl/limits").mock(
        return_value=httpx.Response(200, json={"modes": ["quick"]})
    )
    ins = respx.get(f"{API}/runs/r1/automl/insights").mock(
        return_value=httpx.Response(200, json={"rows": []})
    )
    cmp_ = respx.get(f"{API}/runs/r1/automl/compare").mock(
        return_value=httpx.Response(200, json={"trials": []})
    )
    ch = respx.post(f"{API}/runs/r1/trials/t1/challenger").mock(
        return_value=httpx.Response(201, json={"promoted": True})
    )
    assert client.automl.limits("e1")["modes"] == ["quick"]
    assert lim.calls[0].request.url.params["experiment_id"] == "e1"
    client.automl.insights("r1", metric="F1")
    assert ins.calls[0].request.url.params["metric"] == "F1"
    client.automl.compare("r1", ["t1", "t2"])
    assert cmp_.calls[0].request.url.params["trial_ids"] == "t1,t2"
    assert client.automl.challenger("r1", "t1", "d1", mode="split", split_percent=10)["promoted"]
    body = json.loads(ch.calls[0].request.content)
    assert body == {"deployment_id": "d1", "mode": "split", "split_percent": 10}


@respx.mock
def test_automl_autodoc_and_notebook(client):
    doc = respx.get(f"{API}/runs/r1/trials/t1/autodoc").mock(
        return_value=httpx.Response(200, content=b"<html></html>")
    )
    nb = respx.get(f"{API}/runs/r1/trials/t1/export/training_notebook").mock(
        return_value=httpx.Response(200, content=b"{}")
    )
    tpl = respx.put(f"{API}/workspaces/w1/autodoc-template").mock(
        return_value=httpx.Response(200, json={"sections": ["overview"]})
    )
    assert client.automl.autodoc("r1", "t1", format="pdf", lang="es") == b"<html></html>"
    assert doc.calls[0].request.url.params["format"] == "pdf"
    assert doc.calls[0].request.url.params["lang"] == "es"
    assert client.automl.training_notebook("r1", "t1") == b"{}"
    assert nb.called
    client.automl.set_autodoc_template("w1", sections=["overview"], title="T")
    sent = json.loads(tpl.calls[0].request.content)
    assert sent["sections"] == ["overview"] and "logo_png_b64" not in sent


@respx.mock
def test_permission_reads(client):
    respx.get(f"{API}/workspaces/w1/my-permissions").mock(
        return_value=httpx.Response(200, json={"role": "viewer", "custom_role_id": None, "permissions": ["workspace.read"]})
    )
    respx.get(f"{API}/workspaces/w1/roles").mock(return_value=httpx.Response(200, json=[{"id": "r1", "name": "Builder"}]))
    respx.get(f"{API}/workspaces/w1/security-policy").mock(
        return_value=httpx.Response(200, json={"require_mfa": True, "sso_satisfies_mfa": True, "group_role_sync": False})
    )
    respx.get(f"{API}/auth/mfa").mock(return_value=httpx.Response(200, json={"enabled": False, "factors": []}))
    assert client.workspaces.my_permissions("w1")["permissions"] == ["workspace.read"]
    assert client.workspaces.roles("w1")[0]["name"] == "Builder"
    assert client.workspaces.security_policy("w1")["require_mfa"] is True
    assert client.auth.mfa_status()["enabled"] is False


@respx.mock
def test_governance_aliases_and_comments(client):
    respx.get(f"{API}/registered-models/m1/aliases").mock(
        return_value=httpx.Response(200, json=[{"alias": "champion", "version_id": "v1", "version": 1}])
    )
    put = respx.put(f"{API}/registered-models/m1/aliases/champion").mock(
        return_value=httpx.Response(200, json=[{"alias": "champion", "version_id": "v2", "version": 2}])
    )
    respx.delete(f"{API}/registered-models/m1/aliases/champion").mock(return_value=httpx.Response(200, json=[]))
    post = respx.post(f"{API}/registered-models/m1/comments").mock(
        return_value=httpx.Response(201, json={"id": "c1", "body": "ok"})
    )
    gov = client.governance
    assert gov.aliases("m1")[0]["alias"] == "champion"
    assert gov.set_alias("m1", "champion", version=2)[0]["version"] == 2
    assert json.loads(put.calls.last.request.content)["version"] == 2
    assert gov.delete_alias("m1", "champion") == []
    assert gov.comment_model("m1", "ok")["id"] == "c1"
    assert json.loads(post.calls.last.request.content) == {"body": "ok"}


@respx.mock
def test_governance_transfers_and_bundles(client, tmp_path):
    respx.post(f"{API}/registered-models/m1/versions/v1/copy").mock(
        return_value=httpx.Response(201, json={"version_id": "v9", "validation": "requested"})
    )
    respx.get(f"{API}/registered-models/m1/versions/v1/bundle").mock(
        return_value=httpx.Response(200, content=b"PK-bundle")
    )
    imp = respx.post(f"{API}/workspaces/w2/model-bundles").mock(
        return_value=httpx.Response(201, json={"version_id": "v3", "status": "staging"})
    )
    respx.post(f"{API}/workspaces/w2/model-bundles/inspect").mock(
        return_value=httpx.Response(200, json={"signature_valid": True, "would_import": True})
    )
    keys = respx.post(f"{API}/workspaces/w2/transfer-keys").mock(
        return_value=httpx.Response(201, json={"id": "k1", "key_id": "abc"})
    )
    gov = client.governance
    assert gov.copy_version("m1", "v1", "w2")["validation"] == "requested"
    assert gov.export_bundle("m1", "v1") == b"PK-bundle"
    saved = gov.export_bundle("m1", "v1", tmp_path / "out" / "m.zip")
    assert saved.read_bytes() == b"PK-bundle"
    assert gov.inspect_bundle("w2", saved)["would_import"] is True
    assert gov.import_bundle("w2", saved, name="renamed")["status"] == "staging"
    assert imp.calls.last.request.url.params["name"] == "renamed"
    assert b"PK-bundle" in imp.calls.last.request.content
    assert gov.trust_key("w2", "A" * 44, "partner")["key_id"] == "abc"
    assert json.loads(keys.calls.last.request.content)["label"] == "partner"


@respx.mock
def test_governance_ci_lineage_catalogs_and_sinks(client):
    respx.post(f"{API}/registry-ci-links/l1/test").mock(return_value=httpx.Response(200, json={"ok": True}))
    link = respx.post(f"{API}/workspaces/w1/registry-ci-links").mock(
        return_value=httpx.Response(201, json={"id": "l1"})
    )
    impact = respx.get(f"{API}/workspaces/w1/lineage/column-impact").mock(
        return_value=httpx.Response(200, json={"column": "age", "models": []})
    )
    ol = respx.get(f"{API}/workspaces/w1/lineage/openlineage").mock(
        return_value=httpx.Response(200, json=[{"eventType": "COMPLETE"}])
    )
    cat = respx.post(f"{API}/workspaces/w1/catalog-connections").mock(
        return_value=httpx.Response(201, json={"id": "cc1", "has_secret": True})
    )
    respx.post(f"{API}/catalog-connections/cc1/sync").mock(
        return_value=httpx.Response(200, json={"status": "ok"})
    )
    sink = respx.post(f"{API}/workspaces/w1/audit-sinks").mock(
        return_value=httpx.Response(201, json={"id": "s1"})
    )
    respx.post(f"{API}/audit-sinks/s1/ship").mock(return_value=httpx.Response(200, json={"shipped": 3}))
    gov = client.governance
    assert gov.create_ci_link("w1", "g1", events=["registry.stage_changed"])["id"] == "l1"
    assert json.loads(link.calls.last.request.content)["events"] == ["registry.stage_changed"]
    assert gov.test_ci_link("l1", "abc1234")["ok"] is True
    assert gov.column_impact("w1", "d1", "age")["column"] == "age"
    assert impact.calls.last.request.url.params["data_source_id"] == "d1"
    assert gov.openlineage("w1", limit=5)[0]["eventType"] == "COMPLETE"
    assert ol.calls.last.request.url.params["limit"] == "5"
    gov.create_catalog("w1", "purview", "pv", {"endpoint": "https://x"}, "s3cret")
    assert json.loads(cat.calls.last.request.content)["kind"] == "purview"
    assert gov.sync_catalog("cc1")["status"] == "ok"
    gov.create_audit_sink("w1", "s3", "lock", {"bucket": "b"}, secret={"access_key_id": "a", "secret_access_key": "b"})
    assert json.loads(sink.calls.last.request.content)["secret"]["access_key_id"] == "a"
    assert gov.ship_audit_sink("s1")["shipped"] == 3
