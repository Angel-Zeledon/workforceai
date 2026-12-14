"""Foundation model catalog and fine-tuning: pure rules, the training script's helpers, and the HTTP flow."""

from __future__ import annotations

import io
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from test_security_datasources import _admin, _user, _ws
from test_security_datasources import client as _client_fixture

from pycaret_server.errors import ApiError
from pycaret_server.finetune import catalog, hosted, metrics, spec, train_script
from pycaret_server.finetune.split import split_indices

client = _client_fixture


@pytest.fixture(autouse=True)
def _plain_job_rows(monkeypatch):
    """These tests cover the plain ``jobs`` row submitter; the dltrain one is in test_seams.py."""
    from pycaret_server.finetune import submit

    monkeypatch.setattr(submit, "_submitter", submit.DbJobSubmitter())
    monkeypatch.setattr(submit, "_explicit", True)
    # test_job_validation posts 11 jobs (rejected ones count); the default cap is 10 an hour.
    monkeypatch.setenv("PYCARET_FINETUNE_CREATE_PER_HOUR", "100")
API = "/api/v1"


# ------------------------------------------------------------------ catalog


def test_catalog_entries_are_complete_and_flag_licenses():
    assert len(catalog.CATALOG) >= 20
    for m in catalog.CATALOG:
        assert m.commercial_use in catalog.COMMERCIAL and m.kind in catalog.KINDS
        assert m.license and m.license_url.startswith("https://") and m.hub_id.count("/") == 1
        assert m.vram_infer_gb > 0
        for mode in m.finetune_modes:
            assert mode in spec.LOCAL_MODES
    nc = {m.slug for m in catalog.CATALOG if m.commercial_use == "no"}
    assert {"qwen2.5-3b-instruct", "command-r7b"} <= nc
    assert all(catalog.get(s).to_dict()["non_commercial"] for s in nc)
    assert catalog.get("qwen2.5-7b-instruct").to_dict()["non_commercial"] is False


def test_catalog_filters():
    llms = catalog.search(kind="llm")
    assert llms and all(m.kind == "llm" for m in llms)
    free = catalog.search(commercial_only=True)
    assert free and all(m.commercial_use != "no" for m in free)
    small = catalog.search(max_vram_gb=2)
    assert small and all(m.vram_infer_gb <= 2 for m in small)
    assert [m.slug for m in catalog.search(q="bge-m3")] == ["bge-m3"]
    assert all(m.finetune_modes for m in catalog.search(finetunable=True))
    assert catalog.by_hub_id("QWEN/qwen2.5-0.5b-instruct").slug == "qwen2.5-0.5b-instruct"


# ------------------------------------------------------------- spec + split


COLS = ["text", "label", "prompt", "answer", "tokens", "tags"]


def test_spec_defaults_and_bounds():
    cfg = spec.normalize("classification", {"text_column": "text", "label_column": "label"}, COLS)
    assert cfg["epochs"] == 3 and cfg["learning_rate"] == 2e-5 and "lora_r" not in cfg
    llm = spec.normalize(
        "llm_qlora", {"prompt_column": "prompt", "response_column": "answer", "lora_r": 8, "lora_alpha": 16}, COLS
    )
    assert llm["learning_rate"] == 2e-4 and llm["grad_accum"] == 4 and llm["target_modules"] == ["all-linear"]
    for bad in ({"epochs": 0}, {"epochs": 99}, {"learning_rate": -1}, {"batch_size": "x"}, {"epochs": True}):
        with pytest.raises(ApiError) as e:
            spec.normalize("classification", {"text_column": "text", "label_column": "label", **bad}, COLS)
        assert e.value.code == "finetune_param_invalid"
    with pytest.raises(ApiError) as e:
        spec.normalize("classification", {"text_column": "nope", "label_column": "label"}, COLS)
    assert e.value.code == "finetune_column_not_found"
    with pytest.raises(ApiError) as e:
        spec.normalize("classification", {"label_column": "label"}, COLS)
    assert e.value.code == "finetune_column_required"
    with pytest.raises(ApiError) as e:
        spec.normalize("llm_lora", {"prompt_column": "prompt", "response_column": "answer",
                                    "target_modules": ["q_proj; rm -rf /"]}, COLS)
    assert e.value.code == "finetune_param_invalid"
    with pytest.raises(ApiError) as e:
        spec.normalize("llm_lora", {"prompt_column": "prompt", "response_column": "answer",
                                    "lora_r": 2, "lora_alpha": 64}, COLS)
    assert e.value.code == "finetune_param_invalid"
    with pytest.raises(ApiError) as e:
        spec.normalize("magic", {}, COLS)
    assert e.value.code == "finetune_mode_invalid"


