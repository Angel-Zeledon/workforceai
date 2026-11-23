"""Integration tests for the LLM advisory surface.

Uses `FakeLLMProvider` registered under every provider name so the router's
full dispatch path is exercised without hitting real APIs.
"""

from __future__ import annotations

import io
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "llm.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.llm.providers import register_fake_for_tests
    from pycaret_server.llm.router import reset_router

    Base.metadata.create_all(sess_mod.engine)
    reset_router()
    # Install the fake under every provider name so real SDKs are never hit.
    register_fake_for_tests(
        canned_response={
            "suggested_config_json": {
                "task_type": "classification",
                "target": "target",
                "primary_metric": "auc",
            },
            "suggested_action": "Run a classification compare on this dataset.",
            "reasoning_summary": "Target column has 3 classes; dataset is balanced and small.",
            "risk_flags": ["small_sample"],
        }
    )

    app = create_app()
    with TestClient(app) as c:
        yield c

    reset_router()


# ------------------------------------------------------------ helpers


def _bootstrap(client: TestClient) -> dict:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _auth(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


# ------------------------------------------------------------ settings CRUD


def test_settings_empty_initially(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    r = client.get(f"/api/v1/workspaces/{ws}/llm/settings", headers=_auth(tokens))
    assert r.status_code == 200
    assert r.json() is None


def test_upsert_settings_admin_gated_and_hides_key(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]

    payload = {
        "provider": "anthropic",
        "api_key": "sk-test-abc-123",
        "model_name": "claude-sonnet-4-5",
        "enabled": True,
    }
    r = client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json=payload,
        headers=_auth(tokens),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "anthropic"
    assert body["model_name"] == "claude-sonnet-4-5"
    assert body["enabled"] is True
    assert body["has_api_key"] is True
    assert "api_key" not in body  # never leaked
    assert "api_key_encrypted" not in body


def test_upsert_settings_rejects_unknown_provider(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    r = client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "elephant", "model_name": "x", "api_key": "k"},
        headers=_auth(tokens),
    )
    assert r.status_code == 400


def test_switching_provider_disables_previous(client: TestClient) -> None:
    """Uniqueness is on (workspace_id, provider); switching providers flips
    the prior `enabled` row to False but keeps the row for audit."""
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "anthropic", "model_name": "c", "api_key": "a"},
        headers=_auth(tokens),
    )
    client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "openai", "model_name": "gpt-x", "api_key": "b"},
        headers=_auth(tokens),
    )
    active = client.get(f"/api/v1/workspaces/{ws}/llm/settings", headers=_auth(tokens)).json()
    assert active["provider"] == "openai"
    assert active["model_name"] == "gpt-x"


def test_test_connection_against_fake_provider(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "anthropic", "model_name": "c", "api_key": "a"},
        headers=_auth(tokens),
    )
    r = client.post(
        f"/api/v1/workspaces/{ws}/llm/test-connection",
        headers=_auth(tokens),
    )
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert r.json()["provider"] == "anthropic"
    assert r.json()["latency_ms"] is not None


