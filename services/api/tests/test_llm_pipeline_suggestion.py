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
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from pycaret_server.db import User
from pycaret_server.llm.consultations import pipeline_suggestion as ps

COLUMN_KINDS = {
    "age": "numeric",
    "income": "numeric",
    "city": "categorical",
    "signup": "datetime",
    "y": "categorical",
}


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


def test_build_prompt_sends_no_extremes_and_no_stats_for_id_like_columns() -> None:
    profile = {
        "shape": {"rows": 1000},
        "columns": [
            {
                "name": "salary",
                "dtype": "float64",
                "kind": "numeric",
                "unique": 900,
                "is_id_like": False,
                "stats": {
                    "min": 18234.5,
                    "max": 987654.25,
                    "median": 55555.5,
                    "q1": 41111.5,
                    "q3": 66666.5,
                    "mean": 60000.0,
                    "std": 9000.0,
                    "skew": 1.5,
                },
            },
            {
                "name": "account_number",
                "dtype": "int64",
                "kind": "numeric",
                "unique": 1000,
                "is_id_like": True,
                "stats": {"min": 4000123, "max": 4999877, "mean": 4500321.0, "std": 1.0},
            },
        ],
    }
    _system, user = ps.build_prompt(profile, task="regression", target=None)
    for raw in ("18234.5", "987654.25", "55555.5", "41111.5", "66666.5"):
        assert raw not in user
    for raw in ("4000123", "4999877", "4500321"):
        assert raw not in user
    cols = {c["name"]: c for c in json.loads(user)["columns"]}
    assert cols["salary"]["stats"] == {"mean": 60000.0, "std": 9000.0, "skew": 1.5}
    assert "stats" not in cols["account_number"]
    assert '"min"' not in user and '"max"' not in user


def _numeric(name: str, unique: int, stats: dict, **extra) -> dict:
    return {
        "name": name,
        "dtype": "int64",
        "kind": "numeric",
        "unique": unique,
        "stats": stats,
        **extra,
    }


def test_build_prompt_withholds_stats_that_solve_back_to_cell_values() -> None:
    profile = {
        "shape": {"rows": 500},
        "columns": [
            # Constant: mean *is* the value.
            _numeric(
                "branch_code", 1, {"mean": 40213.0, "std": 0.0, "skew": 0.0}, is_constant=True
            ),
            # Two-valued codes: skew gives the split, mean + std give both codes.
            _numeric("plan_code", 2, {"mean": 7731.4, "std": 1234.5678, "skew": 0.8765}),
            # A 0/1 flag.
            _numeric("churned", 2, {"mean": 0.1234, "std": 0.3289, "skew": 2.2903}),
            # Five distinct values: still low-cardinality.
            _numeric("rating", 5, {"mean": 3.1717, "std": 1.0101, "skew": -0.4242}),
            # Few non-null rows (500 rows, 489 missing).
            _numeric("bonus", 11, {"mean": 913.37, "std": 45.45, "skew": 0.3131}, missing=489),
            # Ordinary feature: allowed.
            _numeric("visits", 80, {"mean": 12.5, "std": 4.25, "skew": 0.5}),
            # All-distinct float is a normal continuous feature, not an identifier.
            {
                "name": "price",
                "dtype": "float64",
                "kind": "numeric",
                "unique": 500,
                "is_id_like": True,
                "stats": {"mean": 99.5, "std": 10.25, "skew": 0.125},
            },
        ],
    }
    _system, user = ps.build_prompt(profile, task="classification", target=None)
    cols = {c["name"]: c for c in json.loads(user)["columns"]}
    for name in ("branch_code", "plan_code", "churned", "rating", "bonus"):
        assert "stats" not in cols[name], name
    for raw in ("40213", "7731.4", "1234.5678", "0.8765", "0.1234", "0.3289", "2.2903"):
        assert raw not in user
    for raw in ("3.1717", "1.0101", "-0.4242", "913.37", "45.45", "0.3131"):
        assert raw not in user
    assert cols["visits"]["stats"] == {"mean": 12.5, "std": 4.25, "skew": 0.5}
    assert cols["price"]["stats"] == {"mean": 99.5, "std": 10.25, "skew": 0.125}


def test_build_prompt_withholds_stats_without_a_row_count() -> None:
    profile = {"columns": [_numeric("visits", 80, {"mean": 12.5, "std": 4.25, "skew": 0.5})]}
    _system, user = ps.build_prompt(profile, task="classification", target=None)
    assert "stats" not in json.loads(user)["columns"][0]