def test_agent_command_carries_data_as_one_json_argument():
    cfg = spec.normalize("ner", {"tokens_column": "tokens", "tags_column": "tags"}, COLS)
    job = spec.build_agent_job("job-1", "ner", "dslim/bert-base-NER@abc", cfg, vram_gb=6.0, data_source_id="ds1")
    assert job.command[:4] == ["python", "-I", "-m", "pycaret_server.finetune.train_script"]
    assert len(job.command) == 6 and job.command[4] == "--spec"
    payload = json.loads(job.command[5])
    assert payload["mode"] == "ner" and payload["base_model"] == "dslim/bert-base-NER@abc"
    assert job.env["FT_JOB_ID"] == "job-1" and job.resources["min_vram_gb"] == 6.0
    assert job.inputs["data"][0]["data_source_id"] == "ds1"
    assert "train_script" in spec.shell_preview(job)


def test_split_is_deterministic_disjoint_and_never_empty():
    a = split_indices(100, 0.2, 7)
    assert a == split_indices(100, 0.2, 7) and a != split_indices(100, 0.2, 8)
    tr, ev = a
    assert len(ev) == 20 and not set(tr) & set(ev) and sorted(tr + ev) == list(range(100))
    tr, ev = split_indices(3, 0.05, 1)
    assert len(ev) == 1 and len(tr) == 2


# ------------------------------------------------------------------ metrics


def test_classification_and_entity_metrics():
    assert metrics.accuracy(["a", "b", "a"], ["a", "a", "a"]) == pytest.approx(2 / 3)
    assert metrics.macro_f1(["a", "b"], ["a", "b"]) == 1.0
    assert metrics.macro_f1(["a", "a", "b"], ["a", "a", "a"]) < 0.5
    tags = ["B-PER", "I-PER", "O", "B-LOC"]
    assert metrics.entities(tags) == {("PER", 0, 2), ("LOC", 3, 4)}
    assert metrics.entities(["I-PER", "I-ORG"]) == {("PER", 0, 1), ("ORG", 1, 2)}
    res = metrics.entity_f1([tags], [["B-PER", "I-PER", "O", "O"]])
    assert res["precision"] == 1.0 and res["recall"] == 0.5 and res["f1"] == pytest.approx(2 / 3)
    assert metrics.entity_f1([tags], [["O"] * 4])["f1"] == 0.0


def test_text_metrics_and_comparison_direction():
    assert metrics.exact_match(["Hello, world!"], ["hello world"]) == 1.0
    assert metrics.token_f1("the cat sat", "the cat") == pytest.approx(0.8)
    assert metrics.token_f1("", "") == 1.0 and metrics.token_f1("a", "b") == 0.0
    assert metrics.perplexity(0.0) == 1.0
    rows = {r["metric"]: r for r in metrics.compare({"accuracy": 0.5, "eval_loss": 2.0}, {"accuracy": 0.7, "eval_loss": 1.0})}
    assert rows["accuracy"]["improved"] and rows["eval_loss"]["improved"]
    worse = metrics.compare({"eval_loss": 1.0}, {"eval_loss": 2.0})
    assert worse[0]["improved"] is False and worse[0]["higher_is_better"] is False


# ------------------------------------------------------------ training script


