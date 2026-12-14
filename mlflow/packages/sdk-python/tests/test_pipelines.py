"""Pipelines resource, code-as-pipeline builder, YAML emitter and CLI (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client, PipelineRunFailedError, WaitTimeoutError
from mlflow_es.pipelines import Pipeline, param, pipeline, python_step, ref, to_yaml, main

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


def build() -> Pipeline:
    p = Pipeline("churn", description="weekly", params={"min_auc": 0.8, "ds": {"type": "string", "required": True}})
    load = p.step("load", "data_load", data_source_id=p.param("ds"))
    train = p.step("train", "train", needs=[load], mode="automl", retry={"max_attempts": 2}, timeout_seconds=60)
    p.step("gate", "evaluate", needs=[train], when=ref(train, "ok"), run_from="train", min=p.param("min_auc"))
    return p


def test_builder_to_dict_shape_and_refs():
    d = build().to_dict()
    assert list(d) == ["name", "description", "params", "steps"]
    assert d["params"]["min_auc"] == {"type": "number", "default": 0.8}
    assert [s["id"] for s in d["steps"]] == ["load", "train", "gate"]
    assert d["steps"][0]["params"] == {"data_source_id": "{{ params.ds }}"}
    assert d["steps"][1]["needs"] == ["load"] and d["steps"][1]["retry"] == {"max_attempts": 2}
    assert d["steps"][2]["when"] == "{{ steps.train.output.ok }}"
    assert param("x") == "{{ params.x }}" and ref("a") == "{{ steps.a.output }}"


def test_builder_rejects_duplicates_unknown_needs_cycles_and_undeclared_param():
    p = Pipeline("x")
    p.step("a", "notify")
    with pytest.raises(ValueError):
        p.step("a", "notify")
    with pytest.raises(KeyError):
        p.param("nope")
    q = Pipeline("q")
    q.step("a", "notify", needs=["ghost"])
    with pytest.raises(ValueError, match="unknown"):
        q.validate()
    c = Pipeline("c")
    c.step("a", "notify", needs=["b"])
    c.step("b", "notify", needs=["a"])
    with pytest.raises(ValueError, match="cycle"):
        c.validate()


def test_decorators():
    @pipeline(name="nightly", params={"t": 1})
    def nightly(p):
        load = p.step("load", "data_load")

        @python_step(p, repo_id="r1", entrypoint="tests.run:main", needs=[load])
        def tests():
            ...

        assert tests.id == "tests"

    d = nightly.to_dict()
    assert d["name"] == "nightly"
    step = d["steps"][1]
    assert step["type"] == "python" and step["needs"] == ["load"]
    assert step["params"] == {"repo_id": "r1", "entrypoint": "tests.run:main"}


def test_yaml_builtin_emitter_roundtrips_with_json_structure():
    pytest.importorskip("yaml")
    import yaml

    d = build().to_dict()
    d["steps"][0]["params"]["note"] = "has: colon # and \"quotes\""
    d["steps"][0]["params"]["empty"] = {}
    d["steps"][0]["params"]["items"] = [1, "yes", None, True, {"a": [1, 2]}]
    from mlflow_es import pipelines as mod

    out: list[str] = []
    mod._emit(d, 0, out)
    assert yaml.safe_load("\n".join(out)) == d
    assert yaml.safe_load(to_yaml(d)) == d


@respx.mock
def test_apply_creates_then_versions(client):
    respx.get(f"{API}/workspaces/w1/orchestration/pipelines").mock(
        side_effect=[
            httpx.Response(200, json={"items": []}),
            httpx.Response(200, json={"items": [{"id": "p1", "name": "churn"}]}),
        ]
    )
    create = respx.post(f"{API}/workspaces/w1/orchestration/pipelines").mock(
        return_value=httpx.Response(201, json={"id": "p1", "name": "churn"})
    )
    ver = respx.post(f"{API}/orchestration/pipelines/p1/versions").mock(
        return_value=httpx.Response(200, json={"version": 1, "unchanged": True})
    )
    respx.get(f"{API}/orchestration/pipelines/p1").mock(
        return_value=httpx.Response(200, json={"id": "p1", "name": "churn", "current_version": 1})
    )
    spec = build().to_dict()
    assert client.pipelines.apply("w1", spec)["id"] == "p1"
    assert json.loads(create.calls[0].request.content)["spec"]["name"] == "churn"
    assert client.pipelines.apply("w1", spec)["current_version"] == 1
    assert ver.called


def test_definition_needs_exactly_one(client):
    with pytest.raises(ValueError):
        client.pipelines.validate()
    with pytest.raises(ValueError):
        client.pipelines.validate({"a": 1}, yaml="x")


@respx.mock
def test_run_wait_success_and_failure(client):
    respx.post(f"{API}/orchestration/pipelines/p1/runs").mock(
        return_value=httpx.Response(202, json={"id": "r1", "status": "queued"})
    )
    respx.get(f"{API}/orchestration/runs/r1").mock(
        side_effect=[
            httpx.Response(200, json={"id": "r1", "status": "running"}),
            httpx.Response(200, json={"id": "r1", "status": "waiting"}),
            httpx.Response(200, json={"id": "r1", "status": "succeeded", "steps": []}),
        ]
    )
    run = client.pipelines.run("p1", {"a": 1}, wait=True)
    assert run["status"] == "succeeded"

    respx.get(f"{API}/orchestration/runs/r2").mock(
        return_value=httpx.Response(
            200,
            json={"id": "r2", "status": "failed", "error": "boom",
                  "steps": [{"key": "train", "status": "failed"}, {"key": "load", "status": "succeeded"}]},
        )
    )
    with pytest.raises(PipelineRunFailedError) as ei:
        client.pipelines.wait("r2")
    assert ei.value.failed_steps == ["train"] and "train" in str(ei.value)
    assert client.pipelines.wait("r2", raise_on_failure=False)["status"] == "failed"


@respx.mock
def test_wait_timeout(client):
    respx.get(f"{API}/orchestration/runs/r1").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "running"})
    )
    with pytest.raises(WaitTimeoutError):
        client.pipelines.wait("r1", timeout=0.0)


@respx.mock
def test_runs_rerun_cancel_triggers_export(client):
    lst = respx.get(f"{API}/workspaces/w1/orchestration/runs").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "r1"}]})
    )
    assert client.pipelines.runs("w1", pipeline_id="p1", status="failed")[0]["id"] == "r1"
    assert lst.calls[0].request.url.params["pipeline_id"] == "p1"
    rr = respx.post(f"{API}/orchestration/runs/r1/rerun").mock(
        return_value=httpx.Response(202, json={"id": "r9", "status": "queued"})
    )
    client.pipelines.rerun("r1", from_step="train")
    assert json.loads(rr.calls[0].request.content) == {"from_step": "train"}
    respx.post(f"{API}/orchestration/runs/r1/cancel").mock(return_value=httpx.Response(200, json={"status": "cancelled"}))
    assert client.pipelines.cancel("r1")["status"] == "cancelled"
    tr = respx.post(f"{API}/orchestration/pipelines/p1/triggers").mock(
        return_value=httpx.Response(201, json={"id": "t1", "secret": "s"})
    )
    client.pipelines.create_trigger("p1", "webhook", {}, params={"a": 1})
    assert json.loads(tr.calls[0].request.content)["kind"] == "webhook"
    ex = respx.get(f"{API}/orchestration/pipelines/p1/export").mock(
        return_value=httpx.Response(200, json={"format": "airflow", "filename": "d.py", "content": "x"})
    )
    assert client.pipelines.export("p1", "airflow", version=2)["content"] == "x"
    assert dict(ex.calls[0].request.url.params) == {"format": "airflow", "version": "2"}


@respx.mock
def test_cli_run_wait_exit_codes(client, tmp_path, capsys):
    respx.post(f"{API}/orchestration/pipelines/p1/runs").mock(
        return_value=httpx.Response(202, json={"id": "r1", "status": "queued"})
    )
    respx.get(f"{API}/orchestration/runs/r1").mock(
        return_value=httpx.Response(
            200, json={"id": "r1", "status": "failed", "steps": [{"key": "gate", "status": "failed"}]}
        )
    )
    code = main(["run", "p1", "--param", "x=2", "--param", "s=abc", "--wait"], client=client)
    assert code == 1
    assert "gate" in capsys.readouterr().err
    respx.get(f"{API}/orchestration/runs/r1").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "succeeded", "steps": []})
    )
    assert main(["run", "p1", "--wait"], client=client) == 0


@respx.mock
def test_cli_validate_apply_yaml_and_py(client, tmp_path, capsys):
    val = respx.post(f"{API}/orchestration/validate").mock(
        return_value=httpx.Response(200, json={"valid": False, "errors": [{"code": "x"}]})
    )
    f = tmp_path / "p.yaml"
    f.write_text("name: churn\nsteps: []\n", encoding="utf-8")
    assert main(["validate", str(f)], client=client) == 1
    assert json.loads(val.calls[0].request.content) == {"yaml": f.read_text(encoding="utf-8")}

    respx.get(f"{API}/workspaces/w1/orchestration/pipelines").mock(return_value=httpx.Response(200, json=[]))
    create = respx.post(f"{API}/workspaces/w1/orchestration/pipelines").mock(
        return_value=httpx.Response(201, json={"id": "p1", "name": "churn"})
    )
    assert main(["apply", str(f), "--workspace", "w1"], client=client) == 0
    assert json.loads(create.calls[0].request.content)["name"] == "churn"

    py = tmp_path / "p.py"
    py.write_text(
        "from mlflow_es.pipelines import Pipeline\n"
        "p = Pipeline('coded')\np.step('a', 'notify')\n",
        encoding="utf-8",
    )
    assert main(["apply", str(py), "--workspace", "w1"], client=client) == 0
    assert json.loads(create.calls[1].request.content)["spec"]["name"] == "coded"


def test_cli_requires_url(monkeypatch, capsys):
    for k in ("PYCARET_URL", "MLFLOW_ES_URL"):
        monkeypatch.delenv(k, raising=False)
    assert main(["run", "p1"]) == 1
    assert "PYCARET_URL" in capsys.readouterr().err