def test_integer_id_with_missing_values_is_treated_as_id_like() -> None:
    # pandas reads an integer ID column with one gap as float64; its distinct
    # count is then rows - missing, not rows, so the profile flag misses it.
    profile = {
        "shape": {"rows": 300},
        "columns": [
            _numeric(
                "account_number",
                299,
                {"mean": 4500321.0, "std": 2887.5, "skew": 0.0013},
                dtype="float64",
                missing=1,
                integer_valued=True,
                is_id_like=False,
            ),
            # Fractional, all distinct, one gap: a measurement, keeps its stats.
            _numeric(
                "weight_kg",
                299,
                {"mean": 71.25, "std": 9.5, "skew": 0.25},
                dtype="float64",
                missing=1,
                integer_valued=False,
                is_id_like=False,
            ),
            # Whole numbers with repeats: an ordinary count feature.
            _numeric(
                "visits",
                40,
                {"mean": 12.5, "std": 4.25, "skew": 0.5},
                dtype="float64",
                missing=3,
                integer_valued=True,
            ),
        ],
    }
    _system, user = ps.build_prompt(profile, task="classification", target=None)
    cols = {c["name"]: c for c in json.loads(user)["columns"]}
    assert "stats" not in cols["account_number"]
    assert cols["account_number"]["is_id_like"] is True
    for raw in ("4500321", "2887.5", "0.0013"):
        assert raw not in user
    assert cols["weight_kg"]["stats"] == {"mean": 71.25, "std": 9.5, "skew": 0.25}
    assert cols["weight_kg"]["is_id_like"] is False
    assert cols["visits"]["stats"] == {"mean": 12.5, "std": 4.25, "skew": 0.5}


def test_profile_marks_integer_valued_numeric_columns() -> None:
    import numpy as np
    import pandas as pd

    from pycaret_server.api.data_sources import _compute_dataset_profile

    df = pd.DataFrame(
        {
            "id_with_gap": [1.0, 2.0, np.nan, 4.0],
            "ints": [1, 2, 3, 4],
            "frac": [0.5, 1.0, 1.5, 2.0],
            "city": ["a", "b", "c", "d"],
        }
    )
    cols = {c["name"]: c for c in _compute_dataset_profile(df)["columns"]}
    assert cols["id_with_gap"]["integer_valued"] is True
    assert cols["ints"]["integer_valued"] is True
    assert cols["frac"]["integer_valued"] is False
    assert cols["city"]["integer_valued"] is False


def test_colliding_long_names_get_unique_prompt_names_and_resolve_one_to_one() -> None:
    prefix = "Q12: How satisfied are you with the following aspect of our service " * 3
    a = prefix + " - delivery speed"
    b = prefix + " - packaging"
    names = [a, b]
    naive_a = ps.prompt_name_map(names)[a]
    # A real, short column whose name equals what ``a`` would be shown as.
    c = naive_a
    shown = ps.prompt_name_map([a, b, c])
    assert len(set(shown.values())) == 3
    assert shown[c] == c
    assert shown[a] != c and shown[a] != shown[b]
    assert all(len(v) <= ps.MAX_COLUMN_NAME_CHARS + 10 for v in shown.values())

    profile = {"columns": [{"name": n, "kind": "categorical"} for n in (a, b, c)]}
    payload = json.loads(ps.build_prompt(profile, task="classification", target=None)[1])
    assert [col["name"] for col in payload["columns"]] == [shown[a], shown[b], shown[c]]
    assert a not in json.dumps(payload) and b not in json.dumps(payload)

    kinds = {a: "categorical", b: "categorical", c: "categorical"}
    cfg, flags = ps.sanitize_suggestion(
        {
            "steps": [
                {"type": "one_hot_encoding", "columns": [shown[b]]},
                {"type": "frequency_encoding", "columns": [c]},
                {"type": "label_encoding", "columns": [shown[a]]},
                # The old ambiguous form (bare prefix) matches nothing.
                {"type": "ordinal_encoding", "columns": [prefix[:120] + "..."]},
            ]
        },
        task="classification",
        column_kinds=kinds,
        target=None,
    )
    assert [s["columns"] for s in cfg["steps"]] == [[b], [c], [a]]
    assert any(f.startswith("unknown_column_dropped") for f in flags)