def test_script_helpers_without_ml_libraries(tmp_path):
    assert train_script.majority_baseline(["a", "a", "b"], ["a", "b"]) == {"accuracy": 0.5, "macro_f1": pytest.approx(1 / 3)}
    assert train_script.chat_text("sys", "hi", "yo").endswith("### Assistant\nyo")
    f = tmp_path / "d.csv"
    f.write_text("text,label\nhello,a\n,b\n", encoding="utf-8")
    assert train_script.load_rows(str(f))[0] == {"text": "hello", "label": "a"}
    assert train_script.classify_error(RuntimeError("CUDA out of memory")) == "finetune_out_of_memory"
    assert train_script.classify_error(OSError("401 Client Error gated repo")) == "finetune_model_download_failed"
    assert train_script.classify_error(ValueError("x")) == "finetune_training_failed"


def test_script_reports_missing_libraries_as_a_result_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        train_script, "importlib", SimpleNamespace(util=SimpleNamespace(find_spec=lambda name: None))
    )
    out = tmp_path / "out"
    payload = {"mode": "llm_qlora", "base_model": "x/y", "config": {}, "data_file": str(tmp_path / "none.csv"),
               "output_dir": str(out)}
    assert train_script.main(["--spec", json.dumps(payload)]) == 1
    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert res["error_code"] == "finetune_dependency_missing" and "peft" in res["error"]
    assert train_script.missing_dependencies("llm_qlora")[0] == "torch"


def test_script_emits_progress_lines(capsys):
    train_script.emit(step=1, loss=0.5)
    line = capsys.readouterr().out.strip()
    assert line.startswith("@@FT ") and json.loads(line[5:]) == {"step": 1, "loss": 0.5}


# ------------------------------------------------------------------ HTTP flow


def _csv(n: int = 40) -> bytes:
    rows = [
        {"text": f"good thing {i}" if i % 2 == 0 else f"bad thing {i}", "label": "pos" if i % 2 == 0 else "neg",
         "prompt": f"say {i}", "answer": f"ok {i}"}
        for i in range(n)
    ]
    return pd.DataFrame(rows).to_csv(index=False).encode()


def _setup(client, n=40):
    h = _admin(client)
    ws = _ws(client, h)
    r = client.post(f"{API}/workspaces/{ws}/data-sources/upload", headers=h, data={"name": "ft"},
                    files={"file": ("d.csv", io.BytesIO(_csv(n)), "text/csv")})
    assert r.status_code == 201, r.text
    return h, ws, r.json()["id"]


def _agent(ws: str, gpu_gb: float | None = 24.0, online: bool = True) -> str:
    from pycaret_server.db import ComputeAgent
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        a = ComputeAgent(
            workspace_id=ws, name="gpu-box", token_hash=uuid.uuid4().hex, token_prefix="mlfa_x",
            last_seen_at=datetime.now(UTC) if online else None,
            info={"gpus": [{"name": "A10", "memory_gb": gpu_gb}] if gpu_gb else []},
        )
        db.add(a)
        db.commit()
        return a.id


def _job_body(ds, agent, **over):
    body = {"mode": "classification", "base_model": "distilbert-base-uncased", "data_source_id": ds,
            "agent_id": agent, "config": {"text_column": "text", "label_column": "label", "epochs": 1}}
    body.update(over)
    return body