def test_test_connection_400_when_no_provider_configured(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    r = client.post(f"/api/v1/workspaces/{ws}/llm/test-connection", headers=_auth(tokens))
    assert r.status_code == 400


# ------------------------------------------------------------ analyze-dataset


def _upload_iris_csv(client: TestClient, tokens: dict, ws_id: str) -> str:
    import sklearn.datasets as sk

    bundle = sk.load_iris(as_frame=True)
    df = bundle.frame.copy()
    if bundle.target.name != "target":
        df = df.rename(columns={bundle.target.name: "target"})
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        headers=_auth(tokens),
        data={"name": "iris"},
        files={"file": ("iris.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_analyze_dataset_happy_path(client: TestClient) -> None:
    """End-to-end: upload CSV → configure LLM → analyze → read back via history."""
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]

    # Must configure LLM before consulting.
    client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "anthropic", "model_name": "claude-sonnet-4-5", "api_key": "k"},
        headers=_auth(tokens),
    )

    ds_id = _upload_iris_csv(client, tokens, ws)

    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers=_auth(tokens),
        json={"data_source_id": ds_id, "workspace_id": ws, "task_type_hint": "classification"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["type"] == "dataset_analysis"
    assert body["provider"] == "anthropic"
    assert body["model_name"] == "claude-sonnet-4-5"
    assert body["generated_config_json"]["task_type"] == "classification"
    assert body["response_json"]["suggested_action"]
    assert body["latency_ms"] is not None
    # Prompt is captured for audit.
    assert "iris" in body["prompt"].lower() or "target" in body["prompt"].lower()

    # History lists it.
    hist = client.get(f"/api/v1/workspaces/{ws}/llm/consultations", headers=_auth(tokens)).json()
    assert len(hist) == 1
    assert hist[0]["id"] == body["id"]

    # Single fetch.
    one = client.get(f"/api/v1/llm/consultations/{body['id']}", headers=_auth(tokens)).json()
    assert one["id"] == body["id"]
    assert one["response_json"] == body["response_json"]


def test_analyze_dataset_requires_configured_llm(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    ds_id = _upload_iris_csv(client, tokens, ws)
    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers=_auth(tokens),
        json={"data_source_id": ds_id, "workspace_id": ws},
    )
    assert r.status_code == 400
    assert "No LLM provider configured" in r.json()["detail"]


def test_analyze_dataset_rejects_non_csv_source(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "anthropic", "model_name": "c", "api_key": "k"},
        headers=_auth(tokens),
    )
    # Register a non-file connector — LLM analyze is csv-only for v1.
    s3 = client.post(
        f"/api/v1/workspaces/{ws}/data-sources",
        headers=_auth(tokens),
        json={"name": "feed", "kind": "http", "config": {"url": "https://example.invalid/x"}},
    ).json()
    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers=_auth(tokens),
        json={"data_source_id": s3["id"], "workspace_id": ws},
    )
    assert r.status_code == 400


# ------------------------------------------------- security: LL-3 / LL-4 / LL-5


def _member_headers(ws: str, role: str, email: str) -> dict:
    """A non-superuser member of ``ws`` holding ``role``."""
    from pycaret_server.auth import create_access_token, hash_password
    from pycaret_server.db import User, WorkspaceMember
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
        db.add(WorkspaceMember(workspace_id=ws, user_id=u.id, role=role))
        db.commit()
        uid = u.id
    token = create_access_token(user_id=uid, email=email, is_superuser=False)
    return {"Authorization": f"Bearer {token}"}


def _configured_ws_with_csv(client: TestClient) -> tuple[dict, str, str]:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "anthropic", "model_name": "c", "api_key": "k"},
        headers=_auth(tokens),
    )
    return tokens, ws, _upload_iris_csv(client, tokens, ws)


@pytest.mark.parametrize("role", ["viewer", "service_account"])
def test_read_only_roles_cannot_trigger_paid_llm_calls(client: TestClient, role: str) -> None:
    """LL-3: a read-only workspace role must not spend the workspace's LLM budget."""
    tokens, ws, ds_id = _configured_ws_with_csv(client)
    ro = _member_headers(ws, role, f"{role}@example.com")

    r = client.post(f"/api/v1/workspaces/{ws}/llm/test-connection", headers=ro)
    assert r.status_code == 403, r.text
    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers=ro,
        json={"data_source_id": ds_id, "workspace_id": ws},
    )
    assert r.status_code == 403, r.text
    r = client.post(
        "/api/v1/llm/design-experiment",
        headers=ro,
        json={"data_source_id": ds_id, "workspace_id": ws, "goal": "predict species"},
    )
    assert r.status_code == 403, r.text
    # Nothing was sent, so nothing was audited.
    hist = client.get(f"/api/v1/workspaces/{ws}/llm/consultations", headers=_auth(tokens))
    assert hist.json() == []
    # Reading the history stays open to them.
    assert client.get(f"/api/v1/workspaces/{ws}/llm/consultations", headers=ro).status_code == 200


