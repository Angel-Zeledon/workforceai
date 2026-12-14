"""EU compliance pack: questionnaire, model card, record keeping, roles and limits."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.compliance import questionnaire as Q

PREDICT = "/api/v1/deployments/{slug}/predict"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def fake(monkeypatch):
    from pycaret_server import serving

    def predict(self, slug, path, rows):  # noqa: ARG001
        return [{"index": i, "prediction": "a"} for i, _ in enumerate(rows)], 1.0

    def input_columns(self, slug, path):  # noqa: ARG001
        return None

    monkeypatch.setattr(serving.DeploymentRegistry, "predict", predict)
    monkeypatch.setattr(serving.DeploymentRegistry, "input_columns", input_columns)


def _deployment(w: World, slug: str = "dep-a", with_trial: bool = False) -> str:
    from pycaret_server.db import Deployment, Pipeline
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        p = Pipeline(
            workspace_id=w.ws,
            name="churn-lr",
            stored_path="file:///x.pkl",
            model_id="lr",
            origin_run_id=w.run if with_trial else None,
            created_by=w.ids["admin"],
        )
        db.add(p)
        db.flush()
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=p.id,
            trial_id=w.trial if with_trial else None,
            run_id=w.run if with_trial else None,
            endpoint_slug=slug,
            status="active",
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return d.id


def _logs(dep_id: str) -> list:
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return list(
            db.query(PredictionLog)
            .filter(PredictionLog.deployment_id == dep_id)
            .order_by(PredictionLog.created_at)
            .all()
        )


# ------------------------------------------------------------ questionnaire


def test_classify_precedence_and_unsure():
    assert Q.classify({})["category"] == "minimal"
    assert Q.classify({"l_interacts": "yes"})["category"] == "limited"
    assert Q.classify({"l_interacts": "yes", "h_employment": "yes"})["category"] == "high"
    both = Q.classify({"h_employment": "yes", "p_social_scoring": "yes"})
    assert both["category"] == "prohibited" and both["triggers"] == ["p_social_scoring"]
    unsure = Q.classify({"h_education": "unsure"})
    assert unsure["category"] == "high" and unsure["unsure"] == ["h_education"]
    assert Q.classify({"h_education": "no"})["category"] == "minimal"


def test_validate_answers():
    assert Q.validate_answers({"h_education": "yes"}) == ({"h_education": "yes"}, None)
    assert Q.validate_answers({"nope": "yes"})[1] == "compliance_unknown_question"
    assert Q.validate_answers({"h_education": "maybe"})[1] == "compliance_bad_answer"
    assert Q.validate_answers([])[1] == "compliance_bad_answer"


@pytest.mark.parametrize("lang", ["en", "es"])
def test_definition_and_obligations_cover_every_category(lang):
    d = Q.definition(lang)
    ids = [q["id"] for s in d["stages"] for q in s["questions"]]
    assert ids == list(Q.QUESTION_IDS) and all(
        q["text"] for s in d["stages"] for q in s["questions"]
    )
    assert any(link["url"].startswith("https://eur-lex.europa.eu/") for link in d["links"])
    for cat in Q.CATEGORIES:
        info = Q.describe(cat, lang)
        assert info["obligations"] and info["name"] and info["disclaimer"]
    assert any(n.startswith("This deployment") for n in Q.describe("high", "en", decision=True)["notes"])


def test_questionnaire_endpoint(world: World):
    r = world.client.get("/api/v1/compliance/risk-questionnaire?lang=es", headers=world.h("wsviewer"))
    assert r.status_code == 200 and r.json()["version"] == Q.VERSION
    assert world.client.get("/api/v1/compliance/risk-questionnaire?lang=fr", headers=world.h("admin")).status_code == 422
    assert world.client.get("/api/v1/compliance/risk-questionnaire").status_code in (401, 403)


# ------------------------------------------------------- written fields, risk


def test_text_roles_and_limits(world: World):
    dep = _deployment(world)
    url = f"/api/v1/deployments/{dep}/compliance"
    r = world.client.get(url, headers=world.h("wsviewer"))
    assert r.status_code == 200 and r.json()["can_edit"] is False and r.json()["text"]["intended_use"] is None
    body = {"intended_use": "  Rank leads for the sales team.  ", "contact": "ml@example.com"}
    assert world.client.put(url, json=body, headers=world.h("wsviewer")).status_code == 403
    assert world.client.put(url, json=body, headers=world.h("outsider")).status_code == 403
    r = world.client.put(url, json=body, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    assert r.json()["text"]["intended_use"] == "Rank leads for the sales team."
    # An omitted field is kept, an empty one is cleared.
    r = world.client.put(url, json={"limitations": "Weak for new markets"}, headers=world.h("editor"))
    assert r.json()["text"]["intended_use"] == "Rank leads for the sales team."
    r = world.client.put(url, json={"contact": ""}, headers=world.h("editor"))
    assert r.json()["text"]["contact"] is None
    r = world.client.put(url, json={"intended_use": "x" * 4001}, headers=world.h("editor"))
    assert r.status_code == 422 and r.json()["code"] == "compliance_text_too_long"
    assert world.client.get(f"/api/v1/deployments/nope/compliance", headers=world.h("editor")).status_code == 404


def test_risk_assessment_flow(world: World):
    dep = _deployment(world)
    url = f"/api/v1/deployments/{dep}/compliance/risk?lang=es"
    r = world.client.put(url, json={"answers": {"h_employment": "yes"}}, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["category"] == "high" and body["triggers"] == ["h_employment"] and body["obligations"]
    assert world.client.put(url, json={"answers": {"h_employment": "yes"}}, headers=world.h("wsviewer")).status_code == 403
    bad = world.client.put(url, json={"answers": {"zzz": "yes"}}, headers=world.h("editor"))
    assert bad.status_code == 422 and bad.json()["code"] == "compliance_unknown_question"
    bad = world.client.put(url, json={"answers": {"h_education": "perhaps"}}, headers=world.h("editor"))
    assert bad.json()["code"] == "compliance_bad_answer"
    got = world.client.get(f"/api/v1/deployments/{dep}/compliance?lang=en", headers=world.h("wsviewer")).json()
    assert got["risk"]["category"] == "high" and got["risk"]["assessed_at"] and got["risk_answers"] == {"h_employment": "yes"}


# --------------------------------------------------------------- model card


@pytest.mark.parametrize("lang", ["en", "es"])
def test_model_card_json_and_pdf(world: World, lang: str):
    dep = _deployment(world, with_trial=True)
    world.client.put(
        f"/api/v1/deployments/{dep}/compliance",
        json={"intended_use": "Prioriza leads", "limitations": "No sirve para clientes nuevos"},
        headers=world.h("editor"),
    )
    world.client.put(
        f"/api/v1/deployments/{dep}/compliance/risk",
        json={"answers": {"l_interacts": "yes"}},
        headers=world.h("editor"),
    )
    r = world.client.get(f"/api/v1/deployments/{dep}/model-card?lang={lang}", headers=world.h("wsviewer"))
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["schema_version"] == 1 and card["lang"] == lang
    assert card["deployment"]["slug"] == "dep-a" and card["model"]["name"] == "churn-lr"
    assert card["intended_use"]["intended_use"] == "Prioriza leads"
    assert card["training"]["trained_by"] == "Admin" and "@" not in json.dumps(card["training"])
    assert card["risk"]["category"] == "limited"
    assert "fairness" in card["missing"] and card["fairness"] is None
    assert card["record_keeping"] == {"log_inputs": True, "log_outputs": True, "retention_days": None, "masked_columns": []}
    pdf = world.client.get(f"/api/v1/deployments/{dep}/model-card.pdf?lang={lang}", headers=world.h("wsviewer"))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"
    assert f"_model_card_{lang}.pdf" in pdf.headers["content-disposition"]
    assert world.client.get(f"/api/v1/deployments/{dep}/model-card", headers=world.h("outsider")).status_code == 403


def test_model_card_without_training_data(world: World):
    dep = _deployment(world, with_trial=False)
    card = world.client.get(f"/api/v1/deployments/{dep}/model-card", headers=world.h("admin")).json()
    assert card["training"] is None and {"training", "data", "performance"} <= set(card["missing"])
    pdf = world.client.get(f"/api/v1/deployments/{dep}/model-card.pdf?lang=es", headers=world.h("admin"))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_model_card_pdf_text_is_in_the_language(world: World):
    from pycaret_server.compliance import card_pdf

    dep = _deployment(world)
    for lang, needle in (("en", "Model card"), ("es", "Ficha del modelo")):
        card = world.client.get(f"/api/v1/deployments/{dep}/model-card?lang={lang}", headers=world.h("admin")).json()
        doc = card_pdf.build(card, "mymlflow")
        assert needle in doc.title


# ------------------------------------------------------------ record keeping


def test_default_logging_is_unchanged(world: World, fake):
    dep = _deployment(world)
    r = world.client.post(PREDICT.format(slug="dep-a"), json={"rows": [{"x": 1, "email": "a@b.co"}]}, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    [log] = _logs(dep)
    assert log.request_sample == [{"x": 1, "email": "a@b.co"}] and log.response_sample


def test_masking_inputs_off_and_outputs_off(world: World, fake):
    dep = _deployment(world)
    url = f"/api/v1/deployments/{dep}/record-keeping"
    assert world.client.put(url, json={"masked_columns": ["Email"]}, headers=world.h("editor")).status_code == 403
    r = world.client.put(url, json={"masked_columns": ["Email", "email", " phone "]}, headers=world.h("wsadmin"))
    assert r.status_code == 200, r.text
    assert r.json()["record_keeping"]["masked_columns"] == ["Email", "phone"]
    world.client.post(PREDICT.format(slug="dep-a"), json={"rows": [{"x": 1, "email": "a@b.co", "phone": "1"}]}, headers=world.h("editor"))
    [log] = _logs(dep)
    assert log.request_sample == [{"x": 1, "email": "***", "phone": "***"}]
    world.client.put(url, json={"log_inputs": False, "log_outputs": False}, headers=world.h("wsadmin"))
    world.client.post(PREDICT.format(slug="dep-a"), json={"rows": [{"x": 2}]}, headers=world.h("editor"))
    newest = _logs(dep)[-1]
    assert newest.request_sample is None and newest.response_sample is None and newest.n_rows == 1


def test_record_keeping_validation(world: World):
    dep = _deployment(world)
    url = f"/api/v1/deployments/{dep}/record-keeping"
    h = world.h("wsadmin")
    assert world.client.put(url, json={"retention_days": 0}, headers=h).json()["code"] == "record_retention_invalid"
    over = world.client.put(url, json={"retention_days": 99999}, headers=h)
    assert over.status_code == 402 and over.json()["code"] == "record_retention_over_plan"
    assert world.client.put(url, json={"masked_columns": ["a"] * 51}, headers=h).json()["code"] == "record_masked_columns_invalid"
    assert world.client.put(url, json={"masked_columns": [1]}, headers=h).status_code == 422
    ok = world.client.put(url, json={"retention_days": 30}, headers=h)
    assert ok.status_code == 200 and ok.json()["record_keeping"]["retention_days"] == 30


def test_plan_caps_retention(world: World, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.compliance import records
    from pycaret_server.config import PlanLimits

    dep = _deployment(world)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("free", PlanLimits(max_record_retention_days=30)))
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        assert records.retention_cap(db, world.ws) == 30
    r = world.client.put(f"/api/v1/deployments/{dep}/record-keeping", json={"retention_days": 31}, headers=world.h("wsadmin"))
    assert r.status_code == 402 and r.json()["params"]["cap"] == 30


def test_retention_prune(world: World, fake):
    from pycaret_server.compliance import records
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    dep, other = _deployment(world), _deployment(world, slug="dep-b")
    world.client.put(f"/api/v1/deployments/{dep}/record-keeping", json={"retention_days": 10}, headers=world.h("wsadmin"))
    now = datetime.now(UTC)
    with sess_mod.session_factory() as db:
        for d_id, age in ((dep, 30), (dep, 1), (other, 30)):
            db.add(PredictionLog(deployment_id=d_id, workspace_id=world.ws, request_id=f"r{age}{d_id[:4]}", n_rows=1, status="ok", created_at=now - timedelta(days=age)))
        db.commit()
        assert records.prune_expired(db) == 1
    assert len(_logs(dep)) == 1 and len(_logs(other)) == 1  # the other deployment has no retention


def test_scheduler_registers_the_retention_job():
    from pycaret_server import scheduler

    scheduler.schedule_record_retention()
    assert scheduler.get_scheduler().get_job(scheduler.RECORD_RETENTION_JOB_ID) is not None


def _seed_logs(w: World, dep: str, n: int, **extra) -> None:
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    base = datetime(2026, 1, 1, tzinfo=UTC)
    with sess_mod.session_factory() as db:
        for i in range(n):
            db.add(
                PredictionLog(
                    deployment_id=dep,
                    workspace_id=w.ws,
                    request_id=f"req-{i:04d}",
                    n_rows=1,
                    status="ok",
                    request_sample=[{"x": i, "email": "a@b.co"}],
                    response_sample=[{"index": 0, "prediction": "a"}],
                    created_at=base + timedelta(minutes=i),
                    **extra,
                )
            )
        db.commit()


def test_export_csv_jsonl_masks_and_roles(world: World):
    dep = _deployment(world)
    _seed_logs(world, dep, 5)
    url = f"/api/v1/deployments/{dep}/records/export"
    assert world.client.get(url, headers=world.h("editor")).status_code == 403
    assert world.client.get(url, headers=world.h("outsider")).status_code == 403
    world.client.put(f"/api/v1/deployments/{dep}/record-keeping", json={"masked_columns": ["email"]}, headers=world.h("wsadmin"))
    r = world.client.get(url, headers=world.h("wsadmin"))
    assert r.status_code == 200 and r.headers["x-export-truncated"] == "false" and r.headers["x-export-rows"] == "5"
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("created_at,request_id") and len(lines) == 6
    assert "a@b.co" not in r.text and "***" in r.text  # old rows are masked on the way out
    j = world.client.get(url + "?format=jsonl", headers=world.h("wsadmin"))
    rows = [json.loads(x) for x in j.text.strip().splitlines()]
    assert [x["request_id"] for x in rows] == [f"req-{i:04d}" for i in range(5)]
    assert rows[0]["input"] == [{"x": 0, "email": "***"}]
    assert j.headers["content-type"].startswith("application/x-ndjson")


def test_export_cap_range_and_errors(world: World, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RECORD_EXPORT_MAX_ROWS", "3")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_RECORD_EXPORT", "50")
    get_settings.cache_clear()
    dep = _deployment(world)
    _seed_logs(world, dep, 6)
    url = f"/api/v1/deployments/{dep}/records/export"
    h = world.h("wsadmin")
    r = world.client.get(url + "?format=jsonl", headers=h)
    assert r.headers["x-export-truncated"] == "true" and len(r.text.strip().splitlines()) == 3
    r = world.client.get(url + "?format=jsonl&limit=2", headers=h)
    assert len(r.text.strip().splitlines()) == 2
    r = world.client.get(url + "?format=jsonl&since=2026-01-01T00:02:00Z&until=2026-01-01T00:04:00Z", headers=h)
    assert [json.loads(x)["request_id"] for x in r.text.strip().splitlines()] == ["req-0002", "req-0003"]
    assert world.client.get(url + "?format=xml", headers=h).json()["code"] == "record_export_format_invalid"
    assert world.client.get(url + "?since=garbage", headers=h).json()["code"] == "record_export_bad_range"
    assert world.client.get(url + "?since=2026-02-01&until=2026-01-01", headers=h).json()["code"] == "record_export_bad_range"


def test_csv_cells_cannot_start_a_formula():
    from pycaret_server.compliance.records import _cell

    assert _cell("=1+1") == "'=1+1" and _cell(None) == "" and _cell("ok") == "ok" and _cell(3) == "3"


def test_demo_cannot_change_record_keeping_or_export():
    from pycaret_server import demo

    assert demo.route_restriction("PUT", "/api/v1/deployments/{deployment_id}/record-keeping")
    assert demo.route_restriction("GET", "/api/v1/deployments/{deployment_id}/records/export")
    assert demo.route_restriction("GET", "/api/v1/deployments/{deployment_id}/model-card") is None
    assert demo.route_restriction("PUT", "/api/v1/deployments/{deployment_id}/compliance") is None


def test_openapi_documents_every_route(client):
    spec = client.get("/api/v1/openapi.json").json()
    routes = [
        ("get", "/api/v1/compliance/risk-questionnaire"),
        ("get", "/api/v1/deployments/{deployment_id}/compliance"),
        ("put", "/api/v1/deployments/{deployment_id}/compliance"),
        ("put", "/api/v1/deployments/{deployment_id}/compliance/risk"),
        ("put", "/api/v1/deployments/{deployment_id}/compliance/role"),
        ("get", "/api/v1/workspaces/{workspace_id}/opt-outs"),
        ("post", "/api/v1/workspaces/{workspace_id}/opt-outs"),
        ("post", "/api/v1/workspaces/{workspace_id}/opt-outs/remove"),
        ("get", "/api/v1/deployments/{deployment_id}/model-card"),
        ("get", "/api/v1/deployments/{deployment_id}/model-card.pdf"),
        ("put", "/api/v1/deployments/{deployment_id}/record-keeping"),
        ("get", "/api/v1/deployments/{deployment_id}/records/export"),
    ]
    for method, path in routes:
        op = spec["paths"][path][method]
        assert op["tags"] == ["compliance"] and op.get("description"), path
    assert any(t["name"] == "compliance" for t in spec["tags"])


# ---------------------------------------------- sweep-a: audit, nested masking, external


def _audit_rows(w: World, action: str) -> list:
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return list(db.query(AuditLog).filter(AuditLog.action == action).all())


def test_record_export_and_model_card_exports_are_audited(world: World, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RATE_LIMIT_RECORD_EXPORT", "50")
    get_settings.cache_clear()
    dep = _deployment(world)
    _seed_logs(world, dep, 4)
    h = world.h("wsadmin")
    r = world.client.get(
        f"/api/v1/deployments/{dep}/records/export?format=jsonl&since=2026-01-01T00:01:00Z", headers=h
    )
    assert r.status_code == 200
    rows = _audit_rows(world, "compliance.records_export")
    assert len(rows) == 1
    row = rows[0]
    assert row.target_id == dep and row.workspace_id == world.ws and row.user_id == world.ids["wsadmin"]
    assert row.payload["format"] == "jsonl" and row.payload["rows"] == 3 and row.payload["since"]
    # a refused export (not admin) leaves no audit row
    world.client.get(f"/api/v1/deployments/{dep}/records/export", headers=world.h("editor"))
    assert len(_audit_rows(world, "compliance.records_export")) == 1
    # the model card, JSON and PDF
    world.client.get(f"/api/v1/deployments/{dep}/model-card", headers=world.h("viewer"))
    world.client.get(f"/api/v1/deployments/{dep}/model-card.pdf", headers=world.h("viewer"))
    cards = _audit_rows(world, "compliance.model_card_export")
    assert sorted(c.payload["format"] for c in cards) == ["json", "pdf"]


def test_masking_reaches_nested_keys_and_dotted_paths():
    from pycaret_server.compliance.records import MASK, mask_rows

    row = {
        "x": 1,
        "Email": "a@b.co",
        "customer": {"Email": "c@d.co", "address": {"street": "Main 1", "city": "Rome"}},
        "contacts": [{"email": "e@f.co", "name": "n"}, {"phone": "1"}],
    }
    out = mask_rows([row], ["email", "customer.address.street"])[0]
    assert out["Email"] == MASK and out["customer"]["Email"] == MASK
    assert out["customer"]["address"] == {"street": MASK, "city": "Rome"}
    assert out["contacts"][0] == {"email": MASK, "name": "n"} and out["contacts"][1] == {"phone": "1"}
    assert row["customer"]["Email"] == "c@d.co"  # the input is not modified
    # a whole nested object can be masked by its name
    assert mask_rows([row], ["customer"])[0]["customer"] == MASK
    # absurdly deep nesting is masked rather than let through
    deep: dict = {"v": "secret"}
    for _ in range(40):
        deep = {"k": deep}
    assert "secret" not in json.dumps(mask_rows([deep], ["email"]))
    # non-dict rows and an empty list of columns are unchanged
    assert mask_rows(["raw"], ["email"]) == ["raw"] and mask_rows([row], []) == [row]


def test_export_masks_nested_keys_in_old_rows(world: World):
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    dep = _deployment(world)
    with sess_mod.session_factory() as db:
        db.add(
            PredictionLog(
                deployment_id=dep,
                workspace_id=world.ws,
                request_id="n1",
                n_rows=1,
                status="ok",
                request_sample=[{"who": {"email": "a@b.co"}}],
                response_sample=[],
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        db.commit()
    h = world.h("wsadmin")
    world.client.put(f"/api/v1/deployments/{dep}/record-keeping", json={"masked_columns": ["email"]}, headers=h)
    r = world.client.get(f"/api/v1/deployments/{dep}/records/export?format=jsonl", headers=h)
    assert "a@b.co" not in r.text and json.loads(r.text)["input"] == [{"who": {"email": "***"}}]


def _external(w: World) -> str:
    from pycaret_server.db import Deployment, ExternalDeployment
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        d = Deployment(
            workspace_id=w.ws,
            endpoint_slug="ext-test",
            status="external",
            auth_mode="api-key",
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.flush()
        ext = ExternalDeployment(
            workspace_id=w.ws, deployment_id=d.id, name="ext", platform="docker", created_by=w.ids["admin"]
        )
        db.add(ext)
        db.commit()
        return ext.id


def test_external_deployments_can_configure_masking_and_retention(world: World, monkeypatch):
    from pycaret_server.compliance.records import settings_for, stored_inputs
    from pycaret_server.config import get_settings
    from pycaret_server.db import ExternalDeployment
    from pycaret_server.db import session as sess_mod

    monkeypatch.setenv("PYCARET_RATE_LIMIT_RECORD_EXPORT", "50")
    get_settings.cache_clear()
    ext = _external(world)
    url = f"/api/v1/external-deployments/{ext}/record-keeping"
    assert world.client.put(url, json={}, headers=world.h("editor")).status_code == 403
    assert world.client.put(url, json={}, headers=world.h("outsider")).status_code in (403, 404)
    assert world.client.get(url, headers=world.h("outsider")).status_code in (403, 404)
    assert world.client.get(url.replace(ext, "nope"), headers=world.h("wsadmin")).json()["code"] == (
        "external_deployment_not_found"
    )
    r = world.client.put(
        url, json={"masked_columns": ["email"], "retention_days": 30}, headers=world.h("wsadmin")
    )
    assert r.status_code == 200 and r.json()["retention_days"] == 30
    assert r.json()["masked_columns"] == ["email"]
    got = world.client.get(url, headers=world.h("viewer")).json()
    assert got["masked_columns"] == ["email"]
    bad = world.client.put(url, json={"retention_days": 0}, headers=world.h("wsadmin"))
    assert bad.json()["code"] == "record_retention_invalid"
    with sess_mod.session_factory() as db:
        dep_id = db.get(ExternalDeployment, ext).deployment_id
        assert settings_for(db, dep_id).rk_retention_days == 30
        assert stored_inputs(db, dep_id, [{"email": "a@b.co", "x": 1}]) == [{"email": "***", "x": 1}]
    # the hosted route still refuses the hidden row
    assert world.client.put(
        f"/api/v1/deployments/{dep_id}/record-keeping", json={}, headers=world.h("wsadmin")
    ).status_code == 404
    # export works and is audited
    ex = world.client.get(f"/api/v1/external-deployments/{ext}/records/export", headers=world.h("wsadmin"))
    assert ex.status_code == 200
    assert world.client.get(
        f"/api/v1/external-deployments/{ext}/records/export", headers=world.h("editor")
    ).status_code == 403
    assert len(_audit_rows(world, "compliance.records_export")) == 1


def test_demo_cannot_change_external_record_keeping_or_export():
    from pycaret_server import demo

    assert demo.route_restriction("PUT", "/api/v1/external-deployments/{external_id}/record-keeping")
    assert demo.route_restriction("GET", "/api/v1/external-deployments/{external_id}/records/export")