def test_catalog_routes_flag_and_gate_non_commercial_models(client: TestClient):
    h, ws, _ds = _setup(client)
    r = client.get(f"{API}/workspaces/{ws}/foundation-models", headers=h, params={"kind": "llm"})
    assert r.status_code == 200
    items = {m["slug"]: m for m in r.json()["items"]}
    assert items["command-r7b"]["non_commercial"] and items["command-r7b"]["commercial_use"] == "no"
    assert not items["qwen2.5-7b-instruct"]["non_commercial"]
    only = client.get(f"{API}/workspaces/{ws}/foundation-models", headers=h, params={"commercial_only": True}).json()
    assert "command-r7b" not in {m["slug"] for m in only["items"]}
    assert client.get(f"{API}/workspaces/{ws}/foundation-models/qwen2.5-0.5b-instruct", headers=h).json()["license"] == "apache-2.0"
    assert client.get(f"{API}/workspaces/{ws}/foundation-models/nope", headers=h).json()["code"] == "finetune_model_not_found"

    url = f"{API}/workspaces/{ws}/foundation-models/import"
    r = client.post(url, headers=h, json={"model": "command-r7b"})
    assert r.status_code == 409 and r.json()["code"] == "finetune_license_ack_required"
    r = client.post(url, headers=h, json={"model": "command-r7b", "acknowledge_license": True})
    assert r.status_code == 201, r.text
    assert r.json()["license"]["commercial_use"] == "no"
    r = client.post(url, headers=h, json={"model": "qwen2.5-0.5b-instruct", "name": "my-qwen"})
    assert r.status_code == 201 and r.json()["name"] == "my-qwen"
    models = client.get(f"{API}/workspaces/{ws}/registered-models", headers=h).json()
    assert {"my-qwen", "Command R7B"} <= {m["name"] for m in models}
    versions = client.get(f"{API}/registered-models/{r.json()['registered_model_id']}/versions", headers=h).json()
    assert versions[0]["stored_path"].startswith("hf://Qwen/Qwen2.5-0.5B-Instruct")
    assert versions[0]["params"]["license"]["license"] == "apache-2.0"


def test_hub_lookup_classifies_licenses(client: TestClient, monkeypatch):
    h, ws, _ds = _setup(client)

    async def fake_get(hub_id):
        data = {"acme/open": {"cardData": {"license": "apache-2.0"}, "sha": "abc123", "pipeline_tag": "text-generation"},
                "acme/nc": {"tags": ["license:cc-by-nc-4.0"], "gated": True}}
        return (200, data[hub_id]) if hub_id in data else (404, {})

    from pycaret_server.finetune import hub

    monkeypatch.setattr(hub, "_get", fake_get)
    url = f"{API}/workspaces/{ws}/foundation-models/lookup"
    a = client.get(url, headers=h, params={"hub_id": "acme/open"}).json()
    assert a["commercial_use"] == "yes" and a["revision"] == "abc123" and a["in_catalog"] is False
    b = client.get(url, headers=h, params={"hub_id": "acme/nc"}).json()
    assert b["commercial_use"] == "no" and b["gated"] is True and b["non_commercial"] is True
    assert client.get(url, headers=h, params={"hub_id": "acme/none"}).json()["code"] == "finetune_hub_model_not_found"
    assert client.get(url, headers=h, params={"hub_id": "bad id"}).json()["code"] == "finetune_hub_id_invalid"
    assert client.get(url, headers=h, params={"hub_id": "Qwen/Qwen2.5-7B-Instruct"}).json()["in_catalog"] is True
    assert hub.classify_license(None) == "conditions" and hub.classify_license("llama3") == "conditions"