def test_writer_roles_can_still_consult(client: TestClient) -> None:
    _tokens, ws, ds_id = _configured_ws_with_csv(client)
    member = _member_headers(ws, "data_scientist", "ds@example.com")
    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers=member,
        json={"data_source_id": ds_id, "workspace_id": ws},
    )
    assert r.status_code == 200, r.text


def test_llm_calls_are_rate_limited_per_user(client: TestClient, monkeypatch) -> None:
    """LL-3: a per-user limit on paid LLM calls bounds runaway spend."""
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RATE_LIMIT_LLM_USER", "2")
    get_settings.cache_clear()
    tokens, ws, ds_id = _configured_ws_with_csv(client)
    body = {"data_source_id": ds_id, "workspace_id": ws}
    for _ in range(2):
        r = client.post("/api/v1/llm/analyze-dataset", headers=_auth(tokens), json=body)
        assert r.status_code == 200, r.text
    r = client.post("/api/v1/llm/analyze-dataset", headers=_auth(tokens), json=body)
    assert r.status_code == 429
    assert r.headers.get("Retry-After")
    # The limit is shared across LLM routes, test-connection included.
    r = client.post(f"/api/v1/workspaces/{ws}/llm/test-connection", headers=_auth(tokens))
    assert r.status_code == 429
    # Another user has their own budget.
    other = _member_headers(ws, "data_scientist", "ds2@example.com")
    r = client.post("/api/v1/llm/analyze-dataset", headers=other, json=body)
    assert r.status_code == 200, r.text


def _pii_csv() -> bytes:
    rows = ["email,salary,city,label"]
    for i in range(30):
        rows.append(f"person{i}@secret.example,{50000 + i * 1371},Town{i % 7},{i % 2}")
    return ("\n".join(rows) + "\n").encode()


def test_dataset_and_experiment_prompts_carry_no_cell_values() -> None:
    """LL-4: the older consultations follow T34's privacy contract (no sample values)."""
    from pycaret_server.llm.consultations import dataset_analysis, experiment_design

    csv = _pii_csv()
    _s, user_a = dataset_analysis.build_prompt(csv, "classification")
    _s, user_b = experiment_design.build_prompt(csv, "predict label")
    for prompt in (user_a, user_b):
        assert "sample_values" not in prompt
        assert "@secret.example" not in prompt
        assert "Town" not in prompt
        assert "50000" not in prompt and "51371" not in prompt
        # Column names, types and cardinality still go out.
        assert '"email"' in prompt and '"salary"' in prompt
        assert "n_unique_in_sample" in prompt