def test_column_params_resolve_prompt_names() -> None:
    long_name = "customer region as captured by the legacy CRM export " * 4
    shown = ps.prompt_name_map([long_name])[long_name]
    cfg, flags = ps.sanitize_suggestion(
        {
            "steps": [
                {
                    "type": "rename_columns",
                    "columns": [shown],
                    "params": {"mapping": {shown: "region"}},
                }
            ]
        },
        task="classification",
        column_kinds={long_name: "categorical", "y": "categorical"},
        target="y",
    )
    assert flags == []
    assert cfg["steps"][0]["columns"] == [long_name]
    assert cfg["steps"][0]["params"] == {"mapping": {long_name: "region"}}


def test_long_column_names_are_capped_in_prompt_and_resolved_back() -> None:
    long_name = "x" * 400
    profile = {"columns": [{"name": long_name, "kind": "numeric", "stats": {"mean": 1.0}}]}
    _system, user = ps.build_prompt(profile, task="classification", target=None)
    shown = json.loads(user)["columns"][0]["name"]
    assert len(shown) <= ps.MAX_COLUMN_NAME_CHARS + 3
    assert long_name not in user
    cfg, flags = ps.sanitize_suggestion(
        {"steps": [{"type": "standard_scaler", "columns": [shown]}]},
        task="classification",
        column_kinds={long_name: "numeric"},
        target=None,
    )
    assert flags == []
    assert cfg["steps"][0]["columns"] == [long_name]


def test_build_prompt_caps_column_count() -> None:
    cols = [{"name": f"c{i}", "kind": "categorical"} for i in range(ps.MAX_COLUMNS_IN_PROMPT + 5)]
    payload = json.loads(ps.build_prompt({"columns": cols}, task="classification", target=None)[1])
    assert len(payload["columns"]) == ps.MAX_COLUMNS_IN_PROMPT
    assert payload["columns_total"] == ps.MAX_COLUMNS_IN_PROMPT + 5


def test_sanitize_drops_step_without_columns() -> None:
    cfg, flags = _sanitize({"steps": [{"type": "standard_scaler", "columns": []}]})
    assert cfg["steps"] == []
    assert "step_dropped_no_columns: standard_scaler" in flags


def test_sanitize_type_checks_free_form_params() -> None:
    cfg, flags = _sanitize(
        {
            "steps": [
                {"type": "imputation", "columns": ["age"], "params": {"fill_value": {"a": 1}}},
                {"type": "imputation", "columns": ["income"], "params": {"fill_value": 0}},
                {"type": "date_extraction", "columns": ["signup"], "params": {"parts": ["eon"]}},
                {"type": "rename_columns", "columns": ["city"], "params": {"mapping": {"y": "z"}}},
            ]
        }
    )
    params = {s["type"] + ":" + ",".join(s["columns"]): s["params"] for s in cfg["steps"]}
    assert params["imputation:age"] == {}
    assert params["imputation:income"] == {"fill_value": 0}
    assert params["date_extraction:signup"] == {}
    assert params["rename_columns:city"] == {}
    assert "invalid_param_dropped: imputation.fill_value" in flags
    assert "invalid_param_dropped: date_extraction.parts" in flags
    assert "invalid_param_dropped: rename_columns.mapping" in flags

    ok, ok_flags = _sanitize(
        {
            "steps": [
                {"type": "date_extraction", "columns": ["signup"], "params": {"parts": ["year"]}},
                {
                    "type": "rename_columns",
                    "columns": ["city"],
                    "params": {"mapping": {"city": "town"}},
                },
            ]
        }
    )
    assert [s["params"] for s in ok["steps"]] == [
        {"parts": ["year"]},
        {"mapping": {"city": "town"}},
    ]
    assert ok_flags == []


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
    rows = ["age,income,city,visits,y"]
    for i in range(30):
        age = "" if i % 7 == 0 else str(20 + i)
        city = ["paris", "rome", "oslo"][i % 3]
        rows.append(f"{age},{1000 + i * 37},{city},{(i * 7) % 12},{i % 2}")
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
    assert {c["name"] for c in prompt["columns"]} == {"age", "income", "city", "visits", "y"}
    assert "paris" not in body["prompt"]
    assert '"min"' not in body["prompt"] and '"max"' not in body["prompt"]

    # Aggregates do reach the prompt through the real profile for a column
    # that qualifies (catches type drift that would silently withhold all).
    cols = {c["name"]: c for c in prompt["columns"]}
    visits = cols["visits"]["stats"]
    assert set(visits) == {"mean", "std", "skew"}
    assert all(isinstance(v, (int, float)) for v in visits.values())
    assert visits["mean"] == pytest.approx(5.5, abs=1e-4)
    # Identifiers are withheld: income is one distinct int per row, and age
    # is whole numbers, all distinct, read as float64 because of its gaps.
    assert "stats" not in cols["income"] and cols["income"]["is_id_like"] is True
    assert "stats" not in cols["age"] and cols["age"]["is_id_like"] is True

    # Advisory only: the spec is unchanged and no run was started.
    after = client.get(f"/api/v1/pipeline-specs/{spec_id}", headers=headers).json()
    assert after["version"] == before["version"]
    assert after["steps"] == before["steps"]
    history = client.get(f"/api/v1/workspaces/{ws}/llm/consultations", headers=headers).json()
    assert [h["id"] for h in history] == [body["id"]]