def test_local_job_lifecycle_from_submit_to_comparison(client: TestClient):
    from pycaret_server.db import Job
    from pycaret_server.db import session as sess_mod
    from pycaret_server.finetune import service

    h, ws, ds = _setup(client)
    agent = _agent(ws)
    cfg = client.get(f"{API}/workspaces/{ws}/finetune/config", headers=h).json()
    assert cfg["agents"][0]["status"] == "online" and cfg["agents"][0]["gpus"][0]["memory_gb"] == 24.0
    assert "classification" in cfg["modes"] and cfg["hyperparameters"]["epochs"]["max"] == 10

    r = client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=h,
                    json=_job_body(ds, agent, register_as="sentiment-ft"))
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "queued" and job["mode"] == "classification" and job["train_rows"] == 40
    assert job["license"]["license"] == "apache-2.0" and job["config"]["text_column"] == "text"
    with sess_mod.session_factory() as db:
        row = db.get(Job, db_job_id(db, job["id"]))
        assert row.kind == "agent_command" and row.queue == "agent" and row.agent_id == agent
        assert row.payload["command"][3] == "pycaret_server.finetune.train_script"
        assert json.loads(row.payload["command"][5])["job_id"] == job["id"]
        assert row.requested_resources["gpu"] == 1

    again = client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=h, json=_job_body(ds, agent))
    assert again.status_code == 409 and again.json()["code"] == "finetune_job_active"

    with sess_mod.session_factory() as db:
        assert service.record_progress(db, job["id"], [
            {"step": 5, "loss": 0.9, "progress": 0.5}, {"loss": float("nan")},
            {"bogus": 1}, "junk",
        ]) == 1
    running = client.get(f"{API}/finetune/jobs/{job['id']}", headers=h).json()
    assert running["status"] == "running" and running["progress"] == 0.5 and running["history"] == [
        {"step": 5.0, "loss": 0.9, "progress": 0.5}]

    with sess_mod.session_factory() as db:
        service.record_result(db, job["id"], {
            "base_metrics": {"accuracy": 0.5, "macro_f1": 0.33, "Bad Key": 1, "nanv": float("nan")},
            "tuned_metrics": {"accuracy": 0.9, "macro_f1": 0.88, "eval_loss": 0.3},
            "samples": [{"input": "good thing 2", "expected": "pos", "base": "neg", "tuned": "pos"}] * 30,
        })
    done = client.get(f"{API}/finetune/jobs/{job['id']}", headers=h).json()
    assert done["status"] == "succeeded" and done["registered_version_id"]
    assert done["artifact_uri"] == f"agent://{agent}/{job['id']}/model"
    assert "Bad Key" not in done["base_metrics"] and "nanv" not in done["base_metrics"]
    cmp = client.get(f"{API}/finetune/jobs/{job['id']}/compare", headers=h).json()
    assert cmp["verdict"] == "better" and len(cmp["samples"]) == 20
    assert {r["metric"] for r in cmp["metrics"]} == {"accuracy", "macro_f1"}
    versions = client.get(f"{API}/registered-models/{done['registered_model_id']}/versions", headers=h).json()
    assert versions[0]["params"]["flavor"] == "hf-transformers" and versions[0]["metrics"]["accuracy"] == 0.9

    # a finished job cannot be cancelled or finished twice; it can be removed from the list
    assert client.post(f"{API}/finetune/jobs/{job['id']}/cancel", headers=h).json()["code"] == "finetune_job_state"
    with sess_mod.session_factory() as db:
        assert service.record_result(db, job["id"], {"tuned_metrics": {"accuracy": 0.1}}) is None
    assert client.delete(f"{API}/finetune/jobs/{job['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/finetune/jobs/{job['id']}", headers=h).json()["code"] == "finetune_job_not_found"
    assert client.get(f"{API}/workspaces/{ws}/finetune/jobs", headers=h).json()["items"] == []


def db_job_id(db, ft_id):
    from pycaret_server.finetune.models import FinetuneJob

    return db.get(FinetuneJob, ft_id).job_id


def test_failure_and_cancel_paths(client: TestClient):
    from pycaret_server.db import Job
    from pycaret_server.db import session as sess_mod
    from pycaret_server.finetune import service

    h, ws, ds = _setup(client)
    agent = _agent(ws)
    j1 = client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=h, json=_job_body(ds, agent)).json()
    with sess_mod.session_factory() as db:
        service.record_result(db, j1["id"], {"error": "CUDA out of memory", "error_code": "finetune_out_of_memory"})
    f = client.get(f"{API}/finetune/jobs/{j1['id']}", headers=h).json()
    assert f["status"] == "failed" and f["error_code"] == "finetune_out_of_memory"
    reg = client.post(f"{API}/finetune/jobs/{j1['id']}/register", headers=h, json={"name": "x"})
    assert reg.status_code == 409 and reg.json()["code"] == "finetune_out_of_memory"
    assert "CUDA" in reg.json()["params"]["detail"]
    j2 = client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=h, json=_job_body(ds, agent)).json()
    assert client.post(f"{API}/finetune/jobs/{j2['id']}/cancel", headers=h).json()["status"] == "cancelled"
    with sess_mod.session_factory() as db:
        assert db.get(Job, db_job_id(db, j2["id"])).status == "cancelled"
        service.record_failure(db, j2["id"], "whatever")  # already terminal: ignored
    assert client.get(f"{API}/finetune/jobs/{j2['id']}", headers=h).json()["status"] == "cancelled"
    j3 = client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=h, json=_job_body(ds, agent)).json()
    with sess_mod.session_factory() as db:
        service.record_failure(db, j3["id"], "not-a-known-code", "boom\x00")
    assert client.get(f"{API}/finetune/jobs/{j3['id']}", headers=h).json()["error_code"] == "finetune_training_failed"