def test_analyze_dataset_prompt_audit_has_no_cell_values(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "anthropic", "model_name": "c", "api_key": "k"},
        headers=_auth(tokens),
    )
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=_auth(tokens),
        data={"name": "people"},
        files={"file": ("people.csv", io.BytesIO(_pii_csv()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers=_auth(tokens),
        json={"data_source_id": r.json()["id"], "workspace_id": ws},
    )
    assert r.status_code == 200, r.text
    assert "@secret.example" not in r.json()["prompt"]


def _seed_run_pipeline_drift(client: TestClient, tokens: dict, ws: str) -> dict:
    """A failed run, a pipeline from it, a deployment and a drift report.

    Rows are inserted directly: the gate under test runs before any of their
    content is read, so no real training is needed.
    """
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import Deployment, DriftReport, Pipeline, Run, get_session

    h = _auth(tokens)
    project = client.post(f"/api/v1/workspaces/{ws}/projects", json={"name": "P"}, headers=h)
    assert project.status_code == 201, project.text
    exp = client.post(
        f"/api/v1/projects/{project.json()['id']}/experiments",
        json={"name": "e", "task": "classification", "target": "target"},
        headers=h,
    )
    assert exp.status_code == 201, exp.text
    me = client.get("/api/v1/auth/me", headers=h).json()["id"]
    s = get_session()
    try:
        run = Run(experiment_id=exp.json()["id"], status="failed", error="boom", created_by=me)
        s.add(run)
        s.flush()
        pipeline = Pipeline(
            workspace_id=ws,
            name="p",
            model_id="lr",
            sha256="a" * 64,
            stored_path="/tmp/x.pkl",
            tags=[],
            origin_run_id=run.id,
            created_by=me,
        )
        s.add(pipeline)
        s.flush()
        dep = Deployment(
            workspace_id=ws,
            pipeline_id=pipeline.id,
            endpoint_slug="p-v1",
            status="active",
            auth_mode="workspace",
            created_by=me,
        )
        s.add(dep)
        s.flush()
        end = datetime.now(UTC)
        report = DriftReport(
            deployment_id=dep.id,
            window_start=end - timedelta(days=7),
            window_end=end,
            drift_score=0.3,
            drift_status="moderate",
            feature_drift_json={},
            created_by=me,
        )
        s.add(report)
        s.commit()
        return {"run": run.id, "pipeline": pipeline.id, "report": report.id}
    finally:
        s.close()


@pytest.mark.parametrize("role", ["viewer", "service_account"])
def test_read_only_roles_cannot_trigger_run_and_deployment_consultations(
    client: TestClient, role: str
) -> None:
    """LL-3: explain-run, debug-run, review-deployment and analyze-drift."""
    tokens, ws, _ds = _configured_ws_with_csv(client)
    ids = _seed_run_pipeline_drift(client, tokens, ws)
    ro = _member_headers(ws, role, f"{role}@example.com")
    calls = [
        ("/api/v1/llm/explain-run", {"run_id": ids["run"]}),
        ("/api/v1/llm/debug-run", {"run_id": ids["run"]}),
        ("/api/v1/llm/review-deployment", {"pipeline_id": ids["pipeline"]}),
        ("/api/v1/llm/analyze-drift", {"drift_report_id": ids["report"]}),
    ]
    for url, body in calls:
        r = client.post(url, headers=ro, json=body)
        assert r.status_code == 403, (url, r.text)
        assert "cannot run LLM consultations" in r.json()["detail"], url
    assert (
        client.get(f"/api/v1/workspaces/{ws}/llm/consultations", headers=_auth(tokens)).json() == []
    )
    # Control: the same calls succeed for a writer, so the 403 is the role gate.
    writer = _member_headers(ws, "data_scientist", "writer@example.com")
    for url, body in calls:
        r = client.post(url, headers=writer, json=body)
        assert r.status_code == 200, (url, r.text)


# ----------------------------------------------- settings row (X-1)


def test_disabled_setting_is_still_returned(client: TestClient) -> None:
    """X-1: saving with Enabled unchecked keeps the key on file and says so."""
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    r = client.put(
        f"/api/v1/workspaces/{ws}/llm/settings",
        json={"provider": "anthropic", "model_name": "c", "api_key": "k", "enabled": False},
        headers=_auth(tokens),
    )
    assert r.status_code == 200, r.text
    body = client.get(f"/api/v1/workspaces/{ws}/llm/settings", headers=_auth(tokens)).json()
    assert body is not None
    assert body["enabled"] is False
    assert body["has_api_key"] is True
    # A disabled row is not usable: test-connection still needs an enabled one.
    r = client.post(f"/api/v1/workspaces/{ws}/llm/test-connection", headers=_auth(tokens))
    assert r.status_code == 400


def test_enabled_setting_wins_over_disabled_one(client: TestClient) -> None:
    tokens = _bootstrap(client)
    ws = client.get("/api/v1/workspaces", headers=_auth(tokens)).json()[0]["id"]
    for provider, enabled in (("anthropic", True), ("openai", True), ("openai", False)):
        client.put(
            f"/api/v1/workspaces/{ws}/llm/settings",
            json={"provider": provider, "model_name": "m", "api_key": "k", "enabled": enabled},
            headers=_auth(tokens),
        )
    body = client.get(f"/api/v1/workspaces/{ws}/llm/settings", headers=_auth(tokens)).json()
    # Both rows are disabled now; the one saved last is shown.
    assert body["provider"] == "openai"
    assert body["enabled"] is False


# ------------------------------------------- response language (X-3)


class _Capture:
    """Provider double recording the system prompt and answering with ``reply``."""

    def __init__(self, reply: dict) -> None:
        self.reply = reply
        self.systems: list[str] = []

    def factory(self, **_kw):
        outer = self

        class _P:
            name = "capture"
            model_name = "m"

            def complete(self, *, system, user, output_schema, **_k):  # noqa: ARG002
                outer.systems.append(system)
                return outer.reply

        return _P()


def _capture_provider(reply: dict) -> _Capture:
    from pycaret_server.llm.providers import register_provider

    cap = _Capture(reply)
    register_provider("anthropic", cap.factory)
    return cap


_BASE_REPLY = {
    "suggested_config_json": {},
    "suggested_action": "x",
    "reasoning_summary": "y",
    "risk_flags": [],
}


def test_accept_language_parsing() -> None:
    from pycaret_server.llm.language import language_directive, parse_accept_language

    assert parse_accept_language(None) == "en"
    assert parse_accept_language("") == "en"
    assert parse_accept_language("es") == "es"
    assert parse_accept_language("es-ES,es;q=0.9,en;q=0.8") == "es"
    assert parse_accept_language("en-US,en;q=0.9,es;q=0.8") == "en"
    assert parse_accept_language("fr;q=0.9, es;q=0.5") == "es"
    assert parse_accept_language("de, fr") == "en"
    assert parse_accept_language("es;q=0, en;q=0.1") == "en"
    assert parse_accept_language("es;q=abc") == "en"
    assert language_directive("en") == ""
    assert language_directive(None) == ""
    assert "Spanish" in language_directive("es")


def test_consultation_prompt_follows_accept_language(client: TestClient) -> None:
    tokens, ws, ds_id = _configured_ws_with_csv(client)
    cap = _capture_provider(_BASE_REPLY)
    body = {"data_source_id": ds_id, "workspace_id": ws}
    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers={**_auth(tokens), "Accept-Language": "es-ES,es;q=0.9"},
        json=body,
    )
    assert r.status_code == 200, r.text
    assert "RESPONSE LANGUAGE" in cap.systems[-1] and "Spanish" in cap.systems[-1]
    r = client.post(
        "/api/v1/llm/analyze-dataset",
        headers={**_auth(tokens), "Accept-Language": "en"},
        json=body,
    )
    assert r.status_code == 200, r.text
    assert "RESPONSE LANGUAGE" not in cap.systems[-1]
    r = client.post("/api/v1/llm/analyze-dataset", headers=_auth(tokens), json=body)
    assert "RESPONSE LANGUAGE" not in cap.systems[-1]


# ------------------------------------------------- verdict codes (X-4)


def test_verdict_codes_for_review_and_drift(client: TestClient) -> None:
    tokens, ws, _ds = _configured_ws_with_csv(client)
    ids = _seed_run_pipeline_drift(client, tokens, ws)
    h = _auth(tokens)

    _capture_provider({**_BASE_REPLY, "verdict": "block", "suggested_action": "No lo despliegues"})
    r = client.post(
        "/api/v1/llm/review-deployment", headers=h, json={"pipeline_id": ids["pipeline"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["response_json"]["verdict"] == "block"

    # Legacy English prefix, no verdict key: derived.
    _capture_provider({**_BASE_REPLY, "suggested_action": "APPROVE WITH CAVEATS: small sample"})
    r = client.post(
        "/api/v1/llm/review-deployment", headers=h, json={"pipeline_id": ids["pipeline"]}
    )
    assert r.json()["response_json"]["verdict"] == "caveats"

    _capture_provider({**_BASE_REPLY, "verdict": "retrain", "suggested_action": "Reentrena"})
    r = client.post("/api/v1/llm/analyze-drift", headers=h, json={"drift_report_id": ids["report"]})
    assert r.status_code == 200, r.text
    assert r.json()["response_json"]["verdict"] == "retrain"

    # Invalid code and no recognisable prefix: null, never a made-up value.
    _capture_provider({**_BASE_REPLY, "verdict": "maybe", "suggested_action": "Quizá"})
    r = client.post("/api/v1/llm/analyze-drift", headers=h, json={"drift_report_id": ids["report"]})
    assert r.json()["response_json"]["verdict"] is None
