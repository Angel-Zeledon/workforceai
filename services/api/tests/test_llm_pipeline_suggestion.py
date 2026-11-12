"""Pipeline assistant (Task 34): advisory LLM suggestion for Pipeline Studio.

Covers the catalogue validation of untrusted model output (unit level) and
the ``/llm/suggest-pipeline`` + ``/llm/consultations/{id}/decision`` routes
end-to-end with the fake provider. The suggestion must never touch the spec
or start a run.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.llm.consultations import pipeline_suggestion as ps

COLUMN_KINDS = {"age": "numeric", "income": "numeric", "city": "categorical", "y": "categorical"}


def _sanitize(raw):
    return ps.sanitize_suggestion(raw, task="classification", column_kinds=COLUMN_KINDS, target="y")


# ================================================================= unit


def test_sanitize_keeps_valid_steps_and_algorithms() -> None:
    cfg, flags = _sanitize(
        {
            "steps": [
                {"type": "imputation", "columns": ["age"], "params": {"strategy": "median"}},
                {"type": "one_hot_encoding", "columns": ["city"]},
                {"type": "standard_scaler", "columns": ["age", "income"]},
            ],
            "algorithms": [{"id": "lr"}, {"id": "rf", "params": {"max_depth": 5}}],
        }
    )
    assert flags == []
    assert [s["type"] for s in cfg["steps"]] == [
        "imputation",
        "one_hot_encoding",
        "standard_scaler",
    ]
    assert all(s["id"] and s["enabled"] is True for s in cfg["steps"])
    assert cfg["steps"][0]["params"] == {"strategy": "median"}
    assert cfg["algorithms"] == [
        {"id": "lr", "mode": "auto", "params": {}},
        {"id": "rf", "mode": "manual", "params": {"max_depth": 5}},
    ]


def test_sanitize_drops_unknown_step_kind_and_flags_it() -> None:
    cfg, flags = _sanitize({"steps": [{"type": "quantum_magic", "columns": ["age"]}]})
    assert cfg["steps"] == []
    assert any(f.startswith("unknown_step_kind_dropped") for f in flags)


def test_sanitize_drops_unknown_columns_and_target() -> None:
    cfg, flags = _sanitize(
        {"steps": [{"type": "standard_scaler", "columns": ["age", "ghost", "y"]}]}
    )
    assert cfg["steps"][0]["columns"] == ["age"]
    assert "unknown_column_dropped: ghost" in flags
    assert "target_column_removed_from_step: standard_scaler" in flags


def test_sanitize_drops_step_left_without_columns() -> None:
    cfg, flags = _sanitize({"steps": [{"type": "standard_scaler", "columns": ["ghost"]}]})
    assert cfg["steps"] == []
    assert "step_dropped_no_valid_columns: standard_scaler" in flags


def test_sanitize_drops_unknown_and_invalid_step_params() -> None:
    cfg, flags = _sanitize(
        {
            "steps": [
                {
                    "type": "imputation",
                    "columns": ["age"],
                    "params": {"strategy": "telepathy", "bogus": 1},
                }
            ]
        }
    )
    assert cfg["steps"][0]["params"] == {}
    assert "invalid_param_dropped: imputation.strategy" in flags
    assert "unknown_param_dropped: imputation.bogus" in flags


def test_sanitize_drops_step_with_wrong_dtype() -> None:
    # A scaler on a categorical column is rejected by the schema simulation.
    cfg, flags = _sanitize({"steps": [{"type": "standard_scaler", "columns": ["city"]}]})
    assert cfg["steps"] == []
    assert any(f.startswith("step_dropped_invalid_for_dataset") for f in flags)


def test_sanitize_drops_unknown_algorithms_and_params() -> None:
    cfg, flags = _sanitize(
        {
            "algorithms": [
                "lr",
                {"id": "gpt_forest"},
                {"id": "rf", "params": {"warp_factor": 9, "max_depth": "deep"}},
                {"id": "lr"},
            ]
        }
    )
    assert [a["id"] for a in cfg["algorithms"]] == ["lr", "rf"]
    assert cfg["algorithms"][1] == {"id": "rf", "mode": "auto", "params": {}}
    assert "unknown_algorithm_dropped: gpt_forest" in flags
    assert "invalid_algorithm_param_dropped: rf.warp_factor" in flags
    assert "invalid_algorithm_param_dropped: rf.max_depth" in flags


def test_sanitize_never_raises_on_garbage() -> None:
    for raw in (None, "steps", [1, 2], {"steps": "x", "algorithms": 3}, {"steps": [1, None]}):
        cfg, flags = _sanitize(raw)
        assert cfg == {"steps": [], "algorithms": []}
        assert flags


def test_build_prompt_carries_profile_only_no_values() -> None:
    profile = {
        "shape": {"rows": 3},
        "columns": [
            {
                "name": "city",
                "dtype": "object",
                "kind": "categorical",
                "missing_pct": 0.0,
                "unique": 2,
                "cardinality_pct": 0.66,
                "top_values": [{"value": "SECRET-PARIS", "count": 2}],
            },
            {
                "name": "age",
                "dtype": "float64",
                "kind": "numeric",
                "missing_pct": 0.1,
                "unique": 3,
                "stats": {"min": 1.0, "max": 3.0, "mean": 2.0, "std": 1.0, "skew": 0.0},
                "histogram": {"counts": [1, 1, 1]},
            },
        ],
        "sample": [{"city": "SECRET-PARIS", "age": 1.0}],
    }
    system, user = ps.build_prompt(profile, task="classification", target="y")
    assert "SECRET-PARIS" not in user
    payload = json.loads(user)
    assert payload["task"] == "classification"
    assert payload["target"] == "y"
    assert {c["name"] for c in payload["columns"]} == {"city", "age"}
    assert "histogram" not in user and "top_values" not in user and "sample" not in payload
    assert any(s["type"] == "imputation" for s in payload["available_steps"])
    assert any(a["id"] == "lr" for a in payload["available_algorithms"])
    assert "Never invent" in system


# ========================================================== integration

CANNED = {
    "suggested_config_json": {
        "steps": [
            {"type": "imputation", "columns": ["age"], "params": {"strategy": "median"}},
            {"type": "one_hot_encoding", "columns": ["city"]},
            {"type": "hyperdrive", "columns": ["age"]},
        ],
        "algorithms": [{"id": "lr"}, {"id": "rf"}, {"id": "not_a_model"}],
    },
    "suggested_action": "Impute age, one-hot city, compare lr and rf.",
    "reasoning_summary": "age has missing values; city is low-cardinality categorical.",
    "risk_flags": ["small_sample"],
}


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "llm-pipe.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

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
    from pycaret_server.llm.providers import register_fake_for_tests
    from pycaret_server.llm.router import reset_router

    Base.metadata.create_all(sess_mod.engine)
    reset_router()
    register_fake_for_tests(canned_response=CANNED)

    with TestClient(create_app()) as c:
        yield c

    reset_router()


def _setup(client: TestClient, *, with_llm: bool = True) -> tuple[dict, str, str]:
    """Bootstrap admin + project + dataset + spec; return (headers, ws_id, spec_id)."""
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
    if with_llm:
        r = client.put(
            f"/api/v1/workspaces/{ws}/llm/settings",
            headers=headers,
            json={"provider": "anthropic", "model_name": "fake", "api_key": "sk"},
        )
        assert r.status_code == 200, r.text
    project = client.post(
        f"/api/v1/workspaces/{ws}/projects", json={"name": "P"}, headers=headers
    ).json()["id"]
    rows = ["age,income,city,y"]
    for i in range(30):
        age = "" if i % 7 == 0 else str(20 + i)
        rows.append(f"{age},{1000 + i * 37},{['paris', 'rome', 'oslo'][i % 3]},{i % 2}")
    csv = ("\n".join(rows) + "\n").encode()
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        files={"file": ("people.csv", BytesIO(csv), "text/csv")},
        data={"name": "people.csv"},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    ds = r.json()["id"]
    r = client.post(f"/api/v1/data-sources/{ds}/refresh", headers=headers)
    assert r.status_code == 201, r.text
    r = client.post(
        f"/api/v1/projects/{project}/pipeline-specs",
        json={
            "name": "Spec",
            "task": "classification",
            "target_column": "y",
            "dataset_id": r.json()["id"],
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return headers, ws, r.json()["id"]


def test_suggest_pipeline_persists_validated_consultation(client: TestClient) -> None:
    headers, ws, spec_id = _setup(client)
    before = client.get(f"/api/v1/pipeline-specs/{spec_id}", headers=headers).json()

    r = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": spec_id}, headers=headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["type"] == "pipeline_recommendation"
    assert body["error"] is None
    cfg = body["generated_config_json"]
    assert [s["type"] for s in cfg["steps"]] == ["imputation", "one_hot_encoding"]
    assert [a["id"] for a in cfg["algorithms"]] == ["lr", "rf"]
    resp = body["response_json"]
    assert resp["suggested_config_json"] == cfg
    assert resp["reasoning_summary"].startswith("age has missing")
    assert resp["suggested_action"]
    assert "small_sample" in resp["risk_flags"]
    assert "unknown_step_kind_dropped: hyperdrive" in resp["risk_flags"]
    assert "unknown_algorithm_dropped: not_a_model" in resp["risk_flags"]

    # The prompt is the profile: column names yes, cell values no.
    prompt = json.loads(body["prompt"])
    assert {c["name"] for c in prompt["columns"]} == {"age", "income", "city", "y"}
    assert "paris" not in body["prompt"]

    # Advisory only: the spec is unchanged and no run was started.
    after = client.get(f"/api/v1/pipeline-specs/{spec_id}", headers=headers).json()
    assert after["version"] == before["version"]
    assert after["steps"] == before["steps"]
    history = client.get(f"/api/v1/workspaces/{ws}/llm/consultations", headers=headers).json()
    assert [h["id"] for h in history] == [body["id"]]


def test_suggest_pipeline_without_provider_is_400(client: TestClient) -> None:
    headers, _ws, spec_id = _setup(client, with_llm=False)
    r = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": spec_id}, headers=headers
    )
    assert r.status_code == 400
    assert "No LLM provider" in r.json()["detail"]


def test_suggest_pipeline_unknown_spec_is_404(client: TestClient) -> None:
    headers, _ws, _spec = _setup(client)
    r = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": "nope"}, headers=headers
    )
    assert r.status_code == 404


def test_suggest_pipeline_provider_failure_returns_audited_error(
    client: TestClient, monkeypatch
) -> None:
    from pycaret_server.llm import providers

    class _Boom:
        def complete(self, **_kwargs):
            raise TimeoutError("provider down")

    monkeypatch.setitem(providers._FACTORIES, "anthropic", lambda **_kw: _Boom())
    headers, _ws, spec_id = _setup(client)
    r = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": spec_id}, headers=headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "provider down" in body["error"]
    assert body["response_json"]["risk_flags"] == ["provider_error"]
    assert body["generated_config_json"] is None


def test_record_decision(client: TestClient) -> None:
    headers, _ws, spec_id = _setup(client)
    cid = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": spec_id}, headers=headers
    ).json()["id"]

    r = client.post(
        f"/api/v1/llm/consultations/{cid}/decision",
        json={"decision": "accepted"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    decision = r.json()["response_json"]["decision"]
    assert decision["status"] == "accepted"
    assert decision["decided_by"]
    # The suggestion itself is untouched by the decision.
    assert r.json()["generated_config_json"]["algorithms"]

    bad = client.post(
        f"/api/v1/llm/consultations/{cid}/decision", json={"decision": "maybe"}, headers=headers
    )
    assert bad.status_code == 422
    missing = client.post(
        "/api/v1/llm/consultations/nope/decision", json={"decision": "rejected"}, headers=headers
    )
    assert missing.status_code == 404