def test_job_validation(client: TestClient):
    h, ws, ds = _setup(client)
    url = f"{API}/workspaces/{ws}/finetune/jobs"
    agent = _agent(ws)

    def code(body, status_=None):
        r = client.post(url, headers=h, json=body)
        if status_:
            assert r.status_code == status_, r.text
        return r.json().get("code")

    assert code(_job_body(ds, agent, mode="magic"), 422) == "finetune_mode_invalid"
    assert code(_job_body(ds, agent, base_model="qwen2.5-7b-instruct"), 422) == "finetune_model_mode_unsupported"
    assert code(_job_body(ds, agent, base_model="command-r7b", mode="llm_lora",
                          config={"prompt_column": "prompt", "response_column": "answer"}), 409) == "finetune_license_ack_required"
    assert code(_job_body(ds, agent, config={"text_column": "x", "label_column": "label"}), 422) == "finetune_column_not_found"
    assert code(_job_body(ds, None), 422) == "finetune_agent_required"
    assert code(_job_body(ds, "00000000-0000-4000-8000-000000000000"), 404) == "compute_agent_not_found"
    assert code(_job_body(ds, _agent(ws, gpu_gb=None)), 409) == "finetune_agent_no_gpu"
    assert code(_job_body(ds, _agent(ws, online=False)), 409) == "compute_agent_offline"
    assert code(_job_body("00000000-0000-4000-8000-000000000000", agent), 404) == "data_source_not_found"
    small = _job_body(ds, _agent(ws, gpu_gb=8), base_model="qwen2.5-7b-instruct", mode="llm_lora",
                      config={"prompt_column": "prompt", "response_column": "answer"})
    assert code(small, 409) == "finetune_agent_gpu_too_small"
    ok = _job_body(ds, agent, base_model="qwen2.5-0.5b-instruct", mode="llm_qlora",
                   config={"prompt_column": "prompt", "response_column": "answer", "system_prompt": "Be brief."})
    assert code(ok, 201) is None


def test_ner_rows_must_align(client: TestClient):
    h = _admin(client)
    ws = _ws(client, h)
    csv = "tokens,tags\nJohn lives here,B-PER O O\n" + "\n".join("a b,O" for _ in range(25))
    r = client.post(f"{API}/workspaces/{ws}/data-sources/upload", headers=h, data={"name": "ner"},
                    files={"file": ("n.csv", io.BytesIO(csv.encode()), "text/csv")})
    agent = _agent(ws)
    body = {"mode": "ner", "base_model": "bert-base-ner", "data_source_id": r.json()["id"], "agent_id": agent,
            "config": {"tokens_column": "tokens", "tags_column": "tags"}}
    r = client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=h, json=body)
    assert r.status_code == 422 and r.json()["code"] == "finetune_ner_misaligned"


def test_roles_and_demo(client: TestClient):
    h, ws, ds = _setup(client)
    agent = _agent(ws)
    _vid, vh = _user("viewer@example.com", ws, "viewer")
    assert client.get(f"{API}/workspaces/{ws}/foundation-models", headers=vh).status_code == 200
    assert client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=vh, json=_job_body(ds, agent)).status_code == 403
    assert client.post(f"{API}/workspaces/{ws}/foundation-models/import", headers=vh,
                       json={"model": "bge-m3"}).status_code == 403
    _oid, oh = _user("outsider@example.com")
    assert client.get(f"{API}/workspaces/{ws}/finetune/jobs", headers=oh).status_code == 403
    job = client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=h, json=_job_body(ds, agent)).json()
    assert client.get(f"{API}/finetune/jobs/{job['id']}", headers=vh).status_code == 200
    assert client.post(f"{API}/finetune/jobs/{job['id']}/cancel", headers=vh).status_code == 403
    assert client.get(f"{API}/finetune/jobs/{job['id']}", headers=oh).status_code == 403


