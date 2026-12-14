"""quick_train / deploy_best / explain_run and the getting-started prompt (REST mocked with respx)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import respx
from mcp.client import Client as MCPClient

from mlflow_es_mcp import build_server, quick

from test_tools import API, CFG, call, payload

CSV = "age,plan,churned\n" + "\n".join(f"{20 + i},{'a' if i % 2 else 'b'},{i % 2}" for i in range(40))
SECRET = "pck_stdio"

TRIALS = {
    "items": [
        {
            "id": "t1", "model_id": "rf", "name": "Random Forest", "rank": 1, "status": "succeeded",
            "is_best": True, "metrics": {"Accuracy": 0.91, "AUC": 0.95}, "duration_ms": 2300,
            "recipe": {"mode": "auto", "name": "Auto", "notes": ["dropped 1 constant column"]},
        },
        {
            "id": "t2", "model_id": "lr", "name": "Logistic Regression", "rank": 2,
            "status": "succeeded", "metrics": {"Accuracy": 0.84, "AUC": 0.9}, "duration_ms": 400,
        },
        {
            "id": "t0", "model_id": "dummy", "name": "Baseline", "rank": 3, "status": "succeeded",
            "is_baseline": True, "metrics": {"Accuracy": 0.5, "AUC": 0.5}, "duration_ms": 10,
        },
    ]
}


def mock_flow(run_status: str = "succeeded") -> dict[str, respx.Route]:
    respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(200, json=[{"id": "w1", "name": "Default"}])
    )
    respx.get(f"{API}/workspaces/w1/projects").mock(return_value=httpx.Response(200, json=[]))
    routes = {
        "project": respx.post(f"{API}/workspaces/w1/projects").mock(
            return_value=httpx.Response(201, json={"id": "p1", "name": quick.QUICK_PROJECT})
        ),
        "upload": respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
            return_value=httpx.Response(
                201,
                json={
                    "id": "d1", "workspace_id": "w1", "name": "n", "kind": "csv_upload",
                    "config": {"rows": 40, "columns": [{"name": "age"}, {"name": "churned"}]},
                },
            )
        ),
        "profile": respx.get(f"{API}/data-sources/d1/profile").mock(
            return_value=httpx.Response(
                200,
                json={
                    "suggested_task": {"task": "classification", "reason": "the target has 2 values"},
                    "warnings": [{"column": "age", "message": "looks like an ID"}],
                },
            )
        ),
        "spec": respx.post(f"{API}/projects/p1/pipeline-specs").mock(
            return_value=httpx.Response(201, json={"id": "s1"})
        ),
        "execute": respx.post(f"{API}/pipeline-specs/s1/execute").mock(
            return_value=httpx.Response(201, json={"id": "r1", "status": "queued"})
        ),
    }
    respx.get(f"{API}/runs/r1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "r1", "status": run_status, "ranked_by": "Accuracy",
                "snapshot": {"task": "classification", "target": "churned"}, "duration_ms": 5000,
            },
        )
    )
    respx.get(f"{API}/runs/r1/trials").mock(return_value=httpx.Response(200, json=TRIALS))
    return routes


@respx.mock
def test_quick_train_csv_to_leaderboard():
    routes = mock_flow()
    out = payload(call(build_server(CFG), "quick_train", {"csv_text": CSV, "target": "churned"}))
    assert out["status"] == "succeeded" and out["run_id"] == "r1"
    assert out["task"] == "classification" and "2 values" in out["task_inferred_because"]
    assert out["main_metric"] == "Accuracy" and "91 of every 100" in out["main_metric_meaning"]
    assert [r["trial_id"] for r in out["leaderboard"]] == ["t1", "t2"]  # baseline excluded
    assert out["leaderboard"][0]["recipe"] == "Auto"
    assert out["leaderboard"][0]["training_seconds"] == 2.3
    assert out["beats_baseline"] is True and out["baseline"]["Accuracy"] == 0.5
    assert out["data_warnings"] == ["age: looks like an ID"]
    assert "deploy_best" in out["next"]
    spec = json.loads(routes["spec"].calls.last.request.content)
    assert spec["task"] == "classification" and spec["target_column"] == "churned"
    assert all(e["recipe"] == {"mode": "auto"} for e in spec["model_selection"]["models"])
    assert json.loads(routes["execute"].calls.last.request.content) == {"data_source_id": "d1"}
    assert SECRET not in json.dumps(out)


@respx.mock
def test_quick_train_still_running_returns_run_id():
    mock_flow(run_status="running")
    out = payload(
        call(
            build_server(CFG),
            "quick_train",
            {"csv_text": CSV, "target": "churned", "time_budget_seconds": 0},
        )
    )
    assert out["status"] == "running" and out["run_id"] == "r1"
    assert "get_run_status" in out["next"] and "leaderboard" not in out


@respx.mock
def test_quick_train_existing_dataset_and_numeric_target_is_regression():
    respx.get(f"{API}/data-sources/d7").mock(
        return_value=httpx.Response(
            200,
            json={"id": "d7", "workspace_id": "w1", "name": "x", "kind": "csv_upload",
                  "config": {"rows": 500, "columns": [{"name": "price"}, {"name": "m2"}]}},
        )
    )
    respx.get(f"{API}/data-sources/d7/profile").mock(
        return_value=httpx.Response(
            200, json={"columns": [{"name": "price", "kind": "numeric", "unique": 480}]}
        )
    )
    respx.get(f"{API}/workspaces/w1/projects").mock(
        return_value=httpx.Response(200, json=[{"id": "p9", "name": quick.QUICK_PROJECT}])
    )
    spec = respx.post(f"{API}/projects/p9/pipeline-specs").mock(
        return_value=httpx.Response(201, json={"id": "s1"})
    )
    respx.post(f"{API}/pipeline-specs/s1/execute").mock(
        return_value=httpx.Response(201, json={"id": "r2", "status": "queued"})
    )
    respx.get(f"{API}/runs/r2").mock(
        return_value=httpx.Response(200, json={"id": "r2", "status": "failed", "error": "boom"})
    )
    out = payload(
        call(
            build_server(CFG),
            "quick_train",
            {"dataset_id": "d7", "target": "price", "time_budget_seconds": 5},
        )
    )
    assert out["task"] == "regression" and "480 distinct" in out["task_inferred_because"]
    assert out["status"] == "failed" and out["error"] == "boom" and "explain_run" in out["next"]
    assert json.loads(spec.calls.last.request.content)["task"] == "regression"


@respx.mock
def test_quick_train_url_goes_through_the_injected_fetcher():
    mock_flow()
    seen = []

    def fetch(url, max_bytes, timeout):
        seen.append(url)
        return CSV.encode(), "churn.csv"

    out = payload(
        call(
            build_server(CFG, fetch=fetch),
            "quick_train",
            {"url": "https://example.com/churn.csv", "target": "churned"},
        )
    )
    assert out["status"] == "succeeded" and seen == ["https://example.com/churn.csv"]


@respx.mock
def test_quick_train_refuses_private_urls():
    respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(200, json=[{"id": "w1", "name": "Default"}])
    )
    result = call(
        build_server(CFG),
        "quick_train",
        {"url": "http://127.0.0.1:8000/secret.csv", "target": "y"},
    )
    assert result.is_error and "public" in result.content[0].text


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        ({"target": "y"}, "exactly one"),
        ({"target": "y", "csv_text": "a,b\n1,2\n", "url": "https://x/y.csv"}, "exactly one"),
        ({"target": "nope", "csv_text": CSV}, "not a column"),
        ({"target": "churned", "csv_text": "age,churned\n1,0\n2,1\n"}, "at least"),
        ({"target": "y", "csv_text": " "}, "empty"),
    ],
)
@respx.mock
def test_quick_train_rejects_bad_input_before_any_call(args, needle):
    result = call(build_server(CFG), "quick_train", args)
    assert result.is_error and needle in result.content[0].text
    assert respx.calls.call_count == 0


@respx.mock
def test_quick_train_preview_changes_nothing():
    out = payload(
        call(build_server(CFG), "quick_train", {"csv_text": CSV, "target": "churned", "preview": True})
    )
    assert out["status"] == "preview" and out["would_do"]["preparation"] == "automatic recipe"
    assert respx.calls.call_count == 0


@respx.mock
def test_explain_run_from_stored_data():
    mock_flow()
    out = payload(call(build_server(CFG), "explain_run", {"run_id": "r1"}))
    assert out["status"] == "succeeded" and out["task"] == "classification"
    assert "Random Forest" in out["summary"] and "beats guessing" in out["summary"]
    assert out["notices"] == ["dropped 1 constant column"]
    assert "deploy_best" in out["next"]
    assert all(c.request.method == "GET" for c in respx.calls)  # nothing recomputed or written


@respx.mock
def test_explain_run_unfinished_and_failed():
    respx.get(f"{API}/runs/r5").mock(
        return_value=httpx.Response(200, json={"id": "r5", "status": "running"})
    )
    respx.get(f"{API}/runs/r6").mock(
        return_value=httpx.Response(
            200, json={"id": "r6", "status": "failed", "error": "target has one class",
                       "error_code": "target_single_class"}
        )
    )
    respx.get(f"{API}/runs/r6/trials").mock(return_value=httpx.Response(200, json={"items": []}))
    server = build_server(CFG)
    assert "not finished" in payload(call(server, "explain_run", {"run_id": "r5"}))["summary"]
    failed = payload(call(server, "explain_run", {"run_id": "r6"}))
    assert "target has one class" in failed["summary"] and failed["error_code"] == "target_single_class"


@respx.mock
def test_deploy_best_returns_endpoint_example_and_snippets():
    respx.get(f"{API}/runs/r1").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "succeeded"})
    )
    respx.get(f"{API}/runs/r1/trials").mock(return_value=httpx.Response(200, json=TRIALS))
    model_block = {"name": "churn-rf", "version": 1, "algorithm": {"id": "rf", "name": "Random Forest"}}
    respx.get(f"{API}/runs/r1/trials/t1/promote-suggestion").mock(
        return_value=httpx.Response(200, json={"name": "churn-rf", "model": model_block})
    )
    promote = respx.post(f"{API}/runs/r1/trials/t1/promote").mock(
        return_value=httpx.Response(201, json={"id": "pipe1", "name": "churn-rf", "version": 1})
    )
    respx.get(f"{API}/pipelines/pipe1/deploy-suggestion").mock(
        return_value=httpx.Response(200, json={"endpoint_slug": "churn-rf", "model": model_block})
    )
    deploy = respx.post(f"{API}/pipelines/pipe1/deployments").mock(
        return_value=httpx.Response(
            201,
            json={"id": "dep1", "endpoint_slug": "churn-rf", "auth_mode": "api-key",
                  "status": "active", "model": model_block},
        )
    )
    respx.get(f"{API}/agent-tools/churn-rf").mock(
        return_value=httpx.Response(
            200,
            json={"columns": [{"name": "age", "type": "integer", "required": True}],
                  "example_request": {"rows": [{"age": 33}]}},
        )
    )
    out = payload(call(build_server(CFG), "deploy_best", {"run_id": "r1", "auth_mode": "api-key"}))
    assert promote.called and json.loads(deploy.calls.last.request.content) == {
        "endpoint_slug": "churn-rf",
        "auth_mode": "api-key",
    }
    assert out["status"] == "deployed" and out["model"]["name"] == "churn-rf"
    assert out["endpoint_url"] == "https://api.test/api/v1/deployments/churn-rf/predict"
    assert out["example_request"] == {"rows": [{"age": 33}]}
    snippets = out["snippets"]
    assert set(snippets) == {"curl", "javascript", "python"}
    assert "curl -X POST 'https://api.test/api/v1/deployments/churn-rf/predict'" in snippets["curl"]
    assert "fetch(" in snippets["javascript"] and "import requests" in snippets["python"]
    for text in snippets.values():
        assert "mlflow_es" not in text and "pycaret" not in text.lower()
    assert SECRET not in json.dumps(out)  # the key never appears in a result


@respx.mock
def test_deploy_best_refuses_unfinished_runs_and_public_mode():
    respx.get(f"{API}/runs/r1").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "running"})
    )
    server = build_server(CFG)
    result = call(server, "deploy_best", {"run_id": "r1"})
    assert result.is_error and "not succeeded" in result.content[0].text
    rejected = call(server, "deploy_best", {"run_id": "r1", "auth_mode": "public"})
    assert rejected.is_error


@respx.mock
def test_deploy_best_preview_writes_nothing():
    respx.get(f"{API}/runs/r1").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "succeeded"})
    )
    respx.get(f"{API}/runs/r1/trials").mock(return_value=httpx.Response(200, json=TRIALS))
    respx.get(f"{API}/runs/r1/trials/t1/promote-suggestion").mock(
        return_value=httpx.Response(200, json={"name": "churn-rf", "model": {"name": "churn-rf"}})
    )
    out = payload(call(build_server(CFG), "deploy_best", {"run_id": "r1", "preview": True}))
    assert out["status"] == "preview" and out["would_deploy"]["registry_name"] == "churn-rf"
    assert all(c.request.method == "GET" for c in respx.calls)


@respx.mock
def test_errors_carry_the_api_code_and_a_fix():
    respx.get(f"{API}/runs/r1").mock(
        return_value=httpx.Response(
            403,
            json={"detail": "demo accounts cannot train", "code": "demo_restricted", "params": {}},
        )
    )
    result = call(build_server(CFG), "deploy_best", {"run_id": "r1"})
    text = result.content[0].text
    assert result.is_error and "demo_restricted" in text and "Fix:" in text
    assert "demo" in text.split("Fix:")[1]


def test_getting_started_prompt_and_tool_descriptions():
    async def go():
        async with MCPClient(build_server(CFG)) as c:
            prompts = (await c.list_prompts()).prompts
            got = await c.get_prompt("getting-started", {"goal": "predict churn"})
            tools = {t.name: t for t in (await c.list_tools()).tools}
            return prompts, got, tools

    prompts, got, tools = asyncio.run(go())
    assert [p.name for p in prompts] == ["getting-started"]
    text = got.messages[0].content.text
    assert "predict churn" in text and "quick_train" in text and "deploy_best" in text
    assert all(tools[n].description for n in ("quick_train", "deploy_best", "explain_run"))
    assert "Example:" in tools["quick_train"].description
    assert tools["quick_train"].meta["mymlflow.com/scope"] == "write"
    assert tools["explain_run"].meta["mymlflow.com/scope"] == "read"
    assert "public" not in tools["deploy_best"].input_schema["properties"]["auth_mode"]["enum"]


def test_predict_url_has_no_double_slash():
    assert quick.predict_url("https://labs.mymlflow.com/", "/api/v1", "m") == (
        "https://labs.mymlflow.com/api/v1/deployments/m/predict"
    )


def test_choose_models_scales_with_data_and_budget():
    assert quick.choose_models("classification", 1_000, 90) == ["lr", "dt", "rf", "et", "knn"]
    assert "knn" not in quick.choose_models("classification", 20_000, 90)
    assert quick.choose_models("regression", 100_000, 90) == ["lr", "ridge", "dt", "rf"]
    assert quick.choose_models("classification", 1_000, 20) == ["lr", "dt", "rf"]


def test_metric_words_cover_both_directions():
    assert "right" in quick.say_metric("Accuracy", 0.9)
    assert "0 = no better" in quick.say_metric("R2", 0.5)
    assert quick.better("MAE", 1.0, 2.0) and quick.better("R2", 0.9, 0.5)


IMG_SRC = {
    "id": "i1",
    "n_images": 36,
    "classes": [{"label": "red", "count": 18}, {"label": "blue", "count": 18}],
    "warnings": [{"code": "too_few_per_class"}],
    "features": None,
}


def mock_images(feat_states: list[dict], run_status: str = "succeeded") -> dict[str, respx.Route]:
    states = [{**IMG_SRC, "features": s} for s in feat_states]
    get = respx.get(f"{API}/image-sources/i1").mock(
        side_effect=[httpx.Response(200, json=x) for x in states] + [httpx.Response(200, json=states[-1])] * 20
    )
    start = respx.post(f"{API}/image-sources/i1/features").mock(
        return_value=httpx.Response(202, json={"job_id": "j1"})
    )
    train = respx.post(f"{API}/image-sources/i1/train").mock(
        return_value=httpx.Response(201, json={"run_id": "r1", "project_id": "p1"})
    )
    respx.get(f"{API}/runs/r1").mock(
        return_value=httpx.Response(
            200, json={"id": "r1", "status": run_status, "ranked_by": "Accuracy"}
        )
    )
    respx.get(f"{API}/runs/r1/trials").mock(return_value=httpx.Response(200, json=TRIALS))
    return {"get": get, "start": start, "train": train}


@respx.mock
def test_quick_train_image_source_prepares_trains_and_ranks():
    routes = mock_images([{"status": "ready"}])
    out = payload(call(build_server(CFG), "quick_train", {"image_source_id": "i1"}))
    assert out["status"] == "succeeded" and out["run_id"] == "r1"
    assert out["images"] == 36 and out["classes"] == {"red": 18, "blue": 18}
    assert out["data_warnings"] == ["too_few_per_class"]
    assert [r["trial_id"] for r in out["leaderboard"]] == ["t1", "t2"]
    assert not routes["start"].called and routes["train"].called  # features were already ready


@respx.mock
def test_quick_train_image_source_starts_the_features_and_reports_progress():
    routes = mock_images([{"status": "running", "done": 10, "total": 36}])
    out = payload(
        call(build_server(CFG), "quick_train", {"image_source_id": "i1", "time_budget_seconds": 0})
    )
    assert out["status"] == "preparing_images" and out["progress"]["done"] == 10
    assert "again" in out["next"] and not routes["train"].called
    assert not routes["start"].called  # already running: not started twice


@respx.mock
def test_quick_train_image_source_starts_features_when_missing():
    routes = mock_images([{"status": "ready"}])
    respx.get(f"{API}/image-sources/i1").mock(
        side_effect=[
            httpx.Response(200, json=IMG_SRC),  # first look: no features
            httpx.Response(200, json={**IMG_SRC, "features": {"status": "ready"}}),
        ]
        * 5
    )
    out = payload(call(build_server(CFG), "quick_train", {"image_source_id": "i1"}))
    assert routes["start"].called and out["status"] == "succeeded"


@respx.mock
def test_quick_train_image_source_preview_and_exclusive_inputs():
    respx.get(f"{API}/image-sources/i1").mock(return_value=httpx.Response(200, json=IMG_SRC))
    out = payload(call(build_server(CFG), "quick_train", {"image_source_id": "i1", "preview": True}))
    assert out["status"] == "preview" and out["would_do"]["images"] == 36
    both = call(
        build_server(CFG), "quick_train", {"image_source_id": "i1", "csv_text": CSV, "target": "y"}
    )
    assert both.is_error and "exactly one" in both.content[0].text
    no_target = call(build_server(CFG), "quick_train", {"csv_text": CSV})
    assert no_target.is_error and "target is required" in no_target.content[0].text
