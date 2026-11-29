"""Bad configurations end to end: preflight, refusal, coded failures, cautions."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from _timeouts import scaled
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")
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
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


def _project(client: TestClient) -> tuple[dict, str]:
    tokens = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    ).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(f"/api/v1/workspaces/{ws}/projects", json={"name": "P1"}, headers=headers)
    return headers, r.json()["id"]


def _spec(client, headers, project, models, task="classification", steps=None, **selection):
    r = client.post(
        f"/api/v1/projects/{project}/pipeline-specs",
        json={
            "name": f"P {len(models)} {np.random.default_rng().integers(1e9)}",
            "task": task,
            "target_column": "y" if task != "clustering" else None,
            "steps": steps or [],
            "model_selection": {"mode": "compare", "models": models, **selection},
        },
        headers=headers,
    )
    return r


def _rows(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records"))


def _frame(n: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    a = rng.normal(size=n)
    df = pd.DataFrame({"a": a, "b": rng.normal(size=n)})
    df["y"] = np.where(a + rng.normal(scale=0.6, size=n) > 0, "yes", "no")
    return df


def _run(client, headers, spec_id, df):
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"data_inline": _rows(df)},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(60))
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers).json()
    trials = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    return run, {t["model_id"]: t for t in trials if not t["is_baseline"]}


def test_preflight_reports_and_execute_refuses(client: TestClient):
    headers, project = _project(client)
    spec = _spec(client, headers, project, [{"id": "lr"}]).json()["id"]
    df = _frame().assign(y=np.random.default_rng(0).normal(size=60))
    url = f"/api/v1/pipeline-specs/{spec}"
    r = client.post(f"{url}/preflight", json={"data_inline": _rows(df)}, headers=headers)
    assert r.status_code == 200, r.text
    first = r.json()["issues"][0]
    assert first["code"] == "data_target_looks_continuous" and first["severity"] == "block"
    assert first["fixes"][0] == {"action": "switch_task", "params": {"task": "regression"}}
    r = client.post(f"{url}/execute", json={"data_inline": _rows(df)}, headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "data_target_looks_continuous"


def test_preflight_judges_unsaved_settings_and_every_algorithm(client: TestClient):
    headers, project = _project(client)
    spec = _spec(client, headers, project, [{"id": "lr"}]).json()["id"]
    body = {
        "data_inline": _rows(_frame(40)),
        "model_selection": {
            "mode": "compare",
            "models": [
                {"id": "knn", "mode": "manual", "params": {"n_neighbors": 900}},
                {"id": "dt"},
            ],
        },
        "suitability": True,
    }
    r = client.post(f"/api/v1/pipeline-specs/{spec}/preflight", json=body, headers=headers).json()
    assert r["status"] == "ok" and r["rows"] == 40
    by_model = {i["model_id"]: i for i in r["issues"] if i["model_id"]}
    assert by_model["knn"]["code"] == "model_neighbors_exceed_rows"
    assert "lightgbm" in r["suitability"] and "dt" not in r["suitability"]


def test_preflight_without_readable_data_says_so(client: TestClient):
    headers, project = _project(client)
    spec = _spec(client, headers, project, [{"id": "lr"}]).json()["id"]
    r = client.post(f"/api/v1/pipeline-specs/{spec}/preflight", json={}, headers=headers)
    assert r.json()["status"] == "unavailable"


def test_out_of_range_setting_is_refused_when_saving(client: TestClient):
    headers, project = _project(client)
    r = _spec(
        client, headers, project, [{"id": "dt", "mode": "manual", "params": {"max_depth": 0}}]
    )
    assert r.status_code == 422 and r.json()["code"] == "param_out_of_range"
    assert r.json()["params"]["allowed"] == "≥ 1, None"


def test_one_failing_model_is_coded_and_the_run_goes_on(client: TestClient):
    headers, project = _project(client)
    bad = {"id": "lr", "mode": "manual", "params": {"penalty": "l1", "solver": "lbfgs"}}
    spec = _spec(client, headers, project, [bad, {"id": "dt"}]).json()["id"]
    run, trials = _run(client, headers, spec, _frame())
    assert run["status"] == "succeeded"
    assert trials["dt"]["status"] == "succeeded"
    assert trials["lr"]["error_code"] == "model_params_incompatible"
    assert "lbfgs" in trials["lr"]["error_params"]["reason"]


def test_a_run_whose_models_all_fail_alike_says_what_to_change(client: TestClient, monkeypatch):
    headers, project = _project(client)
    spec = _spec(client, headers, project, [{"id": "lr"}, {"id": "dt"}]).json()["id"]
    from pycaret_server.runs import orchestrator

    def boom(*_a, **_k):
        raise MemoryError("Unable to allocate 9 GiB")

    monkeypatch.setattr(orchestrator, "execute_plan", boom)
    run, trials = _run(client, headers, spec, _frame())
    assert run["status"] == "failed"
    assert run["error_code"] == "model_out_of_memory"
    assert {t["error_code"] for t in trials.values()} == {"model_out_of_memory"}


def test_results_that_mean_nothing_carry_a_caution(client: TestClient):
    headers, project = _project(client)
    spec = _spec(client, headers, project, [{"id": "lightgbm"}, {"id": "dt"}]).json()["id"]
    df = _frame(40)
    df["answer"] = (df["y"] == "yes").astype(int)
    run, trials = _run(client, headers, spec, df)
    assert run["status"] == "succeeded"
    codes = {m: [n["code"] for n in t["notes"]] for m, t in trials.items()}
    assert "result_constant_predictions" in codes["lightgbm"]
    assert "result_perfect_score_column" in codes["dt"]
    assert "result_few_rows" in codes["dt"]


def test_leaving_out_a_rare_class_is_a_choice(client: TestClient):
    headers, project = _project(client)
    df = _frame()
    df.loc[0, "y"] = "rare"
    spec = _spec(client, headers, project, [{"id": "dt"}]).json()["id"]
    url = f"/api/v1/pipeline-specs/{spec}/execute"
    r = client.post(url, json={"data_inline": _rows(df)}, headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "data_class_too_small"
    spec = _spec(
        client, headers, project, [{"id": "dt"}], validation={"drop_rare_classes": True}
    ).json()["id"]
    run, trials = _run(client, headers, spec, df)
    assert run["status"] == "succeeded"
    assert "preflight_rare_classes_dropped" in [n["code"] for n in trials["dt"]["notes"]]


def test_money_text_target_trains_as_numbers(client: TestClient):
    headers, project = _project(client)
    df = _frame()
    df["y"] = [f"${v:,.2f}" for v in 5000 + 900 * df["a"]]
    spec = _spec(client, headers, project, [{"id": "lr"}], task="regression").json()["id"]
    run, trials = _run(client, headers, spec, df)
    assert run["status"] == "succeeded", trials
    assert trials["lr"]["metrics"]["R2"] > 0.9
    assert "preflight_target_read_as_number" in [n["code"] for n in trials["lr"]["notes"]]


def test_single_cluster_result_is_flagged(client: TestClient):
    headers, project = _project(client)
    spec = _spec(client, headers, project, [{"id": "dbscan"}], task="clustering").json()["id"]
    rng = np.random.default_rng(0)
    df = pd.DataFrame(rng.normal(size=(60, 2)) * 100, columns=["a", "b"])
    _run_row, trials = _run(client, headers, spec, df)
    codes = [n["code"] for n in trials["dbscan"]["notes"]]
    assert {"result_all_noise", "result_single_cluster_noise"} & set(codes)


def test_forecast_with_repeated_dates_by_choice(client: TestClient):
    headers, project = _project(client)
    ds = pd.date_range("2018-01-01", periods=48, freq="MS").strftime("%Y-%m-%d")
    df = pd.DataFrame({"ds": ds, "y": 10 + np.arange(48.0)})
    df = pd.concat([df, df.head(2)], ignore_index=True)
    block = {"fh": 3, "fold": 2, "duplicates": "mean"}
    bad = _spec(
        client, headers, project, [{"id": "naive"}], "time_series", forecast={"fh": 3, "fold": 2}
    ).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{bad}/execute", json={"data_inline": _rows(df)}, headers=headers
    )
    assert r.status_code == 422 and r.json()["code"] == "ts_date_duplicates"
    good = _spec(
        client, headers, project, [{"id": "naive"}], "time_series", forecast=block
    ).json()["id"]
    run, trials = _run(client, headers, good, df)
    assert run["status"] == "succeeded"
    assert "preflight_duplicate_dates_merged" in [n["code"] for n in trials["naive"]["notes"]]


def _upload_csv(client, headers, df: pd.DataFrame) -> str:
    """Upload ``df``; return the dataset id."""
    from io import BytesIO

    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        files={"file": ("d.csv", BytesIO(df.to_csv(index=False).encode()), "text/csv")},
        data={"name": "d.csv"},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    ds = r.json()["id"]
    r = client.post(f"/api/v1/data-sources/{ds}/refresh", headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_execute_without_data_uses_the_pipelines_dataset(client: TestClient):
    headers, project = _project(client)
    bare = _spec(client, headers, project, [{"id": "lr"}]).json()["id"]
    r = client.post(f"/api/v1/pipeline-specs/{bare}/execute", json={}, headers=headers)
    assert r.status_code == 400
    assert r.json()["code"] == "must_supply_sklearn_dataset_data_inline_or"
    dataset = _upload_csv(client, headers, _frame())
    spec = client.post(
        f"/api/v1/projects/{project}/pipeline-specs",
        json={
            "name": "with data",
            "task": "classification",
            "target_column": "y",
            "dataset_id": dataset,
            "steps": [],
            "model_selection": {"mode": "compare", "models": [{"id": "lr"}]},
        },
        headers=headers,
    )
    assert spec.status_code == 201, spec.text
    r = client.post(f"/api/v1/pipeline-specs/{spec.json()['id']}/execute", json={}, headers=headers)
    assert r.status_code == 201, r.text


def _mostly_numbers() -> pd.DataFrame:
    df = _frame(80)
    y = np.arange(80.0) * 2 + df["a"].to_numpy()
    df["y"] = [f"{v:.2f}" for v in y]
    df.loc[[3, 10, 20, 33, 47, 52, 60, 71, 75], "y"] = "N/D"
    return df


def test_text_among_numbers_is_skipped_by_choice(client: TestClient):
    headers, project = _project(client)
    df = _mostly_numbers()
    spec = _spec(client, headers, project, [{"id": "lr"}], task="regression").json()["id"]
    url = f"/api/v1/pipeline-specs/{spec}"
    r = client.post(f"{url}/preflight", json={"data_inline": _rows(df)}, headers=headers)
    first = r.json()["issues"][0]
    assert first["code"] == "data_target_mostly_numbers" and first["severity"] == "block"
    assert first["params"]["rows"] == 9 and "N/D" in first["params"]["examples"]
    assert [f["action"] for f in first["fixes"]] == ["drop_text_targets", "pick_target"]
    r = client.post(f"{url}/execute", json={"data_inline": _rows(df)}, headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "data_target_mostly_numbers"
    chosen = _spec(
        client,
        headers,
        project,
        [{"id": "lr"}],
        task="regression",
        validation={"drop_text_target": True},
    )
    assert chosen.status_code == 201, chosen.text
    run, _trials = _run(client, headers, chosen.json()["id"], df)
    assert run["status"] == "succeeded"


def test_text_among_numbers_in_a_series_is_skipped_by_choice(client: TestClient):
    headers, project = _project(client)
    ds = pd.date_range("2018-01-01", periods=48, freq="MS").strftime("%Y-%m-%d")
    df = pd.DataFrame({"ds": ds, "y": [f"{10 + i}" for i in range(48)]})
    df.loc[[5, 12, 20, 27, 33, 40], "y"] = "N/D"
    block = {"fh": 3, "fold": 2}
    plain = _spec(client, headers, project, [{"id": "naive"}], "time_series", forecast=block)
    r = client.post(
        f"/api/v1/pipeline-specs/{plain.json()['id']}/execute",
        json={"data_inline": _rows(df)},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["code"] == "ts_target_mostly_numbers"
    chosen = _spec(
        client,
        headers,
        project,
        [{"id": "naive"}],
        "time_series",
        forecast={**block, "drop_text_target": True},
    ).json()["id"]
    run, trials = _run(client, headers, chosen, df)
    assert run["status"] == "succeeded"


def test_drop_text_target_must_be_a_boolean(client: TestClient):
    headers, project = _project(client)
    bad = _spec(
        client, headers, project, [{"id": "lr"}], task="regression",
        validation={"drop_text_target": "yes"},
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "validation_drop_text_target_must_be_boolean"