def test_deploy_validation(client: TestClient):
    h, ws, _ds = _setup(client)
    url = f"{API}/workspaces/{ws}/foundation-models"
    r = client.post(f"{url}/bge-m3/deploy", headers=h, json={"target": "gateway"})
    assert r.json()["code"] == "finetune_deploy_unsupported"
    r = client.post(f"{url}/command-r7b/deploy", headers=h, json={"target": "gateway"})
    assert r.json()["code"] == "finetune_license_ack_required"
    r = client.post(f"{url}/qwen2.5-0.5b-instruct/deploy", headers=h, json={"target": "gateway"})
    assert r.json()["code"] == "finetune_deploy_incomplete"
    r = client.post(f"{url}/qwen2.5-0.5b-instruct/deploy", headers=h, json={"target": "moon"})
    assert r.json()["code"] == "finetune_deploy_target_invalid"
    agent = _agent(ws)
    r = client.post(f"{url}/qwen2.5-0.5b-instruct/deploy", headers=h, json={"target": "agent", "agent_id": agent, "port": 8100})
    assert r.status_code == 200, r.text
    assert "--model Qwen/Qwen2.5-0.5B-Instruct" in r.json()["command"] and r.json()["port"] == 8100


def test_monthly_cap_counts_deleted_jobs_and_shows_in_usage(client: TestClient, monkeypatch):
    from pycaret_server.config import get_settings
    from pycaret_server.db import session as sess_mod
    from pycaret_server.finetune import service

    h, ws, ds = _setup(client)
    agent = _agent(ws)
    monkeypatch.setenv("PYCARET_EVALUATION_MODE", "true")
    monkeypatch.setenv("PYCARET_PLAN_LIMITS", json.dumps({"evaluation": {"max_finetune_jobs_per_month": 2}}))
    get_settings.cache_clear()
    url = f"{API}/workspaces/{ws}/finetune/jobs"
    for _ in range(2):
        j = client.post(url, headers=h, json=_job_body(ds, agent))
        assert j.status_code == 201, j.text
        with sess_mod.session_factory() as db:
            service.record_failure(db, j.json()["id"], "finetune_training_failed")
        assert client.delete(f"{API}/finetune/jobs/{j.json()['id']}", headers=h).status_code == 204
    r = client.post(url, headers=h, json=_job_body(ds, agent))
    assert r.status_code == 429 and r.json()["code"] == "finetune_monthly_limit_reached"
    assert r.json()["params"]["cap"] == 2 and r.headers.get("retry-after")
    cfg = client.get(f"{API}/workspaces/{ws}/finetune/config", headers=h).json()
    assert cfg["jobs_this_month"] == 2 and cfg["max_jobs_per_month"] == 2
    usage = {u["key"]: u for u in client.get(f"{API}/workspaces/{ws}/billing", headers=h).json()["usage"]}
    assert usage["finetune_jobs"]["current"] == 2 and usage["finetune_jobs"]["max"] == 2
    assert usage["finetune_jobs"]["period"] == "month"


def test_disabled_server(client: TestClient, monkeypatch):
    from pycaret_server.config import get_settings

    h, ws, _ds = _setup(client)
    monkeypatch.setenv("PYCARET_FINETUNE_ENABLED", "false")
    get_settings.cache_clear()
    r = client.get(f"{API}/workspaces/{ws}/foundation-models", headers=h)
    assert r.status_code == 404 and r.json()["code"] == "finetune_disabled"


# ---------------------------------------------------------- provider-hosted


def _provider(ws: str, protocol: str = "openai", name: str = "oa") -> str:
    from pycaret_server.db import session as sess_mod
    from pycaret_server.llm_endpoints.models import LlmProvider

    with sess_mod.session_factory() as db:
        p = LlmProvider(workspace_id=ws, name=name, kind="openai", protocol=protocol,
                        base_url="https://api.openai.com/v1", enabled=True)
        db.add(p)
        db.commit()
        return p.id


