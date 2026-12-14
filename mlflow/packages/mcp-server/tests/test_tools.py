"""MCP tool surface over the in-memory transport, platform API mocked with respx."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
import respx
from mcp.client import Client as MCPClient

from mlflow_es_mcp import ServerConfig, build_server
from mlflow_es_mcp.results import DATA_NOTICE, MAX_RESULT_CHARS, finish
from mlflow_es_mcp.safe_fetch import UnsafeURLError, check_url

BASE = "https://api.test"
API = f"{BASE}/api/v1"
CFG = ServerConfig(base_url=BASE, api_key="pck_stdio", extra_client_kwargs={"max_retries": 0})

READ_ONLY = {
    "list_workspaces",
    "my_permissions",
    "list_pipelines",
    "list_runs",
    "list_models",
    "list_uploaded_models",
    "list_connections",
    "browse_connection",
    "list_projects",
    "list_datasets",
    "describe_dataset",
    "check_dataset",
    "get_run_status",
    "get_leaderboard",
    "get_drift_report",
    "get_model_validation",
    "get_reason_codes",
    "get_run_reproducibility",
    "get_cost_summary",
    "get_run_cost",
    "get_deployment_cost",
    "explain_run",
    "list_prediction_schedules",
    "list_action_rules",
    "list_evidence_packs",
    "get_uplift_options",
    "get_fairness_summary",
    "get_automl_insights",
    "get_model_blueprint",
    "get_automl_search_log",
    "get_model_documentation",
    "analyze_customers",
    "get_new_data_check",
    "list_metric_definitions",
    "get_metric_definition",
    "list_validation_reports",
    "get_validation_report",
    "list_foundation_models",
    "list_finetune_jobs",
    "list_labeling_projects",
    "get_labeling_progress",
    "list_validation_suites",
    "get_validation_run",
    "list_dataset_versions",
    "get_lineage_impact",
    "list_feature_views",
    "get_feature_view",
    "get_online_features",
    "get_feature_store_backends",
    "list_feature_streams",
    "list_feature_transforms",
    "list_quarantined_rows",
    "get_training_set_sql",
    "list_prompts",
    "get_prompt",
    "list_traces",
    "get_trace",
    "list_rag_pipelines",
    "get_rag_pipeline",
    "query_rag_pipeline",
    "list_rag_runs",
    "get_rag_run",
    "get_guardrails",
    "list_guardrail_events",
    "list_sessions",
    "get_session",
    "get_tool_metrics",
    "list_training_jobs",
    "get_training_job",
    "list_compute_pools",
    "get_compute_usage",
    "list_model_packages",
    "list_training_environments",
    "list_environment_builds",
    "get_training_registry",
    "tracking_search_runs",
    "tracking_get_run",
    "tracking_metric_history",
    "tracking_compare_runs",
    "tracking_list_experiments",
    "tracking_list_reports",
    "tracking_list_dashboards",
    "tracking_list_alert_events",
    "list_optimization_studies",
    "get_optimization_study",
    "list_custom_metrics",
    "list_custom_estimators",
    "get_neural_networks_status",
    "list_vision_finetunes",
    "get_serving_status",
    "list_deploy_targets",
    "list_target_deployments",
    "get_target_deployment",
    "list_gpu_pools",
    "list_stream_consumers",
    "get_async_prediction",
    "get_model_monitor",
    "list_monitor_windows",
    "list_monitor_alerts",
    "get_rai_overview",
    "get_rai_scorecard",
    "list_prediction_explanations",
    "list_dag_pipelines",
    "get_dag_pipeline",
    "list_dag_pipeline_runs",
    "get_dag_pipeline_run",
    "list_notebook_servers",
    "get_notebook_server_connect",
    "list_notebook_runs",
    "get_notebook_run",
    "get_online_evaluation",
    "describe_large_data",
    "list_model_aliases",
    "list_model_transfers",
    "get_column_lineage",
    "get_column_impact",
    "get_cross_workspace_lineage",
    "get_openlineage_events",
    "list_registry_ci_links",
    "list_catalog_connections",
    "list_audit_sinks",
    "list_model_comments",
    "list_deployment_comments",
    "list_published_agents",  # agents-ship
}
#: agents-ship: asking a published agent (an ``agent`` / ``llm`` / ``write`` key).
AGENT_TOOLS = {"ask_agent"}
PREDICT_LOOKUPS = {"list_deployments", "describe_deployment"}
REQUIRES_CONFIRM = {
    "start_training_run",
    "register_model",
    "deploy_model",
    "create_prediction_schedule",
    "run_prediction_schedule",
    "test_action_rule",
    "run_dag_pipeline",
}
#: The one-call developer path (act directly; preview=true describes without changing).
DEV_PATH = {"quick_train", "deploy_best", "check_fairness", "check_model_on_new_data"}


def call(server, name: str, args: dict[str, Any] | None = None):
    async def go():
        async with MCPClient(server) as c:
            return await c.call_tool(name, args or {})

    return asyncio.run(go())


def payload(result) -> dict[str, Any]:
    assert not result.is_error, result.content
    return result.structured_content or json.loads(result.content[0].text)


def test_tool_catalogue_and_annotations():
    async def go():
        async with MCPClient(build_server(CFG)) as c:
            return (await c.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(go())}
    lookups = READ_ONLY | PREDICT_LOOKUPS
    assert set(tools) == lookups | REQUIRES_CONFIRM | DEV_PATH | AGENT_TOOLS | {"upload_dataset", "predict"}
    for name, tool in tools.items():
        assert tool.description and tool.input_schema["type"] == "object"
        assert "ctx" not in tool.input_schema["properties"]
        assert tool.annotations.read_only_hint is (name in lookups), name
    for name in REQUIRES_CONFIRM:
        assert "confirm" in tools[name].input_schema["properties"]
        assert tools[name].annotations.idempotent_hint is False
    assert tools["start_training_run"].meta["mymlflow.com/costly"] is True
    scopes = {name: t.meta["mymlflow.com/scope"] for name, t in tools.items()}
    assert {n for n, sc in scopes.items() if sc == "read"} == READ_ONLY
    assert {n for n, sc in scopes.items() if sc == "predict"} == PREDICT_LOOKUPS | {"predict"}
    # Nothing destructive, and no tool can open an endpoint to the world.
    assert not [n for n in tools if n.startswith(("delete", "remove", "revoke"))]
    modes = tools["deploy_model"].input_schema["properties"]["auth_mode"]["enum"]
    assert modes == ["workspace", "api-key"]
    assert {n for n, sc in scopes.items() if sc == "write"} == (
        REQUIRES_CONFIRM | DEV_PATH | {"upload_dataset"}
    )


@respx.mock
def test_list_projects_uses_stdio_key():
    ws = respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(200, json=[{"id": "w1", "name": "Default"}])
    )
    respx.get(f"{API}/workspaces/w1/projects").mock(
        return_value=httpx.Response(200, json=[{"id": "p1", "name": "Churn", "my_role": "owner"}])
    )
    out = payload(call(build_server(CFG), "list_projects"))
    assert out["workspaces"][0]["projects"] == [
        {"project_id": "p1", "name": "Churn", "role": "owner"}
    ]
    assert ws.calls.last.request.headers["x-api-key"] == "pck_stdio"


@respx.mock
def test_costly_tools_preview_without_confirm():
    server = build_server(CFG)
    out = payload(
        call(
            server,
            "start_training_run",
            {"project_id": "p1", "dataset_id": "d1", "target": "y", "fold_strategy": "kfold"},
        )
    )
    assert out["status"] == "preview" and out["would_start"]["fold_strategy"] == "kfold"
    assert respx.calls.call_count == 0  # training preview reaches nothing


@respx.mock
def test_deploy_preview_reads_pipeline_and_slug_but_writes_nothing():
    respx.get(f"{API}/pipelines/pi").mock(
        return_value=httpx.Response(
            200, json={"id": "pi", "workspace_id": "w1", "name": "churn", "version": 3}
        )
    )
    respx.get(f"{API}/workspaces/w1/deployments").mock(
        return_value=httpx.Response(200, json=[{"id": "d0", "endpoint_slug": "taken-v1"}])
    )
    server = build_server(CFG)
    out = payload(
        call(
            server,
            "deploy_model",
            {"pipeline_id": "pi", "endpoint_slug": "x-v1", "auth_mode": "api-key"},
        )
    )
    assert out["status"] == "preview"
    assert out["would_deploy"]["model"] == {"name": "churn", "version": 3}
    assert out["would_deploy"]["slug_available"] is True
    taken = payload(
        call(server, "deploy_model", {"pipeline_id": "pi", "endpoint_slug": "taken-v1"})
    )
    assert taken["would_deploy"]["slug_available"] is False
    assert all(c.request.method == "GET" for c in respx.calls)


@respx.mock
def test_deploy_preview_unknown_pipeline_is_an_error():
    respx.get(f"{API}/pipelines/nope").mock(
        return_value=httpx.Response(404, json={"detail": "pipeline not found"})
    )
    result = call(
        build_server(CFG), "deploy_model", {"pipeline_id": "nope", "endpoint_slug": "x-v1"}
    )
    assert result.is_error and "pipeline not found" in result.content[0].text


@respx.mock
def test_server_errors_are_not_echoed_to_the_model():
    respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(500, text="Traceback (most recent call last): secret path")
    )
    result = call(build_server(CFG), "list_projects")
    assert result.is_error
    text = result.content[0].text
    assert "Traceback" not in text and "secret" not in text and "500" in text


@respx.mock
def test_start_training_run_with_confirm():
    exp = respx.post(f"{API}/projects/p1/experiments").mock(
        return_value=httpx.Response(201, json={"id": "e1"})
    )
    respx.post(f"{API}/experiments/e1/runs").mock(
        return_value=httpx.Response(
            202, json={"id": "r1", "experiment_id": "e1", "status": "queued"}
        )
    )
    out = payload(
        call(
            build_server(CFG),
            "start_training_run",
            {
                "project_id": "p1",
                "dataset_id": "d1",
                "target": "y",
                "task": "regression",
                "fold": 4,
                "setup_options": {"train_size": 0.8},
                "confirm": True,
            },
        )
    )
    assert out == {
        "data_notice": DATA_NOTICE,
        "status": "queued",
        "run_id": "r1",
        "experiment_id": "e1",
        "next": out["next"],
    }
    body = json.loads(exp.calls.last.request.content)
    assert body["task"] == "regression"
    assert body["setup_params"] == {"fold": 4, "train_size": 0.8}


@respx.mock
def test_register_defaults_to_best_trial_and_status_leaderboard():
    trials = {
        "items": [
            {"id": "t1", "model_id": "lr", "rank": 1, "status": "succeeded", "is_best": True},
            {"id": "t2", "model_id": "rf", "rank": 2, "status": "succeeded"},
            {"id": "t3", "model_id": "svm", "status": "running"},
        ]
    }
    respx.get(f"{API}/runs/r1/trials").mock(return_value=httpx.Response(200, json=trials))
    respx.get(f"{API}/runs/r1").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "running"})
    )
    promote = respx.post(f"{API}/runs/r1/trials/t1/promote").mock(
        return_value=httpx.Response(201, json={"id": "pipe1", "name": "m", "version": 2})
    )
    server = build_server(CFG)
    status = payload(call(server, "get_run_status", {"run_id": "r1"}))
    assert status["trials_by_status"] == {"succeeded": 2, "running": 1}
    assert status["is_finished"] is False
    board = payload(call(server, "get_leaderboard", {"run_id": "r1"}))
    assert board["best_trial_id"] == "t1" and [t["trial_id"] for t in board["trials"]] == [
        "t1",
        "t2",
    ]
    out = payload(call(server, "register_model", {"run_id": "r1", "name": "m", "confirm": True}))
    assert out["pipeline_id"] == "pipe1" and out["version"] == 2
    assert promote.called


@respx.mock
def test_api_errors_become_tool_errors():
    respx.post(f"{API}/deployments/nope/predict").mock(
        return_value=httpx.Response(404, json={"detail": "deployment not found"})
    )
    result = call(build_server(CFG), "predict", {"endpoint_slug": "nope", "rows": [{"x": 1}]})
    assert result.is_error
    assert "deployment not found" in result.content[0].text


@respx.mock
def test_predict_and_drift():
    respx.post(f"{API}/deployments/m-v1/predict").mock(
        return_value=httpx.Response(200, json={"predictions": [0, 1], "latency_ms": 2})
    )
    respx.get(f"{API}/deployments/dep1/drift-reports").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "dr2",
                    "drift_score": 0.31,
                    "drift_status": "high",
                    "feature_drift_json": {},
                },
                {"id": "dr1", "drift_score": 0.05, "drift_status": "none"},
            ],
        )
    )
    server = build_server(CFG)
    out = payload(call(server, "predict", {"endpoint_slug": "m-v1", "rows": [{"a": 1}, {"a": 2}]}))
    assert out["predictions"] == [0, 1]
    drift = payload(call(server, "get_drift_report", {"deployment_id": "dep1"}))
    assert drift["latest"]["report_id"] == "dr2" and len(drift["history"]) == 2


@respx.mock
def test_get_model_validation_summarises_status_findings_and_override():
    respx.get(f"{API}/deployments/dep1/validation").mock(
        return_value=httpx.Response(
            200,
            json={
                "endpoint_slug": "scoring-v1",
                "required": True,
                "status": "approved_conditions",
                "override": {"reason": "fraud spike", "by": {"name": "Boss"}},
                "validation": {
                    "decided_by": {"name": "Val"},
                    "decided_at": "2026-12-09T10:00:00+00:00",
                    "rationale": "ok with a plan",
                    "counts": {"findings": 2, "open": 1, "open_high": 0},
                    "chain_ok": True,
                    "findings": [
                        {"seq": 1, "severity": "medium", "text": "PSI", "status": "open"},
                        {"seq": 2, "severity": "low", "text": "docs", "status": "closed"},
                    ],
                },
            },
        )
    )
    out = payload(call(build_server(CFG), "get_model_validation", {"deployment_id": "dep1"}))
    assert out["status"] == "approved_conditions" and out["validated_by"] == "Val"
    assert [f["seq"] for f in out["open_findings"]] == [1]
    assert out["emergency_override"]["reason"] == "fraud spike" and out["evidence_chain_ok"] is True


@respx.mock
def test_get_reason_codes_is_a_read_only_lookup():
    respx.get(f"{API}/deployments/dep1/reason-codes").mock(
        return_value=httpx.Response(
            200,
            json={
                "saved": True,
                "enabled": True,
                "top_n": 4,
                "entries": [{"code": "R01", "features": ["debt_ratio"], "allowed": True}],
                "features": ["debt_ratio"],
                "importance": {"debt_ratio": 0.4},
            },
        )
    )
    server = build_server(CFG)
    out = payload(call(server, "get_reason_codes", {"deployment_id": "dep1"}))
    assert out["enabled"] is True and out["entries"][0]["code"] == "R01"
    assert "importance" not in out


@respx.mock
def test_upload_inline_csv_and_source_validation():
    route = respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
        return_value=httpx.Response(
            201, json={"id": "d9", "name": "t", "kind": "csv_upload", "config": {"rows": 1}}
        )
    )
    server = build_server(CFG)
    out = payload(
        call(server, "upload_dataset", {"workspace_id": "w1", "name": "t", "csv_text": "a\n1\n"})
    )
    assert out["dataset_id"] == "d9" and b'filename="t.csv"' in route.calls.last.request.content
    both = call(
        server,
        "upload_dataset",
        {"workspace_id": "w1", "name": "t", "csv_text": "a", "url": "https://x/y.csv"},
    )
    assert both.is_error and "exactly one" in both.content[0].text


def test_url_upload_uses_injected_fetcher():
    seen = []

    def fetch(url, max_bytes, timeout):
        seen.append(url)
        return b"a\n1\n", "y.csv"

    with respx.mock:
        respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
            return_value=httpx.Response(201, json={"id": "d1", "name": "y"})
        )
        out = payload(
            call(
                build_server(CFG, fetch=fetch),
                "upload_dataset",
                {"workspace_id": "w1", "name": "y", "url": "https://example.com/y.csv"},
            )
        )
    assert out["dataset_id"] == "d1" and seen == ["https://example.com/y.csv"]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x.csv",
        "http://169.254.169.254/latest",
        "http://[::1]/a",
        "file:///etc/passwd",
    ],
)
def test_safe_fetch_refuses_private_targets(url):
    with pytest.raises(UnsafeURLError):
        check_url(url)


def test_url_upload_refuses_loopback_by_default():
    result = call(
        build_server(CFG),
        "upload_dataset",
        {"workspace_id": "w1", "name": "y", "url": "http://localhost:8020/api/v1/admin"},
    )
    assert result.is_error and "non-public" in result.content[0].text
    assert "127.0.0.1" not in result.content[0].text and "::1" not in result.content[0].text


def test_stdio_without_key_is_a_clear_error():
    server = build_server(ServerConfig(base_url=BASE, api_key=None))
    result = call(server, "list_projects")
    assert result.is_error and "MLFLOW_ES_API_KEY" in result.content[0].text


@respx.mock
def test_listing_tools_trim_and_count():
    respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(200, json=[{"id": "w1", "name": "Default"}])
    )
    respx.get(f"{API}/projects/p1/pipeline-specs").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": "s1", "name": "A", "version": 2, "steps": [{"type": "impute", "x": 1}]},
                {"id": "s2", "name": "B", "version": 1, "steps": []},
            ],
        )
    )
    runs = respx.get(f"{API}/projects/p1/runs").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [{"id": "r1", "status": "succeeded", "best_model_name": "LR"}],
                "total": 7,
            },
        )
    )
    respx.get(f"{API}/workspaces/w1/pipelines").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "pi1",
                    "name": "churn",
                    "version": 3,
                    "stored_path": "s3://secret/location",
                    "registered_model_version_id": "v3",
                },
                {"id": "pi0", "name": "churn", "version": 2},
            ],
        )
    )
    respx.get(f"{API}/workspaces/w1/registered-models").mock(
        return_value=httpx.Response(200, json=[{"id": "m", "current_version_id": "v3"}])
    )
    server = build_server(CFG)
    ws = payload(call(server, "list_workspaces"))
    assert ws["workspaces"] == [{"workspace_id": "w1", "name": "Default"}]
    specs = payload(call(server, "list_pipelines", {"project_id": "p1", "limit": 1}))
    assert specs["total"] == 2 and specs["truncated"] is True
    assert specs["pipelines"][0]["steps"] == ["impute"]
    out = payload(call(server, "list_runs", {"project_id": "p1", "status": "succeeded"}))
    assert out["runs"][0]["run_id"] == "r1" and out["total"] == 7 and out["truncated"] is True
    assert runs.calls.last.request.url.params["status"] == "succeeded"
    models = payload(call(server, "list_models", {"workspace_id": "w1"}))
    assert [m["in_production"] for m in models["models"]] == [True, False]
    assert "s3://" not in json.dumps(models)


@respx.mock
def test_deployment_discovery():
    tools = respx.get(f"{API}/agent-tools").mock(
        return_value=httpx.Response(200, json=[{"slug": "churn-v1", "title": "churn"}])
    )
    respx.get(f"{API}/agent-tools/churn-v1").mock(
        return_value=httpx.Response(
            200,
            json={
                "slug": "churn-v1",
                "columns": [
                    {"name": f"c{i}", "type": "number", "required": i == 250} for i in range(251)
                ],
                "example_request": {"rows": [{"c250": 1}]},
            },
        )
    )
    server = build_server(CFG)
    out = payload(call(server, "list_deployments", {"workspace_id": "w1"}))
    assert out["deployments"][0]["slug"] == "churn-v1"
    assert tools.calls.last.request.url.params["workspace_id"] == "w1"
    d = payload(call(server, "describe_deployment", {"endpoint_slug": "churn-v1"}))
    assert d["columns"][0]["name"] == "c250" and d["columns_truncated"] is True


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("describe_dataset", {"dataset_id": "../admin/users"}),
        ("check_dataset", {"dataset_id": "../admin/users"}),
        ("list_projects", {"workspace_id": "w1/projects?x="}),
        ("describe_deployment", {"endpoint_slug": "a/../../auth/me"}),
        ("predict", {"endpoint_slug": "../x", "rows": [{"a": 1}]}),
        ("get_run_status", {"run_id": "r1/cancel"}),
    ],
)
@respx.mock
def test_ids_cannot_escape_their_route(tool, args):
    result = call(build_server(CFG), tool, args)
    assert result.is_error
    assert respx.calls.call_count == 0


@respx.mock
def test_results_are_labelled_cleaned_and_bounded():
    hidden = "churn\u202e\U000e0041\x07" + "x" * 900
    respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(200, json=[{"id": "w1", "name": hidden}])
    )
    result = call(build_server(CFG), "list_workspaces")
    out = payload(result)
    assert out["data_notice"] == DATA_NOTICE
    assert list(json.loads(result.content[0].text))[0] == "data_notice"
    name = out["workspaces"][0]["name"]
    assert name.startswith("churnxxx") and name.endswith("[truncated]") and len(name) < 600
    with pytest.raises(Exception, match="too large"):
        finish({"rows": ["y" * 400] * (MAX_RESULT_CHARS // 400 + 1)})


def test_predict_row_limit_is_in_the_schema_and_enforced():
    result = call(
        build_server(CFG), "predict", {"endpoint_slug": "m-v1", "rows": [{"a": 1}] * 1001}
    )
    assert result.is_error


def test_downloads_are_capped():
    import threading

    from mlflow_es_mcp import server as srv

    release = threading.Event()
    started = threading.Semaphore(0)

    def slow(url, max_bytes, timeout):
        started.release()
        release.wait(10)
        return b"a\n1\n", "y.csv"

    server = build_server(CFG, fetch=slow)
    args = {"workspace_id": "w1", "name": "y", "url": "https://example.com/y.csv"}

    async def go():
        import anyio

        async with MCPClient(server) as c:
            refused = []

            async def one():
                r = await c.call_tool("upload_dataset", args)
                refused.append(r)

            async with anyio.create_task_group() as tg:
                for _ in range(srv.MAX_CONCURRENT_DOWNLOADS):
                    tg.start_soon(one)
                for _ in range(srv.MAX_CONCURRENT_DOWNLOADS):
                    await anyio.to_thread.run_sync(started.acquire)
                extra = await c.call_tool("upload_dataset", args)
                release.set()
            return extra

    with respx.mock:
        respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
            return_value=httpx.Response(201, json={"id": "d1", "name": "y"})
        )
        extra = asyncio.run(go())
    assert extra.is_error and "too many downloads" in extra.content[0].text


@respx.mock
def test_calls_identify_the_server_in_the_user_agent():
    route = respx.get(f"{API}/workspaces").mock(return_value=httpx.Response(200, json=[]))
    payload(call(build_server(CFG), "list_workspaces"))
    assert route.calls.last.request.headers["user-agent"].startswith("mlflow-es-mcp/")


MODEL = {
    "name": "churn-lr-auto",
    "version": 1,
    "algorithm": {"id": "lr", "name": "Logistic Regression"},
    "recipe": {"mode": "auto", "variant_id": None, "name": "Auto"},
    "trial_id": "t1",
    "run_id": "r1",
}


@respx.mock
def test_deploy_preview_proposes_a_slug_that_names_the_model():
    respx.get(f"{API}/pipelines/pi").mock(
        return_value=httpx.Response(
            200, json={"id": "pi", "workspace_id": "w1", "name": "churn-lr-auto", "version": 1}
        )
    )
    respx.get(f"{API}/workspaces/w1/deployments").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{API}/pipelines/pi/deploy-suggestion").mock(
        return_value=httpx.Response(200, json={"endpoint_slug": "churn-lr-auto", "model": MODEL})
    )
    out = payload(call(build_server(CFG), "deploy_model", {"pipeline_id": "pi", "endpoint_slug": "x-v1"}))
    assert out["would_deploy"]["suggested_slug"] == "churn-lr-auto"
    assert out["would_deploy"]["serves"]["algorithm"]["id"] == "lr"


@respx.mock
def test_predict_returns_the_model_that_answered():
    respx.post(f"{API}/deployments/m-v1/predict").mock(
        return_value=httpx.Response(200, json={"predictions": [0], "latency_ms": 2, "model": MODEL})
    )
    out = payload(call(build_server(CFG), "predict", {"endpoint_slug": "m-v1", "rows": [{"a": 1}]}))
    assert out["model"]["recipe"]["mode"] == "auto" and out["model"]["trial_id"] == "t1"


@respx.mock
def test_prediction_schedule_tools():
    listing = respx.get(f"{API}/deployments/d1/prediction-schedules").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "s1",
                        "name": "Risk",
                        "enabled": True,
                        "timetable": {"frequency": "weekly"},
                        "timezone": "UTC",
                        "data_source_name": "customers",
                        "next_run_at": None,
                        "last_status": "succeeded",
                        "last_run": {"summary": {"rows_in": 3}},
                        "link": {"enabled": True},
                    }
                ]
            },
        )
    )
    out = payload(call(build_server(CFG), "list_prediction_schedules", {"deployment_id": "d1"}))
    assert listing.called
    assert out["schedules"][0]["schedule_id"] == "s1"
    assert out["schedules"][0]["private_link"] is True

    created = respx.post(f"{API}/deployments/d1/prediction-schedules").mock(
        return_value=httpx.Response(201, json={"id": "s2", "next_run_at": "2026-12-07T08:00:00Z"})
    )
    args = {
        "deployment_id": "d1",
        "dataset_id": "ds1",
        "name": "Risk",
        "filter_column": "probability_churn",
        "filter_min": 0.7,
        "top_n": 50,
    }
    preview = payload(call(build_server(CFG), "create_prediction_schedule", args))
    assert preview["status"] == "preview"
    assert not created.called
    assert preview["would_create"]["output"]["filters"][0]["value"] == 0.7
    done = payload(call(build_server(CFG), "create_prediction_schedule", {**args, "confirm": True}))
    assert done["status"] == "created"
    assert created.called

    run = respx.post(f"{API}/prediction-schedules/s2/run-now").mock(
        return_value=httpx.Response(202, json={"id": "r1", "status": "queued"})
    )
    asked = payload(call(build_server(CFG), "run_prediction_schedule", {"schedule_id": "s2"}))
    assert asked["status"] == "preview"
    assert not run.called
    ran = payload(
        call(build_server(CFG), "run_prediction_schedule", {"schedule_id": "s2", "confirm": True})
    )
    assert ran["run_id"] == "r1"
    assert run.called


@respx.mock
def test_action_rules_list_and_confirmed_test():
    listing = respx.get(f"{API}/deployments/d1/action-rules").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "r1",
                        "name": "Churn",
                        "enabled": True,
                        "trigger": "prediction.completed",
                        "condition": {"column": "p"},
                        "destination": {"id": "x", "name": "Sales", "kind": "slack"},
                        "last_status": "sent",
                        "url": "must not leak",
                    }
                ]
            },
        )
    )
    out = payload(call(build_server(CFG), "list_action_rules", {"deployment_id": "d1"}))
    assert listing.called and out["rules"][0]["rule_id"] == "r1"
    assert "must not leak" not in json.dumps(out)
    sent = respx.post(f"{API}/action-rules/r1/test").mock(
        return_value=httpx.Response(200, json={"status": "sent", "attempts": 1, "error_code": None})
    )
    asked = payload(call(build_server(CFG), "test_action_rule", {"rule_id": "r1"}))
    assert asked["status"] == "preview" and not sent.called
    done = payload(call(build_server(CFG), "test_action_rule", {"rule_id": "r1", "confirm": True}))
    assert done["status"] == "sent" and sent.called


@respx.mock
def test_metric_definition_tools_are_read_only_and_trimmed():
    row = {
        "id": "m1",
        "slug": "net_sales",
        "name": "Net sales",
        "status": "approved",
        "approved_version": 2,
        "approved_by": "Ana",
        "data_source_id": "d1",
        "formula_text": "sum of total - tax",
        "spec": {
            "aggregation": "sum",
            "unit": "money",
            "currency": "EUR",
            "synonyms": {"en": ["sales"], "es": ["ventas"]},
            "filters": [{"column": "counts_as_sale", "op": "eq", "value": True}],
        },
        "versions": [{"version": 1, "status": "superseded"}, {"version": 2, "status": "approved"}],
    }
    listing = respx.get(f"{API}/workspaces/w1/metric-definitions").mock(
        return_value=httpx.Response(200, json={"items": [row]})
    )
    out = payload(call(build_server(CFG), "list_metric_definitions", {"workspace_id": "w1"}))
    assert listing.calls.last.request.url.params["status"] == "approved"
    assert out["metrics"][0]["slug"] == "net_sales" and out["metrics"][0]["approved_by"] == "Ana"
    assert "spec" not in out["metrics"][0]
    respx.get(f"{API}/metric-definitions/m1").mock(return_value=httpx.Response(200, json=row))
    one = payload(call(build_server(CFG), "get_metric_definition", {"metric_id": "m1"}))
    assert one["spec"]["filters"][0]["column"] == "counts_as_sale" and len(one["versions"]) == 2


@respx.mock
def test_list_evidence_packs_summarises_without_leaking_paths():
    listing = respx.get(f"{API}/deployments/d1/evidence-packs").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "p1",
                    "status": "succeeded",
                    "period_start": "2026-09-01T00:00:00Z",
                    "period_end": "2026-12-01T00:00:00Z",
                    "created_at": "2026-12-01T00:00:00Z",
                    "size_bytes": 1234,
                    "sha256": "a" * 64,
                    "key_id": "0123456789abcdef",
                    "file_count": 12,
                    "stored_path": "/srv/must-not-leak.zip",
                    "providers": [{"provider": "identity"}],
                }
            ],
        )
    )
    out = payload(call(build_server(CFG), "list_evidence_packs", {"deployment_id": "d1"}))
    assert listing.called and out["packs"][0]["pack_id"] == "p1" and out["packs"][0]["key_id"]
    assert "must-not-leak" not in json.dumps(out)


@respx.mock
def test_check_fairness_posts_columns_and_summarises():
    route = respx.post(f"{API}/runs/r1/trials/t1/fairness").mock(
        return_value=httpx.Response(
            200,
            json={
                "task": "classification",
                "positive_class": "yes",
                "rows_scored": 300,
                "attributes": [
                    {
                        "column": "sex",
                        "overall": "review",
                        "groups": [{"value": "F", "n": 120, "selection_rate": 0.3, "small": False}],
                        "disparities": {
                            "demographic_parity_difference": {"value": 0.15, "verdict": "review"}
                        },
                        "warnings": [{"kind": "proxies", "params": {}}],
                        "proxies": [{"column": "job"}],
                        "mitigations": [{"kind": "remove_proxies"}],
                    }
                ],
            },
        )
    )
    out = payload(
        call(
            build_server(CFG),
            "check_fairness",
            {"run_id": "r1", "trial_id": "t1", "columns": ["sex"], "positive_class": "yes"},
        )
    )
    sent = json.loads(route.calls.last.request.content)
    assert sent == {"columns": [{"column": "sex"}], "positive_class": "yes"}
    a = out["attributes"][0]
    assert a["overall"] == "review" and a["proxy_columns"] == ["job"]
    assert a["measures"]["demographic_parity_difference"]["verdict"] == "review"
    assert "AI Act" in out["note"]


@respx.mock
def test_check_dataset_returns_findings_with_fixes_and_passes_the_target():
    route = respx.get(f"{API}/data-sources/d1/doctor").mock(
        return_value=httpx.Response(
            200,
            json={
                "target": "y",
                "task": "classification",
                "rows": 300,
                "counts": {"blocker": 1, "warning": 0, "info": 0},
                "truncated": False,
                "findings": [
                    {
                        "key": "target_leak:leak",
                        "code": "target_leak",
                        "severity": "blocker",
                        "columns": ["leak"],
                        "params": {"examples": {"leak": ["secret-cell-value"]}},
                        "message": "'leak' gives away the answer in 'y'.",
                        "why": "It was probably made from the answer.",
                        "fixes": [{"action": "drop_columns", "params": {"columns": ["leak"]}}],
                        "dismissed": None,
                    }
                ],
            },
        )
    )
    out = payload(call(build_server(CFG), "check_dataset", {"dataset_id": "d1", "target_column": "y"}))
    assert route.calls.last.request.url.params["target_column"] == "y"
    assert out["counts"]["blocker"] == 1
    (finding,) = out["findings"]
    assert finding["severity"] == "blocker" and finding["fixes"][0]["action"] == "drop_columns"
    assert "secret-cell-value" not in json.dumps(out)


@respx.mock
def test_get_fairness_summary_is_a_read_only_get():
    route = respx.get(f"{API}/runs/r1/trials/t1/fairness/summary").mock(
        return_value=httpx.Response(
            200, json={"schema": "mymlflow.fairness.summary", "schema_version": 1, "status": "flag", "flags": []}
        )
    )
    out = payload(call(build_server(CFG), "get_fairness_summary", {"run_id": "r1", "trial_id": "t1"}))
    assert route.called and route.calls.last.request.method == "GET"
    assert out["schema"] == "mymlflow.fairness.summary" and out["status"] == "flag"
    bad = call(build_server(CFG), "get_fairness_summary", {"run_id": "../x", "trial_id": "t1"})
    assert bad.is_error

@respx.mock
def test_get_uplift_options_is_a_read_only_get():
    route = respx.get(f"{API}/runs/r1/uplift").mock(
        return_value=httpx.Response(
            200,
            json={
                "task": "classification",
                "target": "bought",
                "candidates": [{"column": "discount", "values": ["0", "1"], "suggested_treated": "1"}],
                "limits": {"min_group_rows": 100},
                "classes": ["no", "yes"],
                "default_positive_class": "yes",
            },
        )
    )
    out = payload(call(build_server(CFG), "get_uplift_options", {"run_id": "r1"}))
    assert route.called and route.calls.last.request.method == "GET"
    assert out["outcome_column"] == "bought"
    assert out["candidates"][0] == {"column": "discount", "values": ["0", "1"], "suggested_treated": "1"}
    assert out["limits"]["min_group_rows"] == 100 and out["default_positive_class"] == "yes"
    bad = call(build_server(CFG), "get_uplift_options", {"run_id": "../x"})
    assert bad.is_error


@respx.mock
def test_analyze_customers_is_a_read_only_summary():
    route = respx.post(f"{API}/data-sources/d1/customers/analyze").mock(
        return_value=httpx.Response(
            200,
            json={
                "mapping": {"customer": "cid"},
                "kpis": {"customers": 3},
                "findings": [{"code": "few_customers", "severity": "warning", "params": {"customers": 3}}],
                "segments": [{"segment": "champions", "customers": 1}],
                "abc": {"customers": {"classes": [{"class": "A"}]}, "products": None},
                "cohorts": {"rows": [{"cohort": "2026-01", "customers": 3, "retention": [1.0]}]},
                "watch_list": [{"customer": "x"}] * 12,
                "watch_total": 12,
            },
        )
    )
    out = payload(call(build_server(CFG), "analyze_customers", {"dataset_id": "d1", "date_column": "day"}))
    assert json.loads(route.calls.last.request.content) == {"mapping": {"date": "day"}}
    assert out["kpis"]["customers"] == 3 and out["overdue_customers"] == 12
    assert len(out["overdue_top"]) == 10 and out["abc_customers"] == [{"class": "A"}]
    assert out["value_warnings"] == []
    call(build_server(CFG), "analyze_customers", {"dataset_id": "d1", "vat_rate": 21})
    assert json.loads(route.calls.last.request.content) == {"prices_include_tax": True, "vat_rate": 21}


@respx.mock
def test_notebook_tools_are_read_only_views_of_servers_and_runs():
    respx.get(f"{API}/workspaces/w1/notebook-servers").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "s1",
                    "status": "running",
                    "flavor": "jupyterlab",
                    "size": "small",
                    "access": "full",
                    "idle_stop_in_seconds": 900,
                    "home_volume": "secret-volume-name",
                }
            ],
        )
    )
    respx.get(f"{API}/notebooks/nb1/runs").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": "r2", "notebook_id": "nb1", "status": "failed", "parameters": {"a": 1}, "error_cells": 2},
                {"id": "r1", "notebook_id": "nb1", "status": "succeeded", "duration_ms": 1500.0},
            ],
        )
    )
    respx.get(f"{API}/notebook-runs/r1").mock(
        return_value=httpx.Response(
            200, json={"id": "r1", "notebook_id": "nb1", "status": "succeeded", "has_output": True}
        )
    )
    server = build_server(CFG)
    servers = payload(call(server, "list_notebook_servers", {"workspace_id": "w1"}))
    assert servers["servers"][0]["server_id"] == "s1" and servers["servers"][0]["idle_stop_in_seconds"] == 900
    assert "secret-volume-name" not in json.dumps(servers)
    runs = payload(call(server, "list_notebook_runs", {"notebook_id": "nb1", "limit": 1}))
    assert runs["runs"][0]["run_id"] == "r2" and runs["runs"][0]["error_cells"] == 2
    assert runs["total"] == 2 and runs["truncated"] is True
    one = payload(call(server, "get_notebook_run", {"run_id": "r1"}))
    assert one["status"] == "succeeded" and one["has_output"] is True


def test_notebook_tool_ids_cannot_escape_the_path():
    server = build_server(CFG)
    assert call(server, "get_notebook_run", {"run_id": "../x"}).is_error


# ---------------------------------------------------------------- DAG pipelines


@respx.mock
def test_dag_pipeline_read_tools():
    respx.get(f"{API}/workspaces/w1/orchestration/pipelines").mock(
        return_value=httpx.Response(
            200,
            json={"items": [{"id": "p1", "name": "churn", "current_version": 3, "step_count": 4,
                              "last_run_status": "failed"}]},
        )
    )
    out = payload(call(build_server(CFG), "list_dag_pipelines", {"workspace_id": "w1"}))
    assert out["pipelines"][0]["pipeline_id"] == "p1" and out["pipelines"][0]["version"] == 3
    assert out["truncated"] is False

    respx.get(f"{API}/orchestration/pipelines/p1").mock(
        return_value=httpx.Response(
            200,
            json={"id": "p1", "name": "churn", "current_version": 3,
                  "spec": {"params": {"x": {"type": "number"}},
                           "steps": [{"id": "a", "type": "train", "needs": [], "secret": "no"},
                                     {"id": "b", "type": "evaluate", "needs": ["a"]}]}},
        )
    )
    respx.get(f"{API}/orchestration/pipelines/p1/triggers").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "t1", "kind": "webhook", "enabled": True,
                                                          "secret": "hunter2"}]})
    )
    desc = payload(call(build_server(CFG), "get_dag_pipeline", {"pipeline_id": "p1"}))
    assert [s["id"] for s in desc["steps"]] == ["a", "b"] and desc["steps"][1]["needs"] == ["a"]
    assert desc["triggers"] == [{"trigger_id": "t1", "kind": "webhook", "enabled": True}]
    assert "hunter2" not in json.dumps(desc)


@respx.mock
def test_dag_pipeline_runs_and_run_detail():
    route = respx.get(f"{API}/workspaces/w1/orchestration/runs").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "r1", "pipeline_id": "p1", "status": "waiting"}]})
    )
    out = payload(
        call(build_server(CFG), "list_dag_pipeline_runs", {"workspace_id": "w1", "status": "waiting"})
    )
    assert out["runs"][0]["status"] == "waiting"
    assert route.calls.last.request.url.params["status"] == "waiting"

    respx.get(f"{API}/orchestration/runs/r1").mock(
        return_value=httpx.Response(
            200,
            json={"id": "r1", "status": "failed", "steps": [
                {"key": "load", "status": "succeeded"},
                {"key": "train", "status": "failed", "error": "boom", "attempt": 2},
            ]},
        )
    )
    run = payload(call(build_server(CFG), "get_dag_pipeline_run", {"run_id": "r1"}))
    assert run["failed_steps"] == ["train"] and run["steps"][1]["attempt"] == 2


@respx.mock
def test_run_dag_pipeline_preview_then_confirm():
    server = build_server(CFG)
    prev = payload(call(server, "run_dag_pipeline", {"pipeline_id": "p1", "params": {"a": 1}}))
    assert prev["status"] == "preview" and prev["would_run"]["params"] == {"a": 1}
    assert respx.calls.call_count == 0
    route = respx.post(f"{API}/orchestration/pipelines/p1/runs").mock(
        return_value=httpx.Response(202, json={"id": "r1", "status": "queued"})
    )
    out = payload(call(server, "run_dag_pipeline", {"pipeline_id": "p1", "params": {"a": 1}, "confirm": True}))
    assert out["run_id"] == "r1" and out["status"] == "queued"
    assert json.loads(route.calls.last.request.content)["params"] == {"a": 1}


def test_dag_tool_ids_cannot_escape_the_path():
    res = call(build_server(CFG), "get_dag_pipeline_run", {"run_id": "../x"})
    assert res.is_error


@respx.mock
def test_model_monitoring_and_rai_read_tools():
    base = f"{API}/deployments/dep1/model-monitor"
    respx.get(base).mock(
        return_value=httpx.Response(
            200,
            json={
                "configured": True,
                "config": {"granularity": "day"},
                "catalog": [{"metric": "predictions"}],
                "open_alerts": 1,
            },
        )
    )
    wins = respx.get(f"{base}/windows").mock(
        return_value=httpx.Response(
            200, json={"windows": [{"window_start": "2026-12-01T00:00:00Z", "metrics": {"predictions": 10}}]}
        )
    )
    alerts = respx.get(f"{base}/alerts").mock(
        return_value=httpx.Response(200, json={"alerts": [{"id": "a1", "status": "open"}]})
    )
    respx.get(f"{API}/deployments/dep1/explanations").mock(
        return_value=httpx.Response(200, json={"items": [], "mean_abs": [{"feature": "age", "mean_abs": 0.2}]})
    )
    respx.get(f"{API}/runs/r1/trials/t1/rai").mock(
        return_value=httpx.Response(200, json={"task": "classification"})
    )
    respx.get(f"{API}/runs/r1/trials/t1/rai/scorecard.json").mock(
        return_value=httpx.Response(200, json={"schema": "scorecard"})
    )
    server = build_server(CFG)
    mon = payload(call(server, "get_model_monitor", {"deployment_id": "dep1"}))
    assert mon["configured"] is True and "catalog" not in mon and mon["open_alerts"] == 1
    out = payload(
        call(server, "list_monitor_windows", {"deployment_id": "dep1", "granularity": "week", "limit": 5})
    )
    assert out["windows"][0]["metrics"]["predictions"] == 10
    params = wins.calls.last.request.url.params
    assert params["granularity"] == "week" and params["limit"] == "5" and params["details"] == "false"
    out = payload(call(server, "list_monitor_alerts", {"deployment_id": "dep1", "status": "open"}))
    assert out["alerts"][0]["id"] == "a1" and alerts.calls.last.request.url.params["status"] == "open"
    bad = call(server, "list_monitor_alerts", {"deployment_id": "dep1", "status": "weird"})
    assert bad.is_error
    out = payload(call(server, "list_prediction_explanations", {"deployment_id": "dep1"}))
    assert out["mean_abs"][0]["feature"] == "age"
    assert payload(call(server, "get_rai_overview", {"run_id": "r1", "trial_id": "t1"}))["task"] == "classification"
    assert payload(call(server, "get_rai_scorecard", {"run_id": "r1", "trial_id": "t1"}))["schema"] == "scorecard"


@respx.mock
def test_get_serving_status_summarises_runtime_slo_and_rollout():
    route = respx.get(f"{API}/deployments/d1/serving").mock(
        return_value=httpx.Response(
            200,
            json={
                "deployment_id": "d1",
                "config": {
                    "mode": "dedicated",
                    "runtime_id": "rt1",
                    "fallback_in_process": True,
                    "batching": {"enabled": False},
                    "slo": {"p95_ms": 300, "error_rate": 0.01, "window_seconds": 300},
                },
                "runtime": {
                    "id": "rt1",
                    "name": "default",
                    "status": "ready",
                    "min_replicas": 1,
                    "max_replicas": 3,
                    "gpu": False,
                },
                "slo": {
                    "state": "breach",
                    "window_seconds": 300,
                    "requests": 120,
                    "error_rate": 0.05,
                    "p95_ms": 410.0,
                    "targets": {"p95_ms": 300, "error_rate": 0.01},
                    "breached_at": "2026-12-09T10:00:00Z",
                },
                "rollout": {
                    "id": "ro1",
                    "strategy": "canary",
                    "state": "running",
                    "challenger_id": "ch1",
                    "steps": [10, 25, 50],
                    "current_percent": 25,
                },
                "last_load_test": None,
                "launcher": "external",
            },
        )
    )
    out = payload(call(build_server(CFG), "get_serving_status", {"deployment_id": "d1"}))
    assert route.called and route.calls.last.request.method == "GET"
    assert out["mode"] == "dedicated" and out["runtime"]["status"] == "ready"
    assert out["runtime"]["replicas"] == [1, 3]
    assert out["slo"]["state"] == "breach" and out["slo"]["p95_ms"] == 410.0
    assert out["rollout"]["current_percent"] == 25 and out["rollout"]["strategy"] == "canary"
    assert out["last_load_test"] is None
    assert call(build_server(CFG), "get_serving_status", {"deployment_id": "../x"}).is_error


@respx.mock
def test_get_serving_status_in_process_without_runtime_or_rollout():
    respx.get(f"{API}/deployments/d2/serving").mock(
        return_value=httpx.Response(
            200,
            json={
                "deployment_id": "d2",
                "config": {"mode": "in_process"},
                "runtime": None,
                "slo": {"state": "off"},
                "rollout": None,
                "last_load_test": {"at": "t", "requests": 50, "ok": 50, "rps": 80.0},
            },
        )
    )
    out = payload(call(build_server(CFG), "get_serving_status", {"deployment_id": "d2"}))
    assert out["mode"] == "in_process" and out["runtime"] is None and out["rollout"] is None
    assert out["slo"]["state"] == "off" and out["last_load_test"]["requests"] == 50


@respx.mock
def test_list_stream_consumers_hides_secrets():
    route = respx.get(f"{API}/deployments/d1/stream-consumers").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "sc1",
                        "name": "orders",
                        "kind": "kafka",
                        "input": "orders-in",
                        "output": "orders-out",
                        "enabled": True,
                        "state": "running",
                        "processed_messages": 12,
                        "processed_rows": 30,
                        "error_count": 0,
                        "has_secret": True,
                        "hosts": ["broker.internal:9092"],
                        "password": "must not leak",
                    }
                ],
                "limits": {"max_stream_consumers": 2, "consumers": 1},
                "platform_available": True,
                "kafka_available": True,
            },
        )
    )
    out = payload(call(build_server(CFG), "list_stream_consumers", {"deployment_id": "d1"}))
    assert route.called and route.calls.last.request.method == "GET"
    (consumer,) = out["consumers"]
    assert consumer["consumer_id"] == "sc1" and consumer["state"] == "running"
    assert consumer["processed_messages"] == 12
    assert out["limits"]["max_stream_consumers"] == 2 and out["kafka_available"] is True
    assert "must not leak" not in json.dumps(out)


@respx.mock
def test_get_async_prediction_trims_large_results():
    route = respx.get(f"{API}/async-predictions/a1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "a1",
                "deployment_id": "d1",
                "status": "succeeded",
                "n_rows": 150,
                "callback_url": "https://hooks.example.com/x",
                "callback_status": "delivered",
                "result": {
                    "predictions": [{"index": i, "prediction": 1} for i in range(150)],
                    "model": {"version": 2},
                    "latency_ms": 42.0,
                    "request_id": "req1",
                },
                "error": None,
            },
        )
    )
    out = payload(call(build_server(CFG), "get_async_prediction", {"prediction_id": "a1"}))
    assert route.called and route.calls.last.request.method == "GET"
    assert out["status"] == "succeeded" and out["callback_status"] == "delivered"
    assert len(out["result"]["predictions"]) == 100 and out["result"]["truncated"] is True
    assert out["result"]["request_id"] == "req1"


@respx.mock
def test_get_async_prediction_pending_and_failed():
    respx.get(f"{API}/async-predictions/a2").mock(
        return_value=httpx.Response(200, json={"id": "a2", "status": "queued", "result": None})
    )
    respx.get(f"{API}/async-predictions/a3").mock(
        return_value=httpx.Response(
            200,
            json={"id": "a3", "status": "failed", "error": {"code": "bad_rows", "message": "x"}},
        )
    )
    pending = payload(call(build_server(CFG), "get_async_prediction", {"prediction_id": "a2"}))
    assert pending["status"] == "queued" and pending["result"] is None
    failed = payload(call(build_server(CFG), "get_async_prediction", {"prediction_id": "a3"}))
    assert failed["error"]["code"] == "bad_rows"
    assert call(build_server(CFG), "get_async_prediction", {"prediction_id": "a/b"}).is_error


@respx.mock
def test_optimization_studies_are_readable():
    respx.get(f"{API}/projects/p1/optimization-studies").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "s1", "name": "rf search", "kind": "model", "status": "completed",
                        "counts": {"complete": 12, "total": 12}, "objectives": [{"metric": "AUC"}],
                        "best": {"number": 4, "value": 0.93},
                    }
                ]
            },
        )
    )
    respx.get(f"{API}/optimization-studies/s1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "s1", "name": "rf search", "status": "completed", "counts": {"total": 12},
                "spec": {"space": [{"name": "n_estimators"}], "sampler": {"name": "tpe"}, "budget": {"max_trials": 12}},
                "best": {"number": 4, "value": 0.93},
            },
        )
    )
    respx.get(f"{API}/optimization-studies/s1/analysis").mock(
        return_value=httpx.Response(
            200, json={"best": [{"number": 4}, {"number": 2}], "importance": {"n_estimators": 0.8}}
        )
    )
    server = build_server(CFG)
    lst = payload(call(server, "list_optimization_studies", {"project_id": "p1"}))
    assert lst["studies"][0]["best"]["value"] == 0.93 and lst["studies"][0]["status"] == "completed"
    one = payload(call(server, "get_optimization_study", {"study_id": "s1", "trials": 1}))
    assert one["importance"] == {"n_estimators": 0.8} and len(one["best_trials"]) == 1
    assert one["sampler"] == {"name": "tpe"}


# ------------------------------------------------------------ tracked runs (read only)

TRACK = f"{API}/tracking"


@respx.mock
def test_tracking_search_runs_by_project_shapes_the_answer():
    route = respx.post(f"{TRACK}/runs/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "runs": [
                    {
                        "id": "r1",
                        "name": "sweep",
                        "experiment_id": "e1",
                        "status": "succeeded",
                        "started_at": "2025-01-01T00:00:00Z",
                        "duration_ms": 1200,
                        "parent_run_id": None,
                        "params": {f"p{i}": str(i) for i in range(60)},
                        "tags": {"team": "ml"},
                        "metrics": {"rmse": 0.25, "loss": {"value": 0.1, "step": 3}},
                    }
                ],
                "next_page_token": "abc",
                "total": 9,
            },
        )
    )
    out = payload(
        call(
            build_server(CFG),
            "tracking_search_runs",
            {
                "project_id": "p1",
                "filter": "metrics.rmse < 0.3",
                "order_by": ["metrics.rmse ASC"],
                "max_results": 5,
            },
        )
    )
    sent = json.loads(route.calls.last.request.content)
    assert sent == {
        "filter": "metrics.rmse < 0.3",
        "max_results": 5,
        "include": ["params", "metrics"],
        "order_by": ["metrics.rmse ASC"],
        "project_id": "p1",
    }
    run = out["runs"][0]
    assert run["run_id"] == "r1" and run["metrics"] == {"rmse": 0.25, "loss": 0.1}
    assert run["params"]["_more"] == 20 and len(run["params"]) == 41
    assert "tags" not in run
    assert out["total"] == 9 and out["truncated"] is True
    assert out["data_notice"] == DATA_NOTICE


@respx.mock
def test_tracking_search_runs_with_tags_and_experiment_ids():
    route = respx.post(f"{TRACK}/runs/search").mock(
        return_value=httpx.Response(
            200, json={"runs": [{"id": "r1", "tags": {"team": "ml"}}], "next_page_token": None, "total": 1}
        )
    )
    out = payload(
        call(build_server(CFG), "tracking_search_runs", {"experiment_ids": ["e1", "e2"], "include_tags": True})
    )
    sent = json.loads(route.calls.last.request.content)
    assert sent["experiment_ids"] == ["e1", "e2"] and sent["include"] == ["params", "metrics", "tags"]
    assert out["runs"][0]["tags"] == {"team": "ml"} and out["truncated"] is False


@respx.mock
def test_tracking_search_runs_by_workspace_uses_its_experiments():
    respx.get(f"{TRACK}/experiments").mock(
        return_value=httpx.Response(200, json=[{"id": "e1", "name": "a"}, {"id": "e2", "name": "b"}])
    )
    route = respx.post(f"{TRACK}/runs/search").mock(
        return_value=httpx.Response(200, json={"runs": [], "next_page_token": None, "total": 0})
    )
    payload(call(build_server(CFG), "tracking_search_runs", {"workspace_id": "w1"}))
    assert json.loads(route.calls.last.request.content)["experiment_ids"] == ["e1", "e2"]
    assert respx.calls[0].request.url.params["workspace_id"] == "w1"


@respx.mock
def test_tracking_search_runs_needs_exactly_one_scope():
    server = build_server(CFG)
    for args in ({}, {"project_id": "p1", "workspace_id": "w1"}, {"experiment_ids": ["e1"], "project_id": "p1"}):
        assert call(server, "tracking_search_runs", args).is_error
    assert respx.calls.call_count == 0


@respx.mock
def test_tracking_search_filter_error_reaches_the_agent():
    respx.post(f"{TRACK}/runs/search").mock(
        return_value=httpx.Response(
            422,
            json={
                "detail": "bad filter",
                "code": "tracking_search_invalid",
                "params": {"position": 3, "reason": "unknown field"},
            },
        )
    )
    res = call(build_server(CFG), "tracking_search_runs", {"project_id": "p1", "filter": "x ="})
    assert res.is_error and "filter" in res.content[0].text.lower()


@respx.mock
def test_tracking_get_run():
    respx.get(f"{TRACK}/runs/r1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "r1",
                "name": "sweep",
                "experiment_id": "e1",
                "experiment_name": "alpha",
                "status": "succeeded",
                "parent_run_id": "r0",
                "children": 2,
                "notes": "best so far\x00",
                "params": {"lr": "0.1"},
                "tags": {"team": "ml"},
                "metrics": {"rmse": {"value": 0.2, "step": 5, "timestamp": 1}},
                "inputs": [{"name": "customers", "digest": "abc", "context": "training"}],
                "models": [{"id": "m1", "name": "churn", "status": "ready"}],
                "files": [{"name": f"f{i}.txt"} for i in range(60)],
            },
        )
    )
    out = payload(call(build_server(CFG), "tracking_get_run", {"run_id": "r1"}))
    assert out["run_id"] == "r1" and out["metrics"] == {"rmse": 0.2} and out["children"] == 2
    assert out["notes"] == "best so far"  # hidden characters removed
    assert out["datasets"][0]["name"] == "customers" and out["models"][0]["model_id"] == "m1"
    assert len(out["files"]) == 50 and out["files_total"] == 60


def test_tracking_get_run_refuses_a_path_escape():
    assert call(build_server(CFG), "tracking_get_run", {"run_id": "../x"}).is_error


@respx.mock
def test_tracking_metric_history():
    route = respx.get(f"{TRACK}/runs/r1/metrics").mock(
        return_value=httpx.Response(
            200,
            json={"metrics": {"loss": [{"step": i, "value": 1 / (i + 1), "timestamp": 100 + i} for i in range(10)]}},
        )
    )
    out = payload(
        call(build_server(CFG), "tracking_metric_history", {"run_id": "r1", "metric": "loss", "max_points": 4})
    )
    params = route.calls.last.request.url.params
    assert params["key"] == "loss" and params["max_points"] == "4"
    assert [p["step"] for p in out["metrics"]["loss"]] == [0, 1, 2, 3]


@respx.mock
def test_tracking_compare_runs():
    route = respx.get(f"{TRACK}/compare").mock(
        return_value=httpx.Response(
            200,
            json={
                "runs": [{"id": "a", "name": "A", "status": "succeeded"}, {"id": "b", "name": "B", "status": "failed"}],
                "attributes": [{"key": "status", "values": ["succeeded", "failed"]}],
                "params": [
                    {"key": "lr", "values": ["0.1", "0.2"], "differs": True},
                    {"key": "seed", "values": ["1", "1"], "differs": False},
                ],
                "metrics": [{"key": "rmse", "values": [0.2, None]}],
                "series": {"rmse": [[], []]},
            },
        )
    )
    server = build_server(CFG)
    out = payload(call(server, "tracking_compare_runs", {"run_ids": ["a", "b"]}))
    assert route.calls.last.request.url.params.get_list("run_id") == ["a", "b"]
    assert [p["key"] for p in out["params"]] == ["lr"] and out["params_total"] == 1
    assert out["metrics"] == [{"key": "rmse", "values": [0.2, None]}]
    assert "series" not in out
    all_params = payload(call(server, "tracking_compare_runs", {"run_ids": ["a", "b"], "only_differing_params": False}))
    assert [p["key"] for p in all_params["params"]] == ["lr", "seed"]
    assert call(server, "tracking_compare_runs", {"run_ids": ["a"]}).is_error


@respx.mock
def test_tracking_list_experiments_and_reports():
    exp = respx.get(f"{TRACK}/experiments").mock(
        return_value=httpx.Response(
            200,
            json=[{"id": "e1", "name": "alpha", "project_id": "p1", "runs": 4}, {"id": "e2", "name": "beta"}],
        )
    )
    respx.get(f"{API}/workspaces/w1/tracking/reports").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": "rep1", "title": "Q1", "project_id": "p1", "current_version": 3, "updated_at": "2025-02-01"},
                {"id": "rep2", "title": "Q2"},
            ],
        )
    )
    server = build_server(CFG)
    out = payload(call(server, "tracking_list_experiments", {"project_id": "p1", "limit": 1}))
    assert exp.calls.last.request.url.params["project_id"] == "p1"
    assert out["experiments"] == [
        {"experiment_id": "e1", "name": "alpha", "project_id": "p1", "runs": 4, "created_at": None}
    ]
    assert out["total"] == 2 and out["truncated"] is True
    assert call(server, "tracking_list_experiments", {}).is_error
    assert call(server, "tracking_list_experiments", {"project_id": "p1", "workspace_id": "w1"}).is_error
    reports = payload(call(server, "tracking_list_reports", {"workspace_id": "w1"}))
    assert reports["reports"][0] == {
        "report_id": "rep1",
        "title": "Q1",
        "project_id": "p1",
        "version": 3,
        "updated_at": "2025-02-01",
    }
    assert reports["total"] == 2


@respx.mock
def test_tracking_tools_are_read_only_calls():
    respx.get(f"{TRACK}/runs/r1").mock(return_value=httpx.Response(200, json={"id": "r1"}))
    respx.post(f"{TRACK}/runs/search").mock(
        return_value=httpx.Response(200, json={"runs": [], "total": 0, "next_page_token": None})
    )
    server = build_server(CFG)
    payload(call(server, "tracking_get_run", {"run_id": "r1"}))
    payload(call(server, "tracking_search_runs", {"project_id": "p1"}))
    # the only POST is the search, which reads
    assert {c.request.method for c in respx.calls} == {"GET", "POST"}
    assert [c.request.url.path for c in respx.calls if c.request.method == "POST"] == ["/api/v1/tracking/runs/search"]


@respx.mock
def test_compute_tools_read_pools_and_usage():
    respx.get(f"{API}/workspaces/w1/compute").mock(
        return_value=httpx.Response(
            200,
            json={
                "clusters": [{"id": "c1", "name": "gke", "status": "ok", "namespace": "mymlflow-compute"}],
                "pools": [{"id": "p1", "name": "gpu-spot", "cluster_id": "c1", "spot": True, "gpu_count": 1,
                           "min_nodes": 0, "max_nodes": 4, "nodes_active": 1, "queued": 2}],
                "limits": {"max_pool_nodes": 2},
                "server": {},
            },
        )
    )
    respx.get(f"{API}/workspaces/w1/compute/usage").mock(
        return_value=httpx.Response(
            200,
            json={"projects": [{"project_id": "pr1", "project_name": "Churn", "quota": {"priority": "high"},
                                "usage": {"cpu": 8}, "queued": 1}],
                  "nodes_active": 1, "max_pool_nodes": 2},
        )
    )
    pools = payload(call(build_server(CFG), "list_compute_pools", {"workspace_id": "w1"}))
    assert pools["pools"][0]["cluster"] == "gke" and pools["pools"][0]["queued"] == 2
    assert pools["clusters"] == [{"cluster_id": "c1", "name": "gke", "status": "ok", "namespace": "mymlflow-compute"}]
    usage = payload(call(build_server(CFG), "get_compute_usage", {"workspace_id": "w1"}))
    assert usage["projects"][0]["quota"] == {"priority": "high"} and usage["nodes_active"] == 1


@respx.mock
def test_training_job_tools_are_read_only_gets():
    lst = respx.get(f"{API}/workspaces/w1/training-jobs").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": f"j{i}",
                    "name": "bert",
                    "project_id": "p1",
                    "status": "running",
                    "nodes": [{"rank": 0}, {"rank": 1}],
                    "gpu_hours": 1.5,
                }
                for i in range(3)
            ],
        )
    )
    out = payload(
        call(
            build_server(CFG),
            "list_training_jobs",
            {"workspace_id": "w1", "project_id": "p1", "status": "running", "limit": 2},
        )
    )
    params = lst.calls.last.request.url.params
    assert params["project_id"] == "p1" and params["status"] == "running"
    assert [j["job_id"] for j in out["training_jobs"]] == ["j0", "j1"]
    assert out["training_jobs"][0]["nodes"] == 2 and out["truncated"] is True

    respx.get(f"{API}/training-jobs/j1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "j1",
                "name": "bert",
                "status": "failed",
                "error_code": "exit_code",
                "error": "node 1 exited with 1",
                "environment": {"id": "e1", "name": "torch", "version": 2, "kind": "pip", "gpu": True},
                "nodes": [
                    {"rank": 0, "agent_name": "gpu-a", "status": "cancelled", "exit_code": None, "job_id": "x"},
                    {"rank": 1, "agent_name": "gpu-b", "status": "failed", "exit_code": 1},
                ],
                "package_id": None,
                "tracking_run_id": "r9",
            },
        )
    )
    logs = respx.get(f"{API}/training-jobs/j1/logs").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "lines": [{"seq": i, "node": 1, "stream": "stderr", "text": f"line {i}"} for i in range(1, 4)],
                    "next": 3,
                    "done": True,
                },
            ),
            httpx.Response(200, json={"lines": [], "next": 3, "done": True}),
        ]
    )
    job = payload(call(build_server(CFG), "get_training_job", {"job_id": "j1", "log_lines": 2}))
    assert job["error_code"] == "exit_code" and job["tracking_run_id"] == "r9"
    assert job["environment"] == {"name": "torch", "version": 2, "kind": "pip", "gpu": True}
    assert job["nodes"][1] == {
        "rank": 1,
        "agent_name": "gpu-b",
        "status": "failed",
        "exit_code": 1,
        "started_at": None,
        "finished_at": None,
    }
    assert job["last_log_lines"] == ["[node 1 stderr] line 2", "[node 1 stderr] line 3"]
    assert logs.calls[0].request.url.params["after"] == "0"
    assert all(c.request.method == "GET" for c in logs.calls)
    no_logs = payload(call(build_server(CFG), "get_training_job", {"job_id": "j1", "log_lines": 0}))
    assert no_logs["last_log_lines"] == [] and logs.call_count == 2
    assert call(build_server(CFG), "get_training_job", {"job_id": "../x"}).is_error


@respx.mock
def test_model_package_and_environment_listings():
    respx.get(f"{API}/workspaces/w1/model-packages").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "m1",
                    "name": "churn",
                    "flavor": "pytorch",
                    "origin": "training_job",
                    "gpu": True,
                    "signature": {"inputs": [{"name": "age", "type": "long"}], "outputs": []},
                    "serving": {"status": "ready", "agent_id": "a1"},
                    "registered_model_version": 3,
                }
            ],
        )
    )
    pkgs = payload(call(build_server(CFG), "list_model_packages", {"workspace_id": "w1"}))
    (row,) = pkgs["model_packages"]
    assert row["package_id"] == "m1" and row["serving"] == "ready" and row["inputs"] == ["age"]
    assert row["registered_model_version"] == 3 and pkgs["truncated"] is False

    envs = respx.get(f"{API}/workspaces/w1/training-environments").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": "e2", "name": "torch", "version": 2, "kind": "pip", "spec": "torch==2.5", "archived_at": None},
                {"id": "e1", "name": "torch", "version": 1, "kind": "pip", "archived_at": "2026-12-01"},
            ],
        )
    )
    out = payload(
        call(build_server(CFG), "list_training_environments", {"workspace_id": "w1", "include_archived": True})
    )
    assert envs.calls.last.request.url.params["include_archived"] == "true"
    assert [(e["environment_id"], e["archived"]) for e in out["environments"]] == [("e2", False), ("e1", True)]


@respx.mock
def test_list_environment_builds_is_a_read_only_get():
    route = respx.get(f"{API}/training-environments/e1/builds").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": "b1", "image_digest": "sha256:" + "ab" * 32, "image_ref": "mymlflow-env:0123", "source": "built",
                 "base_image": "python:3.12-slim", "build_seconds": 12.5, "size_bytes": 99, "use_count": 3,
                 "agent_id": "a1", "last_used_at": "2026-12-09T10:00:00+00:00"}
            ],
        )
    )
    out = payload(call(build_server(CFG), "list_environment_builds", {"environment_id": "e1"}))
    assert route.called and route.calls.last.request.method == "GET"
    (b,) = out["builds"]
    assert b["digest"].startswith("sha256:") and b["jobs_used"] == 3 and b["source"] == "built"
    assert out["truncated"] is False


@respx.mock
def test_get_training_registry_never_returns_a_password():
    route = respx.get(f"{API}/workspaces/w1/training-registry").mock(
        return_value=httpx.Response(
            200,
            json={"configured": True, "url": "registry.example.com/team", "username": "bot", "has_password": True,
                  "password_hint": "wxyz", "password": "must-not-pass", "updated_at": "2026-12-09T10:00:00+00:00"},
        )
    )
    out = payload(call(build_server(CFG), "get_training_registry", {"workspace_id": "w1"}))
    assert route.called and route.calls.last.request.method == "GET"
    assert out["configured"] is True and out["url"] == "registry.example.com/team" and out["has_password"] is True
    assert "password" not in out and "must-not-pass" not in str(out)


@respx.mock
def test_prompt_and_trace_tools_are_read_only_gets():
    respx.get(f"{API}/workspaces/w1/genai/prompts").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "p1",
                    "name": "support-reply",
                    "latest_version": 2,
                    "aliases": {"production": 1},
                }
            ],
        )
    )
    out = payload(call(build_server(CFG), "list_prompts", {"workspace_id": "w1"}))
    assert out["prompts"][0]["aliases"] == {"production": 1}
    by_name = respx.get(f"{API}/workspaces/w1/genai/prompts/by-name/support-reply").mock(
        return_value=httpx.Response(
            200,
            json={
                "prompt_name": "support-reply",
                "version": 1,
                "uri": "support-reply@1",
                "kind": "text",
                "template": "Hi {{ name }}",
                "variables": ["name"],
                "aliases": ["production"],
            },
        )
    )
    v = payload(
        call(
            build_server(CFG),
            "get_prompt",
            {"workspace_id": "w1", "name": "support-reply", "alias": "production"},
        )
    )
    assert by_name.calls.last.request.url.params["alias"] == "production"
    assert v["reference"] == "support-reply@1" and v["variables"] == ["name"]
    assert call(build_server(CFG), "get_prompt", {"workspace_id": "w1", "name": "../x"}).is_error

    lst = respx.get(f"{API}/workspaces/w1/genai/traces").mock(
        return_value=httpx.Response(
            200, json={"items": [{"id": "t1", "name": "answer", "status": "ok"}], "total": 1}
        )
    )
    out = payload(call(build_server(CFG), "list_traces", {"workspace_id": "w1", "status": "ok"}))
    assert out["total"] == 1 and out["traces"][0]["trace_id"] == "t1"
    assert lst.calls.last.request.url.params["status"] == "ok"
    respx.get(f"{API}/genai/traces/t1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "t1",
                "name": "answer",
                "spans": [{"span_id": "a", "kind": "llm", "input": "x" * 3000}],
                "feedback": [{"source": "judge", "score": 0.9}],
            },
        )
    )
    t = payload(call(build_server(CFG), "get_trace", {"trace_id": "t1"}))
    assert t["spans"][0]["input"].endswith("[truncated]") and len(t["spans"][0]["input"]) < 2100
    assert t["feedback"][0]["score"] == 0.9


@respx.mock
def test_feature_platform_read_tools():
    respx.get(f"{API}/feature-store/backends").mock(
        return_value=httpx.Response(200, json={"db": {"available": True}, "redis": {"available": False}})
    )
    got = payload(call(build_server(CFG), "get_feature_store_backends", {}))
    assert got["db"]["available"] is True

    respx.get(f"{API}/feature-views/fv1/streams").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [{"id": "s1", "name": "orders", "kind": "kafka", "state": "running", "has_secret": True, "rejected_rows": 2}],
                "limits": {"max_feature_stream_ingests": 2},
            },
        )
    )
    st = payload(call(build_server(CFG), "list_feature_streams", {"feature_view_id": "fv1"}))
    assert st["streams"][0]["stream_id"] == "s1" and "has_secret" not in st["streams"][0]

    respx.get(f"{API}/workspaces/w1/feature-transforms").mock(
        return_value=httpx.Response(
            200,
            json={"items": [{"id": "t1", "name": "ratios", "inputs": [{"name": "amount"}], "outputs": [{"name": "u", "expr": "amount / 2", "dtype": "float"}]}]},
        )
    )
    tr = payload(call(build_server(CFG), "list_feature_transforms", {"workspace_id": "w1"}))
    assert tr["transforms"][0]["outputs"][0]["expr"] == "amount / 2" and tr["transforms"][0]["inputs"] == ["amount"]

    q = respx.get(f"{API}/validation/suites/su1/quarantine").mock(
        return_value=httpx.Response(
            200,
            json={"items": [{"id": "r1", "status": "open", "origin": "suite", "reasons": [{"code": "x"}], "row": {"a": 1}}], "total": 1, "counts": {"open": 1}},
        )
    )
    qr = payload(call(build_server(CFG), "list_quarantined_rows", {"suite_id": "su1"}))
    assert q.calls[0].request.url.params["status"] == "open" and qr["rows"][0]["id"] == "r1"

    sql = respx.post(f"{API}/workspaces/w1/training-sets/sql").mock(
        return_value=httpx.Response(200, json={"pushable": True, "sql": "SELECT 1", "dialect": "postgres"})
    )
    out = payload(
        call(
            build_server(CFG),
            "get_training_set_sql",
            {"workspace_id": "w1", "label_data_source_id": "ds1", "feature_view_ids": ["fv1"]},
        )
    )
    assert out["pushable"] is True
    assert json.loads(sql.calls[0].request.content)["features"] == [{"feature_view_id": "fv1"}]


@respx.mock
def test_ragops_read_tools():
    respx.get(f"{API}/workspaces/w1/ragops/pipelines").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "p1",
                    "name": "handbook",
                    "status": "ready",
                    "deployed": True,
                    "serve_name": "handbook",
                    "index": {"backend": "exact", "chunks": 12},
                }
            ],
        )
    )
    out = payload(call(build_server(CFG), "list_rag_pipelines", {"workspace_id": "w1"}))
    assert out["pipelines"][0]["pipeline_id"] == "p1" and out["pipelines"][0]["deployed"] is True

    respx.get(f"{API}/ragops/pipelines/p1").mock(
        return_value=httpx.Response(
            200, json={"id": "p1", "name": "handbook", "status": "ready", "config": {"a": 1}}
        )
    )
    respx.get(f"{API}/ragops/pipelines/p1/documents").mock(
        return_value=httpx.Response(200, json=[{"id": "d1", "name": "faq.md", "chunk_count": 4}])
    )
    respx.get(f"{API}/ragops/pipelines/p1/runs").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "r1",
                    "kind": "retrieval_eval",
                    "status": "succeeded",
                    "result": {"metrics": {"mrr": 0.8}},
                }
            ],
        )
    )
    p = payload(call(build_server(CFG), "get_rag_pipeline", {"pipeline_id": "p1"}))
    assert p["documents"][0]["chunks"] == 4 and p["recent_runs"][0]["metrics"] == {"mrr": 0.8}

    q = respx.post(f"{API}/ragops/pipelines/p1/query").mock(
        return_value=httpx.Response(
            200,
            json={
                "backend": "exact",
                "mode": "hybrid",
                "took_ms": 3,
                "passages": [{"document": "faq.md", "score": 0.9, "text": "x" * 2000}],
            },
        )
    )
    r = payload(
        call(build_server(CFG), "query_rag_pipeline", {"pipeline_id": "p1", "query": "refunds"})
    )
    assert json.loads(q.calls.last.request.content)["top_k"] == 5
    assert len(r["passages"][0]["text"]) < 900
    assert call(
        build_server(CFG), "query_rag_pipeline", {"pipeline_id": "../x", "query": "a"}
    ).is_error

    respx.get(f"{API}/ragops/runs/r1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "r1",
                "status": "succeeded",
                "result": {"metrics": {"mrr": 1}, "items": [{"question": "q" * 900}]},
            },
        )
    )
    run = payload(call(build_server(CFG), "get_rag_run", {"run_id": "r1"}))
    assert len(run["items"][0]["question"]) < 500 and run["metrics"] == {"mrr": 1}

    lst = respx.get(f"{API}/workspaces/w1/ragops/runs").mock(
        return_value=httpx.Response(200, json=[{"id": "r1", "kind": "simulation"}])
    )
    payload(call(build_server(CFG), "list_rag_runs", {"workspace_id": "w1", "kind": "simulation"}))
    assert lst.calls.last.request.url.params["kind"] == "simulation"

    respx.get(f"{API}/workspaces/w1/ragops/guardrails").mock(
        return_value=httpx.Response(
            200, json=[{"endpoint_id": "e1", "endpoint_name": "chat", "active": True}]
        )
    )
    g = payload(call(build_server(CFG), "get_guardrails", {"workspace_id": "w1"}))
    assert g["endpoints"][0]["endpoint_id"] == "e1"
    respx.get(f"{API}/llm-endpoints/e1/guardrails").mock(
        return_value=httpx.Response(
            200, json={"endpoint_name": "chat", "configured": True, "enabled": True, "config": {}}
        )
    )
    g = payload(call(build_server(CFG), "get_guardrails", {"workspace_id": "w1", "endpoint_id": "e1"}))
    assert g["endpoint"] == "chat" and g["configured"] is True
    respx.get(f"{API}/workspaces/w1/ragops/guardrails/events").mock(
        return_value=httpx.Response(
            200,
            json={"total": 1, "by_rule": {"pii": 1}, "items": [{"rule": "pii", "action": "mask"}]},
        )
    )
    ev = payload(call(build_server(CFG), "list_guardrail_events", {"workspace_id": "w1"}))
    assert ev["by_rule"] == {"pii": 1} and ev["events"][0]["action"] == "mask"

    respx.get(f"{API}/workspaces/w1/ragops/sessions").mock(
        return_value=httpx.Response(
            200, json={"total": 1, "items": [{"session_id": "s1", "turns": 3}]}
        )
    )
    assert payload(call(build_server(CFG), "list_sessions", {"workspace_id": "w1"}))["sessions"][0][
        "turns"
    ] == 3
    respx.get(f"{API}/workspaces/w1/ragops/sessions/s1").mock(
        return_value=httpx.Response(
            200,
            json={
                "session_id": "s1",
                "turns": [{"trace_id": "t1", "user": "hi", "assistant": "a" * 2000}],
                "scores": [{"rubric": "resolution", "score": 0.5, "reason": "ok"}],
                "tools": {"calls": 2},
            },
        )
    )
    s = payload(call(build_server(CFG), "get_session", {"workspace_id": "w1", "session_id": "s1"}))
    assert len(s["turns"][0]["assistant"]) < 700 and s["scores"][0]["rubric"] == "resolution"
    assert call(
        build_server(CFG), "get_session", {"workspace_id": "w1", "session_id": "a/b"}
    ).is_error
    respx.get(f"{API}/workspaces/w1/ragops/tool-metrics").mock(
        return_value=httpx.Response(200, json={"days": 7, "tools": [{"name": "search", "calls": 4}]})
    )
    tm = payload(call(build_server(CFG), "get_tool_metrics", {"workspace_id": "w1"}))
    assert tm["tools"][0]["name"] == "search"


@respx.mock
def test_feature_store_read_tools():
    view = {
        "id": "fv1",
        "name": "customer_stats",
        "version": 2,
        "description": "Orders per customer",
        "data_source_name": "orders.csv",
        "entity_keys": ["customer_id"],
        "timestamp_column": "as_of",
        "ttl_seconds": 86400,
        "features": [{"name": "orders_90d", "dtype": "int"}],
        "tags": ["sales"],
        "freshness": {"state": "fresh"},
        "drifted_features": ["orders_90d"],
        "online_row_count": 40,
        "stats": {
            "features": {"orders_90d": {"null_share": 0.0}},
            "drift": {"features": {"orders_90d": {"psi": 0.31, "drifted": True}}},
        },
    }
    lst = respx.get(f"{API}/workspaces/w1/feature-views").mock(
        return_value=httpx.Response(200, json={"items": [view]})
    )
    out = payload(call(build_server(CFG), "list_feature_views", {"workspace_id": "w1", "query": "cust"}))
    assert lst.calls[0].request.url.params["q"] == "cust"
    (fv,) = out["feature_views"]
    assert fv["feature_view_id"] == "fv1" and fv["features"] == ["orders_90d"]
    assert fv["freshness"] == "fresh" and fv["drifted_features"] == ["orders_90d"]

    respx.get(f"{API}/feature-views/fv1").mock(return_value=httpx.Response(200, json=view))
    respx.get(f"{API}/feature-views/fv1/lineage").mock(
        return_value=httpx.Response(
            200,
            json={"training_sets": [{"name": "churn"}], "models": [], "deployments": [{"endpoint_slug": "churn-v1"}]},
        )
    )
    got = payload(call(build_server(CFG), "get_feature_view", {"feature_view_id": "fv1"}))
    assert got["features"][0] == {
        "name": "orders_90d",
        "type": "int",
        "description": None,
        "null_share": 0.0,
        "psi": 0.31,
        "drifted": True,
    }
    assert got["used_by"] == {"training_sets": ["churn"], "models": [], "deployments": ["churn-v1"]}

    online = respx.post(f"{API}/feature-views/fv1/online").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "customer_stats",
                "version": 2,
                "freshness": {"state": "fresh"},
                "results": [{"entity": {"customer_id": "C1"}, "status": "found", "values": {"orders_90d": 3}}],
            },
        )
    )
    res = payload(
        call(build_server(CFG), "get_online_features", {"feature_view_id": "fv1", "entities": [{"customer_id": "C1"}]})
    )
    assert json.loads(online.calls[0].request.content) == {"entities": [{"customer_id": "C1"}]}
    assert res["results"][0]["values"] == {"orders_90d": 3} and res["freshness"] == "fresh"


@respx.mock
def test_data_quality_read_tools():
    respx.get(f"{API}/data-sources/d1/validation/suites").mock(
        return_value=httpx.Response(
            200,
            json={
                "suites": [
                    {
                        "id": "s1",
                        "name": "orders",
                        "enabled": True,
                        "rules": [{"type": "row_count"}],
                        "policy": {"train": "block"},
                        "schedule": {"frequency": "daily"},
                        "last_run": {"status": "fail"},
                    }
                ]
            },
        )
    )
    respx.get(f"{API}/workspaces/w1/lineage/impact").mock(
        return_value=httpx.Response(200, json={"summary": {"models": 2}, "affected": {}})
    )
    server = build_server(CFG)
    out = payload(call(server, "list_validation_suites", {"data_source_id": "d1"}))
    assert out["suites"][0]["rules"] == 1 and out["suites"][0]["schedule"] == "daily"
    imp = payload(
        call(server, "get_lineage_impact", {"workspace_id": "w1", "node_kind": "data_source", "node_id": "d1"})
    )
    assert imp["summary"]["models"] == 2


@respx.mock
def test_labeling_tools_are_read_only_gets():
    lst = respx.get(f"{API}/workspaces/w1/labeling/projects").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": "p1", "name": "mood", "modality": "text", "task": "classification", "status": "active",
                 "item_count": 100, "labeled": 40, "annotators_per_item": 2, "my_role": "manager"}
            ],
        )
    )
    out = payload(call(build_server(CFG), "list_labeling_projects", {"workspace_id": "w1"}))
    assert lst.called and lst.calls.last.request.method == "GET"
    assert out["projects"][0]["project_id"] == "p1" and out["projects"][0]["labeled"] == 40
    prog = respx.get(f"{API}/labeling/projects/p1/progress").mock(
        return_value=httpx.Response(
            200,
            json={
                "total": 100, "labeled": 40, "percent_done": 40.0,
                "counts": {"open": 60, "agreed": 38, "conflict": 0, "adjudicated": 2},
                "agreement": {"items_compared": 30, "percent_agreement": 0.9, "fleiss_kappa": 0.8,
                              "cohen_kappa_mean": 0.81, "band": "substantial", "pairs": [{"a": "x"}]},
                "annotators": [{"user_id": "u1", "name": "Ada", "answered": 20, "avg_seconds": 4.2,
                                "agreement_with_final": 0.95}],
                "label_distribution": {"pos": 20, "neg": 20},
                "active_learning": {"enabled": True, "retrain_due": False, "labeled": 40, "info": {"x": 1}},
            },
        )
    )
    got = payload(call(build_server(CFG), "get_labeling_progress", {"project_id": "p1"}))
    assert prog.called and got["agreement"]["band"] == "substantial" and "pairs" not in got["agreement"]
    assert got["annotators"][0]["name"] == "Ada" and got["active_learning"]["enabled"] is True
    assert call(build_server(CFG), "get_labeling_progress", {"project_id": "../x"}).is_error


@respx.mock
def test_foundation_models_and_finetune_jobs():
    cat = respx.get(f"{API}/workspaces/w1/foundation-models").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {"slug": "qwen2.5-7b-instruct", "license": "apache-2.0", "commercial_use": "yes", "x": 1},
                    {"slug": "command-r7b", "license": "cc-by-nc-4.0", "commercial_use": "no"},
                ]
            },
        )
    )
    respx.get(f"{API}/workspaces/w1/finetune/jobs").mock(
        return_value=httpx.Response(
            200, json={"items": [{"id": "j1", "name": "n", "status": "succeeded", "mode": "llm_lora"}]}
        )
    )
    respx.get(f"{API}/finetune/jobs/j1/compare").mock(
        return_value=httpx.Response(
            200, json={"status": "succeeded", "verdict": "better", "metrics": [{"metric": "accuracy"}]}
        )
    )
    server = build_server(CFG)
    out = payload(
        call(server, "list_foundation_models", {"workspace_id": "w1", "commercial_only": True})
    )
    assert [m["slug"] for m in out["models"]] == ["qwen2.5-7b-instruct", "command-r7b"]
    assert "x" not in out["models"][0] and out["models"][1]["commercial_use"] == "no"
    assert cat.calls.last.request.url.params["commercial_only"] == "true"
    jobs = payload(call(server, "list_finetune_jobs", {"workspace_id": "w1"}))
    assert jobs["jobs"][0]["id"] == "j1"
    cmp = payload(call(server, "list_finetune_jobs", {"workspace_id": "w1", "job_id": "j1"}))
    assert cmp["verdict"] == "better"


_CHECK = {
    "id": "b1",
    "status": "succeeded",
    "kind": "deployment",
    "deployment_id": "d1",
    "error": None,
    "result": {
        "verdict": {"status": "worse", "metric": "AUC", "original": 0.9, "new": 0.8, "threshold": 0.855, "margin_pct": 5.0, "rows": 300},
        "metrics": [{"name": "AUC", "original": 0.9, "new": 0.8, "delta": -0.1, "primary": True}],
        "data": {"rows_scored": 300, "small": False},
        "business": {"available": True, "acted": 40, "right": 25},
        "drift": {"status": "mild", "score": 0.12, "features": [{"name": "a", "score": 0.3}]},
        "warnings": [{"code": "extra_columns_ignored", "params": {}}],
    },
}


@respx.mock
def test_check_model_on_new_data_starts_a_job_and_returns_the_verdict():
    start = respx.post(f"{API}/deployments/churn-v1/backtests").mock(
        return_value=httpx.Response(202, json={"id": "b1", "status": "queued"})
    )
    respx.get(f"{API}/backtests/b1").mock(return_value=httpx.Response(200, json=_CHECK))
    out = payload(
        call(
            build_server(CFG),
            "check_model_on_new_data",
            {"dataset_id": "d9", "endpoint_slug": "churn-v1", "target": "churned", "wait_seconds": 5},
        )
    )
    assert json.loads(start.calls.last.request.content) == {"data_source_id": "d9", "target": "churned"}
    assert out["check_id"] == "b1" and out["verdict"]["status"] == "worse"
    assert out["verdict"]["threshold"] == 0.855 and out["metrics"][0]["original"] == 0.9
    assert out["input_drift"]["status"] == "mild" and out["warnings"] == ["extra_columns_ignored"]
    assert "never retrains" in out["note"]


@respx.mock
def test_check_model_on_new_data_needs_a_model_and_validates_ids():
    out = call(build_server(CFG), "check_model_on_new_data", {"dataset_id": "d9"})
    assert out.is_error
    bad = call(build_server(CFG), "check_model_on_new_data", {"dataset_id": "../x", "endpoint_slug": "churn-v1"})
    assert bad.is_error and respx.calls.call_count == 0


@respx.mock
def test_check_by_trial_and_get_new_data_check_are_plain_calls():
    start = respx.post(f"{API}/runs/r1/trials/t1/backtests").mock(
        return_value=httpx.Response(202, json={"id": "b1", "status": "queued"})
    )
    respx.get(f"{API}/backtests/b1").mock(return_value=httpx.Response(200, json={"id": "b1", "status": "running"}))
    out = payload(
        call(
            build_server(CFG),
            "check_model_on_new_data",
            {"dataset_id": "d9", "run_id": "r1", "trial_id": "t1", "wait_seconds": 0},
        )
    )
    assert start.called and out["status"] == "queued"
    again = payload(call(build_server(CFG), "get_new_data_check", {"check_id": "b1"}))
    assert again["status"] == "running" and "verdict" not in again


@respx.mock
def test_validation_report_tools_are_read_only_gets():
    listed = respx.get(f"{API}/runs/r1/trials/t1/validation-reports").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {"id": "v1", "kind": "validation", "version": 2, "status": "final", "overall": "amber",
                     "lights": {"green": 8, "amber": 1, "red": 0, "grey": 2}, "texts": {"scope": "hidden"}}
                ],
                "options": {"classes": ["bad", "good"]},
            },
        )
    )
    out = payload(call(build_server(CFG), "list_validation_reports", {"run_id": "r1", "trial_id": "t1"}))
    assert listed.called and listed.calls.last.request.method == "GET"
    (rep,) = out["reports"]
    assert rep["id"] == "v1" and rep["overall"] == "amber" and rep["lights"]["green"] == 8
    assert "texts" not in rep and "monitoring" not in out

    dep = respx.get(f"{API}/deployments/d1/validation-reports").mock(
        return_value=httpx.Response(
            200, json={"items": [], "monitoring": {"enabled": True, "cadence": "monthly", "spec": "x"}}
        )
    )
    out = payload(call(build_server(CFG), "list_validation_reports", {"deployment_id": "d1"}))
    assert dep.called and out["monitoring"]["cadence"] == "monthly" and "spec" not in out["monitoring"]
    assert call(build_server(CFG), "list_validation_reports", {"run_id": "r1"}).is_error
    assert call(build_server(CFG), "list_validation_reports", {"deployment_id": "../x"}).is_error

    one = respx.get(f"{API}/validation-reports/v1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "v1", "kind": "validation", "version": 2, "status": "final", "overall": "amber",
                "content_sha256": "a" * 64, "integrity_ok": True,
                "texts": {"conclusion": "Fit for use."},
                "results": {
                    "task": "classification",
                    "model": {"positive_class": "bad"},
                    "tests": [{"key": "auc", "value": 0.81, "light": "green", "green": 0.7, "amber": 0.6,
                               "direction": "higher", "reason": None, "gini": 0.62}],
                },
            },
        )
    )
    out = payload(call(build_server(CFG), "get_validation_report", {"report_id": "v1"}))
    assert one.called and one.calls.last.request.method == "GET"
    assert out["tests"][0]["key"] == "auc" and out["tests"][0]["light"] == "green"
    assert out["conclusion"] == "Fit for use." and out["integrity_ok"] is True
    assert out["positive_class"] == "bad"


@respx.mock
def test_deploy_target_read_tools():
    respx.get(f"{API}/workspaces/w1/deploy-targets").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [{"id": "t1", "name": "prod", "kind": "kubernetes", "status": "ok", "credentials": "stored", "deployments": 1, "config": {"x": 1}}],
                "limits": {"max_deploy_targets": 1},
            },
        )
    )
    out = payload(call(build_server(CFG), "list_deploy_targets", {"workspace_id": "w1"}))
    assert out["targets"][0]["kind"] == "kubernetes" and "config" not in out["targets"][0]
    assert out["limits"]["max_deploy_targets"] == 1

    respx.get(f"{API}/workspaces/w1/target-deployments").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "d1", "name": "churn", "state": "ready", "engine": "kit"}]})
    )
    out = payload(call(build_server(CFG), "list_target_deployments", {"workspace_id": "w1"}))
    assert out["deployments"][0]["state"] == "ready"

    respx.get(f"{API}/target-deployments/d1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "d1",
                "name": "churn",
                "state": "ready",
                "autoscale": {"metric": "cpu"},
                "revisions": [{"id": "r2", "seq": 2, "percent": 10, "state": "live", "spec": {"secret": 1}}, {"id": "r1", "seq": 1, "percent": 90, "state": "live"}],
            },
        )
    )
    out = payload(call(build_server(CFG), "get_target_deployment", {"deployment_id": "d1"}))
    assert [r["percent"] for r in out["revisions"]] == [10, 90] and "spec" not in out["revisions"][0]
    assert call(build_server(CFG), "get_target_deployment", {"deployment_id": "../x"}).is_error

    respx.get(f"{API}/workspaces/w1/gpu-pools").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "g1", "name": "a100", "gpu_capacity": 2, "gpus_free": 1}], "limits": {"max_gpu_pool_gpus": 2}})
    )
    out = payload(call(build_server(CFG), "list_gpu_pools", {"workspace_id": "w1"}))
    assert out["pools"][0]["gpus_free"] == 1


@respx.mock
def test_get_online_evaluation_summarises_rules_and_open_alerts():
    respx.get(f"{API}/workspaces/w1/genai/online-rules").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "r1",
                    "name": "quality",
                    "enabled": True,
                    "kind": "llm",
                    "endpoint": "judge",
                    "sample_rate": 0.1,
                    "stats_24h": {"samples": 12, "mean_score": 0.55, "pass_rate": 0.5},
                    "spent_today_usd": 0.25,
                    "daily_budget_usd": 1,
                    "last_error": None,
                }
            ],
        )
    )
    alerts = respx.get(f"{API}/workspaces/w1/genai/online-alerts").mock(
        return_value=httpx.Response(
            200,
            json=[{"id": "a1", "rule_name": "quality", "mean_score": 0.55, "threshold": 0.6, "samples": 10}],
        )
    )
    out = payload(call(build_server(CFG), "get_online_evaluation", {"workspace_id": "w1"}))
    assert out["rules"][0]["check"] == "judge" and out["rules"][0]["mean_score_24h"] == 0.55
    assert out["open_alerts"][0]["rule"] == "quality"
    assert alerts.calls.last.request.url.params["status"] == "open"


@respx.mock
def test_describe_large_data_summarises_the_copy_and_is_read_only():
    respx.get(f"{API}/data-sources/d1/scale").mock(
        return_value=httpx.Response(
            200,
            json={
                "kind": "postgres",
                "can_prepare": True,
                "supports_pushdown": True,
                "max_rows": 2_000_000,
                "memory_budget_bytes": 1 << 30,
                "active": {"id": "s1", "status": "ready", "rows": 1_500_000, "partitions": 3, "secret": "x"},
                "copies": [],
            },
        )
    )
    out = payload(call(build_server(CFG), "describe_large_data", {"dataset_id": "d1"}))
    assert out["large_copy"]["rows"] == 1_500_000 and "secret" not in out["large_copy"]
    assert out["max_rows"] == 2_000_000


@respx.mock
def test_reproducibility_and_cost_tools():
    respx.get(f"{API}/runs/r1/repro").mock(
        return_value=httpx.Response(
            200,
            json={
                "run_id": "r1",
                "recorded": True,
                "run": {"data_hash": "a" * 64, "git_commit": None},
                "environments_used": 1,
                "warnings": [{"code": "no_seed"}],
            },
        )
    )
    respx.get(f"{API}/runs/r1/reproductions").mock(
        return_value=httpx.Response(
            200,
            json=[{"id": "rep1", "status": "diverged", "new_run_id": "r2", "report": {"explanations": ["no_seed"]}}],
        )
    )
    respx.get(f"{API}/runs/r1/cost").mock(return_value=httpx.Response(200, json={"run_id": "r1", "cost": 1.25}))
    respx.get(f"{API}/deployments/d1/cost").mock(return_value=httpx.Response(200, json={"total": 4.0}))
    summary = respx.get(f"{API}/workspaces/w1/costs/summary").mock(
        return_value=httpx.Response(200, json={"total": 5.0, "items": [{"key": "p1"}]})
    )
    server = build_server(CFG)
    repro = payload(call(server, "get_run_reproducibility", {"run_id": "r1"}))
    assert repro["run"]["data_hash"] == "a" * 64 and repro["warnings"][0]["code"] == "no_seed"
    assert repro["reproductions"][0]["explanations"] == ["no_seed"]
    assert payload(call(server, "get_run_cost", {"run_id": "r1"}))["cost"] == 1.25
    assert payload(call(server, "get_deployment_cost", {"deployment_id": "d1"}))["total"] == 4.0
    out = payload(call(server, "get_cost_summary", {"workspace_id": "w1", "group_by": "project"}))
    assert out["total"] == 5.0 and summary.calls.last.request.url.params["group_by"] == "project"
    bad = call(server, "get_cost_summary", {"workspace_id": "w1", "group_by": "everything"})
    assert bad.is_error


@respx.mock
def test_my_permissions_tool():
    respx.get(f"{API}/workspaces/w1/my-permissions").mock(
        return_value=httpx.Response(
            200, json={"role": "analyst", "custom_role_id": None, "permissions": ["workspace.read", "analysis.write"]}
        )
    )
    out = payload(call(build_server(CFG), "my_permissions", {"workspace_id": "w1"}))
    assert out["role"] == "analyst" and "analysis.write" in out["permissions"]


@respx.mock
def test_notebook_server_connect_tool_returns_no_ticket():
    respx.get(f"{API}/notebook-servers/s1/connect").mock(
        return_value=httpx.Response(
            200,
            json={
                "server_id": "s1",
                "status": "running",
                "flavor": "code-server",
                "vscode": {"available": True, "reason_code": None},
                "ssh": {
                    "enabled": True, "available": True, "reason_code": None,
                    "host_alias": "mymlflow-s1", "ssh_config": "Host mymlflow-s1",
                    "vscode_remote_uri": "vscode://vscode-remote/ssh-remote+mymlflow-s1/home/jovyan/work",
                    "proxy_command": "mymlflow ssh-proxy s1",
                },
            },
        )
    )
    out = payload(call(build_server(CFG), "get_notebook_server_connect", {"server_id": "s1"}))
    assert out["ssh"]["host_alias"] == "mymlflow-s1" and out["vscode_in_browser"]["available"] is True
    assert "ticket" not in json.dumps(out)


@respx.mock
def test_tracking_dashboard_and_alert_tools():
    respx.get(f"{API}/workspaces/w1/tracking/dashboards").mock(
        return_value=httpx.Response(200, json=[{"id": "d1", "name": "main", "project_id": "p1", "panel_count": 3, "updated_at": "t"}])
    )
    respx.get(f"{API}/workspaces/w1/tracking/alert-events").mock(
        return_value=httpx.Response(
            200,
            json=[{"rule_name": "loss", "run_id": "r1", "metric_key": "val_loss", "value": 3.5, "step": 2, "status": "open", "opened_at": "t"}],
        )
    )
    server = build_server(CFG)
    out = payload(call(server, "tracking_list_dashboards", {"workspace_id": "w1", "project_id": "p1"}))
    assert out["dashboards"][0] == {"dashboard_id": "d1", "name": "main", "project_id": "p1", "panels": 3, "updated_at": "t"}
    ev = payload(call(server, "tracking_list_alert_events", {"workspace_id": "w1", "status": "open"}))
    assert ev["events"][0]["metric"] == "val_loss" and ev["total"] == 1
    assert {c.request.method for c in respx.calls} == {"GET"}


@respx.mock
def test_govern2_tools_are_read_only_gets_and_hide_secrets():
    server = build_server(CFG)
    respx.get(f"{API}/registered-models/m1/aliases").mock(
        return_value=httpx.Response(200, json=[{"alias": "champion", "version_id": "v1", "version": 3}])
    )
    out = payload(call(server, "list_model_aliases", {"model_id": "m1"}))
    assert out["aliases"][0]["version"] == 3
    respx.get(f"{API}/workspaces/w1/model-transfers").mock(
        return_value=httpx.Response(200, json=[{"id": "t1", "direction": "import", "validation": "requested"}])
    )
    assert payload(call(server, "list_model_transfers", {"workspace_id": "w1"}))["transfers"][0]["id"] == "t1"
    respx.get(f"{API}/registered-models/m1/versions/v1/column-lineage").mock(
        return_value=httpx.Response(
            200,
            json={"inputs": ["age"], "dropped": ["id"], "target": "y", "nodes": [{}, {}], "edges": [], "notes": []},
        )
    )
    lin = payload(call(server, "get_column_lineage", {"model_id": "m1", "version_id": "v1"}))
    assert lin["inputs"] == ["age"] and lin["nodes"] == 2
    respx.get(f"{API}/workspaces/w1/lineage/column-impact").mock(
        return_value=httpx.Response(200, json={"column": "age", "models": [{"version_id": "v1"}]})
    )
    imp = payload(call(server, "get_column_impact", {"workspace_id": "w1", "data_source_id": "d1", "column": "age"}))
    assert imp["models"][0]["version_id"] == "v1"
    respx.get(f"{API}/workspaces/w1/lineage/cross-workspace").mock(
        return_value=httpx.Response(200, json={"workspace_id": "w1", "edges": []})
    )
    assert payload(call(server, "get_cross_workspace_lineage", {"workspace_id": "w1"}))["edges"] == []
    respx.get(f"{API}/workspaces/w1/lineage/openlineage").mock(
        return_value=httpx.Response(200, json=[{"eventType": "COMPLETE"}])
    )
    assert payload(call(server, "get_openlineage_events", {"workspace_id": "w1"}))["count"] == 1
    respx.get(f"{API}/workspaces/w1/registry-ci-links").mock(return_value=httpx.Response(200, json=[{"id": "l1"}]))
    assert payload(call(server, "list_registry_ci_links", {"workspace_id": "w1"}))["links"][0]["id"] == "l1"
    respx.get(f"{API}/workspaces/w1/catalog-connections").mock(
        return_value=httpx.Response(
            200, json=[{"id": "c1", "kind": "purview", "name": "pv", "config": {"endpoint": "https://x"}, "has_secret": True}]
        )
    )
    cats = payload(call(server, "list_catalog_connections", {"workspace_id": "w1"}))["connections"]
    assert cats[0]["kind"] == "purview" and "config" not in cats[0] and "has_secret" not in cats[0]
    respx.get(f"{API}/workspaces/w1/audit-sinks").mock(
        return_value=httpx.Response(
            200, json=[{"id": "s1", "kind": "http", "name": "siem", "config": {"url": "https://h?token=1"}, "shipped_total": 9}]
        )
    )
    sinks = payload(call(server, "list_audit_sinks", {"workspace_id": "w1"}))["streams"]
    assert sinks[0]["shipped_total"] == 9 and "config" not in sinks[0]
    respx.get(f"{API}/registered-models/m1/comments").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "c1", "body": "ok"}], "total": 1})
    )
    assert payload(call(server, "list_model_comments", {"model_id": "m1"}))["total"] == 1
    respx.get(f"{API}/deployments/dep1/comments").mock(
        return_value=httpx.Response(200, json={"items": [], "total": 0})
    )
    assert payload(call(server, "list_deployment_comments", {"deployment_id": "dep1"}))["total"] == 0


@respx.mock
def test_list_uploaded_models_is_read_only_and_compact():
    route = respx.get(f"{API}/workspaces/w1/model-uploads").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "u1",
                    "filename": "churn.joblib",
                    "format": "pickle",
                    "status": "registered",
                    "report": {
                        "framework": "sklearn",
                        "task": "classification",
                        "served_format": "onnx",
                        "warnings": [{"code": "pickle_runs_code", "params": {}}],
                    },
                    "registered_model_version_id": "v1",
                    "pipeline_id": "p1",
                    "sha256": "x" * 64,
                }
            ],
        )
    )
    server = build_server(CFG)
    out = payload(call(server, "list_uploaded_models", {"workspace_id": "w1", "registered_only": True}))
    assert out["uploads"][0]["served_format"] == "onnx" and out["uploads"][0]["warnings"] == ["pickle_runs_code"]
    assert "sha256" not in out["uploads"][0]
    assert route.calls.last.request.url.params["registered"] == "true"