def test_suggest_pipeline_builds_the_prompt_name_map_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, _ws, spec_id = _setup(client)
    calls: list[list[str]] = []
    real = ps.prompt_name_map

    def counting(names: list[str]) -> dict[str, str]:
        calls.append(list(names))
        return real(names)

    monkeypatch.setattr(ps, "prompt_name_map", counting)
    r = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": spec_id}, headers=headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["error"] is None
    # The route computes it once and shares it with the prompt and sanitizer.
    assert calls == [["age", "income", "city", "visits", "y"]]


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
    # LL-2: the raw provider text stays in the server log; the client gets a
    # generic description of the failure.
    assert "provider down" not in body["error"]
    assert "did not respond in time" in body["error"]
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

    # Recorded once: a second decision cannot overwrite the first.
    again = client.post(
        f"/api/v1/llm/consultations/{cid}/decision", json={"decision": "rejected"}, headers=headers
    )
    assert again.status_code == 409
    got = client.get(f"/api/v1/llm/consultations/{cid}", headers=headers).json()
    assert got["response_json"]["decision"]["status"] == "accepted"


def test_decision_only_on_successful_pipeline_suggestions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pycaret_server.db import LLMConsultation
    from pycaret_server.db import session as sess_mod
    from pycaret_server.llm import providers

    headers, ws, spec_id = _setup(client)
    with sess_mod.session_factory() as db:
        other = LLMConsultation(
            workspace_id=ws,
            type="dataset_analysis",
            provider="anthropic",
            model_name="fake",
            prompt="{}",
            response_json={},
            created_by=db.scalars(select(User.id)).first(),
        )
        db.add(other)
        db.commit()
        other_id = other.id
    r = client.post(
        f"/api/v1/llm/consultations/{other_id}/decision",
        json={"decision": "accepted"},
        headers=headers,
    )
    assert r.status_code == 400

    class _Boom:
        def complete(self, **_kwargs):
            raise TimeoutError("provider down")

    monkeypatch.setitem(providers._FACTORIES, "anthropic", lambda **_kw: _Boom())
    failed = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": spec_id}, headers=headers
    ).json()
    assert failed["error"]
    r = client.post(
        f"/api/v1/llm/consultations/{failed['id']}/decision",
        json={"decision": "accepted"},
        headers=headers,
    )
    assert r.status_code == 400


def _user_headers(ws: str, role: str | None, email: str) -> dict:
    """A non-superuser; a member of ``ws`` with ``role`` unless ``role`` is None."""
    from pycaret_server.auth import create_access_token, hash_password
    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        u = User(
            email=email,
            display_name=email,
            password_hash=hash_password("supersecret"),
            is_active=True,
            is_superuser=False,
        )
        db.add(u)
        db.flush()
        if role is not None:
            db.add(WorkspaceMember(workspace_id=ws, user_id=u.id, role=role))
        db.commit()
        uid = u.id
    token = create_access_token(user_id=uid, email=email, is_superuser=False)
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("role", ["viewer", "service_account", None])
def test_viewer_gets_403_and_non_member_404(client: TestClient, role: str | None) -> None:
    # Project roles (Task 27): a read-only member is refused (403); someone
    # outside the workspace cannot even see the spec (404, no id probing).
    expected = 403 if role else 404
    headers, ws, spec_id = _setup(client)
    cid = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": spec_id}, headers=headers
    ).json()["id"]
    other = _user_headers(ws, role, f"{role or 'outsider'}@example.com")

    r = client.post(
        "/api/v1/llm/suggest-pipeline", json={"pipeline_spec_id": spec_id}, headers=other
    )
    assert r.status_code == expected
    r = client.post(
        f"/api/v1/llm/consultations/{cid}/decision", json={"decision": "accepted"}, headers=other
    )
    assert r.status_code == expected
    got = client.get(f"/api/v1/llm/consultations/{cid}", headers=headers).json()
    assert "decision" not in got["response_json"]