def test_chat_jsonl_format():
    blob = hosted.chat_jsonl([{"prompt": "q", "response": "a"}], "be brief")
    line = json.loads(blob.decode().strip())
    assert [m["role"] for m in line["messages"]] == ["system", "user", "assistant"]
    assert json.loads(hosted.chat_jsonl([{"prompt": "q", "response": "a"}], None).decode())["messages"][0]["role"] == "user"


def test_hosted_job_against_a_fake_provider(client: TestClient, monkeypatch):
    h, ws, ds = _setup(client)
    prov = _provider(ws)
    seen: list[tuple[str, str]] = []
    states = iter(["running", "succeeded"])

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        assert request.headers["user-agent"] == "mymlflow-finetune"
        if request.url.path.endswith("/files"):
            assert b"messages" in request.content and b'purpose' in request.content
            return httpx.Response(200, json={"id": f"file-{len(seen)}"})
        if request.url.path.endswith("/fine_tuning/jobs") and request.method == "POST":
            body = json.loads(request.content)
            assert body["model"] == "gpt-4o-mini-2024-07-18" and body["hyperparameters"]["n_epochs"] == 2
            assert body["training_file"] != body["validation_file"]
            return httpx.Response(200, json={"id": "ftjob-1"})
        if request.url.path.endswith("/cancel"):
            return httpx.Response(200, json={"id": "ftjob-1", "status": "cancelled"})
        st = next(states)
        return httpx.Response(200, json={"id": "ftjob-1", "status": st,
                                         "fine_tuned_model": "ft:gpt-4o-mini:acme::abc" if st == "succeeded" else None})

    monkeypatch.setattr(hosted, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    body = {"mode": "hosted", "base_model": "gpt-4o-mini-2024-07-18", "data_source_id": ds, "provider_id": prov,
            "config": {"prompt_column": "prompt", "response_column": "answer", "epochs": 2}, "register_as": "ft-hosted"}
    r = client.post(f"{API}/workspaces/{ws}/finetune/jobs", headers=h, json=body)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["mode"] == "hosted" and job["status"] == "queued" and job["provider_id"] == prov
    assert ("POST", "/v1/fine_tuning/jobs") in seen
    r = client.post(f"{API}/finetune/jobs/{job['id']}/refresh", headers=h).json()
    assert r["status"] == "running"
    r = client.post(f"{API}/finetune/jobs/{job['id']}/refresh", headers=h).json()
    assert r["status"] == "succeeded" and r["provider_model"] == "ft:gpt-4o-mini:acme::abc"
    assert r["registered_version_id"]
    versions = client.get(f"{API}/registered-models/{r['registered_model_id']}/versions", headers=h).json()
    assert versions[0]["stored_path"].startswith("provider://") and versions[0]["params"]["flavor"] == "provider-hosted"
    # a finished hosted job needs no more polling
    assert client.post(f"{API}/finetune/jobs/{job['id']}/refresh", headers=h).json()["status"] == "succeeded"


def test_hosted_job_rules(client: TestClient, monkeypatch):
    h, ws, ds = _setup(client)
    base = {"mode": "hosted", "base_model": "gpt-4o-mini-2024-07-18", "data_source_id": ds,
            "config": {"prompt_column": "prompt", "response_column": "answer"}}
    url = f"{API}/workspaces/{ws}/finetune/jobs"
    assert client.post(url, headers=h, json={**base, "provider_id": "nope"}).json()["code"] == "llm_provider_not_found"
    anth = _provider(ws, protocol="anthropic", name="an")
    r = client.post(url, headers=h, json={**base, "provider_id": anth})
    assert r.status_code == 422 and r.json()["code"] == "finetune_provider_unsupported"
    prov = _provider(ws)

    def boom(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "secret provider text"}})

    monkeypatch.setattr(hosted, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(boom)))
    r = client.post(url, headers=h, json={**base, "provider_id": prov})
    assert r.status_code == 502 and r.json()["code"] == "finetune_provider_error"
    assert "secret provider text" not in r.text
    assert client.get(f"{API}/workspaces/{ws}/finetune/jobs", headers=h).json()["items"] == []
